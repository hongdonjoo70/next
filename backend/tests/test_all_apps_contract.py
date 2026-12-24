"""Cross-app contract & auth-isolation tests covering ALL 24 active services."""

import pytest

from app.ai_modules.registry import SERVICE_HANDLERS


ALL_24_SLUGS = [
    "app-01",
    "app-02",
    "app-03",
    "app-04",
    "app-05",
    "app-06",
    "app-08",
    "app-09",
    "app-10",
    "app-11",
    "app-12",
    "app-13",
    "app-14",
    "app-15",
    "app-16",
    "app-17",
    "app-18",
    "app-19",
    "app-20",
    "next-pickit",
    "next-greenways",
    "next-careermate",
    "next-buddytrip",
    "next-penguin-land",
]


def _register_and_login(client, username: str) -> dict[str, str]:
    reg = client.post(
        "/api/auth/register",
        json={
            "username": username,
            "name": f"유저_{username}",
            "name_en": "Contract User",
            "gender": "male",
            "email": f"{username}@example.com",
            "password": "Password!123",
        },
    )
    assert reg.status_code == 201
    login = client.post(
        "/api/auth/login",
        json={"username": username, "password": "Password!123"},
    )
    assert login.status_code == 200
    return {"Authorization": f"Bearer {login.json()['access_token']}"}


def test_all_24_services_are_registered_seeded_and_reject_unauthenticated_calls(client):
    assert set(SERVICE_HANDLERS.keys()) == set(ALL_24_SLUGS)
    headers = _register_and_login(client, "contract_all_24")

    # Dashboard includes all 24 active services
    dash = client.get("/api/services/dashboard", headers=headers)
    assert dash.status_code == 200
    dash_slugs = {s["slug"] for s in dash.json()["all_services"]}
    assert set(ALL_24_SLUGS).issubset(dash_slugs)

    # Every single app requires authentication on /api/ai-apps/{slug}/run and /api/services/{slug}
    for slug in ALL_24_SLUGS:
        assert client.post(f"/api/ai-apps/{slug}/run", json={}).status_code == 401
        assert client.get(f"/api/services/{slug}").status_code == 401
        svc = client.get(f"/api/services/{slug}", headers=headers)
        assert svc.status_code == 200, f"{slug} metadata fetch failed"
        assert svc.json()["slug"] == slug


@pytest.mark.parametrize(
    ("slug", "payload"),
    [
        ("app-01", {"action": "list_projects"}),
        ("app-02", {"action": "list_artworks"}),
        ("app-03", {"action": "report"}),
        ("app-04", {"action": "report"}),
        ("app-05", {"action": "list_items"}),
        ("app-06", {"mode": "test_list"}),
        ("app-08", {"action": "init"}),
        ("app-09", {"action": "init"}),
        ("app-10", {"action": "init"}),
        ("app-11", {"action": "init"}),
        ("app-12", {"mode": "history"}),
        ("app-13", {"action": "init"}),
        ("app-14", {"action": "init"}),
        ("app-15", {"action": "init"}),
        ("app-16", {"action": "init"}),
        ("app-17", {"action": "init"}),
        ("app-18", {"action": "list_rules"}),
        ("app-19", {"action": "init"}),
        ("app-20", {"action": "init"}),
        ("next-pickit", {"action": "init"}),
        ("next-greenways", {"action": "init"}),
        ("next-careermate", {"action": "init"}),
        ("next-buddytrip", {"action": "init"}),
        ("next-penguin-land", {"action": "init"}),
    ],
)
def test_every_active_app_init_endpoint_responds_ok_under_mock_mode(client, slug, payload):
    headers = _register_and_login(client, f"smoke_{slug.replace('-', '_')}")
    res = client.post(f"/api/ai-apps/{slug}/run", json=payload, headers=headers)
    assert res.status_code == 200, f"{slug} init failed: {res.status_code} {res.text}"
    body = res.json()
    assert body["slug"] == slug
    assert body["status"] == "ok"
    assert isinstance(body["result"], dict)


def test_ai_apps_router_returns_404_for_unknown_slug_and_502_on_handler_crash(client, monkeypatch):
    from app.routers import ai_apps as ai_apps_router

    headers = _register_and_login(client, "contract_err_user")
    assert client.post("/api/ai-apps/nonexistent-app/run", json={}, headers=headers).status_code == 404

    async def exploding_handler(_payload, _uid):
        raise RuntimeError("simulated crash")

    monkeypatch.setitem(ai_apps_router.SERVICE_HANDLERS, "app-16", exploding_handler)
    crash = client.post("/api/ai-apps/app-16/run", json={}, headers=headers)
    assert crash.status_code == 502
    assert "simulated crash" in crash.json()["detail"]
