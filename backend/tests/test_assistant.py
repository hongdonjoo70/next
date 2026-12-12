from datetime import datetime, timedelta, timezone

import httpx

from app.db.database import SessionLocal
from app.models.user import User

SAMPLE_RSS_XML = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0">
  <channel>
    <title>주요 뉴스 - Google 뉴스</title>
    <item>
      <title>AI 기술 혁신으로 일상 업무 생산성 대폭 향상</title>
      <link>https://news.example.com/1</link>
      <source>테크일보</source>
      <description>AI 비서 도입이 확산되고 있습니다.</description>
    </item>
    <item>
      <title>주말 전국 맑고 포근한 봄 날씨 전망</title>
      <link>https://news.example.com/2</link>
      <source>기상뉴스</source>
      <description>나들이하기 좋은 날씨가 이어집니다.</description>
    </item>
  </channel>
</rss>
"""


def _make_unified_http_client(weather_counter: list[int], news_counter: list[int]):
    class FakeResponse:
        def __init__(self, *, data: dict | None = None, text: str = ""):
            self._data = data or {}
            self.text = text

        def raise_for_status(self):
            return None

        def json(self):
            return self._data

    class FakeClient:
        def __init__(self, **_kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return False

        async def get(self, url, params=None):
            if "ipwho.is" in url or "ip-api.com" in url:
                raise RuntimeError("fallback to suwon")
            if "rss" in url or "news.google.com" in url or "feed" in url or params is None:
                news_counter[0] += 1
                return FakeResponse(text=SAMPLE_RSS_XML)
            weather_counter[0] += 1
            return FakeResponse(
                data={
                    "current": {
                        "temperature_2m": 10.5,
                        "relative_humidity_2m": 50,
                        "apparent_temperature": 9.0,
                        "weather_code": 0,
                        "wind_speed_10m": 6.5,
                    },
                    "daily": {
                        "weather_code": [0],
                        "temperature_2m_max": [15.0],
                        "temperature_2m_min": [4.0],
                        "precipitation_probability_max": [10],
                    },
                }
            )

    return FakeClient


def _register(client, username: str, name: str, email: str) -> int:
    res = client.post(
        "/api/auth/register",
        json={
            "username": username,
            "name": name,
            "email": email,
            "password": "Password!123",
        },
    )
    assert res.status_code == 201
    return res.json()["id"]


def _login(client, username: str) -> dict[str, str]:
    res = client.post(
        "/api/auth/login",
        json={"username": username, "password": "Password!123"},
    )
    assert res.status_code == 200
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


def test_assistant_requires_auth(client):
    assert client.get("/api/assistant/greeting").status_code == 401
    assert client.get("/api/assistant/history").status_code == 401
    assert client.post("/api/assistant/chat", json={"message": "안녕"}).status_code == 401


def test_assistant_greeting_first_login_returning_and_long_absence(client, monkeypatch):
    uid = _register(client, "sec_user", "홍길동", "sec_user@example.com")

    weather_calls = [0]
    news_calls = [0]
    monkeypatch.setattr(
        httpx, "AsyncClient", _make_unified_http_client(weather_calls, news_calls)
    )

    # 1) First-ever login -> first_login greeting mentioning weather, news, and "무엇을 도와 드릴까요?"
    headers1 = _login(client, "sec_user")
    g1 = client.get("/api/assistant/greeting", headers=headers1)
    assert g1.status_code == 200
    d1 = g1.json()
    assert d1["login_status"] == "first_login"
    assert d1["days_since_last_login"] is None
    assert "처음 방문" in d1["greeting"]
    assert "무엇을 도와 드릴까요" in d1["greeting"]
    assert "경기도 수원시" in d1["greeting"]
    assert "10.5°C" in d1["greeting"]
    assert "AI 기술 혁신" in d1["greeting"]
    assert len(d1["news_highlights"]) >= 1

    # Weather & news fetched ONLY ONCE; calling /api/weather/today & /api/news/today reuses user's hourly DB!
    w_res = client.get("/api/weather/today", headers=headers1)
    n_res = client.get("/api/news/today", headers=headers1)
    assert w_res.status_code == 200 and w_res.json()["cached"] is True
    assert n_res.status_code == 200 and n_res.json()["cached"] is True
    assert weather_calls[0] == 1
    assert news_calls[0] == 1

    # 2) Immediate re-login (same day) -> returning status
    headers2 = _login(client, "sec_user")
    g2 = client.get("/api/assistant/greeting", headers=headers2)
    assert g2.status_code == 200
    d2 = g2.json()
    assert d2["login_status"] == "returning"
    assert d2["days_since_last_login"] == 0
    assert "다시 찾아주셔서 반갑습니다" in d2["greeting"]
    assert "무엇을 도와 드릴까요" in d2["greeting"]

    # 3) Simulate 5 days of inactivity before next login -> long_absence status
    db = SessionLocal()
    try:
        u = db.query(User).filter(User.id == uid).first()
        u.last_login_at = datetime.now(timezone.utc) - timedelta(days=5)
        db.commit()
    finally:
        db.close()

    headers3 = _login(client, "sec_user")
    g3 = client.get("/api/assistant/greeting", headers=headers3)
    assert g3.status_code == 200
    d3 = g3.json()
    assert d3["login_status"] == "long_absence"
    assert d3["days_since_last_login"] == 5
    assert "5일 만에" in d3["greeting"]
    assert "무엇을 도와 드릴까요" in d3["greeting"]
    assert "경기도 수원시" in d3["greeting"]
    assert "AI 기술 혁신" in d3["greeting"]

    # 4) Interactive secretary chat answers weather & news questions using cached context
    chat_w = client.post(
        "/api/assistant/chat",
        json={"message": "오늘 날씨 자세히 알려줘", "history": []},
        headers=headers3,
    )
    assert chat_w.status_code == 200
    assert "경기도 수원시" in chat_w.json()["reply"]

    chat_n = client.post(
        "/api/assistant/chat",
        json={"message": "오늘 주요 뉴스 요약해줘", "history": []},
        headers=headers3,
    )
    assert chat_n.status_code == 200
    assert "AI 기술 혁신" in chat_n.json()["reply"]


def test_assistant_history_persistence_isolation_and_size_pruning(client, monkeypatch):
    _register(client, "hist_user_a", "유저A", "hist_a@example.com")
    _register(client, "hist_user_b", "유저B", "hist_b@example.com")

    weather_calls = [0]
    news_calls = [0]
    monkeypatch.setattr(
        httpx, "AsyncClient", _make_unified_http_client(weather_calls, news_calls)
    )

    # Tighten limits via env to verify both message-count and byte-size eviction
    monkeypatch.setenv("ASSISTANT_HISTORY_MAX_MESSAGES", "4")
    monkeypatch.setenv("ASSISTANT_HISTORY_MAX_BYTES", "700")

    headers_a = _login(client, "hist_user_a")
    headers_b = _login(client, "hist_user_b")

    # Initially empty
    h0 = client.get("/api/assistant/history", headers=headers_a)
    assert h0.status_code == 200
    assert h0.json()["messages"] == []
    assert h0.json()["max_messages"] == 4
    assert h0.json()["max_bytes"] == 700

    # Greeting is persisted to user A's local DB
    g_a = client.get("/api/assistant/greeting", headers=headers_a)
    assert g_a.status_code == 200

    # Send 3 chat turns -> 1 greeting + 6 messages = 7 total -> exceeds max_messages=4 & max_bytes=700
    for idx in range(1, 4):
        resp = client.post(
            "/api/assistant/chat",
            json={"message": f"질문 번호 {idx} - 오늘 일정 정리 부탁해", "history": []},
            headers=headers_a,
        )
        assert resp.status_code == 200

    hist_a = client.get("/api/assistant/history", headers=headers_a).json()
    assert 1 <= len(hist_a["messages"]) <= 4
    assert hist_a["total_bytes"] <= 700
    # Oldest message (initial greeting & 질문 번호 1) must have been pruned, newest kept
    contents = [m["content"] for m in hist_a["messages"]]
    assert any("질문 번호 3" in c for c in contents)
    assert not any("질문 번호 1" in c for c in contents)

    # User B's history is completely isolated
    hist_b = client.get("/api/assistant/history", headers=headers_b).json()
    assert hist_b["messages"] == []

    # DELETE clears history cleanly
    del_res = client.delete("/api/assistant/history", headers=headers_a)
    assert del_res.status_code == 200 and del_res.json()["cleared"] is True
    assert client.get("/api/assistant/history", headers=headers_a).json()["messages"] == []


def test_assistant_history_auto_resets_daily_on_new_date(client, monkeypatch):
    from datetime import datetime, timedelta, timezone
    from app.db import user_cache_db

    kst = timezone(timedelta(hours=9))
    fake_now = [datetime(2026, 12, 10, 14, 0, 0, tzinfo=kst)]
    monkeypatch.setattr(user_cache_db, "current_kst_now", lambda: fake_now[0])

    _register(client, "daily_reset_user", "매일유저", "daily_reset@example.com")
    weather_calls = [0]
    news_calls = [0]
    monkeypatch.setattr(
        httpx, "AsyncClient", _make_unified_http_client(weather_calls, news_calls)
    )
    headers = _login(client, "daily_reset_user")

    # Day 1 (2026-12-10 14:00 KST): greeting + chat stored
    assert client.get("/api/assistant/greeting", headers=headers).status_code == 200
    assert (
        client.post(
            "/api/assistant/chat",
            json={"message": "어제 나누었던 대화 내용입니다", "history": []},
            headers=headers,
        ).status_code
        == 200
    )

    # Later on the SAME day (2026-12-10 23:30 KST): still preserved
    fake_now[0] = datetime(2026, 12, 10, 23, 30, 0, tzinfo=kst)
    same_day_hist = client.get("/api/assistant/history", headers=headers).json()
    assert len(same_day_hist["messages"]) == 3
    assert any("어제 나누었던 대화" in m["content"] for m in same_day_hist["messages"])

    # Next day (2026-12-11 08:30 KST): prior day's messages are automatically cleared!
    fake_now[0] = datetime(2026, 12, 11, 8, 30, 0, tzinfo=kst)
    next_day_hist = client.get("/api/assistant/history", headers=headers).json()
    assert next_day_hist["messages"] == []
    assert next_day_hist["total_bytes"] == 0

    # New Day 2 greeting & chat contain ONLY Day 2 entries
    assert client.get("/api/assistant/greeting", headers=headers).status_code == 200
    assert (
        client.post(
            "/api/assistant/chat",
            json={"message": "오늘 새로 시작한 대화입니다", "history": []},
            headers=headers,
        ).status_code
        == 200
    )
    day2_hist = client.get("/api/assistant/history", headers=headers).json()
    assert len(day2_hist["messages"]) == 3
    assert not any("어제 나누었던 대화" in m["content"] for m in day2_hist["messages"])
    assert any("오늘 새로 시작한 대화" in m["content"] for m in day2_hist["messages"])


def test_assistant_history_resets_on_every_login(client, monkeypatch):
    _register(client, "relogin_reset_user", "재로그인유저", "relogin_reset@example.com")
    weather_calls = [0]
    news_calls = [0]
    monkeypatch.setattr(
        httpx, "AsyncClient", _make_unified_http_client(weather_calls, news_calls)
    )

    headers1 = _login(client, "relogin_reset_user")
    assert client.get("/api/assistant/greeting", headers=headers1).status_code == 200
    assert (
        client.post(
            "/api/assistant/chat",
            json={"message": "첫 로그인에서 나눈 대화입니다", "history": []},
            headers=headers1,
        ).status_code
        == 200
    )
    h1 = client.get("/api/assistant/history", headers=headers1).json()
    assert len(h1["messages"]) == 3

    # Logging in again clears prior assistant chat history
    headers2 = _login(client, "relogin_reset_user")
    h2 = client.get("/api/assistant/history", headers=headers2).json()
    assert h2["messages"] == []
    assert h2["total_bytes"] == 0
