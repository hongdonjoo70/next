from app.ai_modules.registry import SERVICE_HANDLERS


def test_ai_app_exception_isolation(client):
    # Register and login user
    client.post(
        "/api/auth/register",
        json={
            "username": "isouser",
            "name": "격리테스트",
            "email": "iso@example.com",
            "password": "Pass!1234",
        },
    )
    token = client.post(
        "/api/auth/login",
        json={"username": "isouser", "password": "Pass!1234"},
    ).json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    async def failing_handler(payload, user_id):
        raise RuntimeError("Simulated service failure")

    prev_handler = SERVICE_HANDLERS.get("app-01")
    SERVICE_HANDLERS["app-01"] = failing_handler
    try:
        # Failing app returns 502 with isolated error
        r1 = client.post("/api/ai-apps/app-01/run", headers=headers, json={"prompt": "hi"})
        assert r1.status_code == 502

        # Other service app-02 (그림·명화 해설 도슨트) remains 100% healthy
        r2 = client.post("/api/ai-apps/app-02/run", headers=headers, json={"prompt": "hi"})
        assert r2.status_code == 200
        assert r2.json()["status"] == "ok"
    finally:
        if prev_handler is None:
            SERVICE_HANDLERS.pop("app-01", None)
        else:
            SERVICE_HANDLERS["app-01"] = prev_handler
