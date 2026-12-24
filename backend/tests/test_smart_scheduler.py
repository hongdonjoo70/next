import pytest

from app.ai_modules.smart_scheduler.db import reset_smart_scheduler_engine


@pytest.fixture(autouse=True)
def isolated_scheduler_db(tmp_path, monkeypatch):
    db_file = tmp_path / "test_smart_scheduler.db"
    monkeypatch.setenv("SMART_SCHEDULER_DATABASE_URL", f"sqlite:///{db_file.as_posix()}")
    reset_smart_scheduler_engine()
    yield
    reset_smart_scheduler_engine()


def _register_and_login(client, username: str) -> dict[str, str]:
    res = client.post(
        "/api/auth/register",
        json={
            "username": username,
            "name": f"유저_{username}",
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


def test_smart_scheduler_analyzes_memos_and_groups_by_date(client):
    from datetime import timedelta
    from app.ai_modules.smart_scheduler.analyzer import current_kst_now

    base = current_kst_now().date()
    d1 = (base + timedelta(days=5)).isoformat()
    d2 = (base + timedelta(days=6)).isoformat()
    d3 = (base + timedelta(days=10)).isoformat()

    headers_a = _register_and_login(client, "sched_user_a")
    headers_b = _register_and_login(client, "sched_user_b")

    # 1) Create 3 memos with distinct dates, times, and statuses (시작예정 / 진행중 / 시작전)
    r1 = client.post(
        "/api/ai-apps/app-05/run",
        json={
            "action": "create_from_memo",
            "memo_text": f"{d1} 오후 3시 마케팅 킥오프 회의 시작 예정. 발표 자료 공유.",
        },
        headers=headers_a,
    )
    assert r1.status_code == 200
    c1 = r1.json()["result"]["created"]
    assert c1["target_date"] == d1
    assert c1["target_time"] == "15:00"
    assert c1["status"] == "시작예정"
    assert "마케팅" in c1["todo_title"]
    assert c1["analysis_detail"]

    r2 = client.post(
        "/api/ai-apps/app-05/run",
        json={
            "action": "create_from_memo",
            "memo_text": f"{d1} 오후 6시 30분 분기 실적 보고서 작성 중. 최종 검수 필요.",
        },
        headers=headers_a,
    )
    assert r2.status_code == 200
    c2 = r2.json()["result"]["created"]
    assert c2["target_date"] == d1
    assert c2["target_time"] == "18:30"
    assert c2["status"] == "진행중"

    r3 = client.post(
        "/api/ai-apps/app-05/run",
        json={
            "action": "create_from_memo",
            "memo_text": f"{d2} 오전 10시 고객사 제안서 초안 정리.",
        },
        headers=headers_a,
    )
    assert r3.status_code == 200
    c3 = r3.json()["result"]["created"]
    assert c3["target_date"] == d2
    assert c3["target_time"] == "10:00"
    assert c3["status"] == "시작전"

    # Verify dates_summary groups correctly by date
    dates_summary = r3.json()["result"]["dates_summary"]
    assert dates_summary[d1]["total"] == 2
    assert dates_summary[d1]["statuses"]["시작예정"] == 1
    assert dates_summary[d1]["statuses"]["진행중"] == 1
    assert dates_summary[d2]["total"] == 1
    assert dates_summary[d2]["statuses"]["시작전"] == 1

    # 2) Update status to 완료 and edit target_time
    upd = client.post(
        "/api/ai-apps/app-05/run",
        json={
            "action": "update_item",
            "item_id": c3["id"],
            "status": "완료",
            "target_time": "11:15",
        },
        headers=headers_a,
    )
    assert upd.status_code == 200
    updated = upd.json()["result"]["updated"]
    assert updated["status"] == "완료"
    assert updated["target_time"] == "11:15"

    # 3) Per-user isolation: user B sees empty list and cannot modify/delete user A's memo
    list_b = client.post(
        "/api/ai-apps/app-05/run",
        json={"action": "list_items"},
        headers=headers_b,
    )
    assert list_b.status_code == 200
    assert list_b.json()["result"]["items"] == []

    forbid_del = client.post(
        "/api/ai-apps/app-05/run",
        json={"action": "delete_item", "item_id": c1["id"]},
        headers=headers_b,
    )
    assert forbid_del.status_code == 404

    # 4) Past target time automatically classifies as 지연중, and can transition to 미완료종료
    r_past = client.post(
        "/api/ai-apps/app-05/run",
        json={
            "action": "create_from_memo",
            "memo_text": "2026-12-01 오후 2시 마감 서버 보안 점검 보고서 제출.",
        },
        headers=headers_a,
    )
    assert r_past.status_code == 200
    c_past = r_past.json()["result"]["created"]
    assert c_past["status"] == "지연중"
    assert c_past["is_overdue"] is True

    r_inc = client.post(
        "/api/ai-apps/app-05/run",
        json={
            "action": "create_from_memo",
            "memo_text": "2026-12-05 오후 4시 파트너 제안 미팅 취소로 미완료 종료.",
        },
        headers=headers_a,
    )
    assert r_inc.status_code == 200
    c_inc = r_inc.json()["result"]["created"]
    assert c_inc["status"] == "미완료종료"
    assert c_inc["is_overdue"] is False

    upd_inc = client.post(
        "/api/ai-apps/app-05/run",
        json={"action": "update_item", "item_id": c_past["id"], "status": "미완료종료"},
        headers=headers_a,
    )
    assert upd_inc.status_code == 200
    assert upd_inc.json()["result"]["updated"]["status"] == "미완료종료"

    # 5) Edit memo_text -> automatically re-analyzes & updates schedule date, time, status, todo, and dates_summary
    edit_memo = client.post(
        "/api/ai-apps/app-05/run",
        json={
            "action": "update_item",
            "item_id": c2["id"],
            "memo_text": f"{d3} 오후 4시 30분 최종 발표 리허설 시작 예정. 발표 순서 점검.",
            "reanalyze": True,
        },
        headers=headers_a,
    )
    assert edit_memo.status_code == 200
    edited = edit_memo.json()["result"]["updated"]
    assert edited["target_date"] == d3
    assert edited["target_time"] == "16:30"
    assert edited["status"] == "시작예정"
    assert "최종 발표 리허설" in edited["todo_title"]
    assert d3 in edit_memo.json()["result"]["dates_summary"]
    assert edit_memo.json()["result"]["dates_summary"][d1]["total"] == 1

    # 6) Delete item cleanly
    del_res = client.post(
        "/api/ai-apps/app-05/run",
        json={"action": "delete_item", "item_id": c1["id"]},
        headers=headers_a,
    )
    assert del_res.status_code == 200
    assert len(del_res.json()["result"]["items"]) == 4


def test_custom_provider_uses_solar_open_100b_for_scheduler_and_story_expansion(client):
    from app.ai_modules.story_tree.ai_engine import resolve_story_text_model
    from app.core.openai_client import ActiveAIConfig, OpenAIClientWrapper

    headers = _register_and_login(client, "custom_solar_user")

    # Switch user AI provider to custom
    sw = client.put(
        "/api/ai-settings/me",
        json={
            "provider": "custom",
            "model": "llama3.2",
            "custom_base_url": "http://localhost:11434/v1",
            "temperature": 0.5,
        },
        headers=headers,
    )
    assert sw.status_code == 200

    # Smart Scheduler (app-05) uses solar-open-100b under custom provider
    list_res = client.post(
        "/api/ai-apps/app-05/run",
        json={"action": "list_items"},
        headers=headers,
    )
    assert list_res.status_code == 200
    assert list_res.json()["result"]["provider"] == "custom"
    assert list_res.json()["result"]["model"] == "solar-open-100b"

    create_res = client.post(
        "/api/ai-apps/app-05/run",
        json={
            "action": "create_from_memo",
            "memo_text": "2026-12-22 오후 2시 제품 릴리즈 회의 시작 예정",
        },
        headers=headers,
    )
    assert create_res.status_code == 200
    assert create_res.json()["result"]["created"]["model"] == "solar-open-100b"

    # AI Storybook Studio (app-01) story expansion resolves solar-open-100b under custom provider
    custom_client = OpenAIClientWrapper(
        ActiveAIConfig(provider="custom", model="llama3.2", custom_base_url="http://localhost:11434/v1")
    )
    openai_client = OpenAIClientWrapper(ActiveAIConfig(provider="openai", model="gpt-4o-mini"))
    assert resolve_story_text_model(custom_client) == "solar-open-100b"
    assert resolve_story_text_model(openai_client) == "gpt-4o-mini"


def test_smart_scheduler_detects_similar_items_and_merges(client, tmp_path, monkeypatch):
    monkeypatch.setenv(
        "SMART_SCHEDULER_DATABASE_URL",
        f"sqlite:///{(tmp_path / 'smart_scheduler_merge.db').as_posix()}",
    )
    reset_smart_scheduler_engine()
    try:
        headers = _register_and_login(client, "sched_merge_user")

        c1 = client.post(
            "/api/ai-apps/app-05/run",
            json={
                "action": "create_from_memo",
                "memo_text": "2026-12-20 오후 3시에 마케팅팀 신규 캠페인 킥오프 회의 진행",
            },
            headers=headers,
        ).json()["result"]["created"]

        c2 = client.post(
            "/api/ai-apps/app-05/run",
            json={
                "action": "create_from_memo",
                "memo_text": "2026-12-20 오후 3시 30분 마케팅팀 신규 캠페인 킥오프 회의 발표 슬라이드 공유",
            },
            headers=headers,
        ).json()["result"]

        # Unrelated schedule on another day should NOT be grouped
        c3 = client.post(
            "/api/ai-apps/app-05/run",
            json={
                "action": "create_from_memo",
                "memo_text": "2026-12-28 오전 10시 치과 정기 검진 방문",
            },
            headers=headers,
        ).json()["result"]

        groups = c3["similar_groups"]
        assert len(groups) == 1
        grp_ids = {it["id"] for it in groups[0]["items"]}
        assert grp_ids == {c1["id"], c2["created"]["id"]}
        assert c3["created"]["id"] not in grp_ids

        # Merge the two similar items into c1
        merged_res = client.post(
            "/api/ai-apps/app-05/run",
            json={
                "action": "merge_items",
                "item_ids": [c1["id"], c2["created"]["id"]],
                "primary_id": c1["id"],
                "todo_title": "마케팅팀 신규 캠페인 킥오프 회의 (통합)",
            },
            headers=headers,
        )
        assert merged_res.status_code == 200
        m_data = merged_res.json()["result"]
        assert m_data["merged"]["id"] == c1["id"]
        assert m_data["merged"]["todo_title"] == "마케팅팀 신규 캠페인 킥오프 회의 (통합)"
        assert "발표 슬라이드 공유" in m_data["merged"]["memo_text"]
        assert m_data["removed_ids"] == [c2["created"]["id"]]
        assert len(m_data["items"]) == 2
        assert m_data["similar_groups"] == []
    finally:
        reset_smart_scheduler_engine()


def test_smart_scheduler_weekday_correction_and_short_core_keyword_similarity(monkeypatch):
    import asyncio
    from datetime import datetime
    from types import SimpleNamespace
    from app.ai_modules.smart_scheduler import analyzer as sched_analyzer
    from app.ai_modules.smart_scheduler.handler import _find_similar_groups

    # 1) Even if an LLM miscalculates '금요일' onto Saturday (2026-12-19), analyzer corrects it to Friday (2026-12-18)
    monkeypatch.setattr(sched_analyzer, "get_settings", lambda: SimpleNamespace(OPENAI_MOCK_MODE=False))

    class WrongWeekdayClient:
        provider = "openai"
        default_model = "gpt-4o-mini"

        async def chat_completion(self, messages, model=None, temperature=0.2):
            return (
                '{"target_date": "2026-12-19", "target_time": "09:00", "status": "시작예정", '
                '"todo_title": "이사 예정", "todo_summary": "금요일 이사", "analysis_detail": "금요일 이사"}'
            )

    monkeypatch.setattr(sched_analyzer, "get_openai_client", lambda: WrongWeekdayClient())
    base_mon = datetime(2026, 12, 14, 13, 0, tzinfo=sched_analyzer.KST)  # Monday
    res = asyncio.run(sched_analyzer.analyze_memo_with_llm("금요일 이사 예정", now_kst=base_mon))
    assert res["target_date"] == "2026-12-18"  # Friday, NOT Saturday!

    # 2) '이사 준비' and '이사' within a week are detected as similar schedules
    groups = _find_similar_groups(
        [
            {
                "id": 1,
                "todo_title": "이사 준비",
                "memo_text": "금요일 이사 준비",
                "target_date": "2026-12-17",
                "target_time": "10:00",
                "status": "시작전",
            },
            {
                "id": 2,
                "todo_title": "동백동 이사 예정",
                "memo_text": "금요일 동백동 이사 예정",
                "target_date": "2026-12-18",
                "target_time": "09:00",
                "status": "시작예정",
            },
        ]
    )
    assert len(groups) == 1
    assert {it["id"] for it in groups[0]["items"]} == {1, 2}


def test_smart_scheduler_kakao_place_auto_lookup_and_search(client, monkeypatch):
    from app.ai_modules.smart_scheduler import handler as sched_handler
    from app.ai_modules.smart_scheduler.kakao_place import extract_place_query

    assert extract_place_query("정초손만두 인계본점 식사 24일 12시 예정") == "정초손만두 인계본점"
    assert extract_place_query("오늘 오후 2시 분기 보고서 작성") == ""

    mock_place = {
        "name": "정초손만두 인계본점",
        "phone": "031-234-5678",
        "address": "경기 수원시 팔달구 인계로 123",
        "category": "음식점 > 한식 > 만두",
        "link": "https://place.map.kakao.com/12345678",
    }

    async def _fake_lookup(*args, **kwargs):
        return mock_place, ""

    async def _fake_search(query: str, size: int = 5):
        return [mock_place], ""

    monkeypatch.setattr(sched_handler, "lookup_best_kakao_place_with_status", _fake_lookup)
    monkeypatch.setattr(sched_handler, "search_kakao_local_places_with_status", _fake_search)

    headers = _register_and_login(client, "sched_kakao_user")
    res = client.post(
        "/api/ai-apps/app-05/run",
        json={
            "action": "create_from_memo",
            "memo_text": "정초손만두 인계본점 식사 24일 12시 예정",
        },
        headers=headers,
    )
    assert res.status_code == 200
    created = res.json()["result"]["created"]
    assert created["place_name"] == "정초손만두 인계본점"
    assert created["place_phone"] == "031-234-5678"
    assert created["place_address"] == "경기 수원시 팔달구 인계로 123"
    assert "031-234-5678" in created["analysis_detail"]

    search_res = client.post(
        "/api/ai-apps/app-05/run",
        json={"action": "search_place", "query": "정초손만두 인계본점"},
        headers=headers,
    )
    assert search_res.status_code == 200
    payload = search_res.json()["result"]
    assert payload["error"] == ""
    assert len(payload["places"]) == 1
    assert payload["places"][0]["phone"] == "031-234-5678"


def test_smart_scheduler_excludes_reservation_noise_from_place_prompt_and_query():
    import asyncio
    from unittest.mock import MagicMock

    from app.ai_modules.smart_scheduler import analyzer as sched_analyzer
    from app.ai_modules.smart_scheduler.kakao_place import extract_place_query

    # Deterministic query cleaner strips '예약', '방문', '식사', '예정', etc.
    q = extract_place_query("정초손만두 인계본점 예약 확인 24일 12시 식사 예정")
    assert q == "정초손만두 인계본점"
    assert "예약" not in q
    assert "식사" not in q
    assert "예정" not in q

    # Verify LLM system_prompt explicitly instructs excluding non-place words like '예약'
    captured = {}

    class _FakeClient:
        provider = "openai"
        default_model = "gpt-test"

        async def chat_completion(self, *, messages, **kwargs):
            captured["system"] = messages[0]["content"]
            return '{"target_date":"2026-12-24","target_time":"12:00","status":"시작예정","todo_title":"점심 식사","todo_summary":"점심","analysis_detail":"상세","place_query":"정초손만두 인계본점"}'

    orig_get_client = sched_analyzer.get_openai_client
    orig_get_settings = sched_analyzer.get_settings
    fake_settings = MagicMock(OPENAI_MOCK_MODE=False, CUSTOM_AI_SCHEDULER_MODEL="")
    sched_analyzer.get_openai_client = lambda: _FakeClient()
    sched_analyzer.get_settings = lambda: fake_settings
    try:
        res = asyncio.run(sched_analyzer.analyze_memo_with_llm("정초손만두 인계본점 예약 24일 12시"))
        assert "예약" in captured["system"]
        assert "제외" in captured["system"]
        assert res["place_query"] == "정초손만두 인계본점"
    finally:
        sched_analyzer.get_openai_client = orig_get_client
        sched_analyzer.get_settings = orig_get_settings


def test_smart_scheduler_analyzer_date_time_status_and_kakao_branches(monkeypatch):
    import asyncio
    from datetime import date
    from app.ai_modules.smart_scheduler import analyzer, kakao_place
    from app.core.config import get_settings

    # normalize_status
    assert analyzer.normalize_status("완료", allow_done=True) == "완료"
    assert analyzer.normalize_status("미완료종료") == "미완료종료"
    assert analyzer.normalize_status("지연") == "지연중"
    assert analyzer.normalize_status("작업중") == "진행중"
    assert analyzer.normalize_status("예정됨") == "시작예정"
    assert analyzer.normalize_status("대기") == "시작전"
    assert analyzer.normalize_status("unknown") == "시작전"

    base = date(2026, 12, 21)
    assert analyzer._parse_korean_date("2026년 12월 25일", base)[0] == date(2026, 12, 25)
    assert analyzer._parse_korean_date("1월 5일", base)[0] == date(2027, 1, 5)
    assert analyzer._parse_korean_date("글피 회의", base)[0] == date(2026, 12, 24)
    assert analyzer._parse_korean_date("모레 미팅", base)[0] == date(2026, 12, 23)
    assert analyzer._parse_korean_date("내일 점심", base)[0] == date(2026, 12, 22)
    assert analyzer._parse_korean_date("오늘 정리", base)[0] == date(2026, 12, 21)
    assert analyzer._parse_korean_date("3일 후 보고", base)[0] == date(2026, 12, 24)
    assert analyzer._parse_korean_date("28일 회의", base)[0] == date(2026, 12, 28)
    assert analyzer._parse_korean_date("10일 회의", base)[0] == date(2027, 1, 10)
    assert analyzer._parse_korean_date("다음주 금요일", base)[0].weekday() == 4
    assert analyzer._parse_korean_date("날짜 없음", base)[0] == base

    assert analyzer._parse_korean_time("오전 12시 15분")[0] == "00:15"
    assert analyzer._parse_korean_time("오후 14:30")[0] == "14:30"
    assert analyzer._parse_korean_time("아침 산책")[0] == "09:00"
    assert analyzer._parse_korean_time("점심 약속")[0] == "12:00"
    assert analyzer._parse_korean_time("오후 일정")[0] == "14:00"
    assert analyzer._parse_korean_time("저녁 식사")[0] == "18:30"
    assert analyzer._parse_korean_time("밤 독서")[0] == "21:00"
    assert analyzer._parse_korean_time("그냥 메모")[0] == "09:00"

    assert analyzer._infer_status_from_text("미완료 종료됨")[0] == "미완료종료"
    assert analyzer._infer_status_from_text("일정이 지연중")[0] == "지연중"
    assert analyzer._infer_status_from_text("개발 중입니다")[0] == "진행중"
    assert analyzer._infer_status_from_text("미팅 예정")[0] == "시작예정"
    assert analyzer._infer_status_from_text("책 읽기")[0] == "시작전"

    # kakao_place mocked HTTP paths (zero real network calls)
    class _FakeResp:
        def __init__(self, status_code, json_data=None, text=""):
            self.status_code = status_code
            self._json = json_data
            self.text = text

        def json(self):
            if self._json is None:
                raise ValueError("not json")
            return self._json

    class _FakeHttpClient:
        def __init__(self, resp):
            self._resp = resp

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def get(self, *args, **kwargs):
            if isinstance(self._resp, Exception):
                raise self._resp
            return self._resp

    fake_settings = get_settings().model_copy(update={"OPENAI_MOCK_MODE": False, "KAKAO_REST_API_KEY": "fake-kakao-key"})
    monkeypatch.setattr(kakao_place, "get_settings", lambda: fake_settings)
    assert kakao_place.is_kakao_local_configured() is True

    assert asyncio.run(kakao_place.search_kakao_local_places_with_status("")) == ([], "")

    monkeypatch.setattr(kakao_place.httpx, "AsyncClient", lambda **kw: _FakeHttpClient(_FakeResp(401, {"msg": "wrong key"})))
    places, err = asyncio.run(kakao_place.search_kakao_local_places_with_status("스타벅스"))
    assert places == [] and "인증/권한" in err

    monkeypatch.setattr(kakao_place.httpx, "AsyncClient", lambda **kw: _FakeHttpClient(_FakeResp(500, None, "boom")))
    places, err = asyncio.run(kakao_place.search_kakao_local_places_with_status("스타벅스"))
    assert places == [] and "500" in err

    monkeypatch.setattr(kakao_place.httpx, "AsyncClient", lambda **kw: _FakeHttpClient(RuntimeError("offline")))
    places, err = asyncio.run(kakao_place.search_kakao_local_places_with_status("스타벅스"))
    assert places == [] and "연결 실패" in err

    ok_payload = {
        "documents": [
            "skip-non-dict",
            {"place_name": ""},
            {"place_name": "카페A", "phone": "", "address_name": "서울시"},
            {"place_name": "카페B", "phone": "02-1234-5678", "road_address_name": "서울 강남구", "place_url": "https://place.map.kakao.com/1"},
        ]
    }
    monkeypatch.setattr(kakao_place.httpx, "AsyncClient", lambda **kw: _FakeHttpClient(_FakeResp(200, ok_payload)))
    best = asyncio.run(kakao_place.lookup_best_kakao_place("카페B 예약", explicit_place="카페B"))
    assert best["name"] == "카페B" and best["phone"] == "02-1234-5678"

    no_key_settings = get_settings().model_copy(update={"OPENAI_MOCK_MODE": False, "KAKAO_REST_API_KEY": ""})
    monkeypatch.setattr(kakao_place, "get_settings", lambda: no_key_settings)
    monkeypatch.setattr(kakao_place, "_resolve_kakao_rest_api_key", lambda: "")
    places, err = asyncio.run(kakao_place.search_kakao_local_places_with_status("스타벅스"))
    assert places == [] and "KAKAO_REST_API_KEY" in err


def test_smart_scheduler_handler_validation_and_actions(client):
    headers = _register_and_login(client, "sched_val_u")

    assert client.post("/api/ai-apps/app-05/run", json={"action": "create_from_memo", "memo_text": ""}, headers=headers).status_code == 400
    assert client.post("/api/ai-apps/app-05/run", json={"action": "update_item", "item_id": 99999, "status": "완료"}, headers=headers).status_code == 404
    assert client.post("/api/ai-apps/app-05/run", json={"action": "delete_item", "item_id": 99999}, headers=headers).status_code == 404
    assert client.post("/api/ai-apps/app-05/run", json={"action": "nope"}, headers=headers).status_code == 400
    assert client.post("/api/ai-apps/app-05/run", json={"action": "list_items"}, headers=headers).status_code == 200
    assert client.post("/api/ai-apps/app-05/run", json={"action": "search_place", "query": ""}, headers=headers).status_code == 400
    assert client.post("/api/ai-apps/app-05/run", json={"action": "search_place", "query": "스타벅스"}, headers=headers).status_code == 200

    # Length & field validation errors
    assert client.post("/api/ai-apps/app-05/run", json={"action": "create_from_memo", "memo_text": "가" * 2001}, headers=headers).status_code == 400
    assert client.post("/api/ai-apps/app-05/run", json={"action": "update_item", "item_id": "bad"}, headers=headers).status_code == 400
    assert client.post("/api/ai-apps/app-05/run", json={"action": "delete_item", "item_id": "bad"}, headers=headers).status_code == 400

    # Create two items, test update_item validations + explicit place fields + merge_items
    c1 = client.post("/api/ai-apps/app-05/run", json={"action": "create_from_memo", "memo_text": "내일 오후 2시 치과 예약"}, headers=headers).json()["result"]["created"]
    c2 = client.post("/api/ai-apps/app-05/run", json={"action": "create_from_memo", "memo_text": "내일 오후 2시 서울치과 방문"}, headers=headers).json()["result"]["created"]
    id1, id2 = c1["id"], c2["id"]

    assert client.post("/api/ai-apps/app-05/run", json={"action": "update_item", "item_id": id1, "status": "잘못된상태"}, headers=headers).status_code == 400
    assert client.post("/api/ai-apps/app-05/run", json={"action": "update_item", "item_id": id1, "target_date": "2026-02-30"}, headers=headers).status_code == 400
    assert client.post("/api/ai-apps/app-05/run", json={"action": "update_item", "item_id": id1, "target_date": "bad"}, headers=headers).status_code == 400
    assert client.post("/api/ai-apps/app-05/run", json={"action": "update_item", "item_id": id1, "target_time": "25:99"}, headers=headers).status_code == 400
    assert client.post("/api/ai-apps/app-05/run", json={"action": "update_item", "item_id": id1, "target_time": "bad"}, headers=headers).status_code == 400
    assert client.post("/api/ai-apps/app-05/run", json={"action": "update_item", "item_id": id1, "todo_title": "   "}, headers=headers).status_code == 400
    assert client.post("/api/ai-apps/app-05/run", json={"action": "update_item", "item_id": id1, "memo_text": "   "}, headers=headers).status_code == 400
    assert client.post("/api/ai-apps/app-05/run", json={"action": "update_item", "item_id": id1, "memo_text": "가" * 2001}, headers=headers).status_code == 400

    # Update item 2 with explicit place info, then merge into item 1 (which has empty place)
    upd2 = client.post(
        "/api/ai-apps/app-05/run",
        json={
            "action": "update_item",
            "item_id": id2,
            "target_date": "2026-12-25",
            "target_time": "9:30",
            "todo_title": "서울치과 정기검진",
            "place_name": "서울치과",
            "place_phone": "02-555-1234",
            "place_address": "서울시 강남구",
            "place_category": "병원",
            "place_link": "https://place.map.kakao.com/99",
            "memo_text": "서울치과 정기검진 메모 수정",
            "reanalyze": True,
        },
        headers=headers,
    )
    assert upd2.status_code == 200
    assert upd2.json()["result"]["updated"]["target_time"] == "09:30"
    assert upd2.json()["result"]["updated"]["place_name"] == "서울치과"

    # Merge validation errors
    assert client.post("/api/ai-apps/app-05/run", json={"action": "merge_items", "item_ids": "bad"}, headers=headers).status_code == 400
    assert client.post("/api/ai-apps/app-05/run", json={"action": "merge_items", "item_ids": [id1]}, headers=headers).status_code == 400
    assert client.post("/api/ai-apps/app-05/run", json={"action": "merge_items", "item_ids": [id1, 99999]}, headers=headers).status_code == 404
    assert client.post("/api/ai-apps/app-05/run", json={"action": "merge_items", "item_ids": [id1, id2], "status": "bad"}, headers=headers).status_code == 400

    # Valid merge inheriting place info
    merged = client.post(
        "/api/ai-apps/app-05/run",
        json={
            "action": "merge_items",
            "item_ids": [id1, id2],
            "primary_id": id1,
            "target_date": "2026-12-26",
            "target_time": "14:00",
            "status": "완료",
            "todo_title": "치과 통합 일정",
        },
        headers=headers,
    )
    assert merged.status_code == 200
    m_res = merged.json()["result"]
    assert m_res["removed_ids"] == [id2]
    assert m_res["merged"]["place_name"] == "서울치과"
    assert m_res["merged"]["todo_title"] == "치과 통합 일정"



