"""brain-check 단독 테스트: pytest tests/apps/test_brain_check.py

세 부분으로 나뉩니다.
1. 문제 생성·채점(games) 단위 테스트: DB·AI 없이 seed 고정으로 결과를 정확히 확인합니다.
2. API 흐름 테스트: 시작 → 제출 → 기록 → 해설 (Mock 모드, 결정적)
3. 전용 DB 테스트
"""

import pytest
from sqlalchemy import inspect

from datetime import timedelta

from app.ai_modules.brain_check import (
    MODULE, _compat, db as bc_db, digits, games, habit, hanoi, leaderboard, rotation, sets, standing, stroop,
)
from app.ai_modules.brain_check.prompt import mock_set_report
from app.ai_modules.brain_check.prompt import mock_explanation
from app.ai_modules.brain_check.team_entry import TEAM_SLUG

# 개발 포털은 서비스 정의(MODULE)의 slug, 팀 포털은 자리 번호(app-12)로 등록됩니다. 같은 파일을 두 곳에서 씁니다.
SLUG = MODULE.slug if MODULE is not None else TEAM_SLUG
RUN_URL = f"/api/ai-apps/{SLUG}/run"


@pytest.fixture(autouse=True)
def isolated_service_db(tmp_path, monkeypatch):
    """테스트마다 서비스 전용 DB를 새 임시 파일로 바꿉니다 (포털 DB와 별개라 코어 conftest가 비워 주지 않음)."""
    path = tmp_path / "brain_check_test.db"
    monkeypatch.setenv("BRAIN_CHECK_DATABASE_URL", f"sqlite:///{path.as_posix()}")
    bc_db.reset_engine()
    yield path
    bc_db.reset_engine()


def _headers(client, name: str = "brain_check_user") -> dict[str, str]:
    user = {
        "username": name,
        "name": "역량 게임 연습장 테스터",
        "email": f"{name}@example.com",
        "password": "Password!123",
    }
    client.post("/api/auth/register", json=user)
    token = client.post(
        "/api/auth/login",
        json={"username": user["username"], "password": user["password"]},
    ).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def _post(client, headers, payload):
    return client.post(RUN_URL, headers=headers, json=payload)


def _stored_items(session_id: str) -> list[dict]:
    """테스트만 정답을 알기 위해 DB에서 원본 문제를 꺼냅니다 (API는 정답을 주지 않으므로)."""
    with bc_db.service_session(None) as s:
        return s.get(bc_db.GameSession, session_id).items


# ---------- 1. 문제 생성·채점 ----------
def test_same_seed_makes_same_game():
    assert games.make_nback(42) == games.make_nback(42)
    assert games.make_rule(42) == games.make_rule(42)
    assert games.make_rule(42) != games.make_rule(43)


def test_generated_games_follow_rules():
    # 시드 200개를 테스트 하나 안에서 돕니다. 테스트를 200개로 나누면 코어 conftest가 매번 포털 DB를 새로 만들어 몇 분이 걸립니다.
    for seed in range(200):
        _check_generated(seed)


def _check_generated(seed):
    for level in range(1, 7):
        config, nback = games.make_nback(seed, level)
        assert config["n"] == level and len(nback) == level + 20
        for i, it in enumerate(nback):
            # 일치 표시와 실제 도형이 어긋나면(우연한 일치 포함) 채점이 틀어집니다.
            assert (i >= level and it["shape"] == nback[i - level]["shape"]) == it["is_target"]
        # 판단할 칸은 단계와 상관없이 20개, 그중 일치 칸은 20~40%
        assert sum(it["judged"] for it in nback) == 20
        assert 4 <= sum(it["is_target"] for it in nback) <= 8

    _, rule = games.make_rule(seed)
    assert [q["category"] for q in rule][6:] == ["combo"] * 4
    for q in rule:
        assert len({str(o) for o in q["options"]}) == 4  # 보기가 겹치면 정답이 둘이 됩니다
        # 세모는 120°마다 같은 모양이라 45° 회전이 헷갈립니다. 회전 규칙은 겹치는 각도가 없는 화살표만 씁니다.
        if "rotate" in q["rules"]:
            assert all(t["shape"] == "arrow" for t in q["sequence"] + q["options"])
        assert 0 <= q["answer"] <= 3


def test_nback_level_range_and_recommendation():
    with pytest.raises(ValueError):
        games.make_nback(1, 7)
    assert games.recommend_level(2, 85) == 3
    assert games.recommend_level(2, 84) == 2
    assert games.recommend_level(2, 59) == 1
    assert games.recommend_level(6, 100) == 6  # 가장 높은 단계에서는 그대로
    assert games.recommend_level(1, 0) == 1


def test_public_items_hide_answers():
    _, nback = games.make_nback(1)
    _, rule = games.make_rule(1)
    assert all(set(it) == {"index", "shape"} for it in games.public_nback(nback))
    assert all(set(it) == {"index", "sequence", "options"} for it in games.public_rule(rule))


def test_score_nback_perfect_and_too_fast():
    _, items = games.make_nback(7)
    perfect = {it["index"]: {"choice": 1, "rt_ms": 600} for it in items if it["is_target"]}
    r = games.score_nback(items, perfect)
    assert r["score"] == 100 and r["avg_rt_ms"] == 600 and r["flags"] == []

    # 정답이어도 100ms 만에 누르면 사람이 낼 수 없는 속도라 오답 처리하고 표시합니다.
    first = next(it["index"] for it in items if it["is_target"])
    r = games.score_nback(items, {**perfect, first: {"choice": 1, "rt_ms": 100}})
    assert r["score"] < 100
    assert r["flags"] == [{"index": first, "reason": "too_fast"}]


def test_score_nback_no_presses_counts_only_non_targets():
    _, items = games.make_nback(7)
    r = games.score_nback(items, {})
    judged = [it for it in items if it["judged"]]
    non_targets = sum(not it["is_target"] for it in judged)
    # 아무것도 안 누르면 정확도는 70% 안팎이지만 점수는 50점입니다(가만히 있기만 해서 점수를 얻지 못하게).
    assert r["score"] == 50
    assert r["accuracy"] == round(non_targets / len(judged), 3)

    pressed_all = {it["index"]: {"choice": 1, "rt_ms": 500} for it in judged}
    assert games.score_nback(items, pressed_all)["score"] == 50  # 다 눌러도 50점
    assert r["by_category"]["target"]["correct"] == 0
    assert r["avg_rt_ms"] is None


def test_score_rule_counts_by_category():
    _, items = games.make_rule(3)
    answers = {q["index"]: {"choice": q["answer"], "rt_ms": 5000} for q in items[:6]}
    r = games.score_rule(items, answers)  # 조합 4문항은 답하지 않음 → 시간 초과
    assert r["score"] == 60
    assert r["by_category"]["combo"] == {"correct": 0, "total": 4}
    assert r["items"][9]["choice"] == -1


def test_mock_explanation_is_deterministic_and_uses_given_numbers():
    _, items = games.make_rule(3)
    r = games.score_rule(items, {0: {"choice": items[0]["answer"], "rt_ms": 4000}})
    a = mock_explanation("rule", r, [30, 10])
    assert a == mock_explanation("rule", r, [30, 10])
    assert "10점" in a.summary and "내려갔습니다" in a.summary
    assert "합격" not in a.model_dump_json()


# ---------- 2. API 흐름 ----------
def test_team_entry_validates_and_hides_internal_errors(monkeypatch):
    """팀 포털 입구: 형식 오류는 422, 내부 오류는 내용 없는 502로 바꿉니다(팀 라우터가 str(exc)를 화면에 싣기 때문)."""
    import asyncio

    from fastapi import HTTPException

    from app.ai_modules.brain_check import team_entry

    with pytest.raises(HTTPException) as bad:
        asyncio.run(team_entry.run_team({"mode": "start", "game": "nope"}, 1))
    assert bad.value.status_code == 422

    async def explode(req, ctx):
        raise RuntimeError("sk-secret-in-message")

    monkeypatch.setattr(team_entry, "run", explode)
    with pytest.raises(HTTPException) as err:
        asyncio.run(team_entry.run_team({"mode": "history"}, 1))
    assert err.value.status_code == 502 and "sk-secret" not in str(err.value.detail)


def test_brain_check_is_listed_on_dashboard(client):
    dash = client.get("/api/services/dashboard", headers=_headers(client)).json()
    assert SLUG in {s["slug"] for s in dash["all_services"]}


def test_full_rule_flow(client):
    h = _headers(client)
    start = _post(client, h, {"mode": "start", "game": "rule"})
    assert start.status_code == 200, start.text
    body = start.json()["result"]
    assert len(body["items"]) == 10 and "answer" not in body["items"][0]

    items = _stored_items(body["session_id"])
    answers = [{"index": q["index"], "choice": q["answer"], "rt_ms": 3000} for q in items]
    answers[0]["choice"] = (items[0]["answer"] + 1) % 4  # 1문항만 틀리게
    sub = _post(client, h, {"mode": "submit", "session_id": body["session_id"], "answers": answers})
    assert sub.status_code == 200, sub.text
    res = sub.json()["result"]
    assert res["score"] == 90 and res["avg_rt_ms"] == 3000
    assert res["items"][0]["correct"] is False

    # 다시 제출해도 다시 채점하지 않습니다(점수를 고쳐 쓰지 못하게).
    again = _post(client, h, {"mode": "submit", "session_id": body["session_id"], "answers": []})
    assert again.json()["result"]["score"] == 90

    hist = _post(client, h, {"mode": "history"}).json()["result"]["items"]
    assert [x["score"] for x in hist] == [90]

    ex = _post(client, h, {"mode": "explain", "session_id": body["session_id"]}).json()["result"]
    assert ex["cached"] is False and ex["source"] == "ai"  # Mock 모드에서는 mock 값이 AI 응답 자리에 옵니다
    assert 1 <= len(ex["strengths"]) <= 3 and ex["practice_tip"]
    ex2 = _post(client, h, {"mode": "explain", "session_id": body["session_id"]}).json()["result"]
    assert ex2["cached"] is True and ex2["summary"] == ex["summary"]


def test_nback_flow_and_history_filter(client):
    h = _headers(client)
    sid = _post(client, h, {"mode": "start", "game": "nback"}).json()["result"]["session_id"]
    items = _stored_items(sid)
    answers = [{"index": it["index"], "choice": 1, "rt_ms": 700} for it in items if it["is_target"]]
    res = _post(client, h, {"mode": "submit", "session_id": sid, "answers": answers}).json()["result"]
    assert res["score"] == 100

    rule_sid = _post(client, h, {"mode": "start", "game": "rule"}).json()["result"]["session_id"]
    _post(client, h, {"mode": "submit", "session_id": rule_sid, "answers": []})
    hist = _post(client, h, {"mode": "history", "game": "nback"}).json()["result"]["items"]
    assert [x["game"] for x in hist] == ["nback"]


def test_nback_level_six_flow_recommends_and_compares_same_level(client):
    h = _headers(client)

    def play(level, perfect):
        start = _post(client, h, {"mode": "start", "game": "nback", "level": level}).json()["result"]
        assert start["config"]["n"] == level and len(start["items"]) == level + 20
        items = _stored_items(start["session_id"])
        answers = [
            {"index": it["index"], "choice": 1, "rt_ms": 800}
            for it in items
            if it["is_target"] == perfect and it["judged"]
        ]
        res = _post(client, h, {"mode": "submit", "session_id": start["session_id"], "answers": answers}).json()
        return start["session_id"], res["result"]

    _, low = play(6, perfect=False)  # 일치 칸은 놓치고 아닌 칸만 누름 → 0점
    assert low["score"] == 0 and low["level"] == 6 and low["next_level"] == 5
    _, other = play(3, perfect=True)  # 다른 단계 기록: 6단계 비교에 섞이면 안 됨
    assert other["next_level"] == 4
    sid, high = play(6, perfect=True)
    assert high["score"] == 100 and high["next_level"] == 6

    hist = _post(client, h, {"mode": "history", "game": "nback"}).json()["result"]["items"]
    assert [x["level"] for x in hist] == [6, 3, 6]

    ex = _post(client, h, {"mode": "explain", "session_id": sid}).json()["result"]
    # 같은 6단계 기록(0점 → 100점)끼리만 비교하므로 "올랐습니다". 3단계 100점이 섞였다면 "같았습니다"가 됩니다.
    assert "6단계" in ex["summary"] and "올랐습니다" in ex["summary"]
    assert "6개 도형" in ex["practice_tip"]


def test_explain_before_submit_is_conflict(client):
    h = _headers(client)
    sid = _post(client, h, {"mode": "start", "game": "rule"}).json()["result"]["session_id"]
    r = _post(client, h, {"mode": "explain", "session_id": sid})
    assert r.status_code == 409


def test_other_users_session_looks_missing(client):
    owner = _headers(client, "brain_check_owner")
    other = _headers(client, "brain_check_other")
    sid = _post(client, owner, {"mode": "start", "game": "rule"}).json()["result"]["session_id"]
    stolen = _post(client, other, {"mode": "submit", "session_id": sid, "answers": []})
    missing = _post(client, other, {"mode": "submit", "session_id": "0" * 32, "answers": []})
    assert stolen.status_code == missing.status_code == 404
    assert stolen.json() == missing.json()
    assert _post(client, other, {"mode": "history"}).json()["result"]["items"] == []


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"mode": "start", "game": "chess"},  # 없는 게임
        {"mode": "start", "game": "stroop", "level": 2},  # 단계는 기억 짝 찾기에만
        {"mode": "submit", "session_id": "not-hex", "answers": []},
        {"mode": "submit", "session_id": "a" * 32, "answers": [{"index": 0, "choice": 9, "rt_ms": 1}]},
        {"mode": "submit", "session_id": "a" * 32,
         "answers": [{"index": 0, "choice": 1, "rt_ms": 500}, {"index": 0, "choice": 0, "rt_ms": 500}]},
        {"mode": "history", "limit": 0},
        {"mode": "start", "game": "nback", "level": 7},
        {"mode": "start", "game": "nback", "level": 0},
        {"mode": "start", "game": "rule", "level": 3},  # 규칙 찾기에는 단계가 없음
    ],
)
def test_rejects_invalid_payload(client, payload):
    r = _post(client, _headers(client), payload)
    assert r.status_code == 422


def test_answer_outside_game_range_is_rejected(client):
    h = _headers(client)
    sid = _post(client, h, {"mode": "start", "game": "nback"}).json()["result"]["session_id"]
    # 기억 짝 찾기에는 보기 3번이 없습니다. 스키마(0~3)는 통과하지만 게임 규칙으로 막아야 합니다.
    r = _post(client, h, {"mode": "submit", "session_id": sid, "answers": [{"index": 5, "choice": 3, "rt_ms": 500}]})
    assert r.status_code == 422


def test_explain_falls_back_when_ai_fails(client, monkeypatch):
    """AI 호출이 실패해도 502가 아니라 코드가 만든 기본 해설을 주고, 저장하지 않습니다."""
    async def boom(self, *args, **kwargs):
        raise RuntimeError("secret-ish detail")

    # 두 환경 모두 _compat.JsonChat을 거쳐 AI를 부르므로 여기를 실패시킵니다.
    monkeypatch.setattr(_compat.JsonChat, "chat_json", boom)
    h = _headers(client)
    sid = _post(client, h, {"mode": "start", "game": "rule"}).json()["result"]["session_id"]
    _post(client, h, {"mode": "submit", "session_id": sid, "answers": []})
    r = _post(client, h, {"mode": "explain", "session_id": sid})
    assert r.status_code == 200, r.text
    assert r.json()["result"]["source"] == "basic"
    with bc_db.service_session(None) as s:
        assert s.query(bc_db.GameResult).one().explanation is None


# ---------- 3. 전용 DB ----------
def test_service_db_is_separate_file(client, isolated_service_db):
    _post(client, _headers(client), {"mode": "start", "game": "rule"})
    tables = inspect(bc_db._engine).get_table_names()
    assert set(tables) == {
        "app_brain_check_sessions", "app_brain_check_results", "app_brain_check_sets", "app_brain_check_goals",
        "app_brain_check_profiles",
    }
    assert isolated_service_db.exists()


def test_purge_user_data(client):
    h = _headers(client)
    sid = _post(client, h, {"mode": "start", "game": "rule"}).json()["result"]["session_id"]
    _post(client, h, {"mode": "submit", "session_id": sid, "answers": []})
    with bc_db.service_session(None) as s:
        user_id = s.get(bc_db.GameSession, sid).user_id
    assert bc_db.purge_user_data(user_id) == 1
    with bc_db.service_session(None) as s:
        assert s.query(bc_db.GameResult).count() == 0


def test_resolve_db_url_follows_core_test_db(monkeypatch, tmp_path):
    monkeypatch.delenv("BRAIN_CHECK_DATABASE_URL", raising=False)
    monkeypatch.delenv("SERVICE_DB_DIR", raising=False)
    core_db = (tmp_path / "test_app.db").as_posix()
    expected = (tmp_path / "service_dbs" / "brain_check.test_app.db").as_posix()
    url = bc_db.resolve_db_url(f"sqlite:///{core_db}")
    assert url == f"sqlite:///{expected}"


# ---------- 배포 DB(PostgreSQL) (설계서 §19) ----------


@pytest.mark.parametrize("scheme", ["postgres", "postgresql", "postgresql+psycopg"])
def test_resolve_db_url_uses_portal_postgres(monkeypatch, scheme):
    monkeypatch.delenv("BRAIN_CHECK_DATABASE_URL", raising=False)
    # 배포 서버에 SERVICE_DB_DIR이 있어도 사라질 수 있는 파일보다 외부 DB를 먼저 씁니다.
    monkeypatch.setenv("SERVICE_DB_DIR", "D:/x/service_dbs")
    url = bc_db.resolve_db_url(f"{scheme}://u:p@db.test/portal?sslmode=require")
    assert url == "postgresql+psycopg://u:p@db.test/portal?sslmode=require"


def test_resolve_db_url_explicit_wins_and_is_normalized(monkeypatch):
    monkeypatch.setenv("BRAIN_CHECK_DATABASE_URL", "postgres://u:p@db.test/own")
    assert bc_db.resolve_db_url("postgresql://u:p@db.test/portal") == "postgresql+psycopg://u:p@db.test/own"


def test_local_day_ignores_db_server_timezone():
    # 같은 순간을 DB가 어떤 시간대로 돌려줘도 이용자 날짜는 같아야 합니다.
    kst = timezone(timedelta(hours=9))
    moment = datetime(2026, 12, 23, 16, 0, tzinfo=timezone.utc)  # 한국 시각으로 24일 01시
    days = {habit._local_day(dt, timedelta(hours=9)).isoformat()
            for dt in (moment, moment.astimezone(kst), moment.replace(tzinfo=None))}
    assert days == {"2026-12-24"}


def test_history_time_has_timezone(client):
    headers = _headers(client)
    started = _post(client, headers, {"mode": "start", "game": "rule"}).json()["result"]
    _post(client, headers, {"mode": "submit", "session_id": started["session_id"], "answers": []})
    item = _post(client, headers, {"mode": "history"}).json()["result"]["items"][0]
    assert datetime.fromisoformat(item["created_at"]).utcoffset() == timedelta(0)


# ---------- 2차: 색 글자 집중 · 도형 회전 판단 · 연습 라운드 (설계서 §9) ----------
def test_stroop_generation_rules():
    for seed in range(100):
        config, items = stroop.make(seed)
        assert config["questions"] == len(items) == 24
        # 절반은 간섭 문항, 정답은 언제나 잉크 색 번호
        assert sum(it["category"] == "incongruent" for it in items) == 12
        for it in items:
            assert it["answer"] == stroop.COLORS.index(it["ink"])
            same = it["word"] == stroop.COLOR_WORDS[it["ink"]]
            assert same == (it["category"] == "congruent")
        # 같은 잉크 색이 세 번 연달아 나오지 않음
        inks = [it["ink"] for it in items]
        assert all(not (inks[i] == inks[i - 1] == inks[i - 2]) for i in range(2, len(inks)))
    assert stroop.make(5) == stroop.make(5)


def test_stroop_score_and_interference():
    _, items = stroop.make(11)
    # 일치 문항은 500ms, 간섭 문항은 700ms에 모두 맞힘 → 간섭 비용 200ms
    answers = {
        it["index"]: {"choice": it["answer"], "rt_ms": 500 if it["category"] == "congruent" else 700}
        for it in items
    }
    res = stroop.score(items, answers, games.MIN_HUMAN_RT_MS)
    assert res["score"] == 100 and res["extra"]["interference_ms"] == 200
    # 답이 없는 문항은 시간 초과(오답), 너무 빠른 답은 오답 + 표시
    first = items[0]["index"]
    res2 = stroop.score(items, {first: {"choice": items[0]["answer"], "rt_ms": 100}}, games.MIN_HUMAN_RT_MS)
    assert res2["score"] == 0 and res2["flags"] == [{"index": first, "reason": "too_fast"}]
    assert res2["extra"]["interference_ms"] is None


def test_rotation_shapes_are_chiral_and_answers_match():
    for seed in range(60):
        config, items = rotation.make(seed)
        assert config["questions"] == len(items) == 20
        assert sum(it["mirrored"] for it in items) == 10
        assert sorted({it["angle"] for it in items}) == [0, 90, 180, 270]
        for it in items:
            base = [tuple(c) for c in it["base"]]
            compare = [tuple(c) for c in it["compare"]]
            assert 6 <= len(base) <= 7 and rotation.is_chiral(base)
            # 비교 도형이 기준 도형의 어떤 회전과 겹치면 "같음", 아니면 "뒤집힘"이어야 정답이 하나뿐입니다.
            same = any(rotation.rotate(base, a) == compare for a in rotation.ANGLES)
            assert same == (not it["mirrored"]) == (it["answer"] == 0)


def test_rotation_symmetric_shape_is_not_chiral():
    # 막대 모양은 거울로 뒤집어도 같은 모양이라 문제로 쓸 수 없습니다.
    assert not rotation.is_chiral([(0, 0), (1, 0), (2, 0), (3, 0)])
    assert rotation.is_chiral([(0, 0), (0, 1), (0, 2), (1, 2)])  # L자


def test_rotation_score_tracks_angle_times():
    _, items = rotation.make(4)
    answers = {it["index"]: {"choice": it["answer"], "rt_ms": 1000 + it["angle"] * 10} for it in items}
    res = rotation.score(items, answers, games.MIN_HUMAN_RT_MS)
    assert res["score"] == 100
    assert res["extra"]["rt_by_angle"] == {"0": 1000, "90": 1900, "180": 2800, "270": 3700}


def test_practice_differs_from_main_and_has_answers():
    for game in games.GAME_NAMES:
        _, main = games.make_game(game, 123, 3 if game == "nback" else None)
        practice = games.make_practice(game, 123, 3 if game == "nback" else None)
        assert practice and practice != main[: len(practice)]
        # 연습은 바로 맞음·틀림을 보여 주므로 정답을 포함합니다.
        # 원판 옮기기는 목표 모양(goal), 숫자 기억은 숫자열 자체가 판정 기준입니다.
        key = {"nback": "is_target", "hanoi": "goal", "digits": "digits"}.get(game, "answer")
        assert all(key in it for it in practice)
    nback_practice = games.make_practice("nback", 9, 4)
    assert sum(it["judged"] for it in nback_practice) == 8
    assert 2 <= sum(it["is_target"] for it in nback_practice) <= 4


@pytest.mark.parametrize("game,count", [("stroop", 24), ("rotation", 20)])
def test_new_game_flow(client, game, count):
    h = _headers(client, f"bc_{game}")
    start = _post(client, h, {"mode": "start", "game": game})
    assert start.status_code == 200, start.text
    body = start.json()["result"]
    assert len(body["items"]) == count and body["practice"]
    # 본 문제에는 정답·유형이 없습니다.
    assert not {"answer", "category", "mirrored", "angle"} & set(body["items"][0])

    items = _stored_items(body["session_id"])
    answers = [{"index": it["index"], "choice": it["answer"], "rt_ms": 800} for it in items]
    res = _post(client, h, {"mode": "submit", "session_id": body["session_id"], "answers": answers}).json()["result"]
    assert res["score"] == 100 and res["level"] is None
    assert res["extra"]  # 간섭 비용 / 각도별 시간

    hist = _post(client, h, {"mode": "history", "game": game}).json()["result"]["items"]
    assert [x["game"] for x in hist] == [game]
    ex = _post(client, h, {"mode": "explain", "session_id": body["session_id"]}).json()["result"]
    assert ex["source"] == "ai" and ex["practice_tip"]


def test_new_game_choice_range_is_checked(client):
    h = _headers(client)
    sid = _post(client, h, {"mode": "start", "game": "rotation"}).json()["result"]["session_id"]
    # 도형 회전은 0(같음)·1(뒤집힘)만 있습니다.
    r = _post(client, h, {"mode": "submit", "session_id": sid, "answers": [{"index": 0, "choice": 2, "rt_ms": 900}]})
    assert r.status_code == 422
    sid2 = _post(client, h, {"mode": "start", "game": "stroop"}).json()["result"]["session_id"]
    r2 = _post(client, h, {"mode": "submit", "session_id": sid2, "answers": [{"index": 24, "choice": 0, "rt_ms": 900}]})
    assert r2.status_code == 422  # 24문항이라 index 24는 없음


def test_stroop_mock_explanation_mentions_interference():
    result = {
        "score": 92, "accuracy": 0.917, "avg_rt_ms": 640, "flags": [],
        "by_category": {"congruent": {"correct": 12, "total": 12}, "incongruent": {"correct": 10, "total": 12}},
        "extra": {"interference_ms": 180, "congruent_rt_ms": 560, "incongruent_rt_ms": 740},
    }
    ex = mock_explanation("stroop", result, [92])
    assert "0.18초" in ex.summary and "색 글자 집중" in ex.summary
    # 간섭 문항이 오히려 빨랐으면 "더 걸렸다"고 쓰지 않습니다.
    faster = mock_explanation("stroop", {**result, "extra": {**result["extra"], "interference_ms": -30}}, [92])
    assert "-30ms" not in faster.summary and "늦어지지 않았습니다" in faster.summary


# ---------- 3차: 원판 옮기기 · 숫자 순서 기억 (설계서 §10) ----------
def _solve(item):
    """테스트용 최단 풀이: BFS로 경로까지 찾아 [src, dst] 목록을 돌려줍니다."""
    from collections import deque

    start, goal = tuple(item["start"]), tuple(item["goal"])
    prev = {start: None}
    queue = deque([start])
    while queue:
        state = queue.popleft()
        if state == goal:
            break
        for src in range(3):
            for dst in range(3):
                nxt = hanoi.apply_move(state, src, dst)
                if nxt is not None and nxt not in prev:
                    prev[nxt] = (state, [src, dst])
                    queue.append(nxt)
    moves, cur = [], goal
    while prev[cur] is not None:
        cur, move = prev[cur]
        moves.append(move)
    return list(reversed(moves))


def test_hanoi_min_moves_known_values():
    # 원판 n개를 한 막대에서 다른 막대로 모두 옮기는 최소 이동 수는 2^n - 1 (고전 하노이 결과)
    for n in range(1, 6):
        assert hanoi.min_moves((0,) * n, (2,) * n) == 2**n - 1
    # 규칙: 작은 원판(0) 위에 큰 원판(1)을 올릴 수 없음
    assert hanoi.apply_move((0, 1), 1, 0) is None
    assert hanoi.apply_move((1, 0), 1, 2) == (2, 0)  # 막대 1의 맨 위는 원판 0(가장 작음) → 막대 2로


def test_hanoi_generation_ranges():
    for seed in range(30):
        config, items = hanoi.make(seed)
        assert config["questions"] == len(items) == 6
        for it in items:
            _, discs, low, high = next(lv for lv in hanoi.LEVELS if lv[0] == it["category"])
            assert it["discs"] == discs and low <= it["min_moves"] <= high
            assert it["min_moves"] == hanoi.min_moves(tuple(it["start"]), tuple(it["goal"]))
    assert hanoi.make(3) == hanoi.make(3)
    # 화면용 막대 표현: 아래(큰 것)부터 위(작은 것) 순서
    assert hanoi.to_pegs((0, 0, 1)) == [[2, 1], [3], []]


def test_hanoi_score_replays_moves():
    _, items = hanoi.make(8)
    perfect = {it["index"]: {"moves": _solve(it), "plan_ms": 2000, "rt_ms": 9000} for it in items}
    res = hanoi.score(items, perfect)
    assert res["score"] == 100 and res["extra"]["solved"] == 6 and res["extra"]["avg_plan_ms"] == 2000
    assert res["extra"]["avg_efficiency_percent"] == 100

    first = items[0]
    detour = _solve(first)
    # 한 원판을 갔다가 바로 되돌리는 두 수를 앞에 붙이면 최소보다 2수 더 씀
    src, dst = detour[0]
    extra_moves = [[src, dst], [dst, src]] + detour
    res2 = hanoi.score(items, {first["index"]: {"moves": extra_moves, "plan_ms": 500, "rt_ms": 9000}})
    m = first["min_moves"]
    assert res2["items"][0]["point"] == round(100 * m / (m + 2)) and res2["items"][1]["correct"] is False

    # 규칙 위반(빈 막대에서 꺼내기 등)이 섞이면 그 문제는 0점 + 표시
    empty = next(p for p in range(3) if p not in first["start"]) if len(set(first["start"])) < 3 else None
    bad = [[empty, (empty + 1) % 3]] if empty is not None else [[0, 0]]
    res3 = hanoi.score(items, {first["index"]: {"moves": bad + detour, "plan_ms": 500, "rt_ms": 9000}})
    assert res3["items"][0]["correct"] is False and res3["flags"] == [{"index": first["index"], "reason": "illegal_move"}]


def test_digits_generation_and_span():
    config, items = digits.make(4)
    assert config["questions"] == len(items) == 28
    for it in items:
        assert len(it["digits"]) == it["length"]
        assert all(a != b for a, b in zip(it["digits"], it["digits"][1:]))  # 같은 숫자 연달아 없음
    by = {(it["direction"], it["length"], i % 2): it for i, it in enumerate(items)}

    def ans(it, ok):
        return {"digits": digits.expected(it) if ok else "0", "rt_ms": 3000}

    answers = {}
    # 바로: 3~6자리는 한 번씩 맞히고, 7자리 두 번 모두 틀림 → 기억폭 6
    for n in range(3, 7):
        answers[by[("forward", n, 0)]["index"]] = ans(by[("forward", n, 0)], True)
        answers[by[("forward", n, 1)]["index"]] = ans(by[("forward", n, 1)], False)
    for t in (0, 1):
        answers[by[("forward", 7, t)]["index"]] = ans(by[("forward", 7, t)], False)
    # 거꾸로: 2자리 맞힘, 3자리 둘 다 틀림, 4자리는 맞혔더라도 세지 않음 → 기억폭 2
    answers[by[("backward", 2, 0)]["index"]] = ans(by[("backward", 2, 0)], True)
    for t in (0, 1):
        answers[by[("backward", 3, t)]["index"]] = ans(by[("backward", 3, t)], False)
    answers[by[("backward", 4, 0)]["index"]] = ans(by[("backward", 4, 0)], True)
    res = digits.score(items, answers)
    assert res["extra"] == {"forward_span": 6, "backward_span": 2}
    assert res["score"] == round(8 / 17 * 100)
    # 보여 주지 않은(답이 없는) 시도는 정확도 계산에서 뺌
    assert res["by_category"]["forward"]["total"] == 10


def test_hanoi_flow(client):
    h = _headers(client, "bc_hanoi")
    body = _post(client, h, {"mode": "start", "game": "hanoi"}).json()["result"]
    assert len(body["items"]) == 6 and body["practice"]
    first = body["items"][0]
    assert {"start", "goal", "min_moves", "discs"} <= set(first) and "category" not in first
    items = _stored_items(body["session_id"])
    answers = [{"index": it["index"], "moves": _solve(it), "plan_ms": 1500, "rt_ms": 8000} for it in items]
    res = _post(client, h, {"mode": "submit", "session_id": body["session_id"], "answers": answers}).json()["result"]
    assert res["score"] == 100 and res["extra"]["solved"] == 6
    ex = _post(client, h, {"mode": "explain", "session_id": body["session_id"]}).json()["result"]
    assert "원판 옮기기" in ex["summary"]


def test_digits_flow(client):
    h = _headers(client, "bc_digits")
    body = _post(client, h, {"mode": "start", "game": "digits"}).json()["result"]
    assert len(body["items"]) == 28 and len(body["practice"]) == 2
    items = _stored_items(body["session_id"])
    answers = [{"index": it["index"], "digits": digits.expected(it), "rt_ms": 4000} for it in items]
    res = _post(client, h, {"mode": "submit", "session_id": body["session_id"], "answers": answers}).json()["result"]
    assert res["score"] == 100 and res["extra"] == {"forward_span": 9, "backward_span": 8}
    ex = _post(client, h, {"mode": "explain", "session_id": body["session_id"]}).json()["result"]
    assert "9자리" in ex["summary"]


@pytest.mark.parametrize(
    "game,answer",
    [
        ("hanoi", {"index": 0, "choice": 1, "rt_ms": 900}),  # 원판에 보기 번호
        ("hanoi", {"index": 0, "moves": [[0, 1]], "digits": "1", "rt_ms": 900}),  # 칸이 섞임
        ("digits", {"index": 0, "moves": [[0, 1]], "rt_ms": 900}),
        ("digits", {"index": 0, "digits": "123", "plan_ms": 10, "rt_ms": 900}),  # plan_ms는 원판 전용
        ("rule", {"index": 0, "digits": "1", "rt_ms": 900}),  # 보기형 게임에 숫자
        ("rule", {"index": 0, "rt_ms": 900}),  # choice 없음
    ],
)
def test_answer_fields_must_match_game(client, game, answer):
    h = _headers(client)
    sid = _post(client, h, {"mode": "start", "game": game}).json()["result"]["session_id"]
    r = _post(client, h, {"mode": "submit", "session_id": sid, "answers": [answer]})
    assert r.status_code == 422


# ---------- 4차: 종합 모의 세트 · 역량 리포트 · 성장 그래프 (설계서 §11) ----------
def _perfect_answers(game, items):
    """테스트용: DB의 원본 문제로 모두 맞히는 답안을 만듭니다."""
    if game == "nback":
        return [{"index": it["index"], "choice": 1, "rt_ms": 600} for it in items if it["judged"] and it["is_target"]]
    if game == "hanoi":
        return [{"index": it["index"], "moves": _solve(it), "plan_ms": 1200, "rt_ms": 7000} for it in items]
    if game == "digits":
        return [{"index": it["index"], "digits": digits.expected(it), "rt_ms": 3000} for it in items]
    return [{"index": it["index"], "choice": it["answer"], "rt_ms": 900} for it in items]


def _play(client, h, game, set_id=None, wrong=False):
    payload = {"mode": "start", "game": game}
    if set_id:
        payload["set_id"] = set_id
    start = _post(client, h, payload)
    assert start.status_code == 200, start.text
    body = start.json()["result"]
    answers = [] if wrong else _perfect_answers(game, _stored_items(body["session_id"]))
    sub = _post(client, h, {"mode": "submit", "session_id": body["session_id"], "answers": answers})
    assert sub.status_code == 200, sub.text
    return body, sub.json()["result"]


def test_set_flow_report_and_cache(client):
    h = _headers(client, "bc_set")
    st = _post(client, h, {"mode": "set_start", "nback_level": 3}).json()["result"]
    assert st["order"] == sets.SET_ORDER and st["next_game"] == "nback" and st["nback_level"] == 3
    sid = st["set_id"]

    # 처음 하는 게임이라 연습이 있고, 기억 짝 찾기 단계는 세트 값(3)을 씁니다.
    body, res = _play(client, h, "nback", sid)
    assert body["practice"] and body["config"]["n"] == 3 and res["set_id"] == sid
    # 리포트는 6개를 다 끝내야 볼 수 있습니다.
    assert _post(client, h, {"mode": "set_report", "set_id": sid}).status_code == 409
    for game in sets.SET_ORDER[1:]:
        _play(client, h, game, sid)

    status = _post(client, h, {"mode": "set_status"}).json()["result"]
    assert status["current"] is None and status["finished"][0]["set_id"] == sid

    rep = _post(client, h, {"mode": "set_report", "set_id": sid}).json()["result"]
    assert [x["competency"] for x in rep["scores"]] == list(sets.COMPETENCY.values())
    assert all(x["score"] == 100 for x in rep["scores"]) and rep["previous"] is None
    assert rep["source"] == "ai" and rep["cached"] is False and "평균 점수는 100점" in rep["explanation"]["summary"]
    again = _post(client, h, {"mode": "set_report", "set_id": sid}).json()["result"]
    assert again["cached"] is True and again["explanation"] == rep["explanation"]

    # 세트 안 게임도 평소 기록에 그대로 남습니다.
    hist = _post(client, h, {"mode": "history", "limit": 30}).json()["result"]["items"]
    assert len(hist) == 6


def test_set_order_and_replay_are_blocked(client):
    h = _headers(client, "bc_set_order")
    sid = _post(client, h, {"mode": "set_start"}).json()["result"]["set_id"]
    # 순서 건너뛰기 409
    r = _post(client, h, {"mode": "start", "game": "rule", "set_id": sid})
    assert r.status_code == 409
    _play(client, h, "nback", sid, wrong=True)
    # 끝낸 게임 다시 하기 409 (점수를 골라 담지 못하게)
    r2 = _post(client, h, {"mode": "start", "game": "nback", "set_id": sid})
    assert r2.status_code == 409
    st = _post(client, h, {"mode": "set_status"}).json()["result"]["current"]
    assert st["done"] == ["nback"] and st["next_game"] == "rule"
    # 남의 세트는 없음과 똑같이 404
    other = _headers(client, "bc_set_other")
    assert _post(client, other, {"mode": "start", "game": "rule", "set_id": sid}).status_code == 404
    assert _post(client, other, {"mode": "set_report", "set_id": sid}).status_code == 404


def test_set_default_level_and_restart_expires_old(client):
    h = _headers(client, "bc_set_level")
    _post(client, h, {"mode": "start", "game": "nback", "level": 5})  # 시작만 한 판은 기록이 아님
    _play(client, h, "nback")  # 2단계 기록 하나
    body = _post(client, h, {"mode": "start", "game": "nback", "level": 4}).json()["result"]
    _post(client, h, {"mode": "submit", "session_id": body["session_id"], "answers": []})
    first = _post(client, h, {"mode": "set_start"}).json()["result"]
    assert first["nback_level"] == 4  # 가장 최근 기록의 단계
    second = _post(client, h, {"mode": "set_start"}).json()["result"]
    assert _post(client, h, {"mode": "set_status"}).json()["result"]["current"]["set_id"] == second["set_id"]
    r = _post(client, h, {"mode": "start", "game": "nback", "set_id": first["set_id"]})
    assert r.status_code == 409  # 새 세트를 시작하면 이전 세트는 만료


def test_set_expires_after_ttl(client):
    h = _headers(client, "bc_set_ttl")
    sid = _post(client, h, {"mode": "set_start"}).json()["result"]["set_id"]
    with bc_db.service_session(None) as s:
        row = s.get(bc_db.GameSet, sid)
        row.created_at = row.created_at - sets.SET_TTL - timedelta(minutes=1)
    assert _post(client, h, {"mode": "set_status"}).json()["result"]["current"] is None
    assert _post(client, h, {"mode": "start", "game": "nback", "set_id": sid}).status_code == 409


def test_set_report_compares_previous_set(client):
    h = _headers(client, "bc_set_prev")
    first = _post(client, h, {"mode": "set_start", "nback_level": 2}).json()["result"]["set_id"]
    for game in sets.SET_ORDER:
        _play(client, h, game, first, wrong=True)
    second = _post(client, h, {"mode": "set_start", "nback_level": 3}).json()["result"]["set_id"]
    for game in sets.SET_ORDER:
        _play(client, h, game, second)
    rep = _post(client, h, {"mode": "set_report", "set_id": second}).json()["result"]
    assert rep["previous"]["set_id"] == first and rep["level_changed"] is True
    assert rep["previous"]["scores"]["rule"] == 0
    assert "단계가 달라" in rep["explanation"]["summary"]


def test_mock_set_report_is_deterministic():
    payload = {
        "nback_level": 2,
        "level_changed": False,
        "previous": None,
        "scores": [
            {"game": g, "competency": sets.COMPETENCY[g], "score": v}
            for g, v in zip(sets.SET_ORDER, [80, 60, 90, 60, 40, 70])
        ],
    }
    a, b = mock_set_report(payload), mock_set_report(payload)
    assert a == b
    assert "주의력" in a.strengths[0] and "계획(40점)" in a.improvements[0]
    assert "원판 옮기기" in a.practice_tip and "평균 점수는 67점" in a.summary


def test_growth_points_by_game_and_level(client):
    h = _headers(client, "bc_growth")
    for level in (2, 3, 3):
        body = _post(client, h, {"mode": "start", "game": "nback", "level": level}).json()["result"]
        _post(client, h, {"mode": "submit", "session_id": body["session_id"], "answers": []})
    _play(client, h, "rule")
    g = _post(client, h, {"mode": "growth", "game": "nback"}).json()["result"]
    assert g["levels"] == [2, 3] and g["level"] == 3 and len(g["points"]) == 2  # 가장 최근 단계(3) 기본
    assert g["points"][0]["created_at"] <= g["points"][1]["created_at"]  # 오래된 순
    g2 = _post(client, h, {"mode": "growth", "game": "nback", "level": 2}).json()["result"]
    assert len(g2["points"]) == 1 and g2["points"][0]["score"] == 50
    r = _post(client, h, {"mode": "growth", "game": "rule"}).json()["result"]
    assert [p["score"] for p in r["points"]] == [100] and r["level"] is None
    assert _post(client, h, {"mode": "growth", "game": "rule", "level": 2}).status_code == 422


def test_purge_removes_sets(client):
    h = _headers(client, "bc_set_purge")
    _post(client, h, {"mode": "set_start"})
    with bc_db.service_session(None) as s:
        user_id = s.query(bc_db.GameSet.user_id).first()[0]
    bc_db.purge_user_data(user_id)
    with bc_db.service_session(None) as s:
        assert s.query(bc_db.GameSet).count() == 0


def test_expired_set_notice_only_for_time_expiry(client):
    h = _headers(client, "bc_set_notice")
    # 새로 시작해서 그만둔 세트는 "만료" 안내를 띄우지 않습니다.
    _post(client, h, {"mode": "set_start"})
    second = _post(client, h, {"mode": "set_start"}).json()["result"]["set_id"]
    _play(client, h, "nback", second, wrong=True)
    st = _post(client, h, {"mode": "set_status"}).json()["result"]
    assert st["current"]["set_id"] == second and st["last_expired"] is None

    # 24시간이 지나면 진행 중 세트는 없어지고, 몇 개까지 했는지와 함께 안내합니다.
    with bc_db.service_session(None) as s:
        row = s.get(bc_db.GameSet, second)
        row.created_at = row.created_at - sets.SET_TTL - timedelta(minutes=1)
    st = _post(client, h, {"mode": "set_status"}).json()["result"]
    assert st["current"] is None
    assert st["last_expired"]["set_id"] == second and st["last_expired"]["done_count"] == 1

    # 아주 오래전(7일 넘게) 만료된 세트는 더 이상 알리지 않습니다.
    with bc_db.service_session(None) as s:
        row = s.get(bc_db.GameSet, second)
        row.created_at = row.created_at - timedelta(days=sets.EXPIRED_NOTICE_DAYS + 1)
    assert _post(client, h, {"mode": "set_status"}).json()["result"]["last_expired"] is None


def test_mock_set_report_considers_nback_level():
    def payload(level):
        return {
            "nback_level": level,
            "level_changed": False,
            "previous": None,
            "scores": [
                {"game": g, "competency": sets.COMPETENCY[g], "score": v}
                for g, v in zip(sets.SET_ORDER, [30, 80, 90, 70, 60, 75])
            ],
        }
    high = mock_set_report(payload(4))
    assert "4단계 기준" in high.improvements[0] and "약" not in high.improvements[0]
    assert "난이도가 달라" in high.summary
    low = mock_set_report(payload(1))
    assert low.improvements[0] == "작업기억(30점)을 더 연습해 보세요."


# ---------- 5차: 꾸준함 (설계서 §13) ----------
from datetime import date, datetime, timezone  # noqa: E402

KST = timedelta(minutes=540)


def test_local_day_uses_timezone_boundary():
    # 한국 자정 = UTC 전날 15시. 그 전후 1분이 서로 다른 날로 갈라져야 합니다.
    assert habit._local_day(datetime(2026, 12, 13, 14, 59, tzinfo=timezone.utc), KST) == date(2026, 12, 13)
    assert habit._local_day(datetime(2026, 12, 13, 15, 0, tzinfo=timezone.utc), KST) == date(2026, 12, 14)
    # SQLite가 돌려주는 시간대 없는 값도 UTC로 봅니다.
    assert habit._local_day(datetime(2026, 12, 13, 15, 0), KST) == date(2026, 12, 14)
    assert habit._week_start(date(2026, 12, 13)) == date(2026, 12, 7)  # 일요일 → 그 주 월요일
    assert habit._week_start(date(2026, 12, 14)) == date(2026, 12, 14)


def test_streaks_keep_yesterday_and_find_best():
    today = date(2026, 12, 14)
    d = lambda n: today - timedelta(days=n)  # noqa: E731
    assert habit._streaks(set(), today) == (0, 0)
    assert habit._streaks({d(0), d(1), d(2)}, today) == (3, 3)
    assert habit._streaks({d(1), d(2)}, today) == (2, 2)  # 오늘 아직 안 함 → 어제까지 이어진 기록 유지
    assert habit._streaks({d(2), d(3)}, today) == (0, 2)  # 어제를 빠뜨리면 현재 연속은 0
    assert habit._streaks({d(0), d(5), d(6), d(7), d(8)}, today) == (1, 4)


def _add_results(user_id, stamps):
    with bc_db.service_session(None) as s:
        for i, at in enumerate(stamps):
            s.add(bc_db.GameResult(
                session_id=f"habit{user_id}x{i}", user_id=user_id, game="rule", score=50, accuracy=0.5,
                avg_rt_ms=900, answers=[], details={}, flags=[], created_at=at,
            ))


def test_habit_summary_counts_days_weeks_and_goal(monkeypatch):
    now = datetime(2026, 12, 16, 3, 0, tzinfo=timezone.utc)  # 한국 12월 16일(수) 정오
    monkeypatch.setattr(habit, "utcnow", lambda: now)
    _add_results(1, [
        datetime(2026, 12, 14, 1, 0, tzinfo=timezone.utc),   # 월
        datetime(2026, 12, 14, 2, 0, tzinfo=timezone.utc),   # 월 두 번째 판(날 수는 그대로 1)
        datetime(2026, 12, 15, 16, 0, tzinfo=timezone.utc),  # 한국 16일(수) 새벽 1시
        datetime(2026, 12, 9, 1, 0, tzinfo=timezone.utc),    # 지난주 수
    ])
    _add_results(2, [now])  # 다른 사람 기록은 섞이지 않아야 함
    with bc_db.service_session(None) as s:
        habit.set_goal(s, 1, 2)
        out = habit.summary(s, 1, 540)
    assert out["today"] == "2026-12-16" and out["today_games"] == 1
    assert [x["games"] for x in out["this_week"]] == [2, 0, 1, 0, 0, 0, 0]
    assert out["week_days"] == 2 and out["goal_days"] == 2
    assert out["streak"] == 1 and out["best_streak"] == 1  # 화요일을 건너뜀
    assert len(out["recent_weeks"]) == 8 and out["recent_weeks"][-1] == {"week_start": "2026-12-14", "days": 2, "met": True}
    assert out["recent_weeks"][-2] == {"week_start": "2026-12-07", "days": 1, "met": False}
    # 같은 기록도 UTC 기준(시간대 0)이면 16시 판이 15일(화)로 잡혀 연속 3일이 됩니다.
    with bc_db.service_session(None) as s:
        utc = habit.summary(s, 1, 0)
    assert [x["games"] for x in utc["this_week"]][:3] == [2, 1, 0] and utc["streak"] == 2


def test_habit_api_goal_flow_and_purge(client):
    h = _headers(client, "bc_habit")
    empty = _post(client, h, {"mode": "habit"}).json()["result"]
    assert empty["goal_days"] is None and empty["streak"] == 0 and empty["week_days"] == 0
    _play(client, h, "rule")
    after = _post(client, h, {"mode": "habit", "tz_offset_min": 540}).json()["result"]
    assert after["today_games"] == 1 and after["streak"] == 1 and after["week_days"] == 1
    goal = _post(client, h, {"mode": "set_goal", "goal_days": 1}).json()["result"]
    assert goal["goal_days"] == 1 and goal["recent_weeks"][-1]["met"] is True
    assert _post(client, h, {"mode": "set_goal", "goal_days": 3}).json()["result"]["goal_days"] == 3
    assert _post(client, h, {"mode": "set_goal", "goal_days": None}).json()["result"]["goal_days"] is None
    # 다른 사람은 내 기록·목표를 보지 않습니다.
    other = _post(client, _headers(client, "bc_habit_other"), {"mode": "habit"}).json()["result"]
    assert other["today_games"] == 0 and other["goal_days"] is None
    _post(client, h, {"mode": "set_goal", "goal_days": 2})
    with bc_db.service_session(None) as s:
        user_id = s.query(bc_db.HabitGoal.user_id).first()[0]
    bc_db.purge_user_data(user_id)
    with bc_db.service_session(None) as s:
        assert s.query(bc_db.HabitGoal).count() == 0


@pytest.mark.parametrize(
    "payload",
    [
        {"mode": "set_goal", "goal_days": 0},
        {"mode": "set_goal", "goal_days": 8},
        {"mode": "set_goal"},  # 목표를 빠뜨린 요청은 끄기로 보지 않고 거절
        {"mode": "habit", "tz_offset_min": 900},
    ],
)
def test_habit_rejects_invalid_payload(client, payload):
    assert _post(client, _headers(client), payload).status_code == 422


# ---------- 6차: 참여자 중 내 위치 구간 (설계서 §14) ----------
_seq = iter(range(10**6))


def _result(user_id, score, game="rule", level=None, too_fast=0):
    with bc_db.service_session(None) as s:
        row = bc_db.GameResult(
            session_id=f"st{next(_seq)}", user_id=user_id, game=game, score=score, accuracy=score / 100,
            avg_rt_ms=900, answers=[], details={"level": level} if level else {},
            flags=[{"index": i, "reason": "too_fast"} for i in range(too_fast)],
        )
        s.add(row)
        s.flush()
        return row.session_id


def _standing_of(session_id, user_id):
    with bc_db.service_session(None) as s:
        row = s.query(bc_db.GameResult).filter_by(session_id=session_id).one()
        return standing.for_result(s, row, user_id)


def test_band_boundaries_and_ties():
    others = list(range(100))  # 0~99점 100명
    assert standing._band(99, others) == "top10"   # 높은 사람 0%
    assert standing._band(90, others) == "top10"   # 9% (91~99)
    assert standing._band(89, others) == "top25"   # 10% → 경계는 다음 구간
    assert standing._band(75, others) == "top25"   # 24%
    assert standing._band(74, others) == "top50"   # 25%
    assert standing._band(50, others) == "top50"   # 49%
    assert standing._band(49, others) == "rest"    # 50%
    assert standing._band(70, [70] * 20) == "top10"  # 모두 동점이면 아무도 나보다 높지 않음


def test_standing_uses_each_users_best_and_excludes_me():
    for uid in range(100, 120):  # 다른 참여자 20명: 각자 낮은 판 하나 + 최고 판 하나
        _result(uid, 10)
        _result(uid, uid - 100 + 50)  # 최고 점수 50~69
    _result(1, 100)  # 내 예전 최고 기록은 비교 대상에 들어가지 않아야 함
    sid = _result(1, 65)
    out = _standing_of(sid, 1)
    assert out["participants"] == 20 and out["score"] == 65
    assert out["band"] == "top25" and out["reason"] is None  # 66~69 넷 = 20%
    assert set(out) == {"game", "level", "score", "participants", "band", "reason"}  # 남의 정보는 없음


def test_standing_needs_twenty_others_and_excludes_fast_plays():
    for uid in range(200, 219):  # 19명
        _result(uid, 50)
    _result(219, 99, too_fast=3)  # 20번째 사람은 대충 누른 판뿐 → 빠짐
    _result(220, 99, too_fast=2, game="hanoi")  # 다른 게임은 섞이지 않음
    sid = _result(1, 60)
    out = _standing_of(sid, 1)
    assert out["participants"] == 19 and out["band"] is None and out["reason"] == "few_participants"
    _result(221, 40, too_fast=2)  # 2개는 빼지 않음 → 20명
    assert _standing_of(sid, 1)["band"] == "top10"
    fast = _result(1, 90, too_fast=3)
    assert _standing_of(fast, 1)["reason"] == "excluded" and _standing_of(fast, 1)["band"] is None


def test_standing_separates_nback_levels_and_best_lookup():
    for uid in range(300, 320):
        _result(uid, 80, game="nback", level=2)
        _result(uid, 40, game="nback", level=4)
    sid = _result(1, 60, game="nback", level=4)
    assert _standing_of(sid, 1)["band"] == "top10" and _standing_of(sid, 1)["level"] == 4
    with bc_db.service_session(None) as s:
        assert standing.for_best(s, 1, "nback", 4)["score"] == 60
        assert standing.for_best(s, 1, "nback", 2)["reason"] == "no_record"
        assert standing.for_best(s, 1, "rule", None)["reason"] == "no_record"


def test_standing_api(client):
    h = _headers(client, "bc_standing")
    body, _ = _play(client, h, "rule")
    out = _post(client, h, {"mode": "standing", "session_id": body["session_id"]}).json()["result"]
    assert out["reason"] == "few_participants" and out["participants"] == 0
    best = _post(client, h, {"mode": "standing", "game": "rule"}).json()["result"]
    assert best["score"] == out["score"]
    # 남의 판은 없는 판과 같게 404, 제출 전 판은 409
    other = _headers(client, "bc_standing_other")
    assert _post(client, other, {"mode": "standing", "session_id": body["session_id"]}).status_code == 404
    started = _post(client, h, {"mode": "start", "game": "rule"}).json()["result"]["session_id"]
    assert _post(client, h, {"mode": "standing", "session_id": started}).status_code == 409


@pytest.mark.parametrize(
    "payload",
    [
        {"mode": "standing"},
        {"mode": "standing", "session_id": "a" * 32, "game": "rule"},
        {"mode": "standing", "game": "nback"},
        {"mode": "standing", "game": "rule", "level": 2},
    ],
)
def test_standing_rejects_invalid_payload(client, payload):
    assert _post(client, _headers(client), payload).status_code == 422


def test_facts_count_flags_by_reason_and_mock_uses_seconds():
    # 원판 규칙 위반은 "너무 빠른 응답"이 아니라 따로 셉니다(실제 AI 점검에서 섞여 전달되던 문제).
    from app.ai_modules.brain_check.prompt import build_facts
    result = {
        "score": 50, "accuracy": 0.5, "avg_rt_ms": 9000,
        "flags": [{"index": 0, "reason": "illegal_move"}, {"index": 1, "reason": "illegal_move"}],
        "by_category": {"easy": {"correct": 2, "total": 2}, "hard": {"correct": 0, "total": 2}},
        "extra": {"solved": 2, "avg_plan_ms": 2500, "avg_efficiency_percent": 100},
    }
    facts = build_facts("hanoi", result, [50])
    assert "too_fast_count" not in facts and facts["illegal_move_count"] == 2  # 0이면 넣지 않음
    ex = mock_explanation("hanoi", result, [50])
    assert "9초" in ex.summary and "2.5초" in ex.summary and "ms" not in ex.model_dump_json()


@pytest.mark.parametrize("rate, word", [(1.0, "매우 정확"), (0.9, "매우 정확"), (0.79, "대체로 정확"),
                                        (0.7, "대체로 정확"), (0.5, "절반 정도 맞힘"), (0.29, "아직 어려워함"), (0.0, "아직 어려워함")])
def test_accuracy_word_boundaries(rate, word):
    # 정답률을 어떤 말로 부를지는 코드가 정합니다(AI가 79%를 "높은 정확도"라고 부풀린 문제, 실제 AI 점검).
    from app.ai_modules.brain_check.prompt import accuracy_word
    assert accuracy_word(rate) == word


def test_facts_carry_accuracy_words_and_prompt_forbids_trait_words():
    from app.ai_modules.brain_check.prompt import SYSTEM_PROMPT, build_facts
    result = {
        "score": 77, "accuracy": 0.77, "avg_rt_ms": 670, "flags": [],
        "by_category": {"target": {"correct": 4, "total": 6}, "non_target": {"correct": 19, "total": 24},
                        "count": {"correct": 0, "total": 0}},
    }
    facts = build_facts("nback", result, [])
    assert facts["accuracy_word"] == "대체로 정확"
    # 평가 말은 숫자 바로 옆에 붙임. 문제가 없는 유형은 넣지 않음(0으로 나누지 않게)
    assert facts["by_category"] == {"같은 칸 알아채기": "4/6 · 절반 정도 맞힘", "다른 칸에서 참기": "19/24 · 대체로 정확"}
    assert facts["strong_categories"] == ["다른 칸에서 참기"]  # 「대체로 정확」 이상만 강점 후보
    weak = {**result, "by_category": {"target": {"correct": 1, "total": 8}, "non_target": {"correct": 12, "total": 22}}}
    assert build_facts("nback", weak, [])["strong_categories"] == []
    ex = mock_explanation("nback", result, [])
    assert "(4/6)" in ex.improvements[0] and "·" not in ex.model_dump_json()  # Mock 문장은 숫자만
    assert "accuracy_word" in SYSTEM_PROMPT and "인내심" in SYSTEM_PROMPT


# ---------- 7차: 선택 참여 리더보드 (설계서 §15) ----------
def _scored(user_id, score, at, game="rule", level=None, too_fast=0):
    with bc_db.service_session(None) as s:
        s.add(bc_db.GameResult(
            session_id=f"lb{next(_seq)}", user_id=user_id, game=game, score=score, accuracy=score / 100,
            avg_rt_ms=900, answers=[], details={"level": level} if level else {},
            flags=[{"index": i, "reason": "too_fast"} for i in range(too_fast)], created_at=at,
        ))


def _join(user_id, nickname, on=True):
    with bc_db.service_session(None) as s:
        leaderboard.set_profile(s, user_id, nickname, on)


def _board(user_id, game="rule", level=None):
    with bc_db.service_session(None) as s:
        return leaderboard.board(s, user_id, game, level, 540)


T0 = datetime(2026, 12, 10, 1, 0, tzinfo=timezone.utc)


def test_leaderboard_only_opted_in_best_scores_and_ties():
    _join(1, "나야나")
    _join(2, "빠른손")
    _join(3, "숨은고수", on=False)  # 참여를 꺼 둔 사람은 계산에서도 빠짐
    _scored(1, 70, T0)
    _scored(1, 80, T0 + timedelta(days=2))   # 내 최고 점수
    _scored(2, 80, T0 + timedelta(days=1))   # 같은 80점을 먼저 냄 → 내 위
    _scored(2, 30, T0 + timedelta(days=3))
    _scored(3, 100, T0)
    _scored(4, 100, T0)  # 별명조차 없는 사람
    _scored(2, 100, T0, too_fast=3)  # 대충 누른 판은 빠짐
    _scored(1, 100, T0, game="stroop")  # 다른 게임은 섞이지 않음
    out = _board(1)
    assert [(e["rank"], e["nickname"], e["score"]) for e in out["entries"]] == [(1, "빠른손", 80), (2, "나야나", 80)]
    assert out["entries"][1]["is_me"] is True and out["entries"][1]["achieved_on"] == "2026-12-12"
    assert out["me"] == {"rank": 2, "score": 80, "gap": 0} and out["participants"] == 2  # 같은 점수, 먼저 낸 사람이 위
    assert all(set(e) == {"rank", "nickname", "score", "achieved_on", "is_me"} for e in out["entries"])  # user_id 없음
    # 참여를 끄면 바로 빠지고, 내 순위도 없어집니다.
    _join(1, "나야나", on=False)
    off = _board(1)
    assert [e["nickname"] for e in off["entries"]] == ["빠른손"] and off["me"] is None


def test_leaderboard_top_ten_and_my_rank_outside():
    for uid in range(10, 22):  # 12명
        _join(uid, f"user{uid}")
        _scored(uid, 100 - uid, T0)
    out = _board(21)
    assert len(out["entries"]) == 10 and out["entries"][0]["nickname"] == "user10"
    assert out["me"] == {"rank": 12, "score": 79, "gap": 1} and out["participants"] == 12
    assert not any(e["is_me"] for e in out["entries"])


def test_leaderboard_separates_nback_levels():
    _join(1, "삼단계")
    _scored(1, 90, T0, game="nback", level=3)
    assert _board(1, "nback", 3)["me"]["score"] == 90
    assert _board(1, "nback", 2)["entries"] == [] and _board(1, "nback", 2)["participants"] == 0


def test_profile_api_rules_and_purge(client):
    h = _headers(client, "bc_lb")
    assert _post(client, h, {"mode": "profile"}).json()["result"] == {"nickname": None, "leaderboard_on": False}
    ok = _post(client, h, {"mode": "set_profile", "nickname": "  Kim_01 ", "leaderboard_on": True})
    assert ok.json()["result"] == {"nickname": "Kim_01", "leaderboard_on": True}  # 앞뒤 공백 제거
    # 대소문자만 다른 별명은 다른 사람이 쓸 수 없음
    other = _headers(client, "bc_lb_other")
    dup = _post(client, other, {"mode": "set_profile", "nickname": "kim_01", "leaderboard_on": True})
    assert dup.status_code == 409
    # 내 별명은 대소문자만 바꿔 다시 저장할 수 있음
    assert _post(client, h, {"mode": "set_profile", "nickname": "KIM_01", "leaderboard_on": True}).status_code == 200
    _play(client, h, "rule")
    board = _post(client, other, {"mode": "leaderboard", "game": "rule"}).json()["result"]
    assert board["entries"][0]["nickname"] == "KIM_01" and board["me"] is None  # 다른 사람은 참여 전이라 me 없음
    with bc_db.service_session(None) as s:
        user_id = s.query(bc_db.Profile.user_id).first()[0]
    bc_db.purge_user_data(user_id)
    with bc_db.service_session(None) as s:
        assert s.query(bc_db.Profile).count() == 0


@pytest.mark.parametrize(
    "payload",
    [
        {"mode": "set_profile", "nickname": "a", "leaderboard_on": True},                 # 너무 짧음
        {"mode": "set_profile", "nickname": "열세글자가넘는아주긴별명입니다", "leaderboard_on": True},
        {"mode": "set_profile", "nickname": "공백 있음", "leaderboard_on": True},
        {"mode": "set_profile", "nickname": "<b>x</b>", "leaderboard_on": True},
        {"mode": "set_profile", "nickname": "진짜관리자", "leaderboard_on": True},           # 사칭 단어
        {"mode": "set_profile", "nickname": "Admin99", "leaderboard_on": True},
        {"mode": "set_profile", "nickname": "괜찮은별명"},                                  # 참여 여부 빠짐
        {"mode": "leaderboard", "game": "nback"},                                           # 단계 필요
        {"mode": "leaderboard", "game": "rule", "level": 2},
    ],
)
def test_leaderboard_rejects_invalid_payload(client, payload):
    assert _post(client, _headers(client), payload).status_code == 422


def test_leaderboard_week_period_uses_local_monday(monkeypatch):
    # 지금 = 한국 12월 16일(수) 정오. 이번 주 = 한국 12월 14일(월) 0시 = UTC 12월 13일 15시부터.
    now = datetime(2026, 12, 16, 3, 0, tzinfo=timezone.utc)
    monkeypatch.setattr(leaderboard, "utcnow", lambda: now)
    _join(1, "이번주")
    _join(2, "지난주고수")
    _join(3, "경계선")
    _scored(1, 60, datetime(2026, 12, 14, 2, 0, tzinfo=timezone.utc))
    _scored(2, 100, datetime(2026, 12, 10, 2, 0, tzinfo=timezone.utc))   # 지난주 → 이번 주 순위에서 빠짐
    _scored(2, 50, datetime(2026, 12, 15, 2, 0, tzinfo=timezone.utc))    # 이번 주에는 50점
    _scored(3, 90, datetime(2026, 12, 13, 14, 59, tzinfo=timezone.utc))  # 한국 일요일 23:59 → 지난주
    _scored(3, 70, datetime(2026, 12, 13, 15, 0, tzinfo=timezone.utc))   # 한국 월요일 0:00 → 이번 주
    with bc_db.service_session(None) as s:
        week = leaderboard.board(s, 2, "rule", None, 540, "week")
        whole = leaderboard.board(s, 2, "rule", None, 540, "all")
    assert [(e["nickname"], e["score"]) for e in week["entries"]] == [("경계선", 70), ("이번주", 60), ("지난주고수", 50)]
    assert week["me"] == {"rank": 3, "score": 50, "gap": 10} and week["period"] == "week"
    assert [(e["nickname"], e["score"]) for e in whole["entries"]][0] == ("지난주고수", 100)
    assert whole["me"] == {"rank": 1, "score": 100, "gap": None}  # 1위는 차이 없음


def test_leaderboard_api_period_default_and_invalid(client):
    h = _headers(client, "bc_lb_week")
    _post(client, h, {"mode": "set_profile", "nickname": "주간러", "leaderboard_on": True})
    _play(client, h, "rule")
    out = _post(client, h, {"mode": "leaderboard", "game": "rule"}).json()["result"]
    assert out["period"] == "week" and out["me"]["rank"] == 1 and out["me"]["gap"] is None
    assert _post(client, h, {"mode": "leaderboard", "game": "rule", "period": "month"}).status_code == 422


# ---- 8차: 오늘의 추천 게임 (§16) ----
NOW_KST_NOON = datetime(2026, 12, 16, 3, 0, tzinfo=timezone.utc)  # 한국 12월 16일 정오


def _recommend(user_id, monkeypatch, now=NOW_KST_NOON, tz=540):
    monkeypatch.setattr(habit, "utcnow", lambda: now)
    with bc_db.service_session(None) as s:
        return habit.summary(s, user_id, tz)["recommend"]


def _days_ago(n, hour_utc=3):
    return NOW_KST_NOON.replace(hour=hour_utc) - timedelta(days=n)


def test_recommend_first_unplayed_game_in_fixed_order(monkeypatch):
    assert _recommend(201, monkeypatch) == {"game": "nback", "reason": "new", "days": None, "count": None, "level": 2}
    _scored(201, 70, _days_ago(1), game="nback", level=2)
    _scored(201, 70, _days_ago(1), game="stroop")
    rec = _recommend(201, monkeypatch)
    assert rec["game"] == "rule" and rec["reason"] == "new" and rec["level"] is None


def test_recommend_rest_after_seven_days_picks_oldest(monkeypatch):
    for g, ago in [("nback", 1), ("rule", 9), ("stroop", 7), ("rotation", 2), ("hanoi", 3), ("digits", 6)]:
        _scored(202, 70, _days_ago(ago), game=g, level=2 if g == "nback" else None)
    assert _recommend(202, monkeypatch) == {"game": "rule", "reason": "rest", "days": 9, "count": None, "level": None}
    _scored(202, 70, _days_ago(0), game="rule")  # 오늘 한 게임은 빠지고, 7일 된 다음 게임으로
    rec = _recommend(202, monkeypatch)
    assert (rec["game"], rec["reason"], rec["days"]) == ("stroop", "rest", 7)


def test_recommend_less_counts_last_14_days_and_breaks_ties(monkeypatch):
    # 모두 6일 안에 했으므로 rest는 없음. 14일 안 횟수: digits 1, hanoi 1(더 오래전), 나머지 2.
    for g in ["nback", "rule", "stroop", "rotation"]:
        _scored(203, 70, _days_ago(2), game=g, level=2 if g == "nback" else None)
        _scored(203, 70, _days_ago(3), game=g, level=2 if g == "nback" else None)
    _scored(203, 70, _days_ago(20), game="hanoi")  # 14일 밖 → 세지 않음
    _scored(203, 70, _days_ago(20), game="hanoi")
    _scored(203, 70, _days_ago(5), game="hanoi")
    _scored(203, 70, _days_ago(1), game="digits")
    rec = _recommend(203, monkeypatch)
    assert rec == {"game": "hanoi", "reason": "less", "days": None, "count": 1, "level": None}


def test_recommend_none_when_all_games_played_today_and_uses_local_day(monkeypatch):
    for g in ["nback", "rule", "stroop", "rotation", "hanoi"]:
        _scored(204, 70, _days_ago(0), game=g, level=2 if g == "nback" else None)
    # UTC 12월 15일 15:30 = 한국 12월 16일 00:30 → 한국 기준으로는 오늘 한 판
    _scored(204, 70, datetime(2026, 12, 15, 15, 30, tzinfo=timezone.utc), game="digits")
    assert _recommend(204, monkeypatch) is None
    # UTC 기준(tz=0)이면 digits는 어제 한 판이라 다시 권함
    assert _recommend(204, monkeypatch, tz=0)["game"] == "digits"


def test_recommend_nback_uses_last_recommended_level(monkeypatch):
    with bc_db.service_session(None) as s:
        s.add(bc_db.GameResult(session_id="rec-nb", user_id=205, game="nback", score=90, accuracy=0.9, avg_rt_ms=600,
                               answers=[], details={"level": 3, "next_level": 4}, flags=[], created_at=_days_ago(9)))
    for g in ["rule", "stroop", "rotation", "hanoi", "digits"]:
        _scored(205, 70, _days_ago(1), game=g)
    assert _recommend(205, monkeypatch) == {"game": "nback", "reason": "rest", "days": 9, "count": None, "level": 4}


def test_habit_api_includes_recommend(client):
    h = _headers(client, "bc_rec_api")
    out = _post(client, h, {"mode": "habit", "tz_offset_min": 540}).json()["result"]
    assert out["recommend"]["game"] == "nback" and out["recommend"]["reason"] == "new"
    _play(client, h, "nback")
    out = _post(client, h, {"mode": "habit", "tz_offset_min": 540}).json()["result"]
    assert out["recommend"]["game"] == "rule"


# ---- 9차: 기억 짝 찾기 자동 단계 (§17) ----
def _block_answers(session_id, block, mode):
    """mode: perfect(일치 칸만 누름) / none(아무것도 안 누름). 번호는 구간 안 번호(0부터)."""
    items = [it for it in _stored_items(session_id) if it["block"] == block]
    start = items[0]["index"]
    if mode == "none":
        return []
    return [{"index": it["index"] - start, "choice": 1, "rt_ms": 600} for it in items if it["is_target"]]


def _adaptive_game(client, h, level, modes):
    """자동 단계 한 판: modes[i]는 i번째 구간의 답 방식. (시작 응답, 구간 응답들, 제출 결과)."""
    start = _post(client, h, {"mode": "start", "game": "nback", "level": level, "adaptive": True})
    assert start.status_code == 200, start.text
    body = start.json()["result"]
    sid = body["session_id"]
    blocks = []
    for b in range(2):
        r = _post(client, h, {"mode": "nback_block", "session_id": sid, "answers": _block_answers(sid, b, modes[b])})
        assert r.status_code == 200, r.text
        blocks.append(r.json()["result"])
    sub = _post(client, h, {"mode": "submit", "session_id": sid, "answers": _block_answers(sid, 2, modes[2])})
    assert sub.status_code == 200, sub.text
    return body, blocks, sub.json()["result"]


def test_adaptive_levels_follow_block_scores(client):
    h = _headers(client, "bc_adapt_up")
    body, blocks, res = _adaptive_game(client, h, 2, ["perfect", "none", "perfect"])
    assert body["config"] == {"n": 2, "length": 12, "show_ms": 1800, "adaptive": True, "block": 0, "blocks": 3}
    assert [it["index"] for it in body["items"]] == list(range(12)) and "is_target" not in body["items"][0]
    assert body["practice"]  # 연습은 시작 단계로 그대로 제공
    # 100점 → 3단계, 50점 → 2단계, 마지막 100점 → 도달 2단계, 다음 판 권장 3단계
    assert blocks[0]["block_score"] == 100 and blocks[0]["config"]["n"] == 3 and blocks[0]["config"]["block"] == 1
    assert [it["index"] for it in blocks[0]["items"]] == list(range(13))  # 구간 안 번호
    assert blocks[1]["block_score"] == 50 and blocks[1]["config"]["n"] == 2
    assert res["adaptive"] == {"levels": [2, 3, 2], "scores": [100, 50, 100]}
    assert res["level"] == 2 and res["next_level"] == 3
    assert len(res["items"]) == 30  # 판정 칸 10개 × 3구간
    # 결과 화면이 구간별로 1번부터 번호를 매길 수 있게 각 줄에 구간 번호가 있음
    assert [sum(1 for it in res["items"] if it["block"] == b) for b in range(3)] == [10, 10, 10]
    hist = _post(client, h, {"mode": "history"}).json()["result"]["items"][0]
    assert hist["adaptive_levels"] == [2, 3, 2] and hist["level"] == 2


def test_adaptive_level_bounds_and_determinism():
    from app.ai_modules.brain_check import adaptive
    a = adaptive._make_block(777, 1, 3, 12)
    b = adaptive._make_block(777, 1, 3, 12)
    assert a == b and a[0]["index"] == 12 and all(it["block"] == 1 for it in a)
    assert adaptive._make_block(777, 1, 4, 12) != a  # 단계가 다르면 다른 순서
    assert games.recommend_level(6, 100) == 6 and games.recommend_level(1, 0) == 1


def test_adaptive_bottom_level_stays_at_one(client):
    h = _headers(client, "bc_adapt_low")
    _, blocks, res = _adaptive_game(client, h, 1, ["none", "none", "none"])
    assert res["adaptive"]["levels"] == [1, 1, 1] and res["next_level"] == 1


def test_adaptive_request_rules(client):
    h = _headers(client, "bc_adapt_rules")
    other = _headers(client, "bc_adapt_other")
    # 자동 단계는 기억 짝 찾기만, 세트 밖에서만
    assert _post(client, h, {"mode": "start", "game": "rule", "adaptive": True}).status_code == 422
    st = _post(client, h, {"mode": "set_start", "nback_level": 2}).json()["result"]
    assert _post(client, h, {"mode": "start", "game": "nback", "set_id": st["set_id"], "adaptive": True}).status_code == 422
    sid = _post(client, h, {"mode": "start", "game": "nback", "adaptive": True}).json()["result"]["session_id"]
    # 남의 판은 404, 남은 구간이 있으면 제출 409, 구간 밖 번호는 422
    assert _post(client, other, {"mode": "nback_block", "session_id": sid, "answers": []}).status_code == 404
    assert _post(client, h, {"mode": "submit", "session_id": sid, "answers": []}).status_code == 409
    bad = [{"index": 12, "choice": 1, "rt_ms": 500}]
    assert _post(client, h, {"mode": "nback_block", "session_id": sid, "answers": bad}).status_code == 422
    for _ in range(2):
        assert _post(client, h, {"mode": "nback_block", "session_id": sid, "answers": []}).status_code == 200
    # 마지막 구간은 nback_block이 아니라 submit으로
    assert _post(client, h, {"mode": "nback_block", "session_id": sid, "answers": []}).status_code == 409
    assert _post(client, h, {"mode": "submit", "session_id": sid, "answers": []}).status_code == 200
    # 단계 고정 판에는 nback_block을 쓸 수 없음
    fixed = _post(client, h, {"mode": "start", "game": "nback"}).json()["result"]["session_id"]
    assert _post(client, h, {"mode": "nback_block", "session_id": fixed, "answers": []}).status_code == 409


def test_adaptive_results_left_out_of_comparisons(client):
    h = _headers(client, "bc_adapt_cmp")
    _post(client, h, {"mode": "set_profile", "nickname": "자동러", "leaderboard_on": True})
    _, _, res = _adaptive_game(client, h, 2, ["perfect", "perfect", "perfect"])  # 2→3→4, 도달 4단계
    assert res["level"] == 4
    board = _post(client, h, {"mode": "leaderboard", "game": "nback", "level": 4, "period": "all"}).json()["result"]
    assert board["entries"] == [] and board["me"] is None
    stand = _post(client, h, {"mode": "standing", "session_id": res["session_id"]}).json()["result"]
    assert stand["reason"] == "adaptive" and stand["band"] is None
    assert _post(client, h, {"mode": "standing", "game": "nback", "level": 4}).json()["result"]["reason"] == "no_record"
    growth = _post(client, h, {"mode": "growth", "game": "nback"}).json()["result"]
    assert growth["points"] == [] and growth["adaptive_excluded"] == 1  # 빠진 판 수를 알려 줌
    assert _post(client, h, {"mode": "growth", "game": "rule"}).json()["result"]["adaptive_excluded"] == 0
    # 연습한 날·추천 횟수에는 들어감
    habit_out = _post(client, h, {"mode": "habit", "tz_offset_min": 540}).json()["result"]
    assert habit_out["today_games"] == 1 and habit_out["recommend"]["game"] == "rule"


def test_adaptive_explain_mock_describes_flow(client):
    h = _headers(client, "bc_adapt_explain")
    _, _, res = _adaptive_game(client, h, 2, ["perfect", "none", "perfect"])
    out = _post(client, h, {"mode": "explain", "session_id": res["session_id"]}).json()["result"]
    assert "2단계 → 3단계 → 2단계" in out["summary"] and "100점, 50점, 100점" in out["summary"]


# ---------- 10차: 공정한 비교 · 다시 보내기 · 틀린 문제 다시 보기 (설계서 §18) ----------
def _rewind(session_id, seconds):
    """시작 시각을 앞당겨 「그만큼 시간을 들여 한 판」을 만듭니다(테스트가 실제로 기다리지 않게)."""
    with bc_db.service_session(None) as s:
        row = s.get(bc_db.GameSession, session_id)
        row.created_at = row.created_at - timedelta(seconds=seconds)


def _play_for(client, h, game, seconds):
    body = _post(client, h, {"mode": "start", "game": game}).json()["result"]
    sid = body["session_id"]
    _rewind(sid, seconds)
    answers = _perfect_answers(game, _stored_items(sid))
    assert _post(client, h, {"mode": "submit", "session_id": sid, "answers": answers}).status_code == 200
    return sid


def test_min_show_time_counts_only_shown_items():
    config, items = games.make_nback(1, 2)
    assert games.min_show_ms("nback", config, items, set()) == 22 * 1800
    config, items = digits.make(1)
    assert games.min_show_ms("digits", config, items, {0, 1, 2}) == (3 + 3 + 4) * 1000  # 보여 준 시도만
    for game in ("rule", "stroop", "rotation", "hanoi"):  # 스스로 빨리 답할 수 있는 게임
        config, items = games.make_game(game, 1)
        assert games.min_show_ms(game, config, items, {0, 1}) == 0
    assert games.is_too_short(949, 1000) and not games.is_too_short(950, 1000)


@pytest.mark.parametrize("game,level,normal", [("nback", 2, 45), ("digits", None, 170)])
def test_too_short_play_is_left_out_of_comparisons(client, game, level, normal):
    h = _headers(client, f"bc_short_{game}")
    _post(client, h, {"mode": "set_profile", "nickname": "빠른이", "leaderboard_on": True})
    board = {"mode": "leaderboard", "game": game, "period": "all", **({"level": level} if level else {})}
    sid = _play_for(client, h, game, 5)
    assert _post(client, h, board).json()["result"]["entries"] == []
    assert _post(client, h, {"mode": "standing", "session_id": sid}).json()["result"]["reason"] == "too_short"
    # 연습한 것은 맞으므로 기록과 성장 그래프에는 남습니다.
    assert len(_post(client, h, {"mode": "history"}).json()["result"]["items"]) == 1
    assert len(_post(client, h, {"mode": "growth", "game": game}).json()["result"]["points"]) == 1
    # 정해진 속도로 한 판은 들어갑니다.
    sid = _play_for(client, h, game, normal)
    assert _post(client, h, board).json()["result"]["entries"][0]["score"] == 100
    assert _post(client, h, {"mode": "standing", "session_id": sid}).json()["result"]["reason"] == "few_participants"


def test_submit_twice_keeps_one_result(client):
    h = _headers(client, "bc_resend")
    body, first = _play(client, h, "rule")
    again = _post(client, h, {"mode": "submit", "session_id": body["session_id"], "answers": []})
    assert again.status_code == 200 and again.json()["result"] == first  # 다시 채점하지 않음
    assert len(_post(client, h, {"mode": "history"}).json()["result"]["items"]) == 1


def test_adaptive_block_resend_is_not_scored_again(client):
    h = _headers(client, "bc_block_resend")
    sid = _post(client, h, {"mode": "start", "game": "nback", "level": 2, "adaptive": True}).json()["result"]["session_id"]
    req = {"mode": "nback_block", "session_id": sid, "block": 0, "answers": _block_answers(sid, 0, "perfect")}
    first = _post(client, h, req).json()["result"]
    assert first["block_score"] == 100 and first["config"]["block"] == 1
    assert _post(client, h, req).json()["result"] == first  # 응답이 끊겨 다시 보낸 경우
    assert _post(client, h, {**req, "block": 2}).status_code == 409  # 아직 오지 않은 구간
    second = {**req, "block": 1, "answers": _block_answers(sid, 1, "none")}
    out = _post(client, h, second).json()["result"]
    assert out["config"]["block"] == 2 and _post(client, h, second).json()["result"] == out  # 마지막 구간 직전도
    assert _post(client, h, req).status_code == 409  # 두 구간 전 답은 받지 않음
    res = _post(client, h, {"mode": "submit", "session_id": sid, "answers": _block_answers(sid, 2, "perfect")})
    assert res.json()["result"]["adaptive"] == {"levels": [2, 3, 2], "scores": [100, 50, 100]}


def test_late_submit_does_not_revive_expired_set(client):
    h = _headers(client, "bc_late")
    set_id = _post(client, h, {"mode": "set_start", "nback_level": 2}).json()["result"]["set_id"]
    for game in sets.SET_ORDER[:-1]:
        _play(client, h, game, set_id)
    sid = _post(client, h, {"mode": "start", "game": "digits", "set_id": set_id}).json()["result"]["session_id"]
    with bc_db.service_session(None) as s:
        row = s.get(bc_db.GameSet, set_id)
        row.created_at = row.created_at - timedelta(hours=25)
    answers = _perfect_answers("digits", _stored_items(sid))
    assert _post(client, h, {"mode": "submit", "session_id": sid, "answers": answers}).status_code == 200
    status = _post(client, h, {"mode": "set_status"}).json()["result"]
    assert status["finished"] == [] and status["last_expired"]["set_id"] == set_id
    assert len(_post(client, h, {"mode": "history"}).json()["result"]["items"]) == 6  # 개별 기록으로는 남음


def _review_after(client, h, game, change):
    """모두 맞힌 답에서 change가 바꾼 문항만 틀리게 제출한 뒤 review를 부릅니다."""
    sid = _post(client, h, {"mode": "start", "game": game}).json()["result"]["session_id"]
    assert _post(client, h, {"mode": "review", "session_id": sid}).status_code == 409  # 제출 전에는 정답을 주지 않음
    items = _stored_items(sid)
    answers = _perfect_answers(game, items)
    change(items, answers)
    _post(client, h, {"mode": "submit", "session_id": sid, "answers": answers})
    out = _post(client, h, {"mode": "review", "session_id": sid})
    assert out.status_code == 200, out.text
    return sid, items, out.json()["result"]


def test_review_rule_returns_only_wrong_items_with_reasons(client):
    h = _headers(client, "bc_review")

    def change(items, answers):
        answers[1]["choice"] = (items[1]["answer"] + 1) % 4
        answers[4]["choice"] = -1
        answers[7]["rt_ms"] = 100  # 답은 맞지만 사람이 낼 수 없는 속도

    sid, items, out = _review_after(client, h, "rule", change)
    assert out["game"] == "rule" and out["total"] == 10
    assert [(it["index"], it["reason"]) for it in out["items"]] == [(1, "wrong"), (4, "timeout"), (7, "too_fast")]
    first = out["items"][0]
    assert first["answer"] == items[1]["answer"] and first["rules"] == items[1]["rules"]
    assert first["sequence"] == items[1]["sequence"] and first["options"] == items[1]["options"]
    other = _headers(client, "bc_review_other")
    assert _post(client, other, {"mode": "review", "session_id": sid}).status_code == 404


def test_review_rotation_restores_compare_shape(client):
    h = _headers(client, "bc_review_rot")

    def change(_items, answers):
        for a in answers:
            a["choice"] = 1 - a["choice"]  # 전부 틀리게

    _, _, out = _review_after(client, h, "rotation", change)
    assert len(out["items"]) == 20
    for it in out["items"]:
        # 되돌린 모습은 「같음」이면 기준 도형과 똑같고, 「뒤집힘」이면 거울 모양이라 다릅니다.
        assert (it["restored"] == it["base"]) == (not it["mirrored"])
        # 「틀린 문제 다시 풀기」(§21)는 이 값들로 화면에서 채점하고 설명합니다.
        assert it["answer"] == int(it["mirrored"]) and it["angle"] in (0, 90, 180, 270)


def test_review_is_empty_when_all_correct_and_rejects_other_games(client):
    h = _headers(client, "bc_review_none")
    body, _ = _play(client, h, "rule")
    assert _post(client, h, {"mode": "review", "session_id": body["session_id"]}).json()["result"]["items"] == []
    body, _ = _play(client, h, "stroop")
    assert _post(client, h, {"mode": "review", "session_id": body["session_id"]}).status_code == 422


# ---------- 11차: 지난 기록 열기 · 내 변화 · 세트의 첫 연습 (설계서 §20) ----------
def test_result_mode_reopens_submitted_game(client):
    h = _headers(client, "bc_reopen")
    body, sub = _play(client, h, "rule")
    req = {"mode": "result", "session_id": body["session_id"]}
    opened = _post(client, h, req).json()["result"]
    assert {k: opened[k] for k in sub} == sub  # 제출 직후 본 결과와 같은 내용
    assert opened["explanation"] is None and opened["created_at"].endswith("+00:00")

    ex = _post(client, h, {"mode": "explain", "session_id": body["session_id"]}).json()["result"]
    opened = _post(client, h, req).json()["result"]
    assert opened["explanation"]["summary"] == ex["summary"] and opened["explanation"]["source"] == "ai"

    # 남의 판은 없는 판과 똑같이 404, 제출하지 않은 판은 409
    assert _post(client, _headers(client, "bc_reopen2"), req).status_code == 404
    started = _post(client, h, {"mode": "start", "game": "rule"}).json()["result"]
    assert _post(client, h, {"mode": "result", "session_id": started["session_id"]}).status_code == 409


def test_compare_uses_only_earlier_comparable_games(client):
    h = _headers(client, "bc_compare")
    _play(client, _headers(client, "bc_compare_other"), "rule")  # 다른 사람 판은 세지 않음
    first, r1 = _play(client, h, "rule", wrong=True)
    assert r1["score"] == 0 and r1["compare"] == {"previous": None, "best_before": None}
    _, r2 = _play(client, h, "rule")
    assert r2["compare"] == {"previous": 0, "best_before": 0}
    _, r3 = _play(client, h, "rule", wrong=True)
    assert r3["compare"] == {"previous": 100, "best_before": 100}
    _, r4 = _play(client, h, "rule", wrong=True)
    assert r4["compare"] == {"previous": 0, "best_before": 100}
    # 첫 판을 나중에 열거나 다시 제출해도 그때 기준 그대로입니다.
    again = _post(client, h, {"mode": "submit", "session_id": first["session_id"], "answers": []}).json()["result"]
    opened = _post(client, h, {"mode": "result", "session_id": first["session_id"]}).json()["result"]
    assert again["compare"] == opened["compare"] == {"previous": None, "best_before": None}


def test_compare_separates_levels_and_skips_excluded_games():
    from app.ai_modules.brain_check import progress

    _result(1, 90, "nback", level=3)
    _result(1, 95, "nback", level=2, too_fast=3)  # 대충 누른 판은 기준이 되지 못함
    _result(1, 70, "nback", level=2)
    with bc_db.service_session(None) as s:
        rows = s.query(bc_db.GameResult).order_by(bc_db.GameResult.id).all()
        assert progress.compare(s, rows[1]) is None
        assert progress.compare(s, rows[2]) == {"previous": None, "best_before": None}
    _result(1, 60, "nback", level=2)
    with bc_db.service_session(None) as s:
        last = s.query(bc_db.GameResult).order_by(bc_db.GameResult.id.desc()).first()
        assert progress.compare(s, last) == {"previous": 70, "best_before": 70}


def test_played_games_and_set_practice_only_for_new_games(client):
    h = _headers(client, "bc_played")
    played = lambda: _post(client, h, {"mode": "set_status"}).json()["result"]["played_games"]  # noqa: E731
    _post(client, h, {"mode": "start", "game": "rule"})  # 시작만 한 게임은 해 본 게임이 아님
    assert played() == []
    _play(client, h, "nback")
    assert played() == ["nback"]

    sid = _post(client, h, {"mode": "set_start"}).json()["result"]["set_id"]
    known, _ = _play(client, h, "nback", sid)
    new, _ = _play(client, h, "rule", sid)
    assert known["practice"] == [] and new["practice"]
    assert played() == ["nback", "rule"]
