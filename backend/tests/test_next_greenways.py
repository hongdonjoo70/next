"""GreenWays(next-greenways) 단독 테스트.

- 공공데이터 키를 끈 상태로만 테스트해요 → 외부 API 를 부르지 않아요 (AGENTS.md)
- 키가 없으면 예시 둘레길 + CSV 자전거길이 나와요
- 내 기록(완주 · 종주) 저장 / 바꾸기 / 지우기, 다른 사용자와 분리
- 입력 오류는 4xx (502 아님)
- 서비스 전용 DB 파일만 사용 (포털 app.db 에 표를 만들지 않음)
"""

import pytest
from sqlalchemy import inspect

from app.ai_modules.next_greenways import public_api
from app.ai_modules.next_greenways.db import purge_user_data, reset_next_greenways_engine
from app.db.database import engine as core_engine

SLUG = "next-greenways"
RUN_URL = f"/api/ai-apps/{SLUG}/run"


@pytest.fixture(autouse=True)
def isolated_greenways(tmp_path, monkeypatch):
    db_file = tmp_path / "test_next_greenways.db"
    monkeypatch.setenv("NEXT_GREENWAYS_DATABASE_URL", f"sqlite:///{db_file.as_posix()}")
    monkeypatch.setenv("PUBLIC_DATA_API_KEY", "")      # 진짜 키를 절대 쓰지 않아요
    reset_next_greenways_engine()
    yield
    reset_next_greenways_engine()


def _login(client, username: str) -> dict[str, str]:
    res = client.post(
        "/api/auth/register",
        json={"username": username, "name": "그린유저", "email": f"{username}@example.com", "password": "Password!123"},
    )
    assert res.status_code == 201
    login = client.post("/api/auth/login", json={"username": username, "password": "Password!123"})
    assert login.status_code == 200
    return {"Authorization": f"Bearer {login.json()['access_token']}"}


def _run(client, headers, **body):
    return client.post(RUN_URL, json=body, headers=headers)


def test_no_key_never_calls_outside(client, monkeypatch):
    async def boom(*args, **kwargs):
        raise AssertionError("키가 없으면 외부 API 를 부르면 안 돼요")

    monkeypatch.setattr(public_api, "call_api", boom)
    headers = _login(client, "gwnokey")

    init = _run(client, headers, action="init")
    assert init.status_code == 200
    assert init.json()["result"]["has_key"] is False

    walks = _run(client, headers, action="walks").json()["result"]
    assert walks["sample"] is True and len(walks["routes"]) == 5

    weather = _run(client, headers, action="weather", lat=37.5, lng=127.0).json()["result"]
    assert weather["ok"] is False

    photo = _run(client, headers, action="place_photo", keyword="두물머리", sido="경기").json()["result"]
    assert photo["photo"] is None


def test_bikes_from_csv_and_route_detail(client):
    headers = _login(client, "gwbike")
    bikes = _run(client, headers, action="bikes").json()["result"]["routes"]
    assert len(bikes) > 1000
    first = bikes[0]
    assert first["id"].startswith("bike_") and first["type"] == "bike" and len(first["start"]) == 2

    detail = _run(client, headers, action="route", id=first["id"]).json()["result"]
    assert detail["route"]["name"] == first["name"]
    assert detail["shape"]["ok"] is True and detail["shape"]["approx"] is True

    sample = _run(client, headers, action="route", id="sample-w1").json()["result"]
    assert sample["shape"]["ok"] is True

    missing = _run(client, headers, action="route", id="bike_nope")
    assert missing.status_code == 404


def test_marks_save_change_delete_and_isolation(client):
    a = _login(client, "gwusera")
    b = _login(client, "gwuserb")

    res = _run(client, a, action="mark", kind="jongju", item_id="b-hangang", status="go", name="한강 자전거길", km=56)
    assert res.status_code == 200
    assert res.json()["result"]["jongju"]["b-hangang"]["st"] == "go"

    res = _run(client, a, action="mark", kind="jongju", item_id="b-hangang", status="done", name="한강 자전거길", km=56)
    done = res.json()["result"]["jongju"]["b-hangang"]
    assert done["st"] == "done" and len(done["date"]) == 10

    _run(client, a, action="mark", kind="done", item_id="sample-w2", status="done", name="북한산", route_type="walk", km=3.1)
    mine = _run(client, a, action="init").json()["result"]
    assert "sample-w2" in mine["done"] and "b-hangang" in mine["jongju"]

    other = _run(client, b, action="init").json()["result"]
    assert other["done"] == {} and other["jongju"] == {}

    res = _run(client, a, action="mark", kind="jongju", item_id="b-hangang", status="none")
    assert "b-hangang" not in res.json()["result"]["jongju"]

    assert purge_user_data(1) >= 0


def test_bad_input_is_4xx(client):
    headers = _login(client, "gwbad")
    assert _run(client, headers, action="mark", kind="nope", item_id="x", status="go").status_code == 422
    assert _run(client, headers, action="mark", kind="done", item_id="x", status="go").status_code == 422
    assert _run(client, headers, action="weather", lat="abc", lng=1).status_code == 422
    assert _run(client, headers, action="route").status_code == 422
    assert _run(client, headers, action="unknown").status_code == 400


def test_weather_grid_matches_kma_table():
    assert public_api.to_grid(37.5665, 126.978) == (60, 127)   # 서울
    assert public_api.to_grid(35.1796, 129.0756) == (98, 76)   # 부산


def test_service_tables_not_in_core_db(client):
    headers = _login(client, "gwcore")
    _run(client, headers, action="mark", kind="done", item_id="sample-w1", status="done")
    tables = inspect(core_engine).get_table_names()
    assert "greenways_marks" not in tables and "greenways_cache" not in tables


def test_each_api_uses_its_own_key(monkeypatch):
    """두루누비 · 관광정보 · 관광사진 · 날씨가 각자 이름의 키를 써요."""
    monkeypatch.setenv("GREENWAYS_DURUNUBI_KEY", "dkey")
    monkeypatch.setenv("GREENWAYS_TOUR_KEY", "tkey")
    monkeypatch.setenv("GREENWAYS_PHOTO_KEY", "pkey")
    monkeypatch.setenv("GREENWAYS_WEATHER_KEY", "wkey")
    assert public_api.data_key("durunubi") == "dkey"
    assert public_api.data_key("tour") == "tkey"
    assert public_api.data_key("photo") == "pkey"
    assert public_api.data_key("weather") == "wkey"
    assert public_api.hide_key("dkey tkey pkey wkey") == "*** *** *** ***"


def test_key_fallbacks(monkeypatch):
    """사진 · 날씨 키가 비면 관광정보 키를, 모두 비면 예전 GREENWAYS_DATA_KEY 를 써요."""
    monkeypatch.setenv("GREENWAYS_TOUR_KEY", "tkey")
    assert public_api.data_key("photo") == "tkey"
    assert public_api.data_key("weather") == "tkey"
    assert public_api.has_key("durunubi") is False
    monkeypatch.setenv("GREENWAYS_DATA_KEY", "old")
    assert public_api.data_key("durunubi") == "old"
    assert public_api.data_key("tour") == "tkey"


def test_call_api_sends_matching_key(monkeypatch):
    """call_api 가 주소에 맞는 키를 serviceKey 로 보내요 (진짜 인터넷 대신 가짜 응답)."""
    import asyncio

    import httpx

    monkeypatch.setenv("GREENWAYS_DURUNUBI_KEY", "dkey")
    monkeypatch.setenv("GREENWAYS_TOUR_KEY", "tkey")
    monkeypatch.setenv("GREENWAYS_PHOTO_KEY", "pkey")
    monkeypatch.setenv("GREENWAYS_WEATHER_KEY", "wkey")
    sent = []

    def handler(request):
        sent.append(request.url.params.get("serviceKey"))
        code = "00" if "1360000" in str(request.url) else "0000"
        return httpx.Response(200, json={"response": {"header": {"resultCode": code}, "body": {"items": ""}}})

    real_client = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: real_client(transport=httpx.MockTransport(handler), **kw))

    async def go():
        await public_api.call_api(public_api.DURUNUBI, "courseList", {})
        await public_api.call_api(public_api.TOUR, "searchKeyword2", {})
        await public_api.call_api(public_api.GALLERY, "gallerySearchList1", {})
        await public_api.call_api(public_api.WEATHER, "getVilageFcst", {}, ok_code="00")

    asyncio.run(go())
    assert sent == ["dkey", "tkey", "pkey", "wkey"]


def test_greenways_handler_live_key_shapes_photo_and_fallbacks(client, monkeypatch):
    from app.ai_modules.next_greenways import handler as gw_handler

    headers = _login(client, "gwhandler")

    # _approx_shape without start coordinates
    assert gw_handler._approx_shape({"id": "x"})["ok"] is False

    # Sample shapes & sample photo
    sh_sample = _run(client, headers, action="shapes").json()["result"]
    assert sh_sample["total"] == 5 and sh_sample["done"] == 5
    ph_sample = _run(client, headers, action="photo", id="sample-w1").json()["result"]
    assert ph_sample["photo"] is None

    # Fake key enabled: test get_courses success, real route shape, real photo, shapes warm_shapes
    fake_course = {
        "id": "course-1",
        "type": "walk",
        "route": "해파랑길",
        "name": "해파랑길 1코스",
        "region": "부산",
        "sigun": "남구",
        "km": 17.7,
        "time": "6시간",
        "level": "보통",
        "cycle": "",
        "themes": ["바다"],
        "desc": "오륙도 출발",
        "gpx": "https://example.com/1.gpx",
        "start": [35.1, 129.1],
    }
    monkeypatch.setattr(public_api, "has_key", lambda *_a, **_kw: True)

    async def ok_courses():
        return [fake_course]

    async def ok_shape(_route):
        return {"ok": True, "line": [[35.1, 129.1]], "temporary": True}

    async def ok_photo(_route):
        return {"photo": "https://example.com/p.jpg", "retry": False}

    warmed = []

    async def fake_warm(walks):
        warmed.append(len(walks))

    monkeypatch.setattr(public_api, "get_courses", ok_courses)
    monkeypatch.setattr(public_api, "get_shape", ok_shape)
    monkeypatch.setattr(public_api, "route_photo", ok_photo)
    monkeypatch.setattr(public_api, "cached_minis", lambda _w: {})
    monkeypatch.setattr(public_api, "warm_shapes", fake_warm)

    walks_live = _run(client, headers, action="walks").json()["result"]
    assert walks_live["sample"] is False and walks_live["routes"][0]["id"] == "course-1"

    rt_live = _run(client, headers, action="route", id="course-1").json()["result"]
    assert rt_live["shape"]["ok"] is True and "temporary" not in rt_live["shape"]

    ph_live = _run(client, headers, action="photo", id="course-1").json()["result"]
    assert ph_live["photo"] == "https://example.com/p.jpg"

    sh_live = _run(client, headers, action="shapes").json()["result"]
    assert sh_live["total"] == 1 and sh_live["done"] == 0

    # ApiError fallback on get_courses -> returns sample walks with note
    async def fail_courses():
        raise public_api.ApiError("upstream failed")

    monkeypatch.setattr(public_api, "get_courses", fail_courses)
    walks_fb = _run(client, headers, action="walks").json()["result"]
    assert walks_fb["sample"] is True and "불러오지 못해서" in walks_fb["note"]
