import asyncio

import httpx
import pytest

from app.ai_modules.next_greenways import public_api

_REAL_ASYNC_CLIENT = httpx.AsyncClient


def _mock_responses(monkeypatch, handler):
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda **kwargs: _REAL_ASYNC_CLIENT(transport=httpx.MockTransport(handler), **kwargs),
    )


def test_call_api_converts_http_and_payload_errors_to_api_errors(monkeypatch):
    monkeypatch.setenv("GREENWAYS_DURUNUBI_KEY", "mock-service-key")

    def http_error(request):
        raise httpx.ConnectError("unavailable", request=request)

    _mock_responses(monkeypatch, http_error)
    with pytest.raises(public_api.ApiError, match="연결하지 못했어요"):
        asyncio.run(public_api.call_api(public_api.DURUNUBI, "courseList", {}))

    def invalid_json(_request):
        return httpx.Response(200, text="invalid mock-service-key response")

    _mock_responses(monkeypatch, invalid_json)
    with pytest.raises(public_api.ApiError) as error:
        asyncio.run(public_api.call_api(public_api.DURUNUBI, "courseList", {}))
    assert "mock-service-key" not in str(error.value)

    def missing_body(_request):
        return httpx.Response(200, json={"response": {"header": {"resultCode": "0000"}}})

    _mock_responses(monkeypatch, missing_body)
    with pytest.raises(public_api.ApiError, match="API 오류"):
        asyncio.run(public_api.call_api(public_api.DURUNUBI, "courseList", {}))


def test_call_api_reports_provider_error_code(monkeypatch):
    monkeypatch.setenv("GREENWAYS_DURUNUBI_KEY", "mock-service-key")

    def handler(_request):
        return httpx.Response(
            200,
            json={
                "response": {
                    "header": {"resultCode": "9999", "resultMsg": "request rejected"},
                    "body": {"items": []},
                }
            },
        )

    _mock_responses(monkeypatch, handler)
    with pytest.raises(public_api.ApiError, match="9999.*request rejected"):
        asyncio.run(public_api.call_api(public_api.DURUNUBI, "courseList", {}))


def test_greenways_text_and_theme_helpers():
    markup = "<p>바다&nbsp;산책</p><p>- 전망대<br/>· 소나무 숲</p>"
    assert public_api.clean_text(markup) == "바다 산책\n- 전망대\n· 소나무 숲"
    assert public_api.to_lines(markup) == ["바다 산책", "전망대", "소나무 숲"]

    themes = public_api.guess_themes(
        {"crsContents": "해변과 소나무 숲, 강변", "crsLevel": "1", "crsDstnc": "12"},
        "해파랑길",
    )
    assert themes == ["sea", "forest", "river", "family"]
    assert public_api.guess_themes({"crsLevel": "unknown"}, "코스") == ["forest"]


def test_greenways_parses_gpx_and_builds_photo_search_data():
    gpx = (
        '<trkpt lat="37.1" lon="127.1"><ele>15.5</ele></trkpt>'
        '<rtept lat="37.2" lon="127.2"/>'
        '<wpt lat="0" lon="0"/>'
        '<trkpt lat="37.3"><ele>4</ele></trkpt>'
    )
    assert public_api.parse_gpx(gpx) == [[37.1, 127.1, 16], [37.2, 127.2, None]]

    course = {
        "tour_info": ['명소 "두물머리"'],
        "summary": ['정원 "세미원"'],
        "traveler": ["시점: 양수리 (주차장)", "종점: 세미원"],
        "type": "bike",
        "name": "양평 자전거길",
    }
    assert public_api.photo_keywords(course) == ["두물머리", "세미원", "양수리"]
    assert public_api.course_area({"sigun": "경기도 양평군→경기도 가평군"}) == {
        "sido": "경기",
        "town": "양평군",
        "keyword": "양평",
    }


def test_greenways_photo_formatters_upgrade_http_urls():
    assert public_api.to_photo(
        {"firstimage": "http://example.test/photo.jpg"},
        near=True,
    ) == {
        "url": "https://example.test/photo.jpg",
        "thumb": "https://example.test/photo.jpg",
        "title": "",
        "near": True,
    }
    assert public_api.to_gallery_photo(
        {"galWebImageUrl": "http://example.test/gallery.jpg", "galPhotographer": "홍길동"}
    ) == {
        "url": "https://example.test/gallery.jpg",
        "thumb": "https://example.test/gallery.jpg",
        "title": " · 촬영 홍길동",
        "near": False,
    }


def test_greenways_summarizes_weather_forecasts_and_ignores_empty_days():
    date = "20261222"
    items = [
        {"fcstDate": date, "category": "TMP", "fcstValue": "8"},
        {"fcstDate": date, "category": "TMP", "fcstValue": "18"},
        {"fcstDate": date, "category": "POP", "fcstValue": "45"},
        {"fcstDate": date, "category": "PTY", "fcstTime": "1200", "fcstValue": "1"},
        {"fcstDate": date, "category": "SKY", "fcstTime": "1200", "fcstValue": "4"},
        {"fcstDate": "20261223", "category": "TMP", "fcstValue": "2"},
    ]

    assert public_api.summarize_day(items, date) == {
        "date": date,
        "tmin": 8,
        "tmax": 18,
        "pop": 45,
        "sky": 4,
        "pty": 1,
        "text": "비",
    }
    assert public_api.summarize_day(items, "20261224") is None


def test_get_courses_maps_provider_rows_and_caches_results(monkeypatch):
    calls = []

    async def fake_call_api(base, operation, params, **kwargs):
        calls.append((base, operation, params))
        if operation == "routeList":
            return {"items": {"item": [{"routeIdx": "r1", "themeNm": "해파랑길"}]}}
        return {
            "items": {
                "item": [
                    {
                        "crsIdx": 1,
                        "routeIdx": "r1",
                        "crsKorNm": "코스 10",
                        "sigun": "경기도 양평군",
                        "crsDstnc": "12.5",
                        "crsTotlRqrmHour": "3",
                        "crsLevel": "1",
                        "brdDiv": "DNBW",
                        "crsSummary": "<p>바다 산책</p>",
                        "crsContents": "숲과 강변",
                        "crsTourInfo": "<p>명소</p>",
                        "travelerinfo": "시점: 양수리",
                        "gpxpath": "https://example.test/route.gpx",
                    },
                    {
                        "crsIdx": 2,
                        "routeIdx": "missing",
                        "crsKorNm": "코스 2",
                        "crsDstnc": "invalid",
                        "crsTotlRqrmHour": "invalid",
                        "crsLevel": "unknown",
                    },
                ]
            }
        }

    monkeypatch.setattr(public_api, "_courses", {"time": 0.0, "list": []})
    monkeypatch.setattr(public_api, "call_api", fake_call_api)

    courses = asyncio.run(public_api.get_courses())

    assert [course["id"] for course in courses] == ["2", "1"]
    bike = courses[1]
    assert bike["type"] == "bike"
    assert bike["route"] == "해파랑길"
    assert bike["km"] == 12.5
    assert bike["themes"] == ["sea", "forest", "river", "family"]
    assert bike["desc"] == "바다 산책"
    assert bike["approx"] is False
    assert len(calls) == 2
    assert asyncio.run(public_api.get_courses()) == courses
    assert len(calls) == 2


def test_fetch_shape_handles_missing_url_bad_response_and_valid_gpx(monkeypatch):
    assert asyncio.run(public_api.fetch_shape({"id": "missing"})) == {
        "ok": False,
        "reason": "GPX 주소가 없어요",
    }

    def image_response(request):
        assert request.url.scheme == "https"
        return httpx.Response(200, headers={"content-type": "image/png"}, content=b"image")

    _mock_responses(monkeypatch, image_response)
    image = asyncio.run(public_api.fetch_shape({"gpx": "http://example.test/route"}))
    assert image["image"] == "http://example.test/route"
    assert image["ok"] is False

    def valid_gpx(request):
        return httpx.Response(
            200,
            headers={"content-type": "application/gpx+xml"},
            text=(
                '<trkpt lat="37.1" lon="127.1"><ele>10</ele></trkpt>'
                '<trkpt lat="37.2" lon="127.2"><ele>20</ele></trkpt>'
            ),
        )

    monkeypatch.setattr(public_api, "dist_km", lambda _a, _b: 1.26)
    _mock_responses(monkeypatch, valid_gpx)
    shape = asyncio.run(public_api.fetch_shape({"gpx": "https://example.test/route"}))
    assert shape["ok"] is True
    assert shape["km"] == 1.3
    assert shape["start"] == [37.1, 127.1]
    assert shape["end"] == [37.2, 127.2]
    assert shape["ele"] is None


def test_get_weather_uses_mock_forecast_and_caches_success(monkeypatch):
    monkeypatch.setenv("GREENWAYS_WEATHER_KEY", "mock-weather-key")
    monkeypatch.setattr(public_api, "_weather_cache", {})
    monkeypatch.setattr(public_api, "weather_base", lambda: ("20261222", "0200"))
    monkeypatch.setattr(public_api, "kst_date", lambda offset=0: f"2026122{2 + offset}")
    calls = []

    async def fake_call_api(base, operation, params, ok_code):
        calls.append((base, operation, params, ok_code))
        return {
            "items": {
                "item": [
                    {"fcstDate": "20261222", "category": "TMP", "fcstValue": "4"},
                    {"fcstDate": "20261222", "category": "TMP", "fcstValue": "15"},
                    {"fcstDate": "20261222", "category": "POP", "fcstValue": "20"},
                ]
            }
        }

    monkeypatch.setattr(public_api, "call_api", fake_call_api)
    result = asyncio.run(public_api.get_weather(37.5665, 126.978))

    assert result["ok"] is True
    assert result["days"][0]["tmin"] == 4
    assert result["days"][0]["tmax"] == 15
    assert calls[0][1:] == (
        "getVilageFcst",
        {
            "pageNo": 1,
            "numOfRows": 1000,
            "base_date": "20261222",
            "base_time": "0200",
            "nx": 60,
            "ny": 127,
        },
        "00",
    )
    assert asyncio.run(public_api.get_weather(37.5665, 126.978)) == result
    assert len(calls) == 1


def test_get_weather_rejects_outside_coordinates_and_reports_provider_errors(monkeypatch):
    monkeypatch.setattr(public_api, "_weather_cache", {})
    outside = asyncio.run(public_api.get_weather(0, 0))
    assert outside == {"ok": False, "reason": "우리나라 안의 위치가 아니에요."}

    monkeypatch.setenv("GREENWAYS_WEATHER_KEY", "mock-weather-key")

    async def unavailable(*_args, **_kwargs):
        raise public_api.ApiError("bad key mock-weather-key")

    monkeypatch.setattr(public_api, "call_api", unavailable)
    monkeypatch.setattr(public_api, "weather_base", lambda: ("20261222", "0200"))
    result = asyncio.run(public_api.get_weather(37.5665, 126.978))
    assert result == {"ok": False, "reason": "bad key ***"}


def test_find_photo_prefers_matching_tour_result_then_gallery_fallback(monkeypatch):
    course = {
        "id": "route-1",
        "name": "양평 둘레길",
        "sigun": "경기도 양평군",
        "tour_info": ['명소 "두물머리"'],
        "summary": [],
        "traveler": [],
    }

    async def tour_hit(**_params):
        return [{"firstimage": "https://example.test/tour.jpg", "addr1": "경기 양평군"}]

    monkeypatch.setattr(public_api, "_search_tour", tour_hit)
    monkeypatch.setattr(public_api, "_search_gallery", lambda *_args: None)
    photo, temporary = asyncio.run(public_api.find_photo(course))
    assert photo["url"] == "https://example.test/tour.jpg"
    assert photo["near"] is False
    assert temporary is False

    async def no_tour_hit(**_params):
        return []

    async def gallery_hit(_keyword):
        return [
            {
                "galWebImageUrl": "https://example.test/gallery.jpg",
                "galPhotographyLocation": "경기 양평군",
                "galTitle": "두물머리",
            }
        ]

    monkeypatch.setattr(public_api, "_search_tour", no_tour_hit)
    monkeypatch.setattr(public_api, "_search_gallery", gallery_hit)
    photo, temporary = asyncio.run(public_api.find_photo(course))
    assert photo["url"] == "https://example.test/gallery.jpg"
    assert photo["near"] is False
    assert temporary is False


def test_find_photo_marks_temporary_provider_failure_for_retry(monkeypatch):
    course = {
        "id": "route-2",
        "name": "양평 둘레길",
        "sigun": "경기도 양평군",
        "tour_info": ['명소 "두물머리"'],
        "summary": [],
        "traveler": [],
    }

    async def temporary_failure(**_params):
        return None

    monkeypatch.setattr(public_api, "_search_tour", temporary_failure)
    photo, retry = asyncio.run(public_api.find_photo(course))
    assert photo is None
    assert retry is True


def test_route_photo_caches_success_but_retries_temporary_misses(monkeypatch):
    cache = {}
    monkeypatch.setattr(
        public_api,
        "cache_get",
        lambda key: cache.get(key, public_api._MISSING),
    )
    monkeypatch.setattr(public_api, "cache_set", cache.__setitem__)
    monkeypatch.setattr(public_api, "has_photo_key", lambda: True)
    photo = {"url": "https://example.test/photo.jpg"}

    async def found(_course):
        return photo, False

    monkeypatch.setattr(public_api, "find_photo", found)
    course = {"id": "route-3"}
    assert asyncio.run(public_api.route_photo(course)) == {"photo": photo, "retry": False}
    assert cache["photo:route-3"] == photo
    assert asyncio.run(public_api.route_photo(course)) == {"photo": photo, "retry": False}

    async def temporary_miss(_course):
        return None, True

    monkeypatch.setattr(public_api, "find_photo", temporary_miss)
    result = asyncio.run(public_api.route_photo({"id": "route-4"}))
    assert result == {"photo": None, "retry": True}
    assert "photo:route-4" not in cache


def test_get_shape_warm_shapes_and_cached_minis(monkeypatch):
    cache = {}
    monkeypatch.setattr(public_api, "cache_get", lambda k: cache.get(k, public_api._MISSING))
    monkeypatch.setattr(public_api, "cache_set", cache.__setitem__)
    monkeypatch.setattr(public_api, "_shape_working", {})
    monkeypatch.setattr(public_api, "_shape_failed", set())
    monkeypatch.setattr(public_api, "_warming", {"on": False})

    async def fake_fetch_shape(course):
        if course["id"] == "ok-1":
            return {"ok": True, "start": [37.1, 127.1], "mini": [[37.1, 127.1]]}
        return {"ok": False, "reason": "bad"}

    monkeypatch.setattr(public_api, "fetch_shape", fake_fetch_shape)

    courses = [
        {"id": "ok-1", "gpx": "https://example.test/1.gpx"},
        {"id": "fail-1", "gpx": "https://example.test/2.gpx"},
    ]
    asyncio.run(public_api.warm_shapes(courses))

    assert "shape:ok-1" in cache
    assert "fail-1" in public_api._shape_failed
    assert public_api.cached_minis(courses) == {
        "ok-1": {"start": [37.1, 127.1], "mini": [[37.1, 127.1]]}
    }
    # Second call uses cache directly
    assert asyncio.run(public_api.get_shape(courses[0])) == cache["shape:ok-1"]


def test_search_tour_gallery_and_find_photo_region_fallbacks(monkeypatch):
    monkeypatch.setattr(public_api, "_pause", {"tour": 0.0, "gallery": 0.0})
    monkeypatch.setattr(public_api, "_region_pools", {})

    async def ok_call_api(base, op, params, **_kw):
        if op == "searchKeyword2":
            if params.get("keyword") == "양평":
                return {"items": {"item": [{"firstimage": "https://ex/town.jpg", "addr1": "경기 양평군"}]}}
            return {"items": {"item": []}}
        if op == "gallerySearchList1":
            return {"items": {"item": [{"galWebImageUrl": "https://ex/gal.jpg", "galPhotographyLocation": "강원 강릉시"}]}}
        if op == "areaBasedList2":
            return {"items": {"item": [{"firstimage": "https://ex/sido.jpg", "addr1": "제주 서귀포시"}]}}
        return {"items": {"item": []}}

    monkeypatch.setattr(public_api, "call_api", ok_call_api)

    # Town pool fallback
    town_photo, retry = asyncio.run(
        public_api.find_photo({"id": "c-town", "name": "길", "sigun": "경기도 양평군", "tour_info": [], "summary": [], "traveler": []})
    )
    assert town_photo["url"] == "https://ex/town.jpg"
    assert town_photo["near"] is True
    assert retry is False

    # Gallery town pool fallback
    gal_photo, retry = asyncio.run(
        public_api.find_photo({"id": "c-gal", "name": "길", "sigun": "강원특별자치도 강릉시", "tour_info": [], "summary": [], "traveler": []})
    )
    assert gal_photo["url"] == "https://ex/gal.jpg"
    assert gal_photo["near"] is True
    assert retry is False

    # Sido areaBasedList2 fallback
    sido_photo, retry = asyncio.run(
        public_api.find_photo({"id": "c-sido", "name": "길", "sigun": "제주특별자치도 서귀포시", "tour_info": [], "summary": [], "traveler": []})
    )
    assert sido_photo["url"] == "https://ex/sido.jpg"
    assert sido_photo["near"] is True
    assert retry is False

    # ApiError pauses tour and gallery searches
    async def fail_api(*_a, **_kw):
        raise public_api.ApiError("quota")

    monkeypatch.setattr(public_api, "call_api", fail_api)
    assert asyncio.run(public_api._search_tour(keyword="x")) is None
    assert asyncio.run(public_api._search_tour(keyword="x")) is None
    assert asyncio.run(public_api._search_gallery("x")) is None
    assert asyncio.run(public_api._search_gallery("x")) is None


def test_place_photo_and_weather_helpers(monkeypatch):
    cache = {}
    monkeypatch.setattr(public_api, "cache_get", lambda k: cache.get(k, public_api._MISSING))
    monkeypatch.setattr(public_api, "cache_set", cache.__setitem__)
    monkeypatch.setattr(public_api, "has_photo_key", lambda: True)

    async def no_tour(**_kw):
        return []

    async def gal_hit(_kw):
        return [{"galWebImageUrl": "https://ex/place.jpg", "galPhotographyLocation": "서울 종로구"}]

    monkeypatch.setattr(public_api, "_search_tour", no_tour)
    monkeypatch.setattr(public_api, "_search_gallery", gal_hit)

    res = asyncio.run(public_api.place_photo("북촌", "서울"))
    assert res["photo"]["url"] == "https://ex/place.jpg"
    assert res["retry"] is False
    # Cached hit
    assert asyncio.run(public_api.place_photo("북촌", "서울")) == res
    # Empty keyword
    assert asyncio.run(public_api.place_photo("  ", "서울")) == {"photo": None, "retry": False}

    # weather_base & summarize_day weather code variants
    base_date, base_time = public_api.weather_base()
    assert len(base_date) == 8 and base_time in ("0200", "2300")
    for pty, sky, expected in ((2, 1, "비/눈"), (3, 1, "눈"), (0, 3, "구름많음"), (0, 4, "흐림"), (0, 1, "맑음")):
        day = public_api.summarize_day(
            [
                {"fcstDate": "20261222", "category": "TMP", "fcstValue": "10"},
                {"fcstDate": "20261222", "category": "PTY", "fcstTime": "1200", "fcstValue": str(pty)},
                {"fcstDate": "20261222", "category": "SKY", "fcstTime": "1200", "fcstValue": str(sky)},
            ],
            "20261222",
        )
        assert day["text"] == expected

