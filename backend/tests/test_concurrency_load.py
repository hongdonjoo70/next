from concurrent.futures import ThreadPoolExecutor
from datetime import date

from fastapi.testclient import TestClient

from app.ai_modules.life_doc import money_plan
from app.ai_modules.plana import tutor_assist
from app.main import app


def test_concurrent_health_and_authenticated_dashboard_requests(client):
    reg = client.post(
        "/api/auth/register",
        json={
            "username": "load_user",
            "name": "부하테스트",
            "email": "load_user@example.com",
            "password": "Password!123",
        },
    )
    assert reg.status_code == 201
    login = client.post(
        "/api/auth/login",
        json={"username": "load_user", "password": "Password!123"},
    )
    assert login.status_code == 200
    token = login.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    def hit_endpoints(idx: int) -> tuple[int, int]:
        with TestClient(app) as local_client:
            h = local_client.get("/api/health")
            d = local_client.get("/api/services/dashboard", headers=headers)
            return h.status_code, d.status_code

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(hit_endpoints, range(16)))

    assert all(pair == (200, 200) for pair in results)


def test_concurrent_duplicate_registration_produces_no_server_errors(client):
    payload = {
        "username": "race_user",
        "name": "동시가입",
        "email": "race_user@example.com",
        "password": "Password!123",
    }

    def attempt(_idx: int) -> int:
        with TestClient(app) as local_client:
            res = local_client.post("/api/auth/register", json=payload)
            return res.status_code

    with ThreadPoolExecutor(max_workers=6) as pool:
        statuses = list(pool.map(attempt, range(6)))

    assert 500 not in statuses
    assert statuses.count(201) == 1
    assert all(code in (201, 409) for code in statuses)


def test_concurrent_money_plan_builds_are_thread_safe_and_deterministic():
    text = (
        "[납부 안내]\n"
        "납부 기한: 2026년 12월 31일\n"
        "수강료: 500,000원\n"
        "교재비: 100,000원\n"
        "[지원 안내]\n"
        "교육비 지원금: 200,000원\n"
        "수강료에서 지원금을 차감합니다.\n"
    )
    today = date(2026, 12, 22)

    with ThreadPoolExecutor(max_workers=8) as pool:
        plans = list(pool.map(lambda _: money_plan.build_money_plan(text, today), range(16)))

    baseline = plans[0]
    assert baseline["now_pay"]["value"] == 400_000
    assert money_plan.money_plan_shape_errors(baseline) == []
    assert all(p == baseline for p in plans)


def test_concurrent_tutor_assist_daily_limit_enforces_cap(monkeypatch):
    monkeypatch.setattr(tutor_assist, "_used", {})
    limit = tutor_assist.DAILY_LIMIT
    total_calls = limit + 10

    with ThreadPoolExecutor(max_workers=8) as pool:
        outcomes = list(pool.map(lambda _: tutor_assist.over_limit("concurrent-u1"), range(total_calls)))

    allowed = outcomes.count(False)
    blocked = outcomes.count(True)
    assert allowed == limit
    assert blocked == 10
