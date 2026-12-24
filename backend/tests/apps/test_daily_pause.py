"""daily-pause 단독 테스트: pytest tests/apps/test_daily_pause.py"""

import re
from pathlib import Path
from datetime import date, datetime, timedelta, timezone

import pytest

from app.ai_modules.daily_pause import handler as daily_handler
from app.ai_modules.daily_pause import garden as gd
from app.ai_modules.daily_pause import garden_db, message_cache, saju, work_style
from app.ai_modules.daily_pause.clock import KST
from app.ai_modules.daily_pause.prompt import ieyo
from app.ai_modules.daily_pause import work_style_questions as wq
from app.ai_modules.daily_pause import work_style_types as wt
from app.ai_modules.daily_pause.fortune_seed import daily_lucky, daily_scores, saju_overall, two_dice
from app.ai_modules.daily_pause.grades import overall_grade
from app.ai_modules.daily_pause.zodiac import find_sign
from app.ai_modules.daily_pause import MODULE
from app.ai_modules.daily_pause._compat import JsonChat
from app.ai_modules.daily_pause.team_entry import TEAM_SLUG

# 개발 포털은 서비스 정의(MODULE)의 slug, 팀 포털은 자리 번호(app-06)로 등록됩니다. 같은 파일을 두 곳에서 씁니다.
SLUG = MODULE.slug if MODULE is not None else TEAM_SLUG
RUN_URL = f"/api/ai-apps/{SLUG}/run"


def _headers(client) -> dict[str, str]:
    user = {
        "username": "daily_pause_user",
        "name": "오늘의 쉼표 테스터",
        "email": "daily_pause_user@example.com",
        "password": "Password!123",
    }
    client.post("/api/auth/register", json=user)
    token = client.post(
        "/api/auth/login",
        json={"username": user["username"], "password": user["password"]},
    ).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture(autouse=True)
def _empty_message_cache():
    """테스트끼리 저장된 AI 글이 섞이지 않도록 매 테스트 전후로 비운다."""
    message_cache.clear()
    yield
    message_cache.clear()


@pytest.fixture(autouse=True)
def _service_db(tmp_path, monkeypatch):
    """타로 잠금 기록(서비스 전용 DB)을 테스트마다 새 임시 파일에 둔다: 앞 테스트에서 고른 카드가 잠겨 있으면 안 된다."""
    from app.ai_modules.daily_pause import db as service_db

    monkeypatch.setenv("DAILY_PAUSE_DATABASE_URL", f"sqlite:///{(tmp_path / 'daily_pause.db').as_posix()}")
    service_db.reset_engine()
    yield
    service_db.reset_engine()


@pytest.fixture
def fixed_today(monkeypatch):
    """'오늘'을 고정해 날짜가 바뀌어도 테스트 결과가 같게 한다."""
    day = date(2026, 12, 8)
    monkeypatch.setattr(daily_handler, "today_kst", lambda: day)
    return day


def test_daily_pause_is_listed_on_dashboard(client):
    dash = client.get("/api/services/dashboard", headers=_headers(client)).json()
    assert SLUG in {s["slug"] for s in dash["all_services"]}


# ---------- 별자리 판정 (코드만, AI 없음) ----------
@pytest.mark.parametrize(
    ("month", "day", "key"),
    [
        (3, 20, "pisces"),
        (3, 21, "aries"),  # 경계일: 하루 차이로 별자리가 바뀐다
        (12, 24, "sagittarius"),
        (12, 25, "capricorn"),  # 해를 넘기는 염소자리 시작
        (1, 1, "capricorn"),
        (1, 19, "capricorn"),
        (1, 20, "aquarius"),
        (2, 29, "pisces"),  # 윤년 생일
        (8, 23, "virgo"),
    ],
)
def test_find_sign_boundaries(month, day, key):
    assert find_sign(month, day).key == key


def test_screen_zodiac_table_matches_server():
    """입력 화면의 미리보기 별자리표(ZodiacTab.jsx)가 서버 표(zodiac.py)와 같아야 한다: 미리보기와 결과가 어긋나지 않게."""
    import re
    from pathlib import Path

    from app.ai_modules.daily_pause.zodiac import SIGNS

    jsx = Path(__file__).resolve().parents[3] / "frontend/src/ai_apps/DailyPauseApp/ZodiacTab.jsx"
    rows = re.findall(r"\['(\w+)', '([^']+)', '(.)', (\d+), (\d+), '([^']+)'\]", jsx.read_text(encoding="utf-8"))
    assert [(k, n, sym, (int(m), int(d)), p) for k, n, sym, m, d, p in rows] == [
        (s.key, s.name, s.symbol, s.start, s.period) for s in SIGNS
    ]


def test_every_day_of_year_has_exactly_one_sign():
    # 윤년 2000년의 366일을 모두 돌려 빈틈이 없는지 확인
    from datetime import timedelta

    d = date(2000, 1, 1)
    seen = set()
    while d.year == 2000:
        seen.add(find_sign(d.month, d.day).key)
        d += timedelta(days=1)
    assert len(seen) == 12


def test_daily_fortune_is_deterministic_and_changes_by_day():
    day = date(2026, 12, 8)
    assert daily_scores(day, "zodiac", "aries") == daily_scores(day, "zodiac", "aries")
    assert daily_lucky(day, "zodiac", "aries") == daily_lucky(day, "zodiac", "aries")
    # 30일 동안 점수가 한 번도 안 바뀌면 씨앗에 날짜가 안 들어간 것
    month = {
        tuple(daily_scores(date(2026, 12, n), "zodiac", "aries").model_dump().values())
        for n in range(1, 31)
    }
    assert len(month) > 1


# ---------- API ----------
def test_zodiac_runs_in_mock_mode(client, fixed_today):
    r = client.post(
        RUN_URL, headers=_headers(client), json={"mode": "zodiac", "birth_month": 3, "birth_day": 14}
    )
    assert r.status_code == 200, r.text
    result = r.json()["result"]
    assert result["mode"] == "zodiac"
    assert result["date"] == "2026-12-08"
    assert result["sign"]["key"] == "pisces"
    assert result["sign"]["period"] == "2/19~3/20"
    sc = result["scores"]
    # 총운만 100점(30~100), 나머지는 별 5개 (설계서 §16). 단계는 서버가 계산해 함께 준다.
    assert 30 <= sc["overall"] <= 100
    assert all(1 <= sc[k] <= 5 for k in ("work", "relation", "rest"))
    assert (sc["overall_grade"], sc["overall_label"]) == overall_grade(sc["overall"])
    assert result["message_source"] == "ai"
    assert result["message"].startswith("(예시 문장)")


def test_zodiac_same_sign_same_day_same_result(client, fixed_today):
    h = _headers(client)
    a = client.post(RUN_URL, headers=h, json={"mode": "zodiac", "birth_month": 3, "birth_day": 1}).json()
    b = client.post(RUN_URL, headers=h, json={"mode": "zodiac", "birth_month": 3, "birth_day": 20}).json()
    assert a["result"] == b["result"]  # 둘 다 물고기자리


def test_zodiac_falls_back_when_ai_fails(client, fixed_today, monkeypatch):
    async def broken(*_args, **_kwargs):
        raise RuntimeError("secret-key-should-not-leak")

    monkeypatch.setattr(JsonChat, "chat_json", broken)
    r = client.post(
        RUN_URL, headers=_headers(client), json={"mode": "zodiac", "birth_month": 7, "birth_day": 1}
    )
    assert r.status_code == 200, r.text
    result = r.json()["result"]
    assert result["message_source"] == "fallback"
    assert "게자리" in result["message"]
    assert "secret" not in r.text


# ---------- 하루 단위 문장 저장 ----------
def _count_ai_calls(monkeypatch):
    """실제 chat_json을 감싸 몇 번 불렸는지 센다."""
    calls = {"n": 0}
    original = JsonChat.chat_json

    async def counting(self, *args, **kwargs):
        calls["n"] += 1
        return await original(self, *args, **kwargs)

    monkeypatch.setattr(JsonChat, "chat_json", counting)
    return calls


def test_same_target_same_day_reuses_ai_message(client, fixed_today, monkeypatch):
    calls = _count_ai_calls(monkeypatch)
    h = _headers(client)
    for day in (1, 10, 20):  # 모두 물고기자리
        client.post(RUN_URL, headers=h, json={"mode": "zodiac", "birth_month": 3, "birth_day": day})
    assert calls["n"] == 1
    client.post(RUN_URL, headers=h, json={"mode": "zodiac", "birth_month": 4, "birth_day": 1})  # 양자리
    assert calls["n"] == 2


def test_saju_cache_key_includes_hour(client, fixed_today, monkeypatch):
    calls = _count_ai_calls(monkeypatch)
    h = _headers(client)
    client.post(RUN_URL, headers=h, json={"mode": "saju", "birth_date": "2000-01-01"})
    client.post(RUN_URL, headers=h, json={"mode": "saju", "birth_date": "2000-01-01", "birth_hour": 12})
    client.post(RUN_URL, headers=h, json={"mode": "saju", "birth_date": "2000-01-01", "birth_hour": 12})
    assert calls["n"] == 2  # 시각 없음 1번 + 午시 1번


def test_fallback_message_is_not_cached(client, fixed_today, monkeypatch):
    async def broken(*_args, **_kwargs):
        raise RuntimeError("down")

    monkeypatch.setattr(JsonChat, "chat_json", broken)
    h = _headers(client)
    payload = {"mode": "zodiac", "birth_month": 7, "birth_day": 1}
    assert client.post(RUN_URL, headers=h, json=payload).json()["result"]["message_source"] == "fallback"
    monkeypatch.undo()  # AI 복구
    assert client.post(RUN_URL, headers=h, json=payload).json()["result"]["message_source"] == "ai"


def test_message_cache_drops_previous_day():
    message_cache.put("2026-12-08", "zodiac", "aries", "어제 글")
    message_cache.put("2026-12-09", "zodiac", "leo", "오늘 글")
    assert message_cache.get("2026-12-08", "zodiac", "aries") is None
    assert message_cache.get("2026-12-09", "zodiac", "leo") == "오늘 글"


@pytest.mark.parametrize(
    ("word", "expected"),
    [("피치", "피치예요"), ("레몬색", "레몬색이에요"), ("라벤더", "라벤더예요"), ("세이지 그린", "세이지 그린이에요")],
)
def test_ieyo_follows_final_consonant(word, expected):
    assert ieyo(word) == expected


# ---------- 사주 계산 (코드만, AI 없음) ----------
@pytest.mark.parametrize(
    ("day", "hanja"),
    [
        (date(2000, 1, 1), "戊午"),  # 널리 알려진 기준값
        (date(1900, 1, 1), "甲戌"),
        (date(2000, 1, 2), "己未"),  # 하루 지나면 60갑자도 한 칸
    ],
)
def test_day_pillar_known_dates(day, hanja):
    assert saju.day_pillar(day).hanja == hanja


def test_day_pillar_cycles_every_60_days():
    from datetime import timedelta

    d = date(1995, 5, 5)
    assert saju.day_pillar(d) == saju.day_pillar(d + timedelta(days=60))
    assert saju.day_pillar(d) != saju.day_pillar(d + timedelta(days=1))


@pytest.mark.parametrize(
    ("day_stem_index", "hour", "hanja", "time_range"),
    [
        (0, 0, "甲子", "23~01시"),  # 甲일 子시 → 甲子
        (0, 23, "甲子", "23~01시"),  # 23시는 그날의 子시(야자시)
        (2, 12, "甲午", "11~13시"),  # 丙일 午시 → 甲午 (丙·辛일은 戊子시부터)
        (5, 1, "乙丑", "01~03시"),  # 己일 丑시 → 乙丑 (甲·己일은 甲子시부터)
        (9, 22, "癸亥", "21~23시"),  # 癸일 亥시 → 癸亥
    ],
)
def test_hour_pillar(day_stem_index, hour, hanja, time_range):
    day = saju.Pillar(day_stem_index)  # 번호 0~9는 천간 순서와 같다
    p = saju.hour_pillar(day, hour)
    assert p.hanja == hanja
    assert saju.hour_range(p.branch) == time_range


@pytest.mark.parametrize(
    ("mine", "today", "key"),
    [
        ("화", "화", "same"),
        ("화", "목", "supported"),  # 나무가 불을 살린다
        ("화", "토", "giving"),  # 불이 흙을 살린다
        ("화", "금", "leading"),  # 불이 쇠를 녹인다
        ("화", "수", "resting"),  # 물이 불을 끈다
    ],
)
def test_element_relation(mine, today, key):
    assert saju.relation(mine, today).key == key


def test_saju_runs_in_mock_mode(client, fixed_today):
    r = client.post(
        RUN_URL,
        headers=_headers(client),
        json={"mode": "saju", "birth_date": "2000-01-01", "birth_hour": 12},
    )
    assert r.status_code == 200, r.text
    result = r.json()["result"]
    assert result["mode"] == "saju"
    assert result["day_pillar"]["hanja"] == "戊午"
    assert result["day_pillar"]["stem_element"] == "토(흙)"
    assert result["hour_pillar"]["hanja"] == "戊午"  # 戊일 午시 → 戊午
    assert result["today_pillar"]["hanja"] == saju.day_pillar(fixed_today).hanja
    # 총운은 오행 관계의 구간 안에서 날짜마다 정한다
    expected = saju.relation("토", saju.day_pillar(fixed_today).element)
    assert result["relation"]["key"] == expected.key
    lo, hi = expected.band
    assert lo <= result["scores"]["overall"] <= hi
    assert result["message"].startswith("(예시 문장)")


def test_saju_without_hour_has_no_hour_pillar(client, fixed_today):
    r = client.post(
        RUN_URL, headers=_headers(client), json={"mode": "saju", "birth_date": "1995-05-05"}
    )
    assert r.status_code == 200, r.text
    assert r.json()["result"]["hour_pillar"] is None


# ---------- 성향테스트: 데이터 무결성 ----------
AXIS_ORDER = [a[0] for a in wt.AXES]
ALL_CODES = [a + b + c + d for a in "ST" for b in "PR" for c in "DC" for d in "QX"]


def test_questions_are_balanced():
    assert len(wq.QUESTIONS) == 40
    assert len({q.id for q in wq.QUESTIONS}) == 40
    for key, _n, left, _ln, right, _rn in wt.AXES:
        qs = [q for q in wq.QUESTIONS if q.axis == key]
        assert len(qs) == 10
        assert sum(q.anchor for q in qs) == 1
        assert {q.a_side for q in qs} == {left, right}  # A 문장이 한쪽 성향에만 몰리지 않음
    # 같은 축이 연달아 나오지 않음
    assert all(a.axis != b.axis for a, b in zip(wq.QUESTIONS, wq.QUESTIONS[1:]))


def test_all_16_types_are_filled():
    assert sorted(wt.TYPES) == sorted(ALL_CODES)
    for code, t in wt.TYPES.items():
        assert t["name"] and t["summary"] and t["rest"] and t["clash_tip"], code
        assert len(t["strengths"]) == 3 and len(t["cautions"]) == 2, code
        assert set(t["scenes"]) == set(wt.SCENE_LABELS), code
        assert all(t["scenes"].values()), code
        assert len(t["roles"]) == 4, code


def test_peer_rules_are_symmetric():
    for code in ALL_CODES:
        mate, clash = wt.mate_of(code), wt.clash_of(code)
        assert mate != code and clash != code
        assert wt.mate_of(mate) == code  # 서로가 서로의 짝
        assert wt.clash_of(clash) == code


# ---------- 성향테스트: 채점 ----------
def _answers(toward: dict[str, int]) -> list[int]:
    """문항 ID → '왼쪽 성향(S·P·D·Q) 쪽 점수'를 받아 실제 답(A쪽이 +)으로 바꾼다. 없는 문항은 중간(0)."""
    sides = {a[0]: a[2] for a in wt.AXES}
    return [
        toward.get(q.id, 0) * (1 if q.a_side == sides[q.axis] else -1) for q in wq.QUESTIONS
    ]


def _answers_for(code: str, strength: int = 2) -> list[int]:
    toward = {}
    for q in wq.QUESTIONS:
        idx = AXIS_ORDER.index(q.axis)
        left = wt.AXES[idx][2]
        toward[q.id] = strength if code[idx] == left else -strength
    return _answers(toward)


@pytest.mark.parametrize("code", ALL_CODES)
def test_every_type_is_reachable(code):
    got, axes = work_style.score(_answers_for(code))
    assert got == code
    assert all(a.strength == "clear" and a.left_percent in (0, 100) for a in axes)


def test_slight_strength():
    # 몰입 축 10문항 중 7개만 '약간 S', 나머지 중간 → 합계 7 → 67.5%
    toward = {f"F{i}": 1 for i in range(1, 8)}
    _code, axes = work_style.score(_answers(toward))
    focus = axes[0]
    assert (focus.letter, focus.total, focus.left_percent, focus.strength) == ("S", 7, 67.5, "slight")


def test_all_neutral_defaults_to_left_letters():
    code, axes = work_style.score([0] * 40)
    assert code == "SPDQ"
    assert all(a.left_percent == 50 and a.strength == "balanced" for a in axes)


def test_tie_uses_anchor_question():
    # F1(기준)은 T 쪽, F3은 S 쪽으로 같은 세기 → 합계 0 → 기준 문항 방향 T
    code, axes = work_style.score(_answers({"F1": -2, "F3": 2}))
    assert axes[0].total == 0 and code[0] == "T"


def test_tie_with_neutral_anchor_uses_first_answer_in_screen_order():
    # 기준 문항 F1은 중간, F2(화면에서 먼저)는 T 쪽, F3은 S 쪽 → 처음 나온 F2 방향 T
    code, axes = work_style.score(_answers({"F2": -1, "F3": 1}))
    assert axes[0].total == 0 and code[0] == "T"


def test_score_rejects_wrong_length():
    with pytest.raises(ValueError):
        work_style.score([0] * 39)


# ---------- 성향테스트: API ----------
def test_test_list_hides_axis_info(client):
    r = client.post(RUN_URL, headers=_headers(client), json={"mode": "test_list"})
    assert r.status_code == 200, r.text
    test = r.json()["result"]["tests"][0]
    assert test["id"] == "work-style"
    assert "따돌리는" in test["notice"]
    assert [s["value"] for s in test["scale"]] == [2, 1, 0, -1, -2]
    assert len(test["questions"]) == 40
    assert set(test["questions"][0]) == {"id", "text", "a", "b"}  # 축·성향 글자는 보내지 않음


def test_test_submit_returns_full_result(client):
    r = client.post(
        RUN_URL,
        headers=_headers(client),
        json={"mode": "test_submit", "test_id": "work-style", "answers": _answers_for("TRCX")},
    )
    assert r.status_code == 200, r.text
    result = r.json()["result"]
    assert result["type"]["code"] == "TRCX"
    assert result["type"]["name"] == wt.TYPES["TRCX"]["name"]
    assert [s["key"] for s in result["type"]["scenes"]] == list(wt.SCENE_LABELS)
    assert result["mate"]["code"] == "TPCQ"
    assert result["clash"]["code"] == "SPDQ"
    assert result["axes"][0]["strength_label"] == "뚜렷한 함께 주고받으며 쪽"
    assert result["notice"]


@pytest.mark.parametrize(
    "payload",
    [
        {"mode": "test_submit", "test_id": "work-style", "answers": [0] * 39},
        {"mode": "test_submit", "test_id": "work-style", "answers": [0] * 41},
        {"mode": "test_submit", "test_id": "work-style", "answers": [3] + [0] * 39},
        {"mode": "test_submit", "test_id": "unknown", "answers": [0] * 40},
        {"mode": "test_submit", "test_id": "work-style"},
    ],
)
def test_test_submit_rejects_invalid_payload(client, payload):
    r = client.post(RUN_URL, headers=_headers(client), json=payload)
    assert r.status_code == 422


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"mode": "saju"},
        {"mode": "saju", "birth_date": "1899-12-31"},
        {"mode": "saju", "birth_date": "2999-01-01"},  # 미래
        {"mode": "saju", "birth_date": "2000-02-30"},
        {"mode": "saju", "birth_date": "2000-01-01", "birth_hour": 24},
        {"mode": "zodiac"},
        {"mode": "zodiac", "birth_month": 13, "birth_day": 1},
        {"mode": "zodiac", "birth_month": 4, "birth_day": 31},  # 없는 날짜
        {"mode": "zodiac", "birth_month": 2, "birth_day": 30},
        {"mode": "unknown", "birth_month": 1, "birth_day": 1},
    ],
)
def test_daily_pause_rejects_invalid_payload(client, payload):
    r = client.post(RUN_URL, headers=_headers(client), json=payload)
    assert r.status_code == 422


# ---------- 타로 (설계서 §11) ----------
from app.ai_modules.daily_pause import tarot  # noqa: E402
from app.ai_modules.daily_pause import tarot_cards as tc  # noqa: E402
from app.ai_modules.daily_pause.prompt import build_tarot_messages, tarot_fallback_message  # noqa: E402

_DAY = date(2026, 12, 8)
# 카드 문구에 들어가면 안 되는 불안·단정 표현
_BANNED = ("사고", "질병", "파산", "손실", "이별", "실패", "불운", "위험", "재앙")


def test_tarot_cards_are_complete():
    assert [c.number for c in tc.CARDS] == list(range(22))
    assert len({c.key for c in tc.CARDS}) == 22
    for c in tc.CARDS:
        assert len(c.up_keywords) == 3 and len(c.rev_keywords) == 3
        assert c.up_meaning and c.rev_meaning and c.advice and c.rev_advice and c.symbol
        assert c.advice != c.rev_advice
        text = " ".join([c.name, c.up_meaning, c.rev_meaning, c.advice, c.rev_advice, *c.up_keywords, *c.rev_keywords])
        assert not any(word in text for word in _BANNED), c.key


def test_tarot_same_picks_same_cards_and_pick_order_is_position_order():
    a = tarot.draw(_DAY, 7, "work", "three", [4, 10, 2])
    assert a == tarot.draw(_DAY, 7, "work", "three", [4, 10, 2])
    deck = tarot.shuffled_deck(_DAY, 7, "work")
    assert [(d.card, d.reversed) for d in a] == [deck[4], deck[10], deck[2]]
    assert [d.position for d in a] == ["now", "advice", "flow"]
    b = tarot.draw(_DAY, 7, "work", "three", [2, 10, 4])
    assert [d.card for d in b] == [d.card for d in reversed(a)]


def test_tarot_different_picks_different_cards():
    one = {tarot.draw(_DAY, 7, "today", "one", [i])[0].card.key for i in range(22)}
    assert len(one) == 22  # 펼친 22장은 모두 다른 카드
    assert tarot.draw(_DAY, 7, "today", "one", [0])[0].position == "today"


def test_tarot_draw_rejects_wrong_picks():
    with pytest.raises(ValueError):
        tarot.draw(_DAY, 7, "today", "three", [1, 1, 2])
    with pytest.raises(ValueError):
        tarot.draw(_DAY, 7, "today", "one", [1, 2])


def test_tarot_changes_by_day_user_and_topic():
    p = [0, 1, 2]
    base = tarot.draw(_DAY, 1, "today", "three", p)
    days = {tuple(d.card.key for d in tarot.draw(date(2026, 12, n), 1, "today", "three", p)) for n in range(1, 11)}
    users = {tuple(d.card.key for d in tarot.draw(_DAY, u, "today", "three", p)) for u in range(1, 11)}
    assert len(days) > 1 and len(users) > 1
    assert any(tarot.draw(_DAY, 1, t, "three", p) != base for t in ("work", "relation"))


def test_tarot_reversed_ratio_is_about_one_third():
    total = reversed_count = 0
    for user_id in range(1, 1001):
        for card, rev in tarot.shuffled_deck(_DAY, user_id, "today")[:3]:
            total += 1
            reversed_count += rev
    assert 0.25 <= reversed_count / total <= 0.40


def test_tarot_prompt_does_not_include_user_id():
    drawn = tarot.draw(_DAY, 987654, "relation", "three", [0, 1, 2])
    text = " ".join(m["content"] for m in build_tarot_messages("관계", drawn))
    assert "987654" not in text
    assert all(d.card.name in text for d in drawn)


def test_tarot_prompt_fixes_length_and_hides_screen_details():
    """실제 AI 점검(2026-12-09): 영문 이름을 보내면 그대로 옮겨 쓰고, 문장 수 범위를 주면 넘겼다."""
    for spread, shape in (("one", "정확히 3문장"), ("three", "정확히 5문장")):
        drawn = tarot.draw(_DAY, 1, "today", spread, [0] if spread == "one" else [0, 1, 2])
        user = build_tarot_messages("오늘 하루", drawn)[1]["content"]
        assert shape in user
        assert all(d.card.name_en not in user for d in drawn)


def test_tarot_fallback_uses_advice_matching_orientation():
    from app.ai_modules.daily_pause.tarot import Drawn

    card = tc.CARDS[5]  # 교황
    up = tarot_fallback_message([Drawn(card, False, "today", "오늘의 카드")])
    rev = tarot_fallback_message([Drawn(card, True, "today", "오늘의 카드")])
    assert card.advice in up and card.rev_advice not in up
    assert card.rev_advice in rev and card.advice not in rev


def test_tarot_fallback_message_uses_cards():
    drawn = tarot.draw(_DAY, 1, "today", "three", [0, 1, 2])
    text = tarot_fallback_message(drawn)
    assert text.startswith("오늘 당신에게 온 카드는")
    assert drawn[1].card.advice_for(drawn[1].reversed) in text


def test_tarot_runs_in_mock_mode(client, fixed_today):
    r = client.post(RUN_URL, headers=_headers(client), json={"mode": "tarot", "spread": "three", "topic": "work", "picks": [5, 0, 17]})
    assert r.status_code == 200, r.text
    result = r.json()["result"]
    assert result["mode"] == "tarot" and result["date"] == "2026-12-08"
    assert result["topic_label"] == "일"
    assert [c["position_label"] for c in result["cards"]] == ["지금", "조언", "흐름"]
    for c in result["cards"]:
        assert len(c["keywords"]) == 3 and c["meaning"]
        assert c["orientation_label"] == ("역방향 · 점검할 때" if c["reversed"] else "정방향")
    assert result["message_source"] == "ai"
    assert result["message"].startswith("(예시 문장) 오늘 당신에게 온 카드는")
    assert "재미로" in result["notice"]
    assert result["locked"] is False
    assert "public domain" in result["attribution"]
    assert all(c["image"] == f"{c['number']:02d}" for c in result["cards"])


def _tarot(client, h, spread="three", topic="work", picks=(5, 0, 17)):
    r = client.post(RUN_URL, headers=h, json={"mode": "tarot", "spread": spread, "topic": topic, "picks": list(picks)})
    assert r.status_code == 200, r.text
    return r.json()["result"]


def _keys(result):
    return [c["key"] for c in result["cards"]]


def test_tarot_locks_first_picks_for_the_day(client, fixed_today):
    h = _headers(client)
    first = _tarot(client, h, picks=(5, 0, 17))
    again = _tarot(client, h, picks=(1, 2, 3))  # 다른 자리를 골라도
    assert again["locked"] is True
    assert _keys(again) == _keys(first)  # 처음 고른 카드 그대로
    assert again["message"] == first["message"]


def test_tarot_lock_is_separate_per_topic_spread_and_day(client, fixed_today, monkeypatch):
    h = _headers(client)
    first = _tarot(client, h, picks=(5, 0, 17))
    assert _tarot(client, h, topic="relation", picks=(1, 2, 3))["locked"] is False
    assert _tarot(client, h, spread="one", picks=(4,))["locked"] is False
    monkeypatch.setattr(daily_handler, "today_kst", lambda: date(2026, 12, 9))
    tomorrow = _tarot(client, h, picks=(1, 2, 3))
    assert tomorrow["locked"] is False and tomorrow["date"] == "2026-12-09"
    assert _keys(tomorrow) != _keys(first) or tomorrow["cards"] != first["cards"]


def test_tarot_lock_is_separate_per_user(client, fixed_today):
    h1 = _headers(client)
    _tarot(client, h1, picks=(5, 0, 17))
    user = {"username": "daily_pause_user2", "name": "둘째", "email": "daily_pause_user2@example.com", "password": "Password!123"}
    client.post("/api/auth/register", json=user)
    token = client.post("/api/auth/login", json={"username": user["username"], "password": user["password"]}).json()["access_token"]
    assert _tarot(client, {"Authorization": f"Bearer {token}"}, picks=(1, 2, 3))["locked"] is False


def test_tarot_today_before_and_after_drawing(client, fixed_today):
    h = _headers(client)
    body = {"mode": "tarot_today", "spread": "three", "topic": "work"}
    before = client.post(RUN_URL, headers=h, json=body).json()["result"]
    assert before == {"mode": "tarot_today", "drawn": False, "result": None}
    first = _tarot(client, h)
    after = client.post(RUN_URL, headers=h, json=body).json()["result"]
    assert after["drawn"] is True and after["result"]["locked"] is True
    assert _keys(after["result"]) == _keys(first)


def test_tarot_service_db_is_separate_file(tmp_path, monkeypatch):
    from app.ai_modules.daily_pause import db as service_db

    monkeypatch.delenv("DAILY_PAUSE_DATABASE_URL", raising=False)
    monkeypatch.delenv("SERVICE_DB_DIR", raising=False)
    core = f"sqlite:///{(tmp_path / 'app.db').as_posix()}"
    assert service_db.resolve_db_url(core) == f"sqlite:///{(tmp_path / 'service_dbs' / 'daily_pause.db').as_posix()}"
    test_core = f"sqlite:///{(tmp_path / 'test_app.db').as_posix()}"
    assert service_db.resolve_db_url(test_core).endswith("service_dbs/daily_pause.test_app.db")
    monkeypatch.setenv("SERVICE_DB_DIR", str(tmp_path / "dbs"))
    assert service_db.resolve_db_url(core).endswith("dbs/daily_pause.db")


def test_tarot_old_draws_are_purged():
    from datetime import timedelta

    from app.ai_modules.daily_pause import db as service_db

    service_db.lock_picks(1, _DAY - timedelta(days=40), "today", "one", [3])
    service_db.lock_picks(1, _DAY - timedelta(days=5), "today", "one", [4])
    service_db.lock_picks(1, _DAY, "today", "one", [5])  # 새로 저장할 때 30일 지난 기록을 지운다
    assert service_db.get_picks(1, _DAY - timedelta(days=40), "today", "one") is None
    assert service_db.get_picks(1, _DAY - timedelta(days=5), "today", "one") == [4]
    assert service_db.purge_user_data(1) == 2


def test_tarot_images_exist():
    from pathlib import Path

    folder = Path(__file__).resolve().parents[3] / "frontend" / "src" / "ai_apps" / "DailyPauseApp" / "tarot"
    assert sorted(p.name for p in folder.glob("*.jpg")) == [f"{n:02d}.jpg" for n in range(22)]


def test_tarot_falls_back_when_ai_fails(client, fixed_today, monkeypatch):
    async def broken(*_args, **_kwargs):
        raise RuntimeError("secret-key-should-not-leak")

    monkeypatch.setattr(JsonChat, "chat_json", broken)
    r = client.post(RUN_URL, headers=_headers(client), json={"mode": "tarot", "spread": "one", "topic": "today", "picks": [9]})
    assert r.status_code == 200, r.text
    assert r.json()["result"]["message_source"] == "fallback"
    assert "secret" not in r.text


def test_tarot_same_cards_reuse_ai_message(client, fixed_today, monkeypatch):
    calls = _count_ai_calls(monkeypatch)
    h = _headers(client)
    for picks in ([5, 0, 17], [1, 2, 3], [5, 0, 17]):
        client.post(RUN_URL, headers=h, json={"mode": "tarot", "spread": "three", "topic": "work", "picks": picks})
    client.post(RUN_URL, headers=h, json={"mode": "tarot_today", "spread": "three", "topic": "work"})
    assert calls["n"] == 1


@pytest.mark.parametrize(
    "payload",
    [
        {"mode": "tarot"},
        {"mode": "tarot", "spread": "two", "topic": "today"},
        {"mode": "tarot", "spread": "one", "topic": "money"},
        {"mode": "tarot", "spread": "one"},
        {"mode": "tarot", "spread": "one", "topic": "today"},  # picks 없음
        {"mode": "tarot", "spread": "one", "topic": "today", "picks": [1, 2]},  # 개수 틀림
        {"mode": "tarot", "spread": "three", "topic": "today", "picks": [1, 2]},
        {"mode": "tarot", "spread": "three", "topic": "today", "picks": [1, 1, 2]},  # 중복
        {"mode": "tarot", "spread": "one", "topic": "today", "picks": [22]},  # 범위 밖
        {"mode": "tarot", "spread": "one", "topic": "today", "picks": [-1]},
        {"mode": "tarot_today", "spread": "one"},
    ],
)
def test_tarot_rejects_invalid_payload(client, payload):
    assert client.post(RUN_URL, headers=_headers(client), json=payload).status_code == 422


# ---------- 타로 주간·월간 (설계서 §20) ----------
def _tarot_p(client, h, period, offset=0, spread="one", topic="today", picks=(3,)):
    body = {"mode": "tarot", "spread": spread, "topic": topic, "picks": list(picks), "period": period, "offset": offset}
    r = client.post(RUN_URL, headers=h, json=body)
    assert r.status_code == 200, r.text
    return r.json()["result"]


def test_tarot_day_deck_is_unchanged_by_periods():
    from app.ai_modules.daily_pause.period import period_of

    # 기간을 더해도 이미 오늘 카드를 뽑아 둔 사람의 카드가 바뀌면 안 된다
    assert tarot.shuffled_deck(period_of("day", _DAY), 7, "work") == tarot.shuffled_deck(_DAY, 7, "work")
    decks = [tarot.shuffled_deck(period_of(k, _DAY, o), 7, "work") for k, o in (("day", 0), ("week", 0), ("week", 1), ("month", 0), ("month", 1))]
    assert all(decks[i] != decks[j] for i in range(5) for j in range(i))


def test_tarot_period_result_fields(client, fixed_today):
    h = _headers(client)
    week = _tarot_p(client, h, "week", spread="three", picks=(5, 0, 17))
    assert (week["period"], week["period_label"], week["range_start"], week["range_end"]) == ("week", "이번 주", "2026-12-07", "2026-12-13")
    assert week["topic_label"] == "한 주 전체"
    assert [x["position_label"] for x in week["cards"]] == ["초반", "중반", "후반"]
    assert week["message"].startswith("(예시 문장) 이번 주에 당신에게 온 카드는") and "오늘" not in week["message"]
    month = _tarot_p(client, h, "month", offset=1)
    assert (month["period_label"], month["range_start"], month["range_end"]) == ("다음 달", "2027-01-01", "2027-01-31")
    assert month["topic_label"] == "한 달 전체" and month["cards"][0]["position_label"] == "다음 달의 카드"


def test_tarot_period_lock_lasts_whole_period_and_next_becomes_this(client, monkeypatch):
    h = _headers(client)
    monkeypatch.setattr(daily_handler, "today_kst", lambda: date(2026, 12, 7))  # 월요일 = 주간의 첫날
    day = _tarot(client, h, spread="one", topic="work", picks=(1,))
    week = _tarot_p(client, h, "week", topic="work", picks=(2,))
    assert day["locked"] is False and week["locked"] is False  # 같은 날짜로 저장돼도 서로 잠그지 않는다
    coming = _tarot_p(client, h, "week", offset=1, topic="work", picks=(4,))
    monkeypatch.setattr(daily_handler, "today_kst", lambda: date(2026, 12, 13))  # 일요일: 아직 같은 주
    again = _tarot_p(client, h, "week", topic="work", picks=(9,))
    assert again["locked"] is True and _keys(again) == _keys(week)
    monkeypatch.setattr(daily_handler, "today_kst", lambda: date(2026, 12, 14))  # 다음 주가 되면 미리 뽑은 카드가 '이번 주'가 된다
    now = _tarot_p(client, h, "week", topic="work", picks=(9,))
    assert now["locked"] is True and _keys(now) == _keys(coming)
    assert now["message"].startswith("(예시 문장) 이번 주에")
    body = {"mode": "tarot_today", "spread": "one", "topic": "work", "period": "week", "offset": 1}
    assert client.post(RUN_URL, headers=h, json=body).json()["result"]["drawn"] is False


def test_tarot_next_month_draw_keeps_this_month(client, monkeypatch):
    """다음 달 1일 기준으로 오래된 기록을 지우면 이번 달 기록까지 사라진다 → 진짜 오늘을 기준으로 지워야 한다."""
    h = _headers(client)
    monkeypatch.setattr(daily_handler, "today_kst", lambda: date(2026, 12, 31))
    first = _tarot_p(client, h, "month", picks=(2,))
    _tarot_p(client, h, "month", offset=1, picks=(5,))
    again = _tarot_p(client, h, "month", picks=(8,))
    assert again["locked"] is True and _keys(again) == _keys(first)


def test_tarot_period_counts_for_mission_only_on_the_day_drawn(client, monkeypatch):
    h = _headers(client)
    at = {"now": datetime(2026, 12, 8, 10, 0, tzinfo=KST)}
    monkeypatch.setattr(daily_handler, "now_kst", lambda: at["now"])
    monkeypatch.setattr(daily_handler, "today_kst", lambda: at["now"].date())

    def done():
        g = client.post(RUN_URL, headers=h, json={"mode": "garden"}).json()["result"]["garden"]
        return next(m["done"] for m in g["missions"] if m["id"] == "tarot")

    assert done() is False
    _tarot_p(client, h, "week", offset=1)
    assert done() is True
    at["now"] = datetime(2026, 12, 14, 10, 0, tzinfo=KST)  # 미리 뽑아 둔 주의 첫날: 이날 뽑은 것은 아니다
    assert done() is False
    _tarot_p(client, h, "week")  # 잠긴 카드를 다시 보는 것도 새로 뽑은 것이 아니다
    assert done() is False


def test_tarot_period_prompt_and_fallback_text():
    from app.ai_modules.daily_pause import prompt as pr
    from app.ai_modules.daily_pause.period import period_of
    from app.ai_modules.daily_pause.tarot import Drawn

    p = period_of("week", _DAY)
    msgs = pr.build_tarot_period_messages("일", p, tarot.draw(p, 987654, "work", "three", [0, 1, 2]))
    assert "987654" not in msgs[1]["content"] and "오늘" not in msgs[1]["content"]
    assert "정확히 5문장" in msgs[1]["content"] and "(2) 초반" in msgs[1]["content"]
    assert "특정 날짜나 요일" in msgs[0]["content"] and "오늘 당신에게" not in msgs[0]["content"]
    for card in tc.CARDS:
        for rev in (False, True):
            assert "오늘" not in pr.tarot_period_fallback_message(p, [Drawn(card, rev, "period", "이번 주의 카드")])


@pytest.mark.parametrize("extra", [{"period": "year"}, {"period": "week", "offset": 2}, {"period": "week", "offset": -1}, {"period": "day", "offset": 1}])
def test_tarot_rejects_invalid_period(client, extra):
    for body in ({"mode": "tarot", "spread": "one", "topic": "today", "picks": [1]}, {"mode": "tarot_today", "spread": "one", "topic": "today"}):
        assert client.post(RUN_URL, headers=_headers(client), json={**body, **extra}).status_code == 422


# ---------- 팀 포털 입구(team_entry) ----------
def test_team_entry_hides_internal_error(monkeypatch):
    """팀 라우터는 일반 예외 내용을 응답에 싣기 때문에, 입구가 내용 없는 502로 바꿔야 한다."""
    import asyncio

    from fastapi import HTTPException

    from app.ai_modules.daily_pause import team_entry

    async def broken(*_args, **_kwargs):
        raise RuntimeError("sk-secret-should-not-leak")

    monkeypatch.setattr(team_entry, "run", broken)
    with pytest.raises(HTTPException) as info:
        asyncio.run(team_entry.run_team({"mode": "test_list"}, user_id=1))
    assert info.value.status_code == 502
    assert "secret" not in str(info.value.detail)


def test_team_entry_rejects_invalid_payload():
    import asyncio

    from fastapi import HTTPException

    from app.ai_modules.daily_pause import team_entry

    with pytest.raises(HTTPException) as info:
        asyncio.run(team_entry.run_team({"mode": "zodiac"}, user_id=1))
    assert info.value.status_code == 422


# ---------- 쉼 화분 (§13) ----------


class _Clock:
    """테스트가 손으로 돌리는 시계. '3분 뒤', '다음 날'을 기다리지 않고 확인한다."""

    def __init__(self):
        self.now = datetime(2026, 12, 9, 9, 0, tzinfo=KST)

    def advance(self, **kw):
        self.now += timedelta(**kw)


@pytest.fixture
def clock(monkeypatch):
    c = _Clock()
    monkeypatch.setattr(daily_handler, "now_kst", lambda: c.now)
    return c


def _garden(client, h, mode="garden", **extra):
    r = client.post(RUN_URL, headers=h, json={"mode": mode, **extra})
    assert r.status_code == 200, r.text
    return r.json()["result"]


def _grow(client, h, clock, times):
    """물을 times번 준다. 그날 물이 떨어지면(기본 물 3번) 다음 날 아침으로 넘긴다."""
    last = None
    for _ in range(times):
        last = _garden(client, h, "garden_water")
        if last["reason"] in ("no_water", "daily_limit"):
            clock.now = (clock.now + timedelta(days=1)).replace(hour=9, minute=0)
            last = _garden(client, h, "garden_water")
        assert last["ok"], last
        clock.advance(minutes=1)
    return last


def _second_user_headers(client):
    user = {"username": "daily_pause_user2", "name": "둘째", "email": "daily_pause_user2@example.com", "password": "Password!123"}
    client.post("/api/auth/register", json=user)
    token = client.post("/api/auth/login", json={"username": user["username"], "password": user["password"]}).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


@pytest.mark.parametrize(
    ("drops", "index", "name", "next_at"),
    [
        (0, 0, "씨앗", 3), (2, 0, "씨앗", 3), (3, 1, "발아", 7), (7, 2, "새싹", 12),
        (12, 3, "줄기", 18), (18, 4, "꽃몽우리", 24), (24, 5, "꽃", 30), (29, 5, "꽃", 30), (30, 6, "만개", None),
    ],
)
def test_garden_stage_boundaries(drops, index, name, next_at):
    assert gd.stage_of(drops) == gd.Stage(index, name, next_at)


def test_garden_has_ten_random_and_ten_chosen_flowers():
    assert len(gd.RANDOM_FLOWERS) == 10 and len(gd.CHOSEN_FLOWERS) == 10
    assert len(gd.FLOWERS) == 20  # 이름(id)이 겹치지 않는다


def test_garden_random_flower_is_fixed_and_prefers_missing():
    assert gd.pick_random_flower(7, 1, set()) == gd.pick_random_flower(7, 1, set())
    all_random = [f.id for f in gd.RANDOM_FLOWERS]
    # 9종을 이미 피웠으면 남은 한 종만 나온다
    assert gd.pick_random_flower(7, 5, set(all_random[1:])) == all_random[0]
    # 10종을 다 모은 뒤에도 무작위 꽃 중 하나가 나온다
    assert gd.pick_random_flower(7, 11, set(all_random)) in all_random


def test_garden_badges_and_grand_badge():
    d = date(2026, 12, 9)
    assert [b.id for b in gd.badges_for({"tulip": d})] == ["flower:tulip"]
    every = {f.id: d + timedelta(days=i) for i, f in enumerate(gd.RANDOM_FLOWERS)}
    grand = [b for b in gd.badges_for(every) if b.kind == "grand"]
    assert len(grand) == 1 and grand[0].earned_on == d + timedelta(days=9)
    # 선택 꽃 10종만 모으면 큰 뱃지는 없다 (합의: 큰 뱃지는 무작위 10종만)
    assert not [b for b in gd.badges_for({f.id: d for f in gd.CHOSEN_FLOWERS}) if b.kind == "grand"]


@pytest.mark.parametrize(("word", "expected"), [("수국", "수국이"), ("라벤더", "라벤더가"), ("동백", "동백이"), ("장미", "장미가")])
def test_garden_subject_particle(word, expected):
    assert gd.subject(word) == expected


def test_garden_starts_empty(client, clock):
    res = _garden(client, _headers(client))
    assert res["ok"] is True and res["garden"]["pot"] is None
    assert res["garden"]["message"] in gd.MESSAGES["no_pot"]
    assert len(res["garden"]["catalog"]) == 20
    g = res["garden"]
    assert g["daily_limit"] == 10 and g["base_water"] == 3 and g["water_left"] == 3
    # 쉼표 안 미션 3개 + 다른 서비스 써 보기 3칸 + 처음 써 보는 서비스 1칸
    assert [m["id"] for m in g["missions"]] == ["fortune", "tarot", "test"] + ["explore"] * 3 + ["first_visit"]
    assert not any(m["done"] or m["claimed"] for m in g["missions"])


def test_garden_plant_chosen_flower_and_only_one_pot(client, clock):
    h = _headers(client)
    res = _garden(client, h, "garden_plant", seed="chosen", flower="tulip")
    pot = res["garden"]["pot"]
    assert res["ok"] and pot["flower"] == "tulip" and pot["flower_name"] == "분홍 튤립"
    assert pot["pot_no"] == 1 and pot["drops"] == 0 and pot["stage_name"] == "씨앗"
    again = _garden(client, h, "garden_plant", seed="random")
    assert again["ok"] is False and again["reason"] == "pot_exists"
    assert again["garden"]["pot"]["flower"] == "tulip"


def test_garden_random_seed_name_is_hidden_until_bloom(client, clock):
    """무작위 씨앗: 그림용 꽃 id는 처음부터 오고, 이름만 만개 때 밝힌다."""
    from app.ai_modules.daily_pause.db import GardenPot, service_session

    h = _headers(client)
    pot = _garden(client, h, "garden_plant", seed="random")["garden"]["pot"]
    assert pot["seed_kind"] == "random" and pot["flower_name"] is None
    with service_session() as s:
        row = s.query(GardenPot).one()
        uid, saved = row.user_id, row.flower
    assert saved == gd.pick_random_flower(uid, 1, set()) and pot["flower"] == saved
    almost = _grow(client, h, clock, 29)
    assert almost["garden"]["pot"]["flower_name"] is None  # 꽃(5단계)이어도 이름은 아직 비밀
    assert gd.FLOWERS[saved].name not in almost["garden"]["message"]
    bloomed = _grow(client, h, clock, 1)["garden"]["pot"]
    assert bloomed["stage_name"] == "만개" and bloomed["flower_name"] == gd.FLOWERS[saved].name


def test_garden_base_water_then_no_water_and_next_day(client, clock):
    """대기 시간 없이 기본 물 3번을 바로 줄 수 있고, 다 쓰면 no_water, 다음 날 다시 3번 (§13-11-1)."""
    h = _headers(client)
    first = _garden(client, h, "garden_water")
    assert first["ok"] is False and first["reason"] == "no_pot"
    _garden(client, h, "garden_plant", seed="chosen", flower="daisy")
    for left in (2, 1, 0):
        res = _garden(client, h, "garden_water")  # 시계를 움직이지 않아도 된다: 3분 대기 규칙이 없어졌다
        assert res["ok"] and res["garden"]["water_left"] == left
    over = _garden(client, h, "garden_water")
    assert over["ok"] is False and over["reason"] == "no_water" and over["garden"]["pot"]["drops"] == 3
    assert over["garden"]["message"] in gd.MESSAGES["no_water"]
    clock.now = datetime(2026, 12, 10, 0, 1, tzinfo=KST)  # 한국 날짜로 다음 날
    nxt = _garden(client, h, "garden_water")
    assert nxt["ok"] and nxt["garden"]["today_waters"] == 1 and nxt["garden"]["water_left"] == 2
    assert nxt["garden"]["pot"]["drops"] == 4  # 남은 물은 넘어가지 않지만 자란 방울은 그대로


def test_garden_test_mode_is_off_by_default(client, clock, monkeypatch):
    """테스트 모드는 환경 변수를 일부러 넣었을 때만 켜진다 (실서비스에서 실수로 제한이 풀리지 않게)."""
    monkeypatch.delenv(gd.TEST_MODE_ENV, raising=False)
    h = _headers(client)
    g = _garden(client, h)["garden"]
    assert g["test_mode"] is False and g["water_left"] == gd.BASE_WATER


def test_garden_test_mode_waters_without_limit(client, clock, monkeypatch):
    """테스트 모드: 하루 최대·남은 물 제한만 풀리고, 만개 뒤 물 금지 같은 나머지 규칙은 그대로다."""
    monkeypatch.setenv(gd.TEST_MODE_ENV, "true")
    h = _headers(client)
    _garden(client, h, "garden_plant", seed="chosen", flower="tulip")
    for n in range(1, gd.BLOOM_DROPS + 1):  # 같은 날, 미션 없이 만개까지 (하루 최대 10번을 넘어간다)
        res = _garden(client, h, "garden_water")
        assert res["ok"], (n, res.get("reason"))
    g = res["garden"]
    assert g["test_mode"] is True and g["water_left"] == gd.TEST_WATER_LEFT
    assert g["today_waters"] == gd.BLOOM_DROPS > gd.DAILY_LIMIT
    assert g["pot"]["stage"] == gd.BLOOM_STAGE
    more = _garden(client, h, "garden_water")
    assert more["ok"] is False and more["reason"] == "bloomed"


def test_garden_grows_through_stages_and_stops_at_bloom(client, clock):
    h = _headers(client)
    _garden(client, h, "garden_plant", seed="chosen", flower="sunflower")
    res = _grow(client, h, clock, 3)
    assert res["stage_up"] is True and res["garden"]["pot"]["stage_name"] == "발아"
    assert res["garden"]["message"] == gd.STAGE_UP[1]
    assert _grow(client, h, clock, 1)["stage_up"] is False
    early = _garden(client, h, "garden_collect")
    assert early["ok"] is False and early["reason"] == "not_bloomed"
    res = _grow(client, h, clock, 26)
    pot = res["garden"]["pot"]
    assert pot["drops"] == 30 and pot["stage"] == 6 and pot["next_stage_at"] is None
    assert res["garden"]["message"] == "해바라기가 활짝 피었어요! 도감에 담아 두었어요."
    more = _garden(client, h, "garden_water")
    assert more["ok"] is False and more["reason"] == "bloomed" and more["garden"]["pot"]["drops"] == 30


def test_garden_collect_gives_badge_once_per_flower(client, clock):
    h = _headers(client)
    _garden(client, h, "garden_plant", seed="chosen", flower="tulip")
    got = _grow(client, h, clock, 30)  # 보상은 만개하는 순간 바로 준다 (§23)
    assert got["garden"]["pot"]["flower"] == "tulip" and got["garden"]["pot"]["kept"] is False
    assert [b["id"] for b in got["new_badges"]] == ["flower:tulip"]
    assert got["garden"]["collection"][0] | {"first_bloomed_on": None} == {
        "flower": "tulip", "name": "분홍 튤립", "group": "chosen", "first_bloomed_on": None, "count": 1,
        "meaning": "배려, 애정", "meaning_line": "오늘도 누군가를 배려한 당신, 수고했어요.",
    }
    left = _garden(client, h, "garden_collect")
    assert left["ok"] and left["garden"]["pot"] is None and left["new_badges"] == []
    # 같은 꽃을 한 번 더 피우면 횟수만 늘고 뱃지는 새로 생기지 않는다
    second = _garden(client, h, "garden_plant", seed="chosen", flower="tulip")
    assert second["garden"]["pot"]["pot_no"] == 2
    again = _grow(client, h, clock, 30)
    assert again["new_badges"] == [] and again["garden"]["collection"][0]["count"] == 2
    assert _garden(client, h, "garden_collect")["garden"]["collection"][0]["count"] == 2  # 비울 때 또 세지 않는다
    assert _garden(client, h, "garden_collect")["reason"] == "no_pot"
    assert _garden(client, h, "garden_keep")["reason"] == "no_pot"


def _seed_pot(uid, flower, waters, pot_no=1):
    """물을 waters번 준, 아직 담지 않은 화분을 지난달 기록으로 직접 적는다 (오늘 물 한도와 겹치지 않게)."""
    from app.ai_modules.daily_pause.db import GardenPot, GardenWater, service_session

    with service_session() as s:
        pot = GardenPot(user_id=uid, pot_no=pot_no, seed_kind="chosen", flower=flower, planted_at=datetime(2026, 11, 1))
        s.add(pot)
        s.flush()
        for n in range(waters):
            at = datetime(2026, 11, 1 + n // 10, 3)
            s.add(GardenWater(user_id=uid, pot_id=pot.id, day=at.date(), seq=n % 10 + 1, watered_at=at))


def test_keep_flower_after_bloom(client, clock):
    """계속 키우기: 고르기 전에는 물을 받지 않고, 고른 뒤에는 하루 한도 안에서 계속 준다. 포인트는 늘지 않는다."""
    h = _headers(client)
    _seed_pot(_user_id(), "tulip", 29)
    assert _garden(client, h, "garden_keep")["reason"] == "not_bloomed"
    bloom = _garden(client, h, "garden_water")
    assert bloom["points_gained"] == 30 + 20 and bloom["new_pot_styles"] == ["flower:tulip"]
    assert _garden(client, h, "garden_water")["reason"] == "bloomed"

    kept = _garden(client, h, "garden_keep")
    pot = kept["garden"]["pot"]
    assert kept["ok"] and pot["kept"] is True and pot["kept_days"] == 1 and pot["extra_waters"] == 0
    assert _garden(client, h, "garden_keep")["ok"]  # 두 번 눌러도 그대로
    assert _garden(client, h, "garden_plant", seed="random")["reason"] == "pot_exists"
    for n in (1, 2):
        res = _garden(client, h, "garden_water")
        assert res["ok"] and res["points_gained"] == 0 and res["stage_up"] is False and res["new_badges"] == []
        assert res["garden"]["pot"]["extra_waters"] == n and res["garden"]["pot"]["drops"] == gd.BLOOM_DROPS
    assert _garden(client, h, "garden_water")["reason"] == "no_water"  # 오늘 물 3번을 다 썼다

    clock.advance(days=2)
    later = _garden(client, h)["garden"]
    assert later["pot"]["kept_days"] == 3 and later["pot"]["stage"] == gd.BLOOM_STAGE
    assert later["points"]["earned"] == 60 + 20

    left = _garden(client, h, "garden_collect")
    assert left["ok"] and left["garden"]["pot"] is None
    assert [(c["flower"], c["count"]) for c in left["garden"]["collection"]] == [("tulip", 1)]
    new = _garden(client, h, "garden_plant", seed="chosen", flower="daisy")["garden"]["pot"]
    assert new["flower"] == "daisy" and new["kept"] is False and new["kept_days"] is None


def test_kept_flower_shows_in_showcase(client, clock):
    h = _headers(client)
    _seed_pot(_user_id(), "tulip", 29)
    _garden(client, h, "garden_water")
    _garden(client, h, "garden_keep")
    _garden(client, h, "garden_showcase_set", is_on=True, nickname="계속키움", flowers=["tulip"])
    card = _garden(client, h, "garden_showcase_list")["items"][0]
    assert card["pot"]["stage"] == gd.BLOOM_STAGE and card["pot"]["flower"] == "tulip"


def test_old_uncollected_bloom_gets_rewards_when_opened(client, clock):
    """§23 이전에 만개해 두고 담지 않은 화분: 화면을 여는 것만으로 도감·뱃지를 받고 꽃은 남는다."""
    h = _headers(client)
    _seed_pot(_user_id(), "daisy", 30)
    for _ in range(2):  # 다시 열어도 한 번만 센다
        g = _garden(client, h)["garden"]
        assert g["pot"]["flower"] == "daisy" and g["pot"]["kept"] is False
        assert [(c["flower"], c["count"]) for c in g["collection"]] == [("daisy", 1)]
        assert [b["id"] for b in g["badges"]] == ["flower:daisy"]


def test_purge_removes_kept_flower(client, clock):
    from app.ai_modules.daily_pause import db as service_db

    h = _headers(client)
    uid = _user_id()
    _seed_pot(uid, "tulip", 30)
    _garden(client, h, "garden_keep")
    assert service_db.purge_user_data(uid) == 30 + 1 + 1  # 물 30 + 화분 1 + 계속 키우기 1
    assert _garden(client, h)["garden"]["pot"] is None


def test_garden_grand_badge_after_all_random_flowers(client, clock):
    from app.ai_modules.daily_pause.db import GardenPot, service_session

    h = _headers(client)
    _garden(client, h, "garden_plant", seed="random")
    with service_session() as s:
        uid = s.query(GardenPot).one().user_id
        s.query(GardenPot).delete()
        # 무작위 꽃 9종은 이미 피웠다고 기록해 둔다
        for i, f in enumerate(gd.RANDOM_FLOWERS[1:], start=1):
            s.add(GardenPot(user_id=uid, pot_no=i, seed_kind="random", flower=f.id,
                            planted_at=datetime(2026, 11, 1), collected_at=datetime(2026, 11, 1 + i)))
    pot = _garden(client, h, "garden_plant", seed="random")["garden"]["pot"]
    assert pot["pot_no"] == 10
    done = _grow(client, h, clock, 30)
    new_ids = [b["id"] for b in done["new_badges"]]
    assert new_ids == [f"flower:{gd.RANDOM_FLOWERS[0].id}", gd.GRAND_BADGE_ID]
    assert len(done["garden"]["badges"]) == 11


def _bloomed(uid, flower, day, pot_no=1, collected=True):
    """도감 기록을 직접 적는다 (다른 사용자는 포털 회원 없이 번호만: 쉼표 DB에는 외래키가 없다)."""
    from app.ai_modules.daily_pause.db import GardenPot, service_session

    with service_session() as s:
        s.add(GardenPot(user_id=uid, pot_no=pot_no, seed_kind="chosen", flower=flower,
                        planted_at=datetime(2026, 10, 1), collected_at=day if collected else None))


def _badge(garden_state, badge_id):
    return next(b for b in garden_state["badges"] if b["id"] == badge_id)


def test_badge_stats_holders_rank_and_ties(client, clock):
    """§13-12: 받은 사람 수, 나보다 엄격히 빨리 받은 사람 수 + 1 = 내 순위 (같은 시각이면 같은 순위)."""
    h = _headers(client)
    me = _user_id()
    _bloomed(9001, "sunflower", datetime(2026, 11, 1, 3))
    _bloomed(me, "sunflower", datetime(2026, 11, 2, 3))
    _bloomed(9002, "sunflower", datetime(2026, 11, 2, 3))  # 나와 같은 시각
    _bloomed(9003, "sunflower", datetime(2026, 11, 3, 3))
    _bloomed(9003, "daisy", datetime(2026, 11, 1, 3), pot_no=2)  # 다른 꽃은 세지 않는다
    b = _badge(_garden(client, h)["garden"], "flower:sunflower")
    assert (b["holders"], b["my_rank"]) == (3 + 1, 2)
    # 화분을 심어 본 사람이 4명(<5)이라 %는 숨긴다
    assert b["percent"] is None
    # 다른 사람 정보는 숫자로만: 응답 항목에 사용자 번호·이름이 없다
    assert set(b) == {"id", "kind", "flower", "name", "earned_on", "holders", "my_rank", "percent"}


def test_badge_stats_percent_of_gardeners(client, clock):
    h = _headers(client)
    me = _user_id()
    _bloomed(me, "tulip", datetime(2026, 11, 2, 3))
    _bloomed(9001, "tulip", datetime(2026, 11, 1, 3))
    for uid in (9002, 9003, 9004, 9005):  # 심었지만 아직 튤립을 피우지 않은 사람도 분모에 든다
        _bloomed(uid, "daisy", None, collected=False)
    b = _badge(_garden(client, h)["garden"], "flower:tulip")
    assert (b["holders"], b["my_rank"], b["percent"]) == (2, 2, round(2 * 100 / 6))


def test_badge_stats_grand_badge_ranks_by_last_flower(client, clock):
    """큰 뱃지는 무작위 10종 중 마지막 종을 담은 시각으로 줄 세운다."""
    h = _headers(client)
    me = _user_id()
    for i, f in enumerate(gd.RANDOM_FLOWERS, start=1):
        _bloomed(me, f.id, datetime(2026, 11, i, 3), pot_no=i)  # 마지막 종: 11월 10일
        _bloomed(9001, f.id, datetime(2026, 11, 1, 3) + timedelta(hours=i), pot_no=i)  # 마지막 종: 11월 1일
    g = _garden(client, h)["garden"]
    grand = _badge(g, gd.GRAND_BADGE_ID)
    assert (grand["holders"], grand["my_rank"]) == (2, 2)
    # 꽃 뱃지는 꽃마다 따로: 첫 꽃은 나 11월 1일 3시, 9001은 4시 → 내가 1번째
    first = _badge(g, f"flower:{gd.RANDOM_FLOWERS[0].id}")
    assert first["my_rank"] == 1


# ---------- 화분 꾸미기 (§13-13) ----------
def _styles(garden_state):
    return {st["id"]: st for st in garden_state["pot_styles"]}


def test_pot_styles_start_with_basic_only(client, clock):
    h = _headers(client)
    g = _garden(client, h)["garden"]
    styles = _styles(g)
    assert len(styles) == 25 and g["pot_style"] == "basic"
    assert [i for i, st in styles.items() if st["unlocked"]] == ["basic"]
    assert styles["glaze"]["unlock_text"] == "꽃 뱃지 3개 모으면 열려요(지금 0개)"
    assert styles["flower:tulip"]["unlock_text"] == "분홍 튤립을 피우면 열려요"
    assert styles["flower:geranium"]["unlock_text"] == "제라늄을 피우면 열려요"


def test_pot_styles_unlock_by_badge_count_flower_and_grand(client, clock):
    h = _headers(client)
    me = _user_id()
    for i, f in enumerate(("tulip", "daisy"), start=1):
        _bloomed(me, f, datetime(2026, 11, i, 3), pot_no=i)
    styles = _styles(_garden(client, h)["garden"])
    assert styles["flower:tulip"]["unlocked"] and styles["flower:daisy"]["unlocked"]
    assert not styles["glaze"]["unlocked"]  # 꽃 뱃지 2개 < 3
    _bloomed(me, "sunflower", datetime(2026, 11, 3, 3), pot_no=3)
    styles = _styles(_garden(client, h)["garden"])
    assert styles["glaze"]["unlocked"] and not styles["stripe"]["unlocked"] and not styles["gold"]["unlocked"]
    for i, f in enumerate(gd.RANDOM_FLOWERS, start=10):
        _bloomed(me, f.id, datetime(2026, 11, 5, 3), pot_no=i)
    styles = _styles(_garden(client, h)["garden"])
    # 꽃 뱃지 13개 → 단계 화분 모두, 큰 뱃지 → 황금 화분
    assert all(styles[i]["unlocked"] for i in ("glaze", "stripe", "crate", "gold"))


def test_pot_style_choose_saved_locked_refused_unknown_422(client, clock):
    h = _headers(client)
    locked = _garden(client, h, "garden_pot_style", pot_style="flower:tulip")
    assert locked["ok"] is False and locked["reason"] == "pot_locked"
    assert locked["garden"]["pot_style"] == "basic"  # 저장되지 않음
    r = client.post(RUN_URL, headers=h, json={"mode": "garden_pot_style", "pot_style": "flower:rose"})
    assert r.status_code == 422

    _bloomed(_user_id(), "tulip", datetime(2026, 11, 1, 3))
    done = _garden(client, h, "garden_pot_style", pot_style="flower:tulip")
    assert done["ok"] and done["garden"]["pot_style"] == "flower:tulip"
    assert "델프트 블루 화분" in done["garden"]["message"]
    # 다시 불러와도(새로고침) 고른 화분이 유지된다
    assert _garden(client, h)["garden"]["pot_style"] == "flower:tulip"
    # 기본 토분으로 되돌리기
    assert _garden(client, h, "garden_pot_style", pot_style="basic")["garden"]["pot_style"] == "basic"


def test_collect_reports_new_pot_styles(client, clock):
    h = _headers(client)
    me = _user_id()
    _bloomed(me, "daisy", datetime(2026, 11, 1, 3), pot_no=1)
    _bloomed(me, "sunflower", datetime(2026, 11, 2, 3), pot_no=2)
    _garden(client, h, "garden_plant", seed="chosen", flower="tulip")
    done = _grow(client, h, clock, 30)
    # 튤립 전용 화분 + 꽃 뱃지 3개째로 하늘색 유약 화분 (표 순서: 단계 화분 먼저)
    assert done["new_pot_styles"] == ["glaze", "flower:tulip"]
    assert _garden(client, h)["new_pot_styles"] == []


def test_garden_welcome_back_after_three_days(client, clock):
    h = _headers(client)
    _garden(client, h, "garden_plant", seed="chosen", flower="petunia")
    _garden(client, h, "garden_water")
    assert _garden(client, h)["garden"]["message"] in gd.MESSAGES["growing"]
    clock.advance(days=3)
    back = _garden(client, h)["garden"]
    assert back["message"] in gd.MESSAGES["welcome_back"]
    assert back["pot"]["drops"] == 1  # 시들거나 줄지 않는다


def test_garden_is_separate_per_user(client, clock):
    h1 = _headers(client)
    _garden(client, h1, "garden_plant", seed="chosen", flower="geranium")
    _garden(client, h1, "garden_water")
    other = _garden(client, _second_user_headers(client))["garden"]
    assert other["pot"] is None and other["today_waters"] == 0 and other["water_left"] == 3


def test_garden_simultaneous_water_counts_once(client, clock, monkeypatch):
    """남은 물 확인을 둘 다 통과한 두 요청(동시 클릭)이어도 DB의 (날짜, 순번) 유일 조건이 한 방울만 남긴다."""
    h = _headers(client)
    _garden(client, h, "garden_plant", seed="chosen", flower="gerbera")
    assert _garden(client, h, "garden_water")["ok"]
    monkeypatch.setattr(garden_db, "_today_waters", lambda session, uid, today: 0)  # 둘 다 '오늘 첫 물'로 봄
    raced = _garden(client, h, "garden_water")
    assert raced["ok"] is False and raced["reason"] == "duplicate"
    assert raced["garden"]["pot"]["drops"] == 1


def test_garden_purge_removes_pots_and_waters(client, clock):
    from app.ai_modules.daily_pause import db as service_db
    from app.ai_modules.daily_pause.db import GardenPot, service_session

    h = _headers(client)
    _garden(client, h, "garden_plant", seed="chosen", flower="geranium")
    _garden(client, h, "garden_water")
    with service_session() as s:
        uid = s.query(GardenPot).one().user_id
    assert service_db.purge_user_data(uid) == 2
    assert _garden(client, h)["garden"]["pot"] is None


@pytest.mark.parametrize(
    "payload",
    [
        {"mode": "garden_plant"},
        {"mode": "garden_plant", "seed": "chosen"},  # 꽃 없음
        {"mode": "garden_plant", "seed": "random", "flower": "tulip"},  # 무작위인데 꽃을 고름
        {"mode": "garden_plant", "seed": "chosen", "flower": "phalaenopsis"},  # 무작위 전용 꽃은 고를 수 없음
        {"mode": "garden_plant", "seed": "chosen", "flower": "cactus"},
        {"mode": "garden_plant", "seed": "magic"},
    ],
)
def test_garden_rejects_invalid_plant(client, payload):
    assert client.post(RUN_URL, headers=_headers(client), json=payload).status_code == 422


def test_garden_flowers_grow_in_pots_and_have_comforting_meanings():
    names = {f.name for f in gd.FLOWERS.values()}
    # 화분에 맞지 않거나(물·나무) 위로와 결이 다른 꽃은 목록에서 뺐다 (§13-3)
    assert not names & {"연꽃", "동백", "벚꽃", "목련", "무궁화", "국화", "물망초", "작약", "장미", "수국"}
    for f in gd.FLOWERS.values():
        assert f.meaning and f.line.endswith(".")


def test_garden_cheer_changes_every_drop_and_uses_stage_lines():
    assert gd.cheer_for(1, 1, 0) == gd.STAGE_CHEERS[0]
    assert gd.cheer_for(1, 1, 3) == gd.STAGE_CHEERS[1]
    assert gd.cheer_for(1, 1, 24) == gd.STAGE_CHEERS[5]
    lines = [gd.cheer_for(1, 1, d) for d in range(31)]
    assert all(a != b for a, b in zip(lines, lines[1:]))  # 같은 글귀가 연달아 나오지 않는다
    assert gd.cheer_for(1, 1, 5) == gd.cheer_for(1, 1, 5)  # 새로고침해도 같은 글귀
    assert len(set(gd.CHEERS)) == len(gd.CHEERS) >= 30


def test_garden_meaning_is_revealed_only_at_bloom(client, clock):
    h = _headers(client)
    pot = _garden(client, h, "garden_plant", seed="chosen", flower="marigold")["garden"]["pot"]
    assert pot["cheer"] == gd.STAGE_CHEERS[0] and pot["meaning"] is None
    watered = _garden(client, h, "garden_water")["garden"]["pot"]
    assert watered["cheer"] in gd.CHEERS and watered["meaning"] is None
    bloomed = _grow(client, h, clock, 29)["garden"]["pot"]
    assert bloomed["meaning"] == "반드시 오고야 말 행복" and bloomed["meaning_line"] == "행복은 반드시 와요."


# ---------- 오늘의 미션으로 받는 물 (§13-11) ----------
@pytest.fixture
def day_clock(clock, monkeypatch):
    """운세·타로가 쓰는 '오늘'(today_kst)도 화분 시계와 같은 날로 맞춘다."""
    monkeypatch.setattr(daily_handler, "today_kst", lambda: clock.now.date())
    return clock


def _user_id(username="daily_pause_user"):
    from app.db.database import SessionLocal
    from app.models.user import User

    with SessionLocal() as s:
        return s.query(User.id).filter(User.username == username).scalar()


def _portal_services(n=2):
    """미션 대상이 될 수 있는 포털 서비스(쉼표·placeholder·테스트 전용 제외)."""
    from app.db.database import SessionLocal
    from app.models.service import AIService

    with SessionLocal() as s:
        rows = (
            s.query(AIService.id, AIService.slug, AIService.name)
            .filter(AIService.is_active.is_(True))
            .order_by(AIService.id)
            .all()
        )
    picked = [
        (i, slug) for i, slug, name in rows
        if slug != SLUG and not slug.startswith("fx-") and not re.match(r"^AI Service \d+$", name)
    ]
    assert len(picked) >= n, "테스트에 쓸 포털 서비스가 부족합니다"
    return picked[:n]


def _use(user_id, service_slug, when, seconds):
    """포털이 남기는 이용 기록을 직접 적는다 (포털 tracker가 하는 일)."""
    from app.db.database import SessionLocal
    from app.models.service import AIService
    from app.models.usage import ServiceUsageLog

    with SessionLocal() as s:
        sid = s.query(AIService.id).filter(AIService.slug == service_slug).scalar()
        utc = when.astimezone(timezone.utc).replace(tzinfo=None)
        s.add(ServiceUsageLog(user_id=user_id, service_id=sid, clicked_at=utc, last_active_at=utc,
                              duration_seconds=seconds, status="ENDED"))
        s.commit()


def _mission(garden_state, mission_id, target=None):
    items = [m for m in garden_state["missions"] if m["id"] == mission_id]
    return items if target is None else next(m for m in items if m["target"] == target)


def test_garden_mission_rules_fill_the_daily_limit():
    # 기본 물 + 미션을 모두 받으면 정확히 하루 최대치가 된다 (한쪽만 바꾸면 여기서 알려 준다).
    assert gd.BASE_WATER + sum(m.per_day for m in gd.MISSIONS) == gd.DAILY_LIMIT
    assert {m.id for m in gd.MISSIONS} == {"fortune", "tarot", "test", "explore", "first_visit"}


def test_garden_own_missions_give_water_once(client, day_clock):
    h = _headers(client)
    g0 = _garden(client, h)["garden"]
    assert _mission(g0, "fortune")[0]["tab"] == "zodiac"
    early = _garden(client, h, "garden_claim", mission_id="fortune")
    assert early["ok"] is False and early["reason"] == "not_done" and early["garden"]["water_left"] == 3

    client.post(RUN_URL, headers=h, json={"mode": "zodiac", "birth_month": 3, "birth_day": 14})
    client.post(RUN_URL, headers=h, json={"mode": "tarot", "spread": "one", "topic": "today", "picks": [3]})
    client.post(RUN_URL, headers=h, json={"mode": "test_submit", "test_id": "work-style", "answers": _answers_for("TRCX")})
    g1 = _garden(client, h)["garden"]
    assert all(_mission(g1, mid)[0]["done"] for mid in ("fortune", "tarot", "test"))

    got = _garden(client, h, "garden_claim", mission_id="fortune")
    assert got["ok"] and got["garden"]["water_left"] == 4 and _mission(got["garden"], "fortune")[0]["claimed"]
    again = _garden(client, h, "garden_claim", mission_id="fortune")
    assert again["ok"] is False and again["reason"] == "claimed" and again["garden"]["water_left"] == 4
    for mid in ("tarot", "test"):
        assert _garden(client, h, "garden_claim", mission_id=mid)["ok"]
    assert _garden(client, h)["garden"]["water_left"] == 6

    # 다음 날에는 미션이 다시 '아직'이 된다
    day_clock.advance(days=1)
    g2 = _garden(client, h)["garden"]
    assert g2["water_left"] == 3 and not _mission(g2, "fortune")[0]["done"]


def test_garden_mission_water_can_be_poured(client, day_clock):
    h = _headers(client)
    _garden(client, h, "garden_plant", seed="chosen", flower="lavender")
    for _ in range(3):
        assert _garden(client, h, "garden_water")["ok"]
    assert _garden(client, h, "garden_water")["reason"] == "no_water"
    client.post(RUN_URL, headers=h, json={"mode": "zodiac", "birth_month": 7, "birth_day": 1})
    assert _garden(client, h, "garden_claim", mission_id="fortune")["garden"]["message"] in gd.MESSAGES["claimed"]
    poured = _garden(client, h, "garden_water")
    assert poured["ok"] and poured["garden"]["pot"]["drops"] == 4 and poured["garden"]["water_left"] == 0


def test_garden_explore_mission_needs_three_minutes_in_another_service(client, day_clock):
    h = _headers(client)
    uid = _user_id()
    (_, a), (_, b) = _portal_services(2)
    now = day_clock.now
    _use(uid, SLUG, now, 600)  # 쉼표 자신은 세지 않는다
    _use(uid, a, now, 120)
    g1 = _garden(client, h)["garden"]
    assert not any(m["done"] for m in _mission(g1, "explore"))
    # 권하는 서비스 이름과 주소가 함께 온다 (권할 서비스가 칸 수보다 적으면 남는 칸은 비워 둔다)
    hint = _mission(g1, "explore")[0]
    assert hint["service_name"] and hint["route"] and hint["target"] == ""

    _use(uid, a, now + timedelta(minutes=10), 60)  # 그날 합계 3분
    g2 = _garden(client, h)["garden"]
    done = [m for m in _mission(g2, "explore") if m["done"]]
    assert [m["target"] for m in done] == [a]
    assert _garden(client, h, "garden_claim", mission_id="explore", target=b)["reason"] == "not_done"
    got = _garden(client, h, "garden_claim", mission_id="explore", target=a)
    assert got["ok"] and got["garden"]["water_left"] == 4
    assert _garden(client, h, "garden_claim", mission_id="explore", target=a)["reason"] == "claimed"


def test_garden_first_visit_mission_only_for_new_service(client, day_clock):
    h = _headers(client)
    uid = _user_id()
    (_, old), (_, new) = _portal_services(2)
    _use(uid, old, day_clock.now - timedelta(days=5), 30)
    _use(uid, old, day_clock.now, 30)
    g1 = _garden(client, h)["garden"]
    fv = _mission(g1, "first_visit")[0]
    assert fv["done"] is False and fv["service_name"] and fv["route"]  # 아직 안 써 본 서비스를 권한다

    _use(uid, new, day_clock.now, 5)  # 처음 열어 보기만 해도 된다
    fv = _mission(_garden(client, h)["garden"], "first_visit")[0]
    assert fv["done"] and fv["target"] == new
    assert _garden(client, h, "garden_claim", mission_id="first_visit", target=old)["reason"] == "not_done"
    got = _garden(client, h, "garden_claim", mission_id="first_visit", target=new)
    assert got["ok"] and _mission(got["garden"], "first_visit")[0]["claimed"]


def test_portal_usage_reads_through_core_and_skips_placeholders(monkeypatch):
    """포털 기록은 코어 함수로만 읽고, 빈 자리는 이름으로 뺀다 (팀 포털은 실제 서비스도 주소가 app-0N)."""
    from app.ai_modules.daily_pause import portal_usage
    from app.core.usage_summary import ServiceUsage

    today = date(2026, 12, 10)
    seen = {}

    def fake(user_id, start, end):
        seen.update(user_id=user_id, start=start, end=end)
        first = datetime(2026, 12, 9, 15, 30, tzinfo=timezone.utc)  # 한국 시각 12월 10일 0시 30분
        return [
            ServiceUsage("app-03", "주식 정보 30초 체크", "/apps/app-03", first, 200, True),
            ServiceUsage("app-06", "오늘의 쉼표", "/apps/app-06", None, 0, False),
            ServiceUsage("app-09", "AI Service 09", "/apps/app-09", None, 0, False),
            ServiceUsage("fx-01", "Fixture 01", "/apps/fx-01", None, 0, False),
        ]

    monkeypatch.setattr(portal_usage, "get_user_service_usage", fake)
    got = portal_usage.read_services(7, today, own_slug="app-06")
    assert [s.slug for s in got] == ["app-03"]  # 자기 자신·빈 자리·테스트 전용은 빠진다
    assert got[0].first_used_on == today and got[0].today_sec == 200 and got[0].used_today
    # '오늘'은 한국 날짜 하루: 한국 자정부터 다음 자정까지
    assert seen["user_id"] == 7
    assert seen["start"].astimezone(timezone.utc) == datetime(2026, 12, 9, 15, 0, tzinfo=timezone.utc)
    assert seen["end"] - seen["start"] == timedelta(days=1)


def test_portal_usage_module_does_not_touch_core_db():
    """팀 규칙(restriction.md): 서비스는 코어 DB 세션·표를 직접 다루지 않는다."""
    src = (Path(__file__).resolve().parents[2] / "app/ai_modules/daily_pause/portal_usage.py").read_text(encoding="utf-8")
    for banned in ("SessionLocal", "app.models", "app.db"):
        assert banned not in src, banned


def test_garden_without_portal_usage_still_works(client, day_clock, monkeypatch):
    """포털 이용 기록을 못 읽어도 기본 물과 쉼표 안 미션은 그대로 동작한다 (부분 결과)."""
    from app.ai_modules.daily_pause import portal_usage

    def broken(*args, **kwargs):
        raise RuntimeError("no table")

    monkeypatch.setattr(portal_usage, "get_user_service_usage", broken)
    h = _headers(client)
    g = _garden(client, h)["garden"]
    assert g["water_left"] == 3
    assert not any(m["available"] for m in g["missions"] if m["id"] in ("explore", "first_visit"))
    assert all(m["available"] for m in g["missions"] if m["id"] == "fortune")
    client.post(RUN_URL, headers=h, json={"mode": "zodiac", "birth_month": 1, "birth_day": 1})
    assert _garden(client, h, "garden_claim", mission_id="fortune")["ok"]
    assert _garden(client, h, "garden_claim", mission_id="explore", target="anything")["reason"] == "not_done"


def test_garden_purge_removes_missions_and_activity(client, day_clock):
    from app.ai_modules.daily_pause import db as service_db

    h = _headers(client)
    client.post(RUN_URL, headers=h, json={"mode": "zodiac", "birth_month": 5, "birth_day": 5})
    _garden(client, h, "garden_claim", mission_id="fortune")
    assert service_db.purge_user_data(_user_id()) == 2  # 활동 1줄 + 받은 미션 1줄
    assert not _mission(_garden(client, h)["garden"], "fortune")[0]["done"]


@pytest.mark.parametrize(
    "payload",
    [
        {"mode": "garden_claim"},
        {"mode": "garden_claim", "mission_id": "jump"},
        {"mode": "garden_claim", "mission_id": "explore", "target": "x" * 65},
    ],
)
def test_garden_rejects_invalid_claim(client, payload):
    assert client.post(RUN_URL, headers=_headers(client), json=payload).status_code == 422


# ---------- 운세 기간 3단계: 오늘·주간·월간 (§14) ----------
from app.ai_modules.daily_pause import period as pd  # noqa: E402


@pytest.mark.parametrize(
    ("today", "offset", "start", "end"),
    [
        (date(2026, 12, 8), 0, date(2026, 12, 7), date(2026, 12, 13)),  # 화요일 → 그 주 월~일
        (date(2026, 12, 7), 0, date(2026, 12, 7), date(2026, 12, 13)),  # 월요일이면 그날부터
        (date(2026, 12, 13), 0, date(2026, 12, 7), date(2026, 12, 13)),  # 일요일은 그 주의 끝
        (date(2026, 12, 13), 1, date(2026, 12, 14), date(2026, 12, 20)),  # 다음 주
    ],
)
def test_period_week_is_monday_to_sunday(today, offset, start, end):
    p = pd.period_of("week", today, offset)
    assert (p.start, p.end, len(p.days)) == (start, end, 7)
    assert p.label == ("이번 주" if offset == 0 else "다음 주")


@pytest.mark.parametrize(
    ("today", "offset", "start", "days"),
    [
        (date(2026, 12, 8), 0, date(2026, 12, 1), 31),
        (date(2026, 12, 8), 1, date(2027, 1, 1), 31),  # 다음 달이 해를 넘긴다
        (date(2027, 1, 31), 1, date(2027, 2, 1), 28),
        (date(2028, 1, 15), 1, date(2028, 2, 1), 29),  # 윤년 2월
        (date(2026, 11, 30), 0, date(2026, 11, 1), 30),
    ],
)
def test_period_month_lengths_and_year_wrap(today, offset, start, days):
    p = pd.period_of("month", today, offset)
    assert p.start == start and len(p.days) == days and p.end.month == start.month


def test_period_average_rounds_half_up_and_pick_days_prefers_earlier():
    assert pd.average([3, 4]) == 4 and pd.average([2, 3]) == 3 and pd.average([2, 2, 3]) == 2
    d = [date(2026, 12, i) for i in range(7, 14)]
    best, rest = pd.pick_days(list(zip(d, [3, 5, 2, 5, 2, 4, 3])), 1)
    assert best == [date(2026, 12, 8)] and rest == [date(2026, 12, 9)]  # 동점이면 이른 날
    # 모든 날 점수가 같아도 좋은 날과 쉬어 갈 날이 겹치지 않는다
    best, rest = pd.pick_days([(x, 3) for x in d], 3)
    assert best == d[:3] and rest == d[3:6]


def _fortune(client, h, **payload):
    r = client.post(RUN_URL, headers=h, json=payload)
    assert r.status_code == 200, r.text
    return r.json()["result"]


def test_zodiac_week_days_match_daily_scores(client, fixed_today, monkeypatch):
    h = _headers(client)
    week = _fortune(client, h, mode="zodiac", birth_month=7, birth_day=1, period="week")
    assert (week["period"], week["range_start"], week["range_end"]) == ("week", "2026-12-07", "2026-12-13")
    assert [d["weekday"] for d in week["days"]] == list("월화수목금토일")
    # 주간 화면의 날짜별 총운 = 그날 본 '오늘 운세' 총운
    for d in week["days"]:
        day = date.fromisoformat(d["date"])
        monkeypatch.setattr(daily_handler, "today_kst", lambda day=day: day)
        today = _fortune(client, h, mode="zodiac", birth_month=7, birth_day=1)
        assert today["scores"]["overall"] == d["overall"] and today["period"] == "day"
    daily = [daily_scores(date.fromisoformat(d["date"]), "zodiac", "cancer") for d in week["days"]]
    assert week["scores"]["work"] == pd.average([s.work for s in daily])
    assert len(week["best_days"]) == 1 and len(week["rest_days"]) == 1
    assert week["message"].startswith("(예시 문장) 게자리님, 이번 주")
    assert week["relation_counts"] == {}


def test_saju_month_counts_relations_and_matches_daily(client, fixed_today, monkeypatch):
    h = _headers(client)
    payload = dict(mode="saju", birth_date="1995-05-05", period="month", offset=1)
    month = _fortune(client, h, **payload)
    assert (month["range_start"], month["range_end"], len(month["days"])) == ("2027-01-01", "2027-01-31", 31)
    assert sum(month["relation_counts"].values()) == 31
    assert len(month["best_days"]) == 3 and len(month["rest_days"]) == 3
    assert month["date"] == "2026-12-08"  # 본 날(오늘)은 그대로
    mine = saju.day_pillar(date(1995, 5, 5))
    for d in month["days"][:5]:
        rel = saju.relation(mine.element, saju.day_pillar(date.fromisoformat(d["date"])).element)
        assert d["relation_key"] == rel.key
        assert d["overall"] == saju_overall(date.fromisoformat(d["date"]), str(mine.index), rel.band)
        assert d["grade"] == overall_grade(d["overall"])[0]
    assert "다음 달에는" in month["message"]


def test_period_message_is_kept_for_the_whole_week(client, fixed_today, monkeypatch):
    """주간 글은 기간이 끝날 때까지 같은 글, 일간 글은 다음 날 지운다."""
    h = _headers(client)
    payload = dict(mode="zodiac", birth_month=7, birth_day=1, period="week")
    first = _fortune(client, h, **payload)["message"]
    _fortune(client, h, mode="zodiac", birth_month=7, birth_day=1)  # 화요일 일간 글
    monkeypatch.setattr(daily_handler, "today_kst", lambda: date(2026, 12, 10))  # 같은 주 목요일
    calls = []

    async def _fail(*a, **k):
        calls.append(1)
        raise RuntimeError("AI 꺼짐")

    monkeypatch.setattr(JsonChat, "chat_json", _fail)
    again = _fortune(client, h, **payload)
    assert again["message"] == first and again["message_source"] == "ai" and not calls  # 저장된 글
    # 다른 일간 글을 저장할 때 화요일 글은 지워지고, 주간 글은 남는다
    message_cache.put("2026-12-10", "zodiac", "leo", "목요일 글")
    assert message_cache.get("2026-12-08", "zodiac", "cancer") is None
    assert message_cache.get("2026-12-07", "zodiac:week:0", "cancer") == first
    message_cache.put("2026-12-14", "zodiac", "leo", "다음 주 월요일 글")
    assert message_cache.get("2026-12-07", "zodiac:week:0", "cancer") is None  # 주가 끝나면 지운다


@pytest.mark.parametrize("person", [{"mode": "zodiac", "birth_month": 7, "birth_day": 1}, {"mode": "saju", "birth_date": "1995-05-05"}])
@pytest.mark.parametrize(
    ("period", "later", "before", "after"),
    [("week", date(2026, 12, 14), "다음 주", "이번 주"), ("month", date(2027, 1, 1), "다음 달", "이번 달")],
)
def test_next_period_text_is_not_reused_when_it_becomes_current(
    client, fixed_today, monkeypatch, person, period, later, before, after
):
    """미리 본 '다음 주' 글이, 그 주가 되었을 때 '이번 주' 화면에 그대로 나오면 안 된다."""
    h = _headers(client)
    preview = _fortune(client, h, **person, period=period, offset=1)
    assert before in preview["message"]
    monkeypatch.setattr(daily_handler, "today_kst", lambda: later)
    current = _fortune(client, h, **person, period=period)
    assert current["range_start"] == preview["range_start"]  # 같은 기간이라 점수는 그대로
    assert current["scores"] == preview["scores"]
    assert after in current["message"] and before not in current["message"]


def test_period_fallback_when_ai_fails(client, fixed_today, monkeypatch):
    async def _fail(*a, **k):
        raise RuntimeError("AI 꺼짐")

    monkeypatch.setattr(JsonChat, "chat_json", _fail)
    h = _headers(client)
    week = _fortune(client, h, mode="saju", birth_date="1995-05-05", period="week")
    assert week["message_source"] == "fallback"
    assert "이번 주에는 '" in week["message"] and "에는 쉬어 가 보세요" in week["message"]


@pytest.mark.parametrize(
    "extra",
    [{"period": "day", "offset": 1}, {"period": "week", "offset": 2}, {"period": "year"}, {"period": "week", "offset": -1}],
)
def test_period_request_validation(client, extra):
    r = client.post(RUN_URL, headers=_headers(client), json={"mode": "zodiac", "birth_month": 7, "birth_day": 1, **extra})
    assert r.status_code == 422


def test_period_fortune_completes_fortune_mission(client, day_clock):
    h = _headers(client)
    _fortune(client, h, mode="saju", birth_date="1995-05-05", period="month")
    assert _mission(_garden(client, h)["garden"], "fortune")[0]["done"]


@pytest.mark.parametrize(("word", "expected"), [("'세상을 비추는 태양'", "'세상을 비추는 태양'을"), ("'큰 나무'", "'큰 나무'를")])
def test_eul_reul_follows_final_consonant(word, expected):
    from app.ai_modules.daily_pause.prompt import eul_reul

    assert eul_reul(word) == expected


def test_period_picks_days_from_today_onward(client, monkeypatch):
    """이번 달·이번 주의 좋은 날은 오늘부터 고르고, 남은 날이 모자라면 기간 전체에서 고른다."""
    h = _headers(client)
    monkeypatch.setattr(daily_handler, "today_kst", lambda: date(2026, 12, 15))
    month = _fortune(client, h, mode="zodiac", birth_month=7, birth_day=1, period="month")
    assert all(d >= "2026-12-15" for d in month["best_days"] + month["rest_days"])
    nxt = _fortune(client, h, mode="zodiac", birth_month=7, birth_day=1, period="month", offset=1)
    assert len(nxt["best_days"]) == 3  # 다음 달은 기간 전체
    monkeypatch.setattr(daily_handler, "today_kst", lambda: date(2026, 12, 13))  # 일요일: 남은 날 1일
    week = _fortune(client, h, mode="zodiac", birth_month=7, birth_day=1, period="week")
    assert len(week["best_days"]) == 1 and len(week["rest_days"]) == 1


# ---------- 쉼 화분 전시관 (§15) ----------
def _show(client, h, is_on=True, nickname="쉼표정원사", flowers=()):
    """전시 설정 저장. nickname=None이면 보내지 않는다(저장된 별명 유지)."""
    extra = {"nickname": nickname} if nickname is not None else {}
    return _garden(client, h, "garden_showcase_set", is_on=is_on, flowers=list(flowers), **extra)


def _gallery(client, h, **extra):
    r = client.post(RUN_URL, headers=h, json={"mode": "garden_showcase_list", **extra})
    assert r.status_code == 200, r.text
    return r.json()["result"]


def _heart(client, h, showcase_id):
    r = client.post(RUN_URL, headers=h, json={"mode": "garden_heart", "showcase_id": showcase_id})
    assert r.status_code == 200, r.text
    return r.json()["result"]


def test_showcase_starts_off_and_hidden(client, clock):
    h = _headers(client)
    mine = _garden(client, h)["garden"]["my_showcase"]
    assert mine == {"is_on": False, "nickname": None, "flowers": [], "hearts_total": 0, "hearts_today": 0}
    assert _gallery(client, h)["items"] == []


def test_showcase_on_shows_card_and_off_hides_it(client, clock):
    h = _headers(client)
    _bloomed(_user_id(), "sunflower", datetime(2026, 11, 1, 3))
    _garden(client, h, "garden_plant", seed="chosen", flower="tulip")
    res = _show(client, h, nickname="  쉼표   정원사 ", flowers=["sunflower"])
    assert res["ok"] and res["garden"]["my_showcase"]["nickname"] == "쉼표 정원사"  # 공백 정리

    other = _second_user_headers(client)
    [card] = _gallery(client, other)["items"]
    assert card["nickname"] == "쉼표 정원사" and card["flowers"] == ["sunflower"]
    assert card["pot"]["flower_name"] == "분홍 튤립" and card["is_mine"] is False
    assert (card["book_count"], card["badge_count"]) == (1, 1)
    # 다른 사람을 가리키는 값은 무작위 showcase_id뿐: 사용자 번호·아이디가 없다
    assert "user_id" not in card and "daily_pause_user" not in str(card)
    assert _gallery(client, h)["items"][0]["is_mine"] is True

    off = _show(client, h, is_on=False, nickname=None)
    assert off["ok"] and off["garden"]["my_showcase"]["nickname"] == "쉼표 정원사"  # 끄더라도 별명은 남는다
    assert _gallery(client, other)["items"] == []


@pytest.mark.parametrize(
    ("nickname", "reason"),
    [("가", "nickname_invalid"), ("열한글자가넘는긴별명이야", "nickname_invalid"), ("ㅋㅋ", "nickname_invalid"),
     ("정원사!", "nickname_invalid"), ("관 리 자", "nickname_banned"), ("ADMIN kim", "nickname_banned"), (None, "nickname_invalid")],
)
def test_showcase_nickname_rules(client, clock, nickname, reason):
    h = _headers(client)
    res = _show(client, h, nickname=nickname)
    assert (res["ok"], res["reason"]) == (False, reason)
    assert res["garden"]["my_showcase"]["is_on"] is False


def test_showcase_nickname_must_be_unique_ignoring_case_and_spaces(client, clock):
    h = _headers(client)
    assert _show(client, h, nickname="Pause Fan")["ok"]
    res = _show(client, _second_user_headers(client), nickname="pausefan")
    assert (res["ok"], res["reason"]) == (False, "nickname_taken")
    assert _show(client, h, nickname="pause fan")["ok"]  # 내 별명을 대소문자만 바꾸는 것은 된다


def test_showcase_flowers_must_be_collected(client, clock):
    h = _headers(client)
    res = _show(client, h, flowers=["sunflower"])
    assert (res["ok"], res["reason"]) == (False, "flower_not_collected")


@pytest.mark.parametrize(
    "extra",
    [{"flowers": ["sunflower", "tulip", "daisy", "lavender"]}, {"flowers": ["sunflower", "sunflower"]}, {"flowers": ["rose"]}],
)
def test_showcase_flowers_validation(client, extra):
    r = client.post(RUN_URL, headers=_headers(client), json={"mode": "garden_showcase_set", "is_on": True, "nickname": "정원사", **extra})
    assert r.status_code == 422


def test_showcase_hides_random_flower_until_bloom(client, clock):
    h = _headers(client)
    _garden(client, h, "garden_plant", seed="random")
    _show(client, h)
    card = _gallery(client, _second_user_headers(client))["items"][0]
    assert card["pot"]["flower_name"] is None and card["pot"]["stage"] == 0


def test_showcase_heart_once_per_day(client, clock):
    h = _headers(client)
    _show(client, h)
    sid = _gallery(client, h)["items"][0]["showcase_id"]
    assert _heart(client, h, sid)["reason"] == "own"  # 내 화분에는 못 누른다

    other = _second_user_headers(client)
    first = _heart(client, other, sid)
    assert (first["ok"], first["hearts"], first["hearted_today"]) == (True, 1, True)
    again = _heart(client, other, sid)
    assert (again["ok"], again["reason"], again["hearts"]) == (False, "already", 1)
    assert _gallery(client, other)["items"][0]["hearted_today"] is True

    clock.now += timedelta(days=1)
    assert _heart(client, other, sid)["hearts"] == 2  # 다음 날 다시
    mine = _garden(client, h)["garden"]["my_showcase"]
    assert (mine["hearts_total"], mine["hearts_today"]) == (2, 1)


def test_showcase_heart_on_hidden_or_unknown_is_not_found(client, clock):
    h = _headers(client)
    _show(client, h)
    sid = _gallery(client, h)["items"][0]["showcase_id"]
    _show(client, h, is_on=False, nickname=None)
    other = _second_user_headers(client)
    assert _heart(client, other, sid)["reason"] == "not_found"
    assert _heart(client, other, "no-such-id")["reason"] == "not_found"


def test_showcase_sort_and_paging(client, clock):
    """하트 많은 순·최근 가꾼 순 정렬, 12개씩 더 보기. 다른 사용자는 쉼표 DB에 번호로만 적는다."""
    from app.ai_modules.daily_pause.db import GardenHeart, GardenShowcase, GardenWater, service_session

    h = _headers(client)
    stamp = datetime(2026, 12, 1)
    with service_session() as s:
        for i in range(13):
            uid = 9100 + i
            s.add(GardenShowcase(user_id=uid, showcase_id=f"sc{i}", nickname=f"정원사{i}", nickname_key=f"정원사{i}",
                                 is_on=True, flowers="", created_at=stamp, updated_at=stamp))
            s.add(GardenWater(user_id=uid, pot_id=0, day=date(2026, 12, 1), seq=1, watered_at=stamp + timedelta(hours=i)))
        for v in range(3):  # 정원사0에게 하트 3개
            s.add(GardenHeart(viewer_id=9900 + v, owner_id=9100, day=date(2026, 12, 1), created_at=stamp))

    first = _gallery(client, h)
    assert len(first["items"]) == 12 and first["has_more"] is True
    assert first["items"][0]["nickname"] == "정원사12"  # 가장 최근에 물 준 정원
    rest = _gallery(client, h, page=1)
    assert [c["nickname"] for c in rest["items"]] == ["정원사0"] and rest["has_more"] is False
    top = _gallery(client, h, sort="hearts")["items"][0]
    assert (top["nickname"], top["hearts"]) == ("정원사0", 3)


def test_showcase_purge_removes_showcase_and_hearts(client, clock):
    from app.ai_modules.daily_pause import db as service_db

    h = _headers(client)
    _show(client, h)
    sid = _gallery(client, h)["items"][0]["showcase_id"]
    other = _second_user_headers(client)
    _heart(client, other, sid)
    assert service_db.purge_user_data(_user_id()) == 2  # 전시 1줄 + 받은 하트 1줄
    assert _gallery(client, other)["items"] == []


# ---------- 총운 100점 (설계서 §16) ----------
from collections import Counter  # noqa: E402

from app.ai_modules.daily_pause.prompt import describe_scores, fallback_message  # noqa: E402
from app.ai_modules.daily_pause.schema import Lucky, Scores  # noqa: E402


@pytest.mark.parametrize(
    "score,grade,label",
    [(30, 1, "쉬어 가기"), (44, 1, "쉬어 가기"), (45, 2, "숨 고르기"), (59, 2, "숨 고르기"), (60, 3, "보통"),
     (74, 3, "보통"), (75, 4, "좋음"), (89, 4, "좋음"), (90, 5, "아주 좋음"), (100, 5, "아주 좋음")],
)
def test_overall_grade_boundaries(score, grade, label):
    assert overall_grade(score) == (grade, label)


def test_zodiac_overall_is_30_to_100_and_bell_shaped():
    """3년치를 돌려 보면 늘 30~100이고, 가운데(보통) 단계가 양 끝 단계보다 훨씬 흔하다."""
    start = date(2026, 1, 1)
    values = [daily_scores(start + timedelta(days=i), "zodiac", "virgo").overall for i in range(1095)]
    assert min(values) >= 30 and max(values) <= 100
    grades = Counter(overall_grade(v)[0] for v in values)
    assert grades[3] > grades[5] * 3 and grades[3] > grades[1] * 3
    # 같은 날 같은 별자리면 언제나 같은 점수 (새로고침해도 그대로)
    assert daily_scores(start, "zodiac", "virgo") == daily_scores(start, "zodiac", "virgo")


def test_two_dice_covers_both_ends():
    assert two_dice(bytes([0, 0, 0, 0]), 30, 100) == 30
    # 각 쌍이 고를 수 있는 가장 큰 값: 35(0~35)와 35(0~35) → 100
    assert two_dice((35).to_bytes(2, "big") + (35).to_bytes(2, "big"), 30, 100) == 100


@pytest.mark.parametrize("key", ["same", "supported", "giving", "leading", "resting"])
def test_saju_overall_stays_in_relation_band(key):
    band = saju._RELATIONS[key].band
    values = [saju_overall(date(2026, 1, 1) + timedelta(days=i), "12", band) for i in range(400)]
    assert band[0] <= min(values) and max(values) <= band[1]
    assert len(set(values)) > 5  # 관계가 같아도 날마다 점수가 다르다


def test_saju_band_order_keeps_relation_meaning():
    """구간 가운데값 순서: 도움 > 같음 > 이끎 > 나눔 > 쉼 (별 5개 시절 5·4·4·3·2 순서를 지킨다)."""
    mid = {k: sum(r.band) / 2 for k, r in saju._RELATIONS.items()}
    assert mid["supported"] > mid["same"] > mid["leading"] > mid["giving"] > mid["resting"]


def test_describe_scores_tells_ai_100_scale_and_grade():
    text = describe_scores(Scores(overall=82, work=4, relation=3, rest=5))
    assert text == "총운 82/100 (좋음), 일 4/5, 관계 3/5, 휴식 5/5"


def test_lowest_grade_fallback_is_gentle():
    msg = fallback_message("처녀자리", Scores(overall=31, work=2, relation=2, rest=2), Lucky(color="민트", number=3, keyword="산책"))
    assert msg.startswith("처녀자리님, 오늘은 나를 돌보는")


def test_scores_reject_old_5_point_overall():
    with pytest.raises(ValueError):
        Scores(overall=5, work=3, relation=3, rest=3)


# ---------- 쉼 포인트와 화분 장식 (설계서 §17) ----------
from app.ai_modules.daily_pause import decor as dc  # noqa: E402


def _rich(uid, flowers, start=date(2026, 9, 1)):
    """만개해 도감에 담은 화분을 꽃마다 하나씩 직접 적는다 (물 30방울 기록 포함). 꽃 하나에 60 + 새 뱃지 20 = 80포인트."""
    from app.ai_modules.daily_pause.db import GardenPot, GardenWater, service_session

    with service_session() as s:
        for i, flower in enumerate(flowers):
            day = start + timedelta(days=i * 10)
            pot = GardenPot(user_id=uid, pot_no=i + 1, seed_kind="chosen", flower=flower,
                            planted_at=datetime(2026, 8, 1), collected_at=datetime.combine(day, datetime.min.time()))
            s.add(pot)
            s.flush()
            for n in range(gd.BLOOM_DROPS):  # 하루 seq 유일 조건을 피하려고 날마다 10방울씩
                s.add(GardenWater(user_id=uid, pot_id=pot.id, day=day + timedelta(days=n // 10), seq=n % 10 + 1,
                                  watered_at=datetime(2026, 8, 1)))


def _decor(g, decor_id):
    return next(d for d in g["decor"] if d["id"] == decor_id)


@pytest.mark.parametrize(("stage", "points"), [(0, 0), (1, 5), (2, 15), (3, 15), (4, 15), (5, 30), (6, 60)])
def test_stage_points_add_up_to_60_per_pot(stage, points):
    assert dc.stage_points(stage) == points


def test_earned_points_from_pots_and_badges():
    flower = gd.Badge("flower:tulip", "flower", "tulip", "튤립", date(2026, 1, 1))
    grand = gd.Badge(gd.GRAND_BADGE_ID, "grand", None, "큰 뱃지", date(2026, 1, 1))
    # 만개 60 + 새싹(7방울) 15 + 씨앗 0 + 꽃 뱃지 20
    assert dc.earned_points([30, 7, 0], [flower]) == 95
    assert dc.earned_points([], [grand]) == 100
    # 방울 수가 혹시 30을 넘어도 만개 포인트까지만
    assert dc.earned_points([45], []) == 60


def test_decor_catalog_is_12_basic_and_4_christmas():
    basic = [d for d in dc.DECORS if not d.theme]
    assert len(basic) == 12
    assert {k: sum(1 for d in basic if d.kind == k) for k in dc.KINDS} == {"soil": 4, "ground": 4, "air": 4}
    assert sum(d.price for d in basic) == 1260
    # 크리스마스 4종 (§19): 값과 모양 종류
    xmas = {d.id: (d.kind, d.price) for d in dc.DECORS if d.theme == "christmas"}
    assert xmas == {"gift": ("soil", 30), "bell": ("air", 50), "snowman": ("ground", 60), "xmas_tree": ("ground", 100)}
    assert len(dc.DECORS) == len(dc.DECOR_BY_ID) == 16  # 겹치는 id 없음
    assert (dc.MAX_PLACED, dc.MAX_PER_DECOR) == (6, 6)


def test_christmas_decors_can_be_bought_and_placed(client, clock):
    h = _headers(client)
    _rich(_user_id(), ["tulip", "iris", "daisy"])  # 240 = 4종 값의 합
    for decor_id in ("gift", "bell", "snowman", "xmas_tree"):
        r = _buy(client, h, decor_id)
        assert r["ok"] is True, decor_id
    garden = r["garden"]
    assert garden["points"]["balance"] == 0
    assert [p["decor_id"] for p in garden["decor_pieces"] if p["placed"]] == ["gift", "bell", "snowman", "xmas_tree"]
    assert {d["id"] for d in garden["decor"] if d["theme"] == "christmas"} == {"gift", "bell", "snowman", "xmas_tree"}
    # 눈사람과 트리는 모양 종류가 같아 처음부터 겹치지 않게 비켜 놓인다
    pos = {p["decor_id"]: (p["x"], p["y"]) for p in garden["decor_pieces"]}
    assert pos["snowman"] != pos["xmas_tree"]


def test_points_count_pots_grown_before_this_feature(client, clock):
    """받은 포인트는 기록에서 계산하므로, 기능 전에 키운 화분도 자동으로 들어간다 (§17-1)."""
    h = _headers(client)
    _rich(_user_id(), ["tulip", "iris"])
    g = _garden(client, h)["garden"]
    assert g["points"] == {"earned": 160, "spent": 0, "balance": 160}
    assert all(d["owned_count"] == 0 for d in g["decor"])
    assert g["decor_pieces"] == []
    assert (g["decor_max_placed"], g["decor_max_per_item"]) == (6, 6)


def test_watering_to_new_stage_reports_points(client, clock, monkeypatch):
    monkeypatch.setenv(gd.TEST_MODE_ENV, "true")
    h = _headers(client)
    _garden(client, h, "garden_plant", seed="chosen", flower="tulip")
    gained = [_garden(client, h, "garden_water")["points_gained"] for _ in range(7)]
    # 3방울째 발아 +5, 7방울째 새싹 +10, 나머지는 0
    assert gained == [0, 0, 5, 0, 0, 0, 10]
    assert _garden(client, h)["garden"]["points"]["earned"] == 15
    # 조회만 할 때는 늘 0
    assert _garden(client, h)["points_gained"] == 0


def test_collecting_new_flower_gives_badge_points_once(client, clock, monkeypatch):
    monkeypatch.setenv(gd.TEST_MODE_ENV, "true")
    h = _headers(client)
    for round_ in (1, 2):
        _garden(client, h, "garden_plant", seed="chosen", flower="tulip")
        for _ in range(gd.BLOOM_DROPS):
            last = _garden(client, h, "garden_water")
        # 만개 30 + 첫 튤립은 새 뱃지 20, 두 번째 튤립은 뱃지가 없어 만개 30만
        assert last["points_gained"] == (50 if round_ == 1 else 30)
        done = _garden(client, h, "garden_collect")
        assert done["ok"] and done["points_gained"] == 0
    assert done["garden"]["points"]["earned"] == 60 * 2 + 20


# ---------- 장식 하나하나 (설계서 §17-11) ----------
def _pieces(g, decor_id=None):
    return [p for p in g["decor_pieces"] if decor_id is None or p["decor_id"] == decor_id]


def _placed(g):
    return [p for p in g["decor_pieces"] if p["placed"]]


def _buy(client, h, decor_id):
    return _garden(client, h, "garden_decor_buy", decor_id=decor_id)


def _piece_id(g, decor_id, nth=0):
    return _pieces(g, decor_id)[nth]["id"]


def test_buy_decor_checks_points_and_places_right_away(client, clock):
    h = _headers(client)
    _rich(_user_id(), ["tulip"])  # 80포인트
    short = _buy(client, h, "rainbow")  # 250
    assert (short["ok"], short["reason"]) == (False, "points_short")

    got = _buy(client, h, "mushroom")  # 50
    assert got["ok"] and got["reason"] is None
    g = got["garden"]
    assert g["points"] == {"earned": 80, "spent": 50, "balance": 30}
    assert _decor(g, "mushroom")["owned_count"] == 1
    (piece,) = g["decor_pieces"]
    # 놓은 장식이 6개보다 적어 바로 놓였고, 흙 위 모양의 기본 위치에 있다
    assert (piece["placed"], piece["x"], piece["y"], piece["flip"], piece["angle"]) == (True, 44, 104, False, 0)

    # 같은 모양(흙 위)을 하나 더 놓아도 자리 제한이 없다 → 둘 다 놓이고, 두 번째는 옆으로 비켜 있다
    pebbles = _buy(client, h, "pebbles")  # 30
    assert pebbles["ok"] and pebbles["garden"]["points"]["balance"] == 0
    first, second = _placed(pebbles["garden"])
    assert (first["decor_id"], second["decor_id"]) == ("mushroom", "pebbles")
    assert (second["x"], second["y"]) == (44 + dc.STAGGER_STEP, 104)


def test_same_decor_can_be_bought_up_to_six(client, clock):
    h = _headers(client)
    _rich(_user_id(), ["tulip", "iris", "daisy"])  # 240
    for _ in range(6):
        assert _buy(client, h, "pebbles")["ok"]  # 30 × 6 = 180
    seventh = _buy(client, h, "pebbles")
    assert (seventh["ok"], seventh["reason"]) == (False, "decor_max")
    g = seventh["garden"]
    assert g["points"]["spent"] == 180
    assert _decor(g, "pebbles")["owned_count"] == 6
    placed = _placed(g)
    assert len(placed) == 6
    # 여섯 개가 한 곳에 겹치지 않는다
    assert len({(p["x"], p["y"]) for p in placed}) == 6


def test_buy_records_price_and_continues_old_exchange_number(client, clock):
    """교환할 때의 값을 적어 둔다. 교환 번호는 옛 교환 표에 이어서 센다 (동시 교환 막기, §17-3)."""
    from app.ai_modules.daily_pause.db import GardenDecorOwned, GardenDecorPiece, service_session

    h = _headers(client)
    uid = _user_id()
    _rich(uid, ["tulip", "iris"])  # 160
    with service_session() as s:
        s.add(GardenDecorOwned(user_id=uid, seq=1, decor_id="pebbles", price=30, acquired_at=datetime(2026, 12, 1)))
    assert _buy(client, h, "bee")["ok"]
    with service_session() as s:
        row = s.query(GardenDecorPiece).filter_by(decor_id="bee").one()
        assert (row.price, row.seq) == (60, 2)


def test_seventh_piece_waits_in_storage_and_place_limit(client, clock):
    h = _headers(client)
    _rich(_user_id(), ["tulip", "iris", "daisy"])  # 240
    for _ in range(6):
        _buy(client, h, "pebbles")  # 180
    g = _buy(client, h, "bee")["garden"]  # 60 → 놓을 칸이 없어 보관만 된다
    bee = _pieces(g, "bee")[0]
    assert bee["placed"] is False
    assert g["decor_pieces"][-1]["id"] == bee["id"]  # 안 놓은 것은 놓은 것 뒤에

    full = _garden(client, h, "garden_decor_place", piece_id=bee["id"], placed=True)
    assert (full["ok"], full["reason"]) == (False, "decor_full")

    first = _placed(g)[0]["id"]
    _garden(client, h, "garden_decor_place", piece_id=first, placed=False)
    on = _garden(client, h, "garden_decor_place", piece_id=bee["id"], placed=True)
    assert on["ok"]
    # 나중에 놓은 장식이 맨 위(목록 끝)에 그려진다
    assert _placed(on["garden"])[-1]["id"] == bee["id"]


def test_remove_keeps_position_and_replace_goes_on_top(client, clock):
    h = _headers(client)
    _rich(_user_id(), ["tulip", "iris"])  # 160
    _buy(client, h, "mushroom")
    g = _buy(client, h, "bee")["garden"]
    mush = _piece_id(g, "mushroom")
    _garden(client, h, "garden_decor_move", piece_id=mush, x=70, y=120)
    off = _garden(client, h, "garden_decor_place", piece_id=mush, placed=False)
    assert off["ok"]
    piece = _pieces(off["garden"], "mushroom")[0]
    assert (piece["placed"], piece["x"], piece["y"]) == (False, 70, 120)
    assert _decor(off["garden"], "mushroom")["owned_count"] == 1  # 빼도 가진 장식은 그대로

    back = _garden(client, h, "garden_decor_place", piece_id=mush, placed=True)["garden"]
    assert [p["decor_id"] for p in _placed(back)] == ["bee", "mushroom"]
    assert (_placed(back)[-1]["x"], _placed(back)[-1]["y"]) == (70, 120)


def test_cannot_touch_someone_elses_or_unknown_piece(client, clock):
    h = _headers(client)
    _rich(_user_id(), ["tulip"])
    mine = _piece_id(_buy(client, h, "mushroom")["garden"], "mushroom")
    other = _second_user_headers(client)
    for mode, extra in (
        ("garden_decor_place", {"placed": False}),
        ("garden_decor_move", {"x": 60, "y": 60}),
        ("garden_decor_pose", {"flip": True, "angle": 30}),
    ):
        for pid in (mine, 9999):
            r = _garden(client, other, mode, piece_id=pid, **extra)
            assert (r["ok"], r["reason"]) == (False, "decor_not_owned"), (mode, pid)
    # 주인 쪽 장식은 그대로
    piece = _pieces(_garden(client, h)["garden"], "mushroom")[0]
    assert (piece["placed"], piece["x"], piece["flip"]) == (True, 44, False)


def test_not_placed_piece_cannot_be_moved_or_turned(client, clock):
    h = _headers(client)
    _rich(_user_id(), ["tulip"])
    pid = _piece_id(_buy(client, h, "mushroom")["garden"], "mushroom")
    _garden(client, h, "garden_decor_place", piece_id=pid, placed=False)
    moved = _garden(client, h, "garden_decor_move", piece_id=pid, x=60, y=60)
    assert (moved["ok"], moved["reason"]) == (False, "decor_not_placed")
    turned = _garden(client, h, "garden_decor_pose", piece_id=pid, flip=True, angle=10)
    assert (turned["ok"], turned["reason"]) == (False, "decor_not_placed")


@pytest.mark.parametrize(
    "payload",
    [
        {"placed": True},  # 번호 빠짐
        {"piece_id": 0, "placed": True},  # 번호는 1부터
        {"piece_id": 3},  # placed 빠짐
        {"piece_id": "abc", "placed": True},
    ],
)
def test_place_rejects_bad_input(client, payload):
    r = client.post(RUN_URL, headers=_headers(client), json={"mode": "garden_decor_place", **payload})
    assert r.status_code == 422


def test_buy_rejects_unknown_decor(client):
    r = client.post(RUN_URL, headers=_headers(client), json={"mode": "garden_decor_buy", "decor_id": "gold_crown"})
    assert r.status_code == 422


def test_showcase_card_shows_placed_pieces_in_order(client, clock):
    h = _headers(client)
    _rich(_user_id(), ["tulip", "iris"])  # 160
    _buy(client, h, "bee")
    _buy(client, h, "bee")
    g = _buy(client, h, "pebbles")["garden"]
    _garden(client, h, "garden_decor_place", piece_id=_piece_id(g, "pebbles"), placed=False)
    _show(client, h)
    card = _gallery(client, _second_user_headers(client))["items"][0]
    # 안 놓은 조약돌은 빠지고, 꿀벌 두 마리가 놓은 순서대로
    assert [p["decor_id"] for p in card["decor_pieces"]] == ["bee", "bee"]
    assert all(p["placed"] for p in card["decor_pieces"])


def test_purge_removes_decor(client, clock):
    from app.ai_modules.daily_pause import db as service_db
    from app.ai_modules.daily_pause.db import GardenDecorPiece, GardenPot, GardenWater, service_session

    h = _headers(client)
    uid = _user_id()
    _rich(uid, ["tulip"])
    _buy(client, h, "pebbles")
    _buy(client, h, "pebbles")
    with service_session() as s:
        made = s.query(GardenWater).filter_by(user_id=uid).count() + s.query(GardenPot).filter_by(user_id=uid).count()
    # 물·화분 + 장식 2줄
    assert service_db.purge_user_data(uid) == made + 2
    with service_session() as s:
        assert s.query(GardenDecorPiece).filter_by(user_id=uid).count() == 0
    g = _garden(client, h)["garden"]
    assert g["points"] == {"earned": 0, "spent": 0, "balance": 0}


# ---------- 옛 기록 옮기기 (§17-11) ----------
def _legacy(uid):
    """§17-11 전의 저장 방식(자리마다 하나)으로 기록을 직접 적는다."""
    from app.ai_modules.daily_pause.db import (
        GardenDecorLayout, GardenDecorOwned, GardenDecorPos, GardenDecorPose, service_session,
    )

    t = datetime(2026, 12, 1)
    with service_session() as s:
        for seq, (did, price) in enumerate((("mushroom", 50), ("bee", 60), ("pebbles", 30)), start=1):
            s.add(GardenDecorOwned(user_id=uid, seq=seq, decor_id=did, price=price, acquired_at=t))
        s.add(GardenDecorLayout(user_id=uid, soil="mushroom", ground=None, air="bee", updated_at=t))
        s.add(GardenDecorPos(user_id=uid, soil_x=70, soil_y=120, updated_at=t))
        s.add(GardenDecorPose(user_id=uid, air_flip=True, air_angle=30, soil_flip=True, soil_angle=0, updated_at=t))


def test_old_records_move_to_pieces_once(client, clock):
    from app.ai_modules.daily_pause.db import GardenDecorPiece, service_session

    h = _headers(client)
    uid = _user_id()
    _rich(uid, ["tulip", "iris"])  # 160
    _legacy(uid)
    g = _garden(client, h)["garden"]
    assert g["points"] == {"earned": 160, "spent": 140, "balance": 20}  # 포인트는 그대로
    got = {p["decor_id"]: p for p in g["decor_pieces"]}
    assert (got["mushroom"]["placed"], got["mushroom"]["x"], got["mushroom"]["y"], got["mushroom"]["flip"]) == (True, 70, 120, True)
    # 하늘 기본 위치(17, 60)는 30도로 돌리면 잘려서 범위 안으로 맞춘다 (§17-10과 같은 규칙)
    assert (got["bee"]["x"], got["bee"]["y"], got["bee"]["flip"], got["bee"]["angle"]) == (18, 60, True, 30)
    assert got["pebbles"]["placed"] is False  # 자리에 놓여 있지 않던 장식은 보관
    # 예전처럼 흙 위 → 하늘 순서로 그린다
    assert [p["decor_id"] for p in _placed(g)] == ["mushroom", "bee"]
    # 옮긴 장식 번호로 바로 다룰 수 있다
    assert _garden(client, h, "garden_decor_move", piece_id=got["bee"]["id"], x=60, y=30)["ok"]
    _garden(client, h)
    with service_session() as s:
        assert s.query(GardenDecorPiece).filter_by(user_id=uid).count() == 3  # 두 번 읽어도 한 번만 옮긴다


def test_old_records_show_on_showcase_before_moving(client, clock):
    """전시관은 읽기만 한다: 아직 옮기지 않은 옛 기록도 그대로 그린다 (번호 0)."""
    from app.ai_modules.daily_pause.decor_db import pieces_of
    from app.ai_modules.daily_pause.db import GardenDecorPiece, service_session

    _headers(client)
    uid = _user_id()
    _legacy(uid)
    with service_session() as s:
        placed = [p for p in pieces_of(s, uid) if p.placed]
        assert [(p.id, p.decor_id) for p in placed] == [(0, "mushroom"), (0, "bee")]
        assert s.query(GardenDecorPiece).count() == 0


def test_buy_after_old_records_counts_old_spending(client, clock):
    h = _headers(client)
    uid = _user_id()
    _rich(uid, ["tulip", "iris", "daisy"])  # 240
    _legacy(uid)  # 140 씀 → 남은 100
    r = _buy(client, h, "lantern")  # 150 > 100
    assert (r["ok"], r["reason"]) == (False, "points_short")
    g = _buy(client, h, "pebbles")["garden"]  # 옛 표에 조약돌 1개 + 새로 1개
    assert g["points"]["balance"] == 70
    assert _decor(g, "pebbles")["owned_count"] == 2


# ---------- 장식 자유 배치 (설계서 §17-9) ----------
def test_clamp_pos_keeps_decor_inside_picture():
    assert dc.clamp_pos("soil", 60, 100) == (60, 100)  # 범위 안은 그대로
    assert dc.clamp_pos("soil", 0, 0) == (10, 19)  # 왼쪽 위로 넘치면 모서리로
    assert dc.clamp_pos("air", 120, 150) == (105, 140)
    for kind, (x_min, x_max, y_min, y_max) in dc.POS_BOUNDS.items():
        assert 0 < x_min < x_max < dc.CANVAS_W and 0 < y_min < y_max <= dc.CANVAS_H, kind


def test_start_pos_steps_toward_middle_and_stays_inside():
    assert dc.start_pos("soil", 0) == dc.DEFAULT_POS["soil"]
    assert dc.start_pos("soil", 1) == (58, 104)  # 왼쪽에 있는 기본 위치 → 오른쪽으로
    assert dc.start_pos("ground", 1) == (92, 148)  # 오른쪽 끝 → 왼쪽으로
    for kind in dc.KINDS:
        for n in range(dc.MAX_PLACED):
            assert dc.clamp_pos(kind, *dc.start_pos(kind, n)) == dc.start_pos(kind, n)


def test_move_decor_saves_position_and_reset(client, clock):
    h = _headers(client)
    _rich(_user_id(), ["tulip"])  # 80
    pid = _piece_id(_buy(client, h, "mushroom")["garden"], "mushroom")
    moved = _garden(client, h, "garden_decor_move", piece_id=pid, x=80, y=120)
    assert moved["ok"] and moved["mode"] == "garden_decor_move"
    assert (_pieces(moved["garden"])[0]["x"], _pieces(moved["garden"])[0]["y"]) == (80, 120)
    # 새로 불러와도 그대로 (저장됨)
    assert _pieces(_garden(client, h)["garden"])[0]["x"] == 80

    back = _garden(client, h, "garden_decor_move", piece_id=pid, x=None, y=None)["garden"]
    assert (_pieces(back)[0]["x"], _pieces(back)[0]["y"]) == dc.DEFAULT_POS["soil"]


def test_any_decor_can_go_anywhere_in_picture(client, clock):
    """자리 구분이 없어졌다: 하늘 장식을 바닥에, 흙 장식을 하늘에 놓을 수 있다 (그림 밖으로 잘리는 곳만 맞춘다)."""
    h = _headers(client)
    _rich(_user_id(), ["tulip", "iris"])  # 160
    _buy(client, h, "mushroom")
    g = _buy(client, h, "bee")["garden"]
    bee, mush = _piece_id(g, "bee"), _piece_id(g, "mushroom")
    down = _garden(client, h, "garden_decor_move", piece_id=bee, x=60, y=140)["garden"]
    assert (_pieces(down, "bee")[0]["x"], _pieces(down, "bee")[0]["y"]) == (60, 140)
    up = _garden(client, h, "garden_decor_move", piece_id=mush, x=60, y=20)["garden"]
    assert (_pieces(up, "mushroom")[0]["x"], _pieces(up, "mushroom")[0]["y"]) == (60, 20)
    edge = _garden(client, h, "garden_decor_move", piece_id=bee, x=120, y=0)["garden"]
    assert (_pieces(edge, "bee")[0]["x"], _pieces(edge, "bee")[0]["y"]) == (105, 12)


def test_reset_second_same_kind_goes_beside_first(client, clock):
    h = _headers(client)
    _rich(_user_id(), ["tulip"])  # 80
    _buy(client, h, "pebbles")
    g = _buy(client, h, "pebbles")["garden"]
    second = _piece_id(g, "pebbles", 1)
    _garden(client, h, "garden_decor_move", piece_id=second, x=100, y=40)
    back = _garden(client, h, "garden_decor_move", piece_id=second, x=None, y=None)["garden"]
    p = next(p for p in back["decor_pieces"] if p["id"] == second)
    assert (p["x"], p["y"]) == (58, 104)  # 첫 번째(44, 104)와 겹치지 않는 곳으로


@pytest.mark.parametrize(
    "payload",
    [
        {"x": 50, "y": 40},  # 번호 빠짐
        {"piece_id": 1, "x": 50},  # y 없이 x만
        {"piece_id": 1, "x": None, "y": 40},  # 하나만 null
        {"piece_id": 1, "x": 121, "y": 40},  # 그림 칸 밖
        {"piece_id": 1, "x": 50, "y": -1},
        {"piece_id": 1, "x": 50.5, "y": 40},  # 정수만
    ],
)
def test_move_rejects_bad_input(client, payload):
    r = client.post(RUN_URL, headers=_headers(client), json={"mode": "garden_decor_move", **payload})
    assert r.status_code == 422


# ---------- 장식 좌우 반전과 자유 회전 (설계서 §17-10) ----------
def test_rotated_bounds_keep_turning_circle_inside_picture():
    for kind in dc.KINDS:
        x_min, x_max, y_min, y_max = dc.bounds_for(kind, 45)
        cx, cy = dc.PIVOT[kind]
        r = dc.TURN_RADIUS[kind]
        # 범위 양 끝에서도 회전 원이 그림 칸 안에 있다
        assert x_min + cx - r >= 0 and x_max + cx + r <= dc.CANVAS_W, kind
        assert y_min + cy - r >= 0 and y_max + cy + r <= dc.CANVAS_H, kind
    assert dc.bounds_for("soil", 0) == dc.POS_BOUNDS["soil"]  # 돌리지 않으면 원래 범위
    assert dc.bounds_for("soil", 360) == dc.POS_BOUNDS["soil"]


def test_default_pos_matches_unrotated_bounds():
    for kind, (x, y) in dc.DEFAULT_POS.items():
        assert dc.clamp_pos(kind, x, y) == (x, y), kind


def test_pose_saves_flip_and_angle(client, clock):
    h = _headers(client)
    _rich(_user_id(), ["tulip"])
    pid = _piece_id(_buy(client, h, "mushroom")["garden"], "mushroom")
    r = _garden(client, h, "garden_decor_pose", piece_id=pid, flip=True, angle=30)
    assert r["ok"] and r["mode"] == "garden_decor_pose"
    assert (_pieces(r["garden"])[0]["flip"], _pieces(r["garden"])[0]["angle"]) == (True, 30)
    again = _pieces(_garden(client, h)["garden"])[0]  # 저장됨
    assert (again["flip"], again["angle"]) == (True, 30)


def test_pose_moves_position_inside_when_rotation_would_clip(client, clock):
    """화분 옆 기본 위치(106, 148)는 돌리면 오른쪽 아래가 잘린다 → 돌릴 때 범위 안으로 옮겨 저장."""
    h = _headers(client)
    _rich(_user_id(), ["tulip", "iris", "daisy"])  # 240
    pid = _piece_id(_buy(client, h, "cat")["garden"], "cat")  # 200, 화분 옆 모양
    r = _garden(client, h, "garden_decor_pose", piece_id=pid, flip=False, angle=45)
    assert (_pieces(r["garden"])[0]["x"], _pieces(r["garden"])[0]["y"]) == (99, 142)
    # 뒤집기만 하면(0도) 칸이 바뀌지 않아 위치를 건드리지 않는다
    _garden(client, h, "garden_decor_move", piece_id=pid, x=None, y=None)
    flip_only = _garden(client, h, "garden_decor_pose", piece_id=pid, flip=True, angle=0)
    assert (_pieces(flip_only["garden"])[0]["x"], _pieces(flip_only["garden"])[0]["y"]) == (106, 148)


def test_move_while_rotated_uses_turning_bounds(client, clock):
    h = _headers(client)
    _rich(_user_id(), ["tulip"])
    pid = _piece_id(_buy(client, h, "mushroom")["garden"], "mushroom")
    _garden(client, h, "garden_decor_pose", piece_id=pid, flip=False, angle=90)
    r = _garden(client, h, "garden_decor_move", piece_id=pid, x=10, y=148)  # 돌리지 않았다면 (10, 148) 그대로
    assert (_pieces(r["garden"])[0]["x"], _pieces(r["garden"])[0]["y"]) == (15, 143)


def test_reset_clears_position_and_pose(client, clock):
    h = _headers(client)
    _rich(_user_id(), ["tulip"])
    pid = _piece_id(_buy(client, h, "mushroom")["garden"], "mushroom")
    _garden(client, h, "garden_decor_move", piece_id=pid, x=70, y=120)
    _garden(client, h, "garden_decor_pose", piece_id=pid, flip=True, angle=200)
    back = _pieces(_garden(client, h, "garden_decor_move", piece_id=pid, x=None, y=None)["garden"])[0]
    assert (back["x"], back["y"], back["flip"], back["angle"]) == (44, 104, False, 0)


def test_each_piece_keeps_its_own_pose(client, clock):
    """같은 장식 두 개도 모양이 따로 저장된다."""
    h = _headers(client)
    _rich(_user_id(), ["tulip"])
    _buy(client, h, "pebbles")
    g = _buy(client, h, "pebbles")["garden"]
    a, b = _piece_id(g, "pebbles", 0), _piece_id(g, "pebbles", 1)
    g = _garden(client, h, "garden_decor_pose", piece_id=b, flip=True, angle=90)["garden"]
    got = {p["id"]: (p["flip"], p["angle"]) for p in g["decor_pieces"]}
    assert got == {a: (False, 0), b: (True, 90)}


@pytest.mark.parametrize(
    "payload",
    [
        {"piece_id": 1, "flip": True, "angle": 360},  # 0~359만
        {"piece_id": 1, "flip": True, "angle": -15},
        {"piece_id": 1, "flip": True, "angle": 12.5},  # 정수만
        {"piece_id": 1, "angle": 30},  # flip 빠짐
        {"piece_id": 1, "flip": True},  # angle 빠짐
        {"flip": True, "angle": 0},  # 번호 빠짐
    ],
)
def test_pose_rejects_bad_input(client, payload):
    r = client.post(RUN_URL, headers=_headers(client), json={"mode": "garden_decor_pose", **payload})
    assert r.status_code == 422


def test_showcase_card_shows_pose_and_position(client, clock):
    h = _headers(client)
    _rich(_user_id(), ["tulip"])
    pid = _piece_id(_buy(client, h, "bee")["garden"], "bee")
    _garden(client, h, "garden_decor_move", piece_id=pid, x=90, y=40)
    _garden(client, h, "garden_decor_pose", piece_id=pid, flip=True, angle=330)
    _show(client, h)
    (piece,) = _gallery(client, _second_user_headers(client))["items"][0]["decor_pieces"]
    assert (piece["decor_id"], piece["x"], piece["y"], piece["flip"], piece["angle"]) == ("bee", 90, 40, True, 330)


# ---------- 배포 DB(PostgreSQL) ----------


@pytest.mark.parametrize("scheme", ["postgres", "postgresql", "postgresql+psycopg"])
def test_db_url_uses_portal_postgres(monkeypatch, scheme):
    from app.ai_modules.daily_pause import db as service_db

    monkeypatch.delenv("DAILY_PAUSE_DATABASE_URL", raising=False)
    # 배포 서버에 SERVICE_DB_DIR이 있어도 사라질 수 있는 파일보다 외부 DB를 먼저 씁니다.
    monkeypatch.setenv("SERVICE_DB_DIR", "D:/x/service_dbs")
    url = service_db.resolve_db_url(f"{scheme}://u:p@db.test/portal?sslmode=require")
    assert url == "postgresql+psycopg://u:p@db.test/portal?sslmode=require"


def test_db_url_explicit_wins_and_is_normalized(monkeypatch):
    from app.ai_modules.daily_pause import db as service_db

    monkeypatch.setenv("DAILY_PAUSE_DATABASE_URL", "postgres://u:p@db.test/own")
    assert service_db.resolve_db_url("postgresql://u:p@db.test/portal") == "postgresql+psycopg://u:p@db.test/own"


# ---------- 지난 운세 다시 보기 (§22) ----------
def _hist(client, h, **payload):
    res = client.post(RUN_URL, json=payload, headers=h)
    assert res.status_code == 200, res.text
    return res.json()["result"]


def _hist_on(client, h):
    assert _hist(client, h, mode="history_set", is_on=True)["is_on"] is True


def _hist_day(client, h, day=date(2026, 12, 8)):
    return _hist(client, h, mode="history_day", day=day.isoformat())


_ZODIAC = dict(mode="zodiac", birth_month=7, birth_day=1)
_SAJU = dict(mode="saju", birth_date="1995-05-05", birth_hour=11)


def _draw_one(client, h, topic="work", pick=3, **extra):
    return _hist(client, h, mode="tarot", spread="one", topic=topic, picks=[pick], **extra)


def test_history_is_off_until_user_turns_it_on(client, fixed_today):
    h = _headers(client)
    _hist(client, h, **_ZODIAC)
    _draw_one(client, h)
    month = _hist(client, h, mode="history", month="2026-12")
    assert (month["is_on"], month["total"], month["days"]) == (False, 0, [])
    assert (month["today"], month["first_month"]) == ("2026-12-08", "2025-12")


def test_history_keeps_scores_and_cards_of_the_day(client, fixed_today):
    h = _headers(client)
    _hist_on(client, h)
    zodiac, saju_res = _hist(client, h, **_ZODIAC), _hist(client, h, **_SAJU)
    drawn = _draw_one(client, h)
    three = _hist(client, h, mode="tarot", spread="three", topic="today", picks=[1, 2, 5])

    (cell,) = _hist(client, h, mode="history", month="2026-12")["days"]
    assert cell["zodiac"] == {
        "overall": zodiac["scores"]["overall"],
        "grade": zodiac["scores"]["overall_grade"],
        "label": zodiac["scores"]["overall_label"],
    }
    assert cell["saju"]["overall"] == saju_res["scores"]["overall"] and cell["tarot_count"] == 2
    day = _hist_day(client, h)
    assert day["zodiac"] == zodiac["scores"] and day["saju"] == saju_res["scores"]
    # 카드 이름·뜻·자리까지 뽑았을 때와 똑같이 되살아난다
    assert [t["cards"] for t in day["tarot"]] == [drawn["cards"], three["cards"]]
    assert day["tarot"][0]["message"] == drawn["message"] and day["tarot"][0]["topic_label"] == "일"
    assert _hist(client, h, mode="history", month="2026-11")["days"] == []


def test_history_keeps_first_result_of_the_day(client, fixed_today):
    """내 운세를 본 뒤 친구 생일을 넣어 봐도 내 기록은 바뀌지 않는다."""
    h = _headers(client)
    _hist_on(client, h)
    mine = _hist(client, h, **_ZODIAC)["scores"]
    friend = _hist(client, h, mode="zodiac", birth_month=1, birth_day=1)["scores"]
    assert friend != mine
    assert _hist_day(client, h)["zodiac"] == mine


def test_history_stores_no_birth_sign_or_pillar(client, fixed_today):
    from app.ai_modules.daily_pause.db import History, service_session

    h = _headers(client)
    _hist_on(client, h)
    _hist(client, h, **_ZODIAC)
    _hist(client, h, **_SAJU)
    with service_session() as s:
        rows = s.query(History).all()
        assert {r.kind for r in rows} == {"zodiac", "saju"}
        assert all(set(r.data) == {"overall", "work", "relation", "rest"} and r.slot == "" for r in rows)


def test_history_skips_week_and_month(client, fixed_today):
    h = _headers(client)
    _hist_on(client, h)
    _hist(client, h, **_ZODIAC, period="week")
    _hist(client, h, **_SAJU, period="month")
    _draw_one(client, h, period="week")
    assert _hist(client, h, mode="history", month="2026-12")["total"] == 0


def test_history_turning_off_keeps_old_records(client, fixed_today, monkeypatch):
    h = _headers(client)
    _hist_on(client, h)
    _hist(client, h, **_ZODIAC)
    _hist(client, h, mode="history_set", is_on=False)
    monkeypatch.setattr(daily_handler, "today_kst", lambda: date(2026, 12, 9))
    _hist(client, h, **_ZODIAC)
    month = _hist(client, h, mode="history", month="2026-12")
    assert month["is_on"] is False and [d["date"] for d in month["days"]] == ["2026-12-08"]


def test_history_deleted_tarot_does_not_come_back(client, fixed_today, monkeypatch):
    """타로 탭은 열기만 해도 오늘 카드를 다시 불러온다. 그때 지운 기록이 되살아나면 안 된다."""
    h = _headers(client)
    _hist_on(client, h)
    _hist(client, h, **_ZODIAC)
    _draw_one(client, h)
    monkeypatch.setattr(daily_handler, "today_kst", lambda: date(2026, 12, 9))
    _hist(client, h, **_ZODIAC)
    monkeypatch.setattr(daily_handler, "today_kst", lambda: date(2026, 12, 8))
    assert _hist(client, h, mode="history_delete", day="2026-12-08")["removed"] == 2
    assert _hist(client, h, mode="tarot_today", spread="one", topic="work")["drawn"] is True
    assert _hist_day(client, h)["tarot"] == []
    assert [d["date"] for d in _hist(client, h, mode="history", month="2026-12")["days"]] == ["2026-12-09"]
    assert _hist(client, h, mode="history_delete", all=True)["removed"] == 1
    assert _hist(client, h, mode="history", month="2026-12")["total"] == 0


def test_history_replaces_fallback_text_with_ai_text(client, fixed_today, monkeypatch):
    h = _headers(client)
    _hist_on(client, h)
    with monkeypatch.context() as m:

        async def broken(self, *a, **k):
            raise RuntimeError("AI 꺼짐")

        m.setattr(JsonChat, "chat_json", broken)
        _draw_one(client, h)
    assert _hist_day(client, h)["tarot"][0]["message_source"] == "fallback"
    again = _hist(client, h, mode="tarot_today", spread="one", topic="work")["result"]
    saved = _hist_day(client, h)["tarot"][0]
    assert saved["message_source"] == "ai" and saved["message"] == again["message"]


def test_history_is_private_and_cleanup_touches_only_own_rows():
    from app.ai_modules.daily_pause import history_db

    old, today = date(2025, 12, 1), date(2026, 12, 8)
    for uid in (1, 2):
        history_db.set_on(uid, True)
        assert history_db.save_first(uid, old, "zodiac", "", {"overall": 50})
    history_db.save_first(1, today, "zodiac", "", {"overall": 60})  # 1번의 1년 지난 기록만 지워진다
    assert [i.day for i in history_db.list_items(1, old, today)] == [today]
    assert [i.day for i in history_db.list_items(2, old, today)] == [old]
    assert history_db.delete(1) == 1 and history_db.count(2) == 1


def test_history_purged_with_user():
    from app.ai_modules.daily_pause import db as service_db
    from app.ai_modules.daily_pause import history_db

    history_db.set_on(1, True)
    history_db.save_first(1, date(2026, 12, 8), "zodiac", "", {"overall": 60})
    assert service_db.purge_user_data(1) == 2  # 기록 1줄 + 설정 1줄
    assert history_db.is_on(1) is False


def test_fortune_survives_history_failure(client, fixed_today, monkeypatch):
    from app.ai_modules.daily_pause import history_db

    def broken(*a, **k):
        raise RuntimeError("DB 꺼짐")

    h = _headers(client)
    monkeypatch.setattr(history_db, "save_first", broken)
    assert _hist(client, h, **_ZODIAC)["scores"]["overall"] >= 30
    assert _draw_one(client, h)["cards"]


@pytest.mark.parametrize(
    "payload",
    [
        {"mode": "history", "month": "2026-13"},
        {"mode": "history", "month": "2026-1"},
        {"mode": "history_day", "day": "2026-02-30"},
        {"mode": "history_delete"},  # 대상을 빠뜨린 요청이 전부 지우기가 되면 안 된다
        {"mode": "history_delete", "day": "2026-12-08", "all": True},
    ],
)
def test_history_rejects_bad_requests(client, payload):
    assert client.post(RUN_URL, json=payload, headers=_headers(client)).status_code == 422
