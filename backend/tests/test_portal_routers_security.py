from types import SimpleNamespace


def _login_admin(client) -> dict[str, str]:
    res = client.post(
        "/api/auth/login",
        json={"username": "admin", "password": "PytestAdmin!123"},
    )
    assert res.status_code == 200
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


def _register_and_login(client, username: str) -> tuple[int, dict[str, str]]:
    reg = client.post(
        "/api/auth/register",
        json={
            "username": username,
            "name": f"유저_{username}",
            "email": f"{username}@example.com",
            "password": "Password!123",
        },
    )
    assert reg.status_code == 201
    uid = reg.json()["id"]
    login = client.post(
        "/api/auth/login",
        json={"username": username, "password": "Password!123"},
    )
    assert login.status_code == 200
    return uid, {"Authorization": f"Bearer {login.json()['access_token']}"}


def test_admin_router_blocks_non_admins_and_protects_admin_invariants(client):
    uid, user_headers = _register_and_login(client, "non_admin_u")
    admin_headers = _login_admin(client)

    # Regular user gets 403 on all admin routes
    assert client.get("/api/admin/users", headers=user_headers).status_code == 403
    assert client.patch(f"/api/admin/users/{uid}", json={"name": "hack"}, headers=user_headers).status_code == 403
    assert client.delete(f"/api/admin/users/{uid}", headers=user_headers).status_code == 403
    assert client.get("/api/admin/blocked-emails", headers=user_headers).status_code == 403
    assert client.post(
        "/api/admin/blocked-emails",
        json={"email_pattern": "bad@example.com", "match_type": "EXACT"},
        headers=user_headers,
    ).status_code == 403
    assert client.delete("/api/admin/blocked-emails/1", headers=user_headers).status_code == 403

    # Admin search query
    listed = client.get("/api/admin/users?q=non_admin_u", headers=admin_headers)
    assert listed.status_code == 200
    assert [u["username"] for u in listed.json()] == ["non_admin_u"]

    admin_id = client.get("/api/auth/me", headers=admin_headers).json()["id"]

    # Missing user & blank name & self-demotion & self-deletion guards
    assert client.patch("/api/admin/users/999999", json={"name": "x"}, headers=admin_headers).status_code == 404
    assert client.patch(f"/api/admin/users/{uid}", json={"name": "   "}, headers=admin_headers).status_code == 422
    assert client.patch(f"/api/admin/users/{admin_id}", json={"role": "USER"}, headers=admin_headers).status_code == 400
    assert client.delete("/api/admin/users/999999", headers=admin_headers).status_code == 404
    assert client.delete(f"/api/admin/users/{admin_id}", headers=admin_headers).status_code == 400

    # Valid admin user update (name, email, role promote/demote, password, name_en, gender) & delete
    updated = client.patch(
        f"/api/admin/users/{uid}",
        json={
            "name": "수정유저",
            "email": "updated_non_admin@example.com",
            "role": "ADMIN",
            "password": "NewPassword!123",
            "name_en": "Updated User",
            "gender": "female",
        },
        headers=admin_headers,
    )
    assert updated.status_code == 200
    assert updated.json()["role"] == "ADMIN"
    assert updated.json()["name_en"] == "Updated User"

    demoted = client.patch(
        f"/api/admin/users/{uid}",
        json={"role": "USER"},
        headers=admin_headers,
    )
    assert demoted.status_code == 200
    assert demoted.json()["role"] == "USER"

    deleted = client.delete(f"/api/admin/users/{uid}", headers=admin_headers)
    assert deleted.status_code == 200
    assert deleted.json()["deleted_user_id"] == uid

    # Blocked emails validation, list, duplicate 409, and missing delete 404
    assert client.post(
        "/api/admin/blocked-emails",
        json={"email_pattern": "invalid-no-at", "match_type": "EXACT"},
        headers=admin_headers,
    ).status_code == 422
    created = client.post(
        "/api/admin/blocked-emails",
        json={"email_pattern": "spam@example.com", "match_type": "EXACT", "reason": "스팸"},
        headers=admin_headers,
    )
    assert created.status_code == 201
    block_id = created.json()["id"]
    listed_blocks = client.get("/api/admin/blocked-emails", headers=admin_headers)
    assert listed_blocks.status_code == 200
    assert any(b["id"] == block_id for b in listed_blocks.json())
    assert client.post(
        "/api/admin/blocked-emails",
        json={"email_pattern": "SPAM@EXAMPLE.COM", "match_type": "EXACT"},
        headers=admin_headers,
    ).status_code == 409
    assert client.delete("/api/admin/blocked-emails/999999", headers=admin_headers).status_code == 404
    assert client.delete(f"/api/admin/blocked-emails/{block_id}", headers=admin_headers).status_code == 200


def test_services_router_handles_unknown_slug_and_readiness_missing_keys(client, monkeypatch, tmp_path):
    from app.routers import services as svc_router
    from app.ai_modules.ssh_terminal import session_mgr

    # Test _read_env_value fallback reading from ENV_FILE
    env_file = tmp_path / ".env"
    env_file.write_text("# comment\n\nTEST_CUSTOM_KEY='quoted_val'\n", encoding="utf-8")
    monkeypatch.delenv("TEST_CUSTOM_KEY", raising=False)
    monkeypatch.delenv("TEST_MISSING_KEY", raising=False)
    monkeypatch.setattr(svc_router, "ENV_FILE", env_file)
    assert svc_router._read_env_value("TEST_CUSTOM_KEY") == "quoted_val"
    assert svc_router._read_env_value("TEST_MISSING_KEY") == ""

    _, headers = _register_and_login(client, "svc_sec_u")
    assert client.get("/api/services/nonexistent-slug", headers=headers).status_code == 404

    fake_settings = svc_router.get_settings().model_copy(
        update={
            "OPENAI_MOCK_MODE": False,
            "OPENAI_API_KEY": "",
            "NVIDIA_API_KEY": "",
            "CUSTOM_AI_BASE_URL": "",
            "KAKAO_REST_API_KEY": "",
        }
    )
    monkeypatch.setattr(svc_router, "get_settings", lambda: fake_settings)
    monkeypatch.setattr(svc_router, "_read_env_value", lambda _k: "")
    monkeypatch.setattr(session_mgr, "is_paramiko_available", lambda: False)

    # 1) OpenAI provider missing key + external keys + paramiko
    res_openai = client.get("/api/services/readiness", headers=headers)
    assert res_openai.status_code == 200
    svcs = res_openai.json()["services"]
    assert any(i["code"] == "missing_openai_key" for i in svcs.get("app-01", []))
    assert any(i["code"] == "missing_stock_external_keys" for i in svcs.get("app-03", []))
    assert any(i["code"] == "missing_kakao_key" for i in svcs.get("app-05", []))
    assert any(i["code"] == "missing_paramiko" for i in svcs.get("app-19", []))

    # 2) NVIDIA provider missing key
    monkeypatch.setattr(
        svc_router,
        "build_active_ai_config",
        lambda *_a, **_kw: SimpleNamespace(provider="nvidia", custom_base_url=""),
    )
    res_nv = client.get("/api/services/readiness", headers=headers)
    assert any(i["code"] == "missing_nvidia_key" for i in res_nv.json()["services"].get("app-01", []))

    # 3) Custom provider missing base_url
    monkeypatch.setattr(
        svc_router,
        "build_active_ai_config",
        lambda *_a, **_kw: SimpleNamespace(provider="custom", custom_base_url=""),
    )
    res_custom = client.get("/api/services/readiness", headers=headers)
    assert any(i["code"] == "missing_custom_base_url" for i in res_custom.json()["services"].get("app-01", []))


def test_usage_router_validation_and_session_lifecycle(client):
    _, headers_a = _register_and_login(client, "usage_u_a")
    _, headers_b = _register_and_login(client, "usage_u_b")

    assert client.post("/api/usage/start", json={}, headers=headers_a).status_code == 422
    assert client.post("/api/usage/start", json={"service_id": 999999}, headers=headers_a).status_code == 404
    assert client.post("/api/usage/start", json={"slug": "no-such-app"}, headers=headers_a).status_code == 404

    svc = client.get("/api/services/app-01", headers=headers_a).json()
    started = client.post("/api/usage/start", json={"service_id": svc["id"]}, headers=headers_a)
    assert started.status_code == 200
    sid = started.json()["session_id"]

    # Another user cannot heartbeat/end user A's session
    assert client.post("/api/usage/heartbeat", json={"session_id": sid}, headers=headers_b).status_code == 404
    assert client.post("/api/usage/end", json={"session_id": sid}, headers=headers_b).status_code == 404

    hb = client.post("/api/usage/heartbeat", json={"session_id": sid}, headers=headers_a)
    assert hb.status_code == 200
    ended = client.post("/api/usage/end", json={"session_id": sid}, headers=headers_a)
    assert ended.status_code == 200
    assert ended.json()["status"] == "CLOSED"
