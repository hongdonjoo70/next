"""BuddyTrip(next-buddytrip) 단독 테스트.

- 공공데이터 키를 끈 상태로만 테스트해요 → 외부 API 를 부르지 않아요 (AGENTS.md)
- 키가 없으면 예시 장소 8곳이 나와요 (내 주변 · 검색 · 지역 · 상세)
- 내 기록(프로필 · 찜 · 다녀온 곳 · 메모 · 사진 · 코스 · 준비물) 저장 / 바꾸기 / 지우기, 다른 사용자와 분리
- 입력 오류는 4xx (502 아님)
- 서비스 전용 DB 파일만 사용 (포털 app.db 에 표를 만들지 않음)
- 캐시 · 날씨 계산은 가짜 응답으로만 확인해요
"""

import asyncio
import json
from types import SimpleNamespace

import pytest
from sqlalchemy import inspect

from app.ai_modules.next_buddytrip import public_api
from app.ai_modules.next_buddytrip.db import purge_user_data, reset_next_buddytrip_engine
from app.db.database import engine as core_engine

SLUG = "next-buddytrip"
RUN_URL = f"/api/ai-apps/{SLUG}/run"
PHOTO = "data:image/jpeg;base64," + "A" * 200
PLACE = {"id": "sample-4", "title": "예시) 경포 바닷가 산책로", "area": "강원 강릉시", "img": "", "type": "관광지",
         "typeId": "12", "lat": 37.805, "lng": 128.9076}


@pytest.fixture(autouse=True)
def isolated_buddytrip(tmp_path, monkeypatch):
    db_file = tmp_path / "test_next_buddytrip.db"
    monkeypatch.setenv("NEXT_BUDDYTRIP_DATABASE_URL", f"sqlite:///{db_file.as_posix()}")
    monkeypatch.setenv("PUBLIC_DATA_API_KEY", "")      # 진짜 키를 절대 쓰지 않아요
    reset_next_buddytrip_engine()
    yield
    reset_next_buddytrip_engine()


def _login(client, username: str) -> dict[str, str]:
    res = client.post(
        "/api/auth/register",
        json={"username": username, "name": "버디유저", "email": f"{username}@example.com", "password": "Password!123"},
    )
    assert res.status_code == 201
    login = client.post("/api/auth/login", json={"username": username, "password": "Password!123"})
    assert login.status_code == 200
    return {"Authorization": f"Bearer {login.json()['access_token']}"}


def _run(client, headers, **body):
    return client.post(RUN_URL, json=body, headers=headers)


def _ok(client, headers, **body):
    res = _run(client, headers, **body)
    assert res.status_code == 200, res.text
    return res.json()["result"]


def test_no_key_uses_samples_and_never_calls_outside(client, monkeypatch):
    async def boom(*args, **kwargs):
        raise AssertionError("키가 없으면 외부 API 를 부르면 안 돼요")

    monkeypatch.setattr(public_api, "call_api", boom)
    headers = _login(client, "btnokey")

    init = _ok(client, headers, action="init")
    assert init["has_key"] is False
    assert init["profile"] is None and init["visited"] == {} and init["liked"] == {} and init["courses"] == []

    near = _ok(client, headers, action="near", lat=37.80, lng=128.90)
    assert near["ok"] is True and near["sample"] is True and len(near["items"]) == 8
    assert near["items"][0]["id"] == "sample-4"          # 강릉에서 가장 가까운 곳
    assert near["items"][0]["dist"] < near["items"][-1]["dist"]

    food = _ok(client, headers, action="near", lat=37.5, lng=127.0, type="39")
    assert {p["type"] for p in food["items"]} == {"식당"}

    assert len(_ok(client, headers, action="list")["items"]) == 8
    assert [p["id"] for p in _ok(client, headers, action="search", q="강릉")["items"]] == ["sample-3", "sample-4"]
    assert _ok(client, headers, action="search", q="")["items"] == []

    region = _ok(client, headers, action="region", code="51")
    assert region["total"] == 2 and len(region["items"]) == 2
    assert _ok(client, headers, action="region", code="11", type="39")["total"] == 1

    detail = _ok(client, headers, action="place", id="sample-3")
    assert detail["ok"] is True and detail["place"]["pet"]["zone"] == "일부구역 동반가능"
    assert detail["place"]["area"] == "강원 강릉시"

    real = _ok(client, headers, action="place", id="125266")
    assert real["ok"] is False

    weather = _ok(client, headers, action="weather", lat=37.5, lng=127.0)
    assert weather["ok"] is False


def test_records_saved_per_user(client):
    me = _login(client, "btowner")
    other = _login(client, "btother")

    prof = _ok(client, me, action="profile", name="코코", size="대형견")
    assert prof["profile"] == {"name": "코코", "size": "대형견"}
    assert _ok(client, me, action="profile", name="  ", size="소형견")["profile"]["name"] == "우리 아이"
    _ok(client, me, action="profile", name="코코", size="대형견")

    like = _ok(client, me, action="like", place=PLACE, on=True)
    assert like["on"] is True and like["item"]["title"] == PLACE["title"] and like["item"]["t"] > 0

    visit = _ok(client, me, action="visit", place=PLACE, on=True)
    assert visit["item"]["memo"] == "" and visit["item"]["photos"] == []

    memo = _ok(client, me, action="memo", id="sample-4", memo="  코코가 신나게 뛰었어요 ")
    assert memo["item"]["memo"] == "코코가 신나게 뛰었어요"

    for _ in range(3):
        _ok(client, me, action="photo_add", id="sample-4", data=PHOTO)
    too_many = _run(client, me, action="photo_add", id="sample-4", data=PHOTO)
    assert too_many.status_code == 422
    assert len(_ok(client, me, action="photo_del", id="sample-4", index=1)["item"]["photos"]) == 2

    course = {"id": "c1abc", "name": "강릉 하루", "items": [PLACE],
              "check": [{"t": "목줄 · 하네스", "e": "🦮", "done": True}, {"t": "배변봉투", "e": "🧻", "done": False}]}
    saved = _ok(client, me, action="course_save", course=course)["course"]
    assert saved["name"] == "강릉 하루" and saved["check"][0]["done"] is True
    course["name"] = "강릉 1박"
    course["check"][1]["done"] = True
    _ok(client, me, action="course_save", course=course)

    init = _ok(client, me, action="init")
    assert init["profile"] == {"name": "코코", "size": "대형견"}
    assert list(init["liked"]) == ["sample-4"]
    assert init["visited"]["sample-4"]["memo"] == "코코가 신나게 뛰었어요"
    assert len(init["visited"]["sample-4"]["photos"]) == 2
    assert len(init["courses"]) == 1 and init["courses"][0]["name"] == "강릉 1박"
    assert all(x["done"] for x in init["courses"][0]["check"])

    # 다른 사용자에게는 보이지 않아요
    theirs = _ok(client, other, action="init")
    assert theirs["profile"] is None and theirs["visited"] == {} and theirs["liked"] == {} and theirs["courses"] == []
    assert _run(client, other, action="memo", id="sample-4", memo="남의 기록").status_code == 404

    # 지우기
    assert _ok(client, me, action="like", place=PLACE, on=False)["on"] is False
    _ok(client, me, action="visit", place=PLACE, on=False)
    _ok(client, me, action="course_delete", id="c1abc")
    after = _ok(client, me, action="init")
    assert after["liked"] == {} and after["visited"] == {} and after["courses"] == []
    assert after["profile"]["name"] == "코코"


def test_bad_input_is_4xx(client):
    headers = _login(client, "btbad")
    bad = [
        {"action": "near", "lat": "abc", "lng": 127},
        {"action": "near", "lat": 37.5, "lng": 127, "type": "99"},
        {"action": "region", "code": "강원"},
        {"action": "place", "id": "../etc"},
        {"action": "profile", "name": "이름이너무너무너무길어요", "size": "중형견"},
        {"action": "profile", "name": "코코", "size": "공룡"},
        {"action": "like", "place": {**PLACE, "img": "javascript:alert(1)"}, "on": True},
        {"action": "visit", "place": {**PLACE, "id": "<script>"}, "on": True},
        {"action": "photo_add", "id": "sample-4", "data": "data:image/png;base64,AAAA"},
        {"action": "course_save", "course": {"id": "c 1", "name": "코스"}},
        {"action": "course_save", "course": {"id": "c1", "name": ""}},
        {"action": "what"},
    ]
    for body in bad:
        res = _run(client, headers, **body)
        assert 400 <= res.status_code < 500, (body, res.status_code)
    # 다녀온 기록이 없는 곳에 메모 · 사진은 404
    assert _run(client, headers, action="memo", id="sample-1", memo="메모").status_code == 404
    assert _run(client, headers, action="photo_add", id="sample-1", data=PHOTO).status_code == 404


def test_uses_own_db_file_and_purge(client):
    headers = _login(client, "btpurge")
    _ok(client, headers, action="profile", name="몽이", size="소형견")
    _ok(client, headers, action="like", place=PLACE, on=True)
    me = client.get("/api/auth/me", headers=headers).json()

    core_tables = set(inspect(core_engine).get_table_names())
    assert not any(t.startswith("buddytrip_") for t in core_tables)

    assert purge_user_data(me["id"]) == 2
    init = _ok(client, headers, action="init")
    assert init["profile"] is None and init["liked"] == {}


def test_key_name_and_hiding(monkeypatch):
    monkeypatch.setenv("PUBLIC_DATA_API_KEY", "abc%2Bdef")
    assert public_api.data_key() == "abc+def"
    assert public_api.hide_key("serviceKey=abc+def&x=abc%2Bdef") == "serviceKey=***&x=***"
    monkeypatch.setenv("PUBLIC_DATA_API_KEY", "samekey")
    assert public_api.data_key() == "samekey"
    assert "하루 1,000번" in public_api.friendly(public_api.ApiError("22 LIMITED_NUMBER_OF_SERVICE_REQUESTS"))


def test_invalid_key_returns_friendly_error_without_exposing_key(client, monkeypatch):
    secret = "buddytrip-test-secret"
    monkeypatch.setenv("PUBLIC_DATA_API_KEY", secret)
    requests = []

    class FakeAsyncClient:
        def __init__(self, **_kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def get(self, url, params):
            requests.append((url, params))
            return SimpleNamespace(
                text=json.dumps({
                    "response": {
                        "header": {
                            "resultCode": "30",
                            "resultMsg": f"NOT_REGISTERED {secret}",
                        }
                    }
                })
            )

    monkeypatch.setattr(public_api.httpx, "AsyncClient", FakeAsyncClient)
    headers = _login(client, "btbadkey")
    response = _run(client, headers, action="list")

    assert response.status_code == 200
    result = response.json()["result"]
    assert result["ok"] is False
    assert "키가 아직 등록 안 됐어요" in result["message"]
    assert secret not in result["message"]
    assert requests[0][0] == f"{public_api.PET}/areaBasedList2"
    assert requests[0][1]["serviceKey"] == secret


def test_call_api_parses_mock_success_response(monkeypatch):
    secret = "buddytrip-fake-key"
    monkeypatch.setenv("PUBLIC_DATA_API_KEY", secret)
    requests = []

    class FakeAsyncClient:
        def __init__(self, **_kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def get(self, url, params):
            requests.append((url, params))
            return SimpleNamespace(
                text=json.dumps({
                    "response": {
                        "header": {"resultCode": "0000"},
                        "body": {"items": {"item": [{"contentid": "123", "title": "모의 장소"}]}},
                    }
                })
            )

    monkeypatch.setattr(public_api.httpx, "AsyncClient", FakeAsyncClient)
    body = asyncio.run(public_api.call_api(public_api.PET, "areaBasedList2", {"pageNo": 1}))

    assert body["items"]["item"][0]["title"] == "모의 장소"
    assert requests[0][0] == f"{public_api.PET}/areaBasedList2"
    assert requests[0][1]["serviceKey"] == secret
    assert requests[0][1]["MobileApp"] == "BuddyTrip"


def test_cache_and_weather_with_fake_api(monkeypatch):
    monkeypatch.setenv("PUBLIC_DATA_API_KEY", "fakekey")
    calls = []

    async def fake_call(base, operation, params, ok_code="0000"):
        calls.append(operation)
        if operation == "getVilageFcst":
            from datetime import datetime
            today = datetime.now(public_api.KST).strftime("%Y%m%d")
            items = [{"fcstDate": today, "fcstTime": f"{h:02d}00", "category": c, "fcstValue": v}
                     for h in range(24) for c, v in (("TMP", "5"), ("SKY", "4"), ("PTY", "0"), ("POP", "20"))]
            items += [{"fcstDate": today, "fcstTime": "0600", "category": "TMN", "fcstValue": "-1.0"},
                      {"fcstDate": today, "fcstTime": "1500", "category": "TMX", "fcstValue": "8.0"}]
            return {"items": {"item": items}}
        return {"totalCount": 1, "items": {"item": [{
            "contentid": "125266", "contenttypeid": "12", "title": "경포해변", "addr1": "강원특별자치도 강릉시 창해로 514",
            "firstimage": "https://tong.visitkorea.or.kr/a.jpg", "mapx": "128.9", "mapy": "37.8", "dist": "321.5"}]}}

    monkeypatch.setattr(public_api, "call_api", fake_call)

    first = asyncio.run(public_api.near(37.8, 128.9, "", 10000))
    again = asyncio.run(public_api.near(37.8, 128.9, "", 10000))
    assert first == again and calls.count("locationBasedList2") == 1      # 두 번째는 캐시
    assert first[0] == {"id": "125266", "typeId": "12", "type": "관광지", "title": "경포해변",
                        "addr": "강원특별자치도 강릉시 창해로 514", "area": "강원 강릉시",
                        "img": "https://tong.visitkorea.or.kr/a.jpg", "lat": 37.8, "lng": 128.9, "dist": 322}

    wx = asyncio.run(public_api.weather(37.5665, 126.978))
    assert wx["temp"] == 5 and wx["text"] == "흐림" and wx["min"] == -1.0 and wx["max"] == 8.0
    assert public_api.to_grid(37.5665, 126.978) == (60, 127)       # 서울시청 격자


def test_public_api_error_text_weather_and_place_helpers(monkeypatch):
    monkeypatch.setenv("PUBLIC_DATA_API_KEY", "secret-key-99")
    assert "1,000번" in public_api.friendly(Exception("22 LIMITED"))
    assert "1시간" in public_api.friendly(Exception("30 NOT_REGISTERED"))
    assert "활용신청" in public_api.friendly(Exception("20 ACCESS_DENIED"))
    msg = public_api.friendly(Exception("99 FAIL secret-key-99"))
    assert "secret-key-99" not in msg

    assert public_api._xml_error("<returnReasonCode>22</returnReasonCode><returnAuthMsg>LIMIT</returnAuthMsg>") == "22 LIMIT"
    assert public_api._xml_error("plain garbage") == "응답을 읽을 수 없어요"
    assert public_api.clean_text("<p>안녕<br/>&amp; &quot;강아지&quot;</p>") == '안녕\n& "강아지"'
    assert public_api._num("bad") is None
    assert public_api._num("0") is None

    # describe covers all sky/pty/temperature tip combinations
    assert public_api.describe({"TMP": "30", "PTY": "0", "SKY": "1", "POP": "10"}, 22, 32)["tip"].startswith("더워요")
    assert public_api.describe({"TMP": "-2", "PTY": "0", "SKY": "3", "POP": "10"}, -5, 1)["tip"].startswith("추워요")
    assert public_api.describe({"TMP": "10", "PTY": "1", "SKY": "4", "POP": "80"}, 8, 12)["text"] == "비"
    assert public_api.describe({"TMP": "2", "PTY": "2", "SKY": "4", "POP": "70"}, 0, 4)["text"] == "비/눈"
    assert public_api.describe({"TMP": "-1", "PTY": "3", "SKY": "4", "POP": "60"}, -4, 0)["text"] == "눈"
    assert public_api.describe({"TMP": "18", "PTY": "0", "SKY": "4", "POP": "20"}, 12, 20)["text"] == "흐림"

    # search, region fallback to OLD_AREA, and place aggregation with partial image error
    calls = []

    async def fake_pet(op, params):
        calls.append((op, params))
        if op == "searchKeyword2":
            return ([{"contentid": "10", "contenttypeid": "39", "title": "멍카페", "addr1": "서울 마포구"}], 1)
        if op == "areaBasedList2":
            if "lDongRegnCd" in params:
                return ([], 0)
            return ([{"contentid": "20", "contenttypeid": "12", "title": "제주공원", "addr1": "제주특별자치도 제주시"}], 1)
        if op == "detailCommon2":
            if params["contentId"] == "missing":
                return ([], 0)
            return (
                [{
                    "contentid": "20",
                    "contenttypeid": "12",
                    "title": "제주공원",
                    "addr1": "제주특별자치도 제주시",
                    "firstimage": "https://ex/main.jpg",
                    "tel": "064-000-0000",
                    "overview": "<p>넓은&nbsp;잔디</p>",
                }],
                1,
            )
        if op == "detailPetTour2":
            return ([{"acmpyTypeCd": "전구역 동반가능", "acmpyPsblCpam": "전견종"}], 1)
        if op == "detailImage2":
            return ([{"originimgurl": "https://ex/main.jpg"}, {"originimgurl": "https://ex/sub.jpg"}], 2)
        return ([], 0)

    monkeypatch.setattr(public_api, "call_pet", fake_pet)

    searched = asyncio.run(public_api.search("멍카페", "39"))
    assert searched[0]["title"] == "멍카페"

    reg = asyncio.run(public_api.region("50", "12", 1))
    assert reg["total"] == 1
    assert any(params.get("areaCode") == 39 for op, params in calls if op == "areaBasedList2")

    detail = asyncio.run(public_api.place("20"))
    assert detail["overview"] == "넓은 잔디"
    assert detail["photos"] == ["https://ex/main.jpg", "https://ex/sub.jpg"]
    assert detail["pet"]["zone"] == "전구역 동반가능"
    assert asyncio.run(public_api.place("missing")) is None
