import asyncio
import json
from types import SimpleNamespace

import pytest

from app.ai_modules.aqua_quest import ai_generator
from app.ai_modules.aqua_quest.db import reset_aqua_quest_engine
from app.ai_modules.aqua_quest.stages import get_preset_stages, is_stage_solvable


@pytest.fixture(autouse=True)
def isolated_aqua_db(tmp_path, monkeypatch):
    db_file = tmp_path / "test_aqua_quest.db"
    monkeypatch.setenv("AQUA_QUEST_DATABASE_URL", f"sqlite:///{db_file.as_posix()}")
    reset_aqua_quest_engine()
    yield
    reset_aqua_quest_engine()


def _register_and_login(client, username: str) -> dict[str, str]:
    res = client.post(
        "/api/auth/register",
        json={
            "username": username,
            "name": "게임유저",
            "email": f"{username}@example.com",
            "password": "Password!123",
        },
    )
    assert res.status_code == 201
    login = client.post(
        "/api/auth/login",
        json={"username": username, "password": "Password!123"},
    )
    assert login.status_code == 200
    return {"Authorization": f"Bearer {login.json()['access_token']}"}


def test_all_11_preset_stages_meet_difficulty_counts_size_speed_and_solvability():
    stages = get_preset_stages()
    assert len(stages) == 11

    counts = {}
    for st in stages:
        counts[st["difficulty"]] = counts.get(st["difficulty"], 0) + 1
        assert st["rows"] >= 20
        assert st["cols"] >= 20
        assert st["max_dry_steps"] == 10
        assert st["trail_duration_ms"] == 3000
        assert 60 <= st["time_limit_seconds"] <= 240
        # Enemy speed must be ~1.2x player speed
        ratio = st["player_step_ms"] / st["enemy_step_ms"]
        assert abs(ratio - 1.2) < 0.01
        assert len(st["treasures"]) >= 4
        assert len(st["enemies"]) >= 1
        assert is_stage_solvable(st, max_dry=10), f"Stage {st['stage_number']} failed solvability check"

    assert counts == {"easy": 3, "normal": 3, "hard": 2, "master": 3}


def test_aqua_quest_init_preset_fetch_and_ai_adaptive_generation(client):
    headers = _register_and_login(client, "aqua_player_1")

    # 1) Init returns all 11 presets and initial Stage 1
    init_res = client.post(
        "/api/ai-apps/app-08/run",
        json={"action": "init"},
        headers=headers,
    )
    assert init_res.status_code == 200
    data = init_res.json()["result"]
    assert len(data["presets"]) == 11
    assert data["preset_counts"] == {"easy": 3, "normal": 3, "hard": 2, "master": 3}
    assert data["initial_stage"]["rows"] >= 20
    assert data["initial_stage"]["cols"] >= 20

    # 2) Fetch Master preset stage 11 (without using AI API)
    st11_res = client.post(
        "/api/ai-apps/app-08/run",
        json={"action": "get_preset_stage", "stage_number": 11},
        headers=headers,
    )
    assert st11_res.status_code == 200
    st11 = st11_res.json()["result"]["stage"]
    assert st11["difficulty"] == "master"
    assert st11["rows"] == 24 and st11["cols"] == 24

    # 3) AI adaptive next stage for easy_clear -> steps up difficulty (easy -> normal)
    gen_easy = client.post(
        "/api/ai-apps/app-08/run",
        json={
            "action": "generate_next_stage",
            "current_stage_number": 1,
            "current_difficulty": "easy",
            "outcome": "easy_clear",
            "elapsed_seconds": 14.2,
            "max_dry_steps": 4,
            "retries": 0,
            "treasures_collected": 4,
            "treasures_total": 4,
        },
        headers=headers,
    )
    assert gen_easy.status_code == 200
    st_easy_next = gen_easy.json()["result"]["stage"]
    assert st_easy_next["source"] == "ai"
    assert st_easy_next["stage_number"] == 2
    assert st_easy_next["difficulty"] == "normal"
    assert st_easy_next["rows"] >= 20 and st_easy_next["cols"] >= 20
    assert is_stage_solvable(st_easy_next, max_dry=10)
    assert "쉽게 클리어" in st_easy_next["ai_note"]

    # 4) AI adaptive next stage for gameover (dry_steps) -> steps down difficulty & assists
    gen_over = client.post(
        "/api/ai-apps/app-08/run",
        json={
            "action": "generate_next_stage",
            "current_stage_number": 5,
            "current_difficulty": "hard",
            "outcome": "gameover",
            "death_reason": "dry_steps",
            "elapsed_seconds": 22.0,
            "max_dry_steps": 11,
            "retries": 1,
            "treasures_collected": 3,
            "treasures_total": 8,
        },
        headers=headers,
    )
    assert gen_over.status_code == 200
    st_over_next = gen_over.json()["result"]["stage"]
    assert st_over_next["source"] == "ai"
    assert st_over_next["stage_number"] == 5
    assert st_over_next["difficulty"] == "normal"
    assert is_stage_solvable(st_over_next, max_dry=10)
    assert "10칸" in st_over_next["ai_note"]

    # 5) AI adaptive next stage for hard_clear -> keeps difficulty and reinforces safe water
    gen_hard = client.post(
        "/api/ai-apps/app-08/run",
        json={
            "action": "generate_next_stage",
            "current_stage_number": 4,
            "current_difficulty": "normal",
            "outcome": "hard_clear",
            "elapsed_seconds": 95.0,
            "max_dry_steps": 9,
            "retries": 2,
            "treasures_collected": 6,
            "treasures_total": 6,
        },
        headers=headers,
    )
    assert gen_hard.status_code == 200
    st_hard_next = gen_hard.json()["result"]["stage"]
    assert st_hard_next["difficulty"] == "normal"
    assert st_hard_next["stage_number"] == 5
    assert is_stage_solvable(st_hard_next, max_dry=10)
    assert "어렵게 클리어" in st_hard_next["ai_note"]

    # 6) AI custom stage options: enemy/obstacle count+size/prey boost + custom comment
    gen_boost = client.post(
        "/api/ai-apps/app-08/run",
        json={
            "action": "generate_next_stage",
            "current_stage_number": 2,
            "current_difficulty": "normal",
            "outcome": "clear",
            "elapsed_seconds": 35.0,
            "max_dry_steps": 5,
            "retries": 0,
            "treasures_collected": 7,
            "treasures_total": 7,
            "enemy_count_adj": "increase",
            "obstacle_count_adj": "increase",
            "obstacle_size_adj": "large",
            "prey_count_adj": "boost",
            "custom_comment": "큰 바위 방해물과 먹이를 아주 많이 배치해 주세요",
        },
        headers=headers,
    )
    assert gen_boost.status_code == 200
    st_boost = gen_boost.json()["result"]["stage"]
    assert st_boost["source"] == "ai"
    assert is_stage_solvable(st_boost, max_dry=10)
    assert "큰 바위 방해물과 먹이를 아주 많이 배치해 주세요" in st_boost["ai_note"]
    assert len(st_boost["treasures"]) >= 12
    assert len(st_boost["enemies"]) >= 4

    gen_light = client.post(
        "/api/ai-apps/app-08/run",
        json={
            "action": "generate_next_stage",
            "current_stage_number": 2,
            "current_difficulty": "normal",
            "outcome": "clear",
            "elapsed_seconds": 35.0,
            "max_dry_steps": 5,
            "retries": 0,
            "treasures_collected": 7,
            "treasures_total": 7,
            "enemy_count_adj": "decrease",
            "obstacle_count_adj": "decrease",
            "obstacle_size_adj": "small",
            "prey_count_adj": "decrease",
            "custom_comment": "방해물을 작고 적게 연습용으로 만들어 주세요",
        },
        headers=headers,
    )
    assert gen_light.status_code == 200
    st_light = gen_light.json()["result"]["stage"]
    assert is_stage_solvable(st_light, max_dry=10)
    assert "방해물을 작고 적게 연습용으로 만들어 주세요" in st_light["ai_note"]
    assert len(st_boost["treasures"]) > len(st_light["treasures"])
    assert len(st_boost["enemies"]) > len(st_light["enemies"])

    def _count_interior_walls(st_obj: dict) -> int:
        g = st_obj["grid"]
        return sum(
            1
            for r in range(1, len(g) - 1)
            for c in range(1, len(g[r]) - 1)
            if g[r][c] == "#"
        )

    assert _count_interior_walls(st_boost) > _count_interior_walls(st_light)

    # Run history was persisted in isolated aqua_quest.db
    assert len(gen_light.json()["result"]["recent_runs"]) >= 5


def test_aqua_quest_clear_vs_fail_complexity_progression(client):
    """Same starting stage & difficulty: easy_clear must be harder/more complex than gameover."""
    from app.ai_modules.aqua_quest.stages import DIFFICULTY_ORDER

    headers = _register_and_login(client, "aqua_cmp_player")

    clear_res = client.post(
        "/api/ai-apps/app-08/run",
        json={
            "action": "generate_next_stage",
            "current_stage_number": 3,
            "current_difficulty": "normal",
            "outcome": "easy_clear",
            "elapsed_seconds": 15.0,
            "max_dry_steps": 4,
            "retries": 0,
            "treasures_collected": 7,
            "treasures_total": 7,
        },
        headers=headers,
    )
    assert clear_res.status_code == 200
    st_clear = clear_res.json()["result"]["stage"]

    fail_collision_res = client.post(
        "/api/ai-apps/app-08/run",
        json={
            "action": "generate_next_stage",
            "current_stage_number": 3,
            "current_difficulty": "normal",
            "outcome": "gameover",
            "death_reason": "enemy_collision",
            "elapsed_seconds": 18.0,
            "max_dry_steps": 6,
            "retries": 2,
            "treasures_collected": 2,
            "treasures_total": 7,
        },
        headers=headers,
    )
    assert fail_collision_res.status_code == 200
    st_fail_col = fail_collision_res.json()["result"]["stage"]

    fail_dry_res = client.post(
        "/api/ai-apps/app-08/run",
        json={
            "action": "generate_next_stage",
            "current_stage_number": 3,
            "current_difficulty": "normal",
            "outcome": "gameover",
            "death_reason": "dry_steps",
            "elapsed_seconds": 25.0,
            "max_dry_steps": 10,
            "retries": 2,
            "treasures_collected": 3,
            "treasures_total": 7,
        },
        headers=headers,
    )
    assert fail_dry_res.status_code == 200
    st_fail_dry = fail_dry_res.json()["result"]["stage"]

    # Difficulty steps UP on easy_clear (normal -> hard) and DOWN on gameover (normal -> easy)
    assert DIFFICULTY_ORDER.index(st_clear["difficulty"]) > DIFFICULTY_ORDER.index(st_fail_col["difficulty"])
    assert DIFFICULTY_ORDER.index(st_clear["difficulty"]) > DIFFICULTY_ORDER.index(st_fail_dry["difficulty"])
    assert st_clear["difficulty"] == "hard"
    assert st_fail_col["difficulty"] == "easy"
    assert st_fail_dry["difficulty"] == "easy"

    # Enemy & prey counts are strictly higher on easy_clear than gameover
    assert len(st_clear["enemies"]) > len(st_fail_col["enemies"])
    assert len(st_clear["enemies"]) > len(st_fail_dry["enemies"])
    assert len(st_clear["treasures"]) > len(st_fail_col["treasures"])
    assert len(st_clear["treasures"]) > len(st_fail_dry["treasures"])

    # Every generated stage remains solvable within 10 dry steps
    assert is_stage_solvable(st_clear, max_dry=10)
    assert is_stage_solvable(st_fail_col, max_dry=10)
    assert is_stage_solvable(st_fail_dry, max_dry=10)

    def _water_ratio(st_obj: dict) -> float:
        water = sum(1 for row in st_obj["grid"] for ch in row if ch == "W")
        return water / (st_obj["rows"] * st_obj["cols"])

    # dry_steps gameover grants higher water/oasis density compared to clear (normalized for board size)
    assert _water_ratio(st_fail_dry) > _water_ratio(st_clear)


def test_ai_generator_uses_deterministic_solvable_fallback_when_provider_fails(monkeypatch):
    class FakeClient:
        provider = "test-provider"
        default_model = "test-model"

        async def chat_completion(self, **_kwargs):
            raise RuntimeError("provider unavailable")

    client = FakeClient()
    monkeypatch.setattr(ai_generator, "get_openai_client", lambda: client)
    monkeypatch.setattr(
        ai_generator,
        "get_settings",
        lambda: SimpleNamespace(OPENAI_MOCK_MODE=False),
    )
    args = {
        "next_stage_number": 3,
        "outcome": "gameover",
        "current_difficulty": "normal",
        "death_reason": "dry_steps",
        "user_id": 42,
        "custom_comment": "안전한 물길을 늘려 주세요",
    }

    stage, provider, model = asyncio.run(ai_generator.generate_ai_next_stage(**args))
    repeated_stage, _, _ = asyncio.run(ai_generator.generate_ai_next_stage(**args))

    assert (provider, model) == ("test-provider", "test-model")
    assert stage == repeated_stage
    assert stage["stage_number"] == 3
    assert stage["difficulty"] == "easy"
    assert "안전한 물길을 늘려 주세요" in stage["ai_note"]
    assert is_stage_solvable(stage, max_dry=10)


def test_ai_generator_falls_back_when_provider_returns_invalid_json(monkeypatch):
    class FakeClient:
        provider = "test-provider"
        default_model = "test-model"

        async def chat_completion(self, **_kwargs):
            return "스테이지 정보는 {잘못된 JSON}"

    monkeypatch.setattr(ai_generator, "get_openai_client", lambda: FakeClient())
    monkeypatch.setattr(
        ai_generator,
        "get_settings",
        lambda: SimpleNamespace(OPENAI_MOCK_MODE=False),
    )

    stage, _, _ = asyncio.run(
        ai_generator.generate_ai_next_stage(
            next_stage_number=2,
            outcome="clear",
            current_difficulty="easy",
            user_id=7,
        )
    )

    assert stage["title"].startswith("AI Stage 2")
    assert is_stage_solvable(stage, max_dry=10)


def test_ai_generator_preserves_user_adjustments_against_ai_counts(monkeypatch):
    response = {
        "title": "물길 탐험",
        "subtitle": "안전한 길을 찾아요",
        "ai_note": "새로운 스테이지입니다.",
        "rows": 10,
        "cols": 99,
        "enemy_count": 1,
        "treasure_count": 3,
        "wall_clusters": 1,
        "wall_cluster_size": "small",
        "extra_oases": 50,
        "layout_seed": 12345,
    }

    class FakeClient:
        provider = "test-provider"
        default_model = "test-model"

        async def chat_completion(self, **_kwargs):
            return json.dumps(response, ensure_ascii=False)

    monkeypatch.setattr(ai_generator, "get_openai_client", lambda: FakeClient())
    monkeypatch.setattr(
        ai_generator,
        "get_settings",
        lambda: SimpleNamespace(OPENAI_MOCK_MODE=False),
    )

    stage, _, _ = asyncio.run(
        ai_generator.generate_ai_next_stage(
            next_stage_number=2,
            outcome="clear",
            current_difficulty="normal",
            enemy_count_adj="increase",
            obstacle_count_adj="increase",
            obstacle_size_adj="large",
            prey_count_adj="boost",
            custom_comment="코브라와 먹이를 충분히 배치해 주세요",
        )
    )

    assert stage["rows"] == 20
    assert stage["cols"] == 26
    assert len(stage["enemies"]) >= 5
    assert len(stage["treasures"]) >= 13
    assert "코브라와 먹이를 충분히 배치해 주세요" in stage["ai_note"]
    assert is_stage_solvable(stage, max_dry=10)


def test_aqua_quest_handler_record_result_and_ai_generator_branches(client, monkeypatch):
    headers = _register_and_login(client, "aqua_extra_player")

    # record_result with auto-classified outcomes + unknown action
    rec_easy = client.post(
        "/api/ai-apps/app-08/run",
        json={
            "action": "record_result",
            "stage_number": 1,
            "stage_title": "Stage 1",
            "difficulty": "easy",
            "cleared": True,
            "elapsed_seconds": 12.0,
            "target_clear_seconds": 45.0,
            "max_dry_steps": 4,
            "retries": 0,
            "treasures_collected": 4,
            "treasures_total": 4,
        },
        headers=headers,
    )
    assert rec_easy.status_code == 200
    assert rec_easy.json()["result"]["outcome"] == "easy_clear"

    rec_hard = client.post(
        "/api/ai-apps/app-08/run",
        json={
            "action": "record_result",
            "stage_number": 2,
            "cleared": True,
            "elapsed_seconds": 70.0,
            "target_clear_seconds": 45.0,
            "max_dry_steps": 9,
            "retries": 2,
        },
        headers=headers,
    )
    assert rec_hard.status_code == 200
    assert rec_hard.json()["result"]["outcome"] == "hard_clear"

    rec_over = client.post(
        "/api/ai-apps/app-08/run",
        json={
            "action": "record_result",
            "stage_number": 2,
            "cleared": False,
            "death_reason": "time_out",
        },
        headers=headers,
    )
    assert rec_over.status_code == 200
    assert rec_over.json()["result"]["outcome"] == "gameover"

    bad_act = client.post(
        "/api/ai-apps/app-08/run",
        json={"action": "unknown_action"},
        headers=headers,
    )
    assert bad_act.status_code == 200
    assert "지원하지 않는 action" in bad_act.json()["result"]["error"]

    # classify_stage_outcome & compute_adaptation_plan edge branches
    assert ai_generator.classify_stage_outcome(
        cleared=True, elapsed_seconds=35.0, target_clear_seconds=45.0, max_dry_steps=7, retries=1
    ) == "clear"
    for reason in ("water_evaporated", "time_out", None):
        plan = ai_generator.compute_adaptation_plan(
            outcome="gameover", current_difficulty="normal", death_reason=reason, prey_count_adj="increase"
        )
        assert plan["next_difficulty"] == "easy"
        assert "먹이 수 증가" in plan["applied_tags"]

    # _extract_json_block empty/no-braces
    assert ai_generator._extract_json_block("") is None
    assert ai_generator._extract_json_block("plain text") is None

    # Non-mock LLM returning decrease clamps & explicit grid path
    preset1 = get_preset_stages()[0]
    explicit_reply = json.dumps(
        {
            "title": "직접 그리드 스테이지",
            "subtitle": "커스텀 격자",
            "ai_note": "직접 설계",
            "grid": preset1["grid"],
            "player_start": preset1["player_start"],
            "treasures": preset1["treasures"],
            "enemies": preset1["enemies"],
        },
        ensure_ascii=False,
    )

    class FakeClient:
        provider = "p"
        default_model = "m"

        def __init__(self, reply):
            self._reply = reply

        async def chat_completion(self, **_kwargs):
            return self._reply

    monkeypatch.setattr(ai_generator, "get_settings", lambda: SimpleNamespace(OPENAI_MOCK_MODE=False))
    monkeypatch.setattr(ai_generator, "get_openai_client", lambda: FakeClient(explicit_reply))
    st_grid, _, _ = asyncio.run(
        ai_generator.generate_ai_next_stage(
            next_stage_number=2,
            outcome="clear",
            current_difficulty="easy",
        )
    )
    assert st_grid["title"] == "직접 그리드 스테이지"
    assert is_stage_solvable(st_grid, max_dry=10)

    # Non-mock decrease clamps
    dec_reply = json.dumps(
        {
            "title": "감소 스테이지",
            "subtitle": "완화",
            "ai_note": "완화됨",
            "enemy_count": 9,
            "treasure_count": 18,
            "wall_clusters": 20,
            "wall_cluster_size": "large",
        },
        ensure_ascii=False,
    )
    monkeypatch.setattr(ai_generator, "get_openai_client", lambda: FakeClient(dec_reply))
    st_dec, _, _ = asyncio.run(
        ai_generator.generate_ai_next_stage(
            next_stage_number=3,
            outcome="clear",
            current_difficulty="normal",
            enemy_count_adj="decrease",
            obstacle_count_adj="decrease",
            prey_count_adj="decrease",
        )
    )
    assert len(st_dec["enemies"]) <= 3
    assert is_stage_solvable(st_dec, max_dry=10)


def test_aqua_quest_stages_solvability_and_repair_edge_cases():
    from app.ai_modules.aqua_quest import stages

    # is_stage_solvable False branches: undersized grid, non-water start, no treasures, wall treasure, unreachable treasure
    assert stages.is_stage_solvable({"grid": ["W" * 10] * 10, "player_start": {"r": 1, "c": 1}, "treasures": [{"r": 2, "c": 2}]}) is False
    dry_grid = ["#" * 20] + ["#" + "." * 18 + "#" for _ in range(18)] + ["#" * 20]
    assert stages.is_stage_solvable({"grid": dry_grid, "player_start": {"r": 2, "c": 2}, "treasures": [{"r": 5, "c": 5}]}) is False

    w_grid = [list(row) for row in dry_grid]
    w_grid[2][2] = "W"
    w_grid[2][3] = "W"
    w_grid[5][5] = "#"
    g_str = ["".join(r) for r in w_grid]
    assert stages.is_stage_solvable({"grid": g_str, "player_start": {"r": 2, "c": 2}, "treasures": []}) is False
    assert stages.is_stage_solvable({"grid": g_str, "player_start": {"r": 2, "c": 2}, "treasures": [{"r": 5, "c": 5}]}) is False
    assert stages.is_stage_solvable({"grid": g_str, "player_start": {"r": 2, "c": 2}, "treasures": [{"r": 17, "c": 17}]}) is False

    # validate_and_repair_stage: tiny grid padded to 20x20, wall barrier carved with stepping-stone oases, bad enemy moved
    walled_grid = ["#" * 20] + ["#" + "." * 18 + "#" for _ in range(18)] + ["#" * 20]
    walled_rows = [list(r) for r in walled_grid]
    for r in range(1, 19):
        walled_rows[r][9] = "#"  # solid vertical barrier isolating right half
    repaired = stages.validate_and_repair_stage(
        {
            "stage_number": 9,
            "grid": ["".join(r) for r in walled_rows],
            "player_start": {"r": 2, "c": 2},
            "treasures": [
                {"r": 2, "c": 2},    # duplicate of player_start -> skipped
                {"r": 9, "c": 9},    # sits on '#' -> cleared to '.'
                {"r": 2, "c": 3},    # sits on 'W' -> cleared to '.'
                {"r": 17, "c": 17},  # isolated far corner -> forces stepping-stone oasis carving
            ],
            "enemies": [
                {"r": 2, "c": 2, "dir": 0},  # too close to player -> relocated to valid water
            ],
            "difficulty": "unknown_diff",
            "time_limit_seconds": 120,
        }
    )
    assert repaired["rows"] == 20 and repaired["cols"] == 20
    assert repaired["difficulty"] == "easy"
    assert repaired["time_limit_seconds"] == 120
    assert len(repaired["enemies"]) >= 1
    assert stages.is_stage_solvable(repaired, max_dry=10)

    # Tiny undersized grid with no treasures & no enemies -> auto-repaired with fallback treasure & enemy
    tiny = stages.validate_and_repair_stage({"grid": ["W."], "treasures": [], "enemies": []})
    assert tiny["rows"] == 20 and tiny["cols"] == 20
    assert len(tiny["treasures"]) >= 1
    assert stages.is_stage_solvable(tiny, max_dry=10)
