"""Focused tests for app.services.news_rss caching, parsing, and fallback branches."""

import asyncio
import httpx

from app.services import news_rss


SAMPLE_RSS = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel>
  <title>테스트 뉴스</title>
  <item>
    <title>첫 번째 기사</title>
    <link>https://news.example.com/1</link>
    <description><![CDATA[<p>요약 본문입니다.</p>]]></description>
    <pubDate>Wed, 23 Dec 2026 09:00:00 +0900</pubDate>
  </item>
</channel></rss>"""


def test_news_rss_memory_cache_and_stale_fallback(monkeypatch):
    news_rss._NEWS_CACHE.clear()
    state = {"mode": "ok", "calls": 0}

    def handler(req):
        state["calls"] += 1
        if state["mode"] == "ok":
            return httpx.Response(200, text=SAMPLE_RSS)
        return httpx.Response(500, text="server error")

    real_client = httpx.AsyncClient
    monkeypatch.setattr(
        news_rss.httpx,
        "AsyncClient",
        lambda **kw: real_client(transport=httpx.MockTransport(handler), **kw),
    )

    # 1) Cold fetch populates in-memory cache
    r1 = asyncio.run(
        news_rss._fetch_today_news_impl("https://rss.example.com/feed", 5, "news:k", False, None)
    )
    assert r1.error is None and len(r1.items) == 1 and state["calls"] == 1

    # 2) Subsequent call hits in-memory cache (no HTTP call)
    r2 = asyncio.run(
        news_rss._fetch_today_news_impl("https://rss.example.com/feed", 5, "news:k", False, None)
    )
    assert len(r2.items) == 1 and state["calls"] == 1

    # 3) force_refresh failure falls back to stale in-memory cache
    state["mode"] = "fail"
    r3 = asyncio.run(
        news_rss._fetch_today_news_impl("https://rss.example.com/feed", 5, "news:k", True, None)
    )
    assert len(r3.items) == 1 and state["calls"] == 2

    # 4) Failure with empty cache returns graceful error response
    news_rss._NEWS_CACHE.clear()
    r4 = asyncio.run(
        news_rss._fetch_today_news_impl("https://rss.example.com/feed", 5, "news:k", True, None)
    )
    assert r4.items == [] and r4.error is not None


def test_news_rss_user_hourly_cache_hit_and_stale_fallback(monkeypatch):
    stored = {}

    def fake_read(user_id, cache_key, current_hour_slot):
        item = stored.get((user_id, cache_key))
        if not item:
            return None, False, None
        return item["payload"], item["slot"] == current_hour_slot, item["slot"]

    def fake_write(user_id, cache_key, category, hour_slot, fetched_at, payload):
        stored[(user_id, cache_key)] = {"payload": payload, "slot": hour_slot}

    monkeypatch.setattr(news_rss, "read_user_hourly_cache", fake_read)
    monkeypatch.setattr(news_rss, "write_user_hourly_cache", fake_write)

    mode = {"fail": False}

    def handler(req):
        if mode["fail"]:
            raise httpx.ConnectError("offline")
        return httpx.Response(200, text=SAMPLE_RSS)

    real_client = httpx.AsyncClient
    monkeypatch.setattr(
        news_rss.httpx,
        "AsyncClient",
        lambda **kw: real_client(transport=httpx.MockTransport(handler), **kw),
    )

    # Fetch writes DB hourly cache
    r1 = asyncio.run(
        news_rss._fetch_today_news_impl("https://rss.example.com/u", 5, "news:u", False, user_id=77)
    )
    assert r1.cached is False and len(r1.items) == 1

    # Same hour reads DB cache
    r2 = asyncio.run(
        news_rss._fetch_today_news_impl("https://rss.example.com/u", 5, "news:u", False, user_id=77)
    )
    assert r2.cached is True and len(r2.items) == 1

    # force_refresh error restores stale DB payload
    mode["fail"] = True
    r3 = asyncio.run(
        news_rss._fetch_today_news_impl("https://rss.example.com/u", 5, "news:u", True, user_id=77)
    )
    assert r3.cached is True and len(r3.items) == 1
