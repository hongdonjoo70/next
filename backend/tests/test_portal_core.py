from datetime import datetime, timedelta, timezone
import pytest
from pydantic import ValidationError

from app.core.config import Settings
from app.db.database import SessionLocal
from app.models.usage import ServiceUsageLog, UserServiceStat


def _auth_header(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _register_and_login(client, username: str, name: str, email: str, password: str = "Pass!1234"):
    reg = client.post(
        "/api/auth/register",
        json={"username": username, "name": name, "email": email, "password": password},
    )
    assert reg.status_code == 201, reg.text
    login = client.post(
        "/api/auth/login",
        json={"username": username, "password": password},
    )
    assert login.status_code == 200, login.text
    return login.json()["access_token"], login.json()["user"]


def test_config_rejects_placeholder_secrets():
    with pytest.raises(ValidationError):
        Settings(
            _env_file=None,
            OPENAI_API_KEY="sk-your-openai-api-key-here",
            JWT_SECRET_KEY="valid-secret",
            ADMIN_PASSWORD="valid-password",
        )
    with pytest.raises(ValidationError):
        Settings(
            _env_file=None,
            OPENAI_API_KEY="sk-valid",
            JWT_SECRET_KEY="valid-secret",
            ADMIN_PASSWORD="change-this-strong-admin-password",
        )


def test_unauthenticated_access_blocked(client):
    assert client.get("/api/services/dashboard").status_code == 401
    assert client.get("/api/auth/me").status_code == 401
    assert client.post("/api/usage/start", json={"service_id": 1}).status_code == 401
    assert client.get("/api/admin/users").status_code == 401


def test_registration_duplicate_email_and_blocklist(client):
    # Admin login
    admin_login = client.post(
        "/api/auth/login",
        json={"username": "admin", "password": "PytestAdmin!123"},
    )
    assert admin_login.status_code == 200
    admin_token = admin_login.json()["access_token"]

    # Register user 1
    token1, _ = _register_and_login(client, "user1", "홍길동", "Hong@Example.com")

    # Regular user cannot access admin routes
    assert client.get("/api/admin/users", headers=_auth_header(token1)).status_code == 403

    # Duplicate email with different case and different username -> 409
    dup_email = client.post(
        "/api/auth/register",
        json={
            "username": "user2",
            "name": "김철수",
            "email": "hong@example.com",
            "password": "Pass!1234",
        },
    )
    assert dup_email.status_code == 409

    # Block exact email & domain
    b1 = client.post(
        "/api/admin/blocked-emails",
        headers=_auth_header(admin_token),
        json={"email_pattern": "bad@spam.com", "match_type": "EXACT", "reason": "abuse"},
    )
    assert b1.status_code == 201
    b2 = client.post(
        "/api/admin/blocked-emails",
        headers=_auth_header(admin_token),
        json={"email_pattern": "@temp-mail.org", "match_type": "DOMAIN", "reason": "disposable"},
    )
    assert b2.status_code == 201

    # Blocked exact email rejected with 403
    r_bad = client.post(
        "/api/auth/register",
        json={"username": "baduser", "name": "Bad", "email": "BAD@spam.com", "password": "Pass!1234"},
    )
    assert r_bad.status_code == 403

    # Blocked domain rejected with 403
    r_dom = client.post(
        "/api/auth/register",
        json={"username": "domuser", "name": "Dom", "email": "anyone@temp-mail.org", "password": "Pass!1234"},
    )
    assert r_dom.status_code == 403

    # Unblock and verify registration succeeds
    del_res = client.delete(
        f"/api/admin/blocked-emails/{b1.json()['id']}",
        headers=_auth_header(admin_token),
    )
    assert del_res.status_code == 200
    r_ok = client.post(
        "/api/auth/register",
        json={"username": "baduser", "name": "OkNow", "email": "bad@spam.com", "password": "Pass!1234"},
    )
    assert r_ok.status_code == 201


def test_admin_user_update_delete_and_cascade(client):
    admin_login = client.post(
        "/api/auth/login",
        json={"username": "admin", "password": "PytestAdmin!123"},
    )
    admin_token = admin_login.json()["access_token"]
    admin_id = admin_login.json()["user"]["id"]

    u1_token, u1 = _register_and_login(client, "u1", "유저1", "u1@example.com")
    _, u2 = _register_and_login(client, "u2", "유저2", "u2@example.com")

    # Duplicate email update -> 409
    bad_patch = client.patch(
        f"/api/admin/users/{u1['id']}",
        headers=_auth_header(admin_token),
        json={"email": "u2@example.com"},
    )
    assert bad_patch.status_code == 409

    # Valid update
    ok_patch = client.patch(
        f"/api/admin/users/{u1['id']}",
        headers=_auth_header(admin_token),
        json={"name": "변경된유저1", "email": "u1_new@example.com"},
    )
    assert ok_patch.status_code == 200
    assert ok_patch.json()["name"] == "변경된유저1"
    assert ok_patch.json()["email"] == "u1_new@example.com"

    # Record usage for u1
    dash = client.get("/api/services/dashboard", headers=_auth_header(u1_token)).json()
    svc_id = dash["all_services"][0]["id"]
    start_res = client.post(
        "/api/usage/start",
        headers=_auth_header(u1_token),
        json={"service_id": svc_id},
    )
    assert start_res.status_code == 200

    # Admin cannot delete self
    assert (
        client.delete(f"/api/admin/users/{admin_id}", headers=_auth_header(admin_token)).status_code
        == 400
    )

    # Delete u1 -> invalidates u1 token & cascades usage records
    del_u1 = client.delete(f"/api/admin/users/{u1['id']}", headers=_auth_header(admin_token))
    assert del_u1.status_code == 200

    assert client.get("/api/auth/me", headers=_auth_header(u1_token)).status_code == 401
    db = SessionLocal()
    try:
        assert db.query(ServiceUsageLog).filter(ServiceUsageLog.user_id == u1["id"]).count() == 0
        assert db.query(UserServiceStat).filter(UserServiceStat.user_id == u1["id"]).count() == 0
    finally:
        db.close()


def test_usage_tracking_and_recommendations(client):
    token_a, user_a = _register_and_login(client, "usera", "유저A", "a@example.com")
    token_b, user_b = _register_and_login(client, "userb", "유저B", "b@example.com")

    dash = client.get("/api/services/dashboard", headers=_auth_header(token_a)).json()
    assert len(dash["personal_top3"]) == 3
    assert len(dash["global_top3"]) == 3
    assert len(dash["all_services"]) >= 8
    assert all(item["is_fallback"] for item in dash["personal_top3"])

    svcs = {s["slug"]: s["id"] for s in dash["all_services"]}

    # User A uses app-05, app-06, app-07 heavily
    for slug in ["app-05", "app-05", "app-06", "app-07"]:
        res = client.post(
            "/api/usage/start",
            headers=_auth_header(token_a),
            json={"service_id": svcs[slug]},
        )
        sid = res.json()["session_id"]
        # Simulate 30s elapsed in DB to test duration scoring deterministically
        db = SessionLocal()
        try:
            log = db.query(ServiceUsageLog).filter(ServiceUsageLog.id == sid).first()
            log.clicked_at = datetime.now(timezone.utc) - timedelta(seconds=30)
            db.commit()
        finally:
            db.close()
        end_res = client.post(
            "/api/usage/end",
            headers=_auth_header(token_a),
            json={"session_id": sid},
        )
        assert end_res.status_code == 200
        assert end_res.json()["duration_seconds"] >= 30
        assert end_res.json()["status"] == "CLOSED"

    # User B only uses app-02
    res_b = client.post(
        "/api/usage/start",
        headers=_auth_header(token_b),
        json={"service_id": svcs["app-02"]},
    )
    sid_b = res_b.json()["session_id"]
    client.post("/api/usage/end", headers=_auth_header(token_b), json={"session_id": sid_b})

    dash_b = client.get("/api/services/dashboard", headers=_auth_header(token_b)).json()
    assert dash_b["personal_top3"][0]["slug"] == "app-02"
    assert dash_b["personal_top3"][0]["is_fallback"] is False
    assert dash_b["global_top3"][0]["slug"] == "app-05"

    all_by_slug = {s["slug"]: s for s in dash_b["all_services"]}
    assert all_by_slug["app-02"]["my_clicks"] == 1
    assert all_by_slug["app-05"]["my_clicks"] == 0
    assert all_by_slug["app-05"]["total_clicks"] == 2
    assert all_by_slug["app-05"]["total_duration_seconds"] >= 60


def test_registered_services_hide_service_number_while_placeholders_keep_it(client):
    from app.db.seed import seed_initial_data
    from app.models.service import AIService

    token, _ = _register_and_login(client, "svc_name_user", "이름체크", "svc_name@example.com")
    headers = _auth_header(token)

    dash = client.get("/api/services/dashboard", headers=headers).json()
    by_slug = {svc["slug"]: svc["name"] for svc in dash["all_services"]}
    cats_by_slug = {svc["slug"]: svc["categories"] for svc in dash["all_services"]}

    # Registered services must NOT display "AI Service NN" or leading "AI " prefix
    assert by_slug["app-01"] == "스토리북 스튜디오"
    assert by_slug["app-02"] == "그림·명화 해설 도슨트"
    assert by_slug["app-03"] == "주식 정보 30초 체크"
    assert by_slug["app-04"] == "기술 면접 모의 코치"
    assert by_slug["app-05"] == "스마트 일정 스케줄러"
    assert by_slug["app-06"] == "오늘의 쉼표"
    assert by_slug["app-07"] == "몬스터 디펜스"
    assert by_slug["app-08"] == "초원의 개구리"
    assert by_slug["app-09"] == "그림일기"
    assert by_slug["app-10"] == "독서 토론"
    assert by_slug["app-12"] == "역량 게임 연습장"
    assert dash["category_order"] == ["그림", "게임", "주식", "일상생활", "역량강화"]
    assert "그림" in cats_by_slug["app-09"] and "일상생활" in cats_by_slug["app-09"]
    assert cats_by_slug["app-04"] == ["역량강화"]
    assert cats_by_slug["app-10"] == ["역량강화"]
    assert cats_by_slug["app-11"] == ["역량강화"]
    assert cats_by_slug["app-01"] == ["그림"]
    assert cats_by_slug["app-02"] == ["그림"]
    assert cats_by_slug["app-03"] == ["주식"]
    assert cats_by_slug["app-06"] == ["일상생활"]
    assert "게임" in cats_by_slug["app-07"] and "게임" in cats_by_slug["app-08"]
    assert cats_by_slug["app-12"] == ["게임", "역량강화"]
    assert "일상생활" in cats_by_slug["app-05"]

    # Dynamic '기타' rule: only included when an active service belongs to no other category
    from app.db.seed import build_visible_category_order

    assert build_visible_category_order([["그림"], ["역량강화"]]) == [
        "그림",
        "게임",
        "주식",
        "일상생활",
        "역량강화",
    ]
    assert build_visible_category_order([["그림"], ["기타"]]) == [
        "그림",
        "게임",
        "주식",
        "일상생활",
        "역량강화",
        "기타",
    ]
    for slug in ("app-01", "app-02", "app-03", "app-04", "app-05", "app-06", "app-07", "app-08", "app-09"):
        assert "AI" not in by_slug[slug]
        detail = client.get(f"/api/services/{slug}", headers=headers).json()
        assert detail["name"] == by_slug[slug]
        assert detail["categories"] == cats_by_slug[slug]

    # Model settings service_specs also omit "AI " prefix for registered services
    ai_settings = client.get("/api/ai-settings/me", headers=headers).json()
    specs_by_key = {s["service_key"]: s["service_name"] for s in ai_settings["service_specs"]}
    assert specs_by_key["app-01"] == "스토리북 스튜디오"
    assert specs_by_key["app-02"] == "그림·명화 해설 도슨트"
    assert specs_by_key["app-03"] == "주식 정보 30초 체크"
    assert specs_by_key["app-04"] == "기술 면접 모의 코치"
    assert specs_by_key["app-05"] == "스마트 일정 스케줄러"
    assert specs_by_key["app-06"] == "오늘의 쉼표"
    assert specs_by_key["app-07"] == "몬스터 디펜스"
    assert specs_by_key["app-08"] == "초원의 개구리"
    assert specs_by_key["app-09"] == "그림일기"
    assert specs_by_key["app-10"] == "독서 토론"
    assert specs_by_key["assistant"] == "비서 챗봇"

    # Simulate legacy DB rows -> seed migrates cleanly
    db = SessionLocal()
    try:
        for slug, legacy, legacy_icon in (
            ("app-01", "AI Service 01 · AI 스토리북 스튜디오", "BookOpen"),
            ("app-02", "AI Service 02 · AI 그림·명화 해설 도슨트", "Image"),
            ("app-03", "AI Service 03 · 주식 정보 30초 체크", "BarChart"),
            ("app-05", "AI 스마트 일정 스케줄러", "Calendar"),
            ("app-07", "몬스터 디펜스", "Layers"),
            ("app-08", "초원의 개구리", "Sparkles"),
            ("app-09", "AI 그림일기", "BookOpen"),
        ):
            row = db.query(AIService).filter(AIService.slug == slug).first()
            row.name = legacy
            row.icon_key = legacy_icon
        db.commit()
        seed_initial_data(db)
    finally:
        db.close()

    dash_after = client.get("/api/services/dashboard", headers=headers).json()
    by_slug_after = {svc["slug"]: svc["name"] for svc in dash_after["all_services"]}
    assert by_slug_after["app-01"] == "스토리북 스튜디오"
    assert by_slug_after["app-02"] == "그림·명화 해설 도슨트"
    assert by_slug_after["app-03"] == "주식 정보 30초 체크"
    assert by_slug_after["app-04"] == "기술 면접 모의 코치"
    assert by_slug_after["app-05"] == "스마트 일정 스케줄러"
    assert by_slug_after["app-06"] == "오늘의 쉼표"
    assert by_slug_after["app-07"] == "몬스터 디펜스"
    assert by_slug_after["app-08"] == "초원의 개구리"
    assert by_slug_after["app-09"] == "그림일기"
