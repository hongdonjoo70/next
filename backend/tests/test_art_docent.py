import base64

from app.core.config import get_settings


def _register_and_login(client, username: str) -> dict[str, str]:
    res = client.post(
        "/api/auth/register",
        json={
            "username": username,
            "name": "도슨트유저",
            "email": f"{username}@example.com",
            "password": "Password!123",
        },
    )
    assert res.status_code == 201
    login = client.post(
        "/api/auth/login",
        json={"username": username, "password": "Password!123"},
    )
    assert login.status_code == 200
    return {"Authorization": f"Bearer {login.json()['access_token']}"}


def test_art_docent_lists_10_masterpieces_and_switches_vision_models_by_provider(client):
    headers = _register_and_login(client, "docent_models_user")
    settings = get_settings()

    # 1) List 10 downloaded famous paintings (default provider = openai -> OpenAI default model)
    list_res = client.post(
        "/api/ai-apps/app-02/run",
        json={"action": "list_artworks"},
        headers=headers,
    )
    assert list_res.status_code == 200
    result = list_res.json()["result"]
    assert len(result["artworks"]) == 10
    assert all(a["file_available"] is True for a in result["artworks"])
    assert result["provider"] == "openai"
    assert result["vision_model"] == settings.OPENAI_DEFAULT_MODEL

    # 2) Explain a masterpiece with OpenAI -> uses OpenAI default model
    exp_openai = client.post(
        "/api/ai-apps/app-02/run",
        json={
            "action": "explain_image",
            "artwork_id": "starry-night",
            "style": "docent",
            "question": "밤하늘 소용돌이 표현의 의미는?",
        },
        headers=headers,
    )
    assert exp_openai.status_code == 200
    r_openai = exp_openai.json()["result"]
    assert r_openai["provider"] == "openai"
    assert r_openai["vision_model"] == settings.OPENAI_DEFAULT_MODEL
    assert r_openai["artwork"]["title_ko"] == "별이 빛나는 밤"
    assert len(r_openai["sections"]) >= 4
    assert "밤하늘 소용돌이" in r_openai["explanation"]

    # 3) Switch provider to NVIDIA -> uses google/paligemma (NVIDIA VLM endpoint)
    sw_nv = client.put(
        "/api/ai-settings/me",
        json={
            "provider": "nvidia",
            "model": "meta/llama-3.1-70b-instruct",
            "temperature": 0.5,
        },
        headers=headers,
    )
    assert sw_nv.status_code == 200
    nv_specs = {
        s["service_key"]: {sl["slot_key"]: sl["effective_model"] for sl in s["slots"]}
        for s in sw_nv.json()["service_specs"]
    }
    assert nv_specs["app-02"]["vision"] == "google/paligemma"

    exp_nv = client.post(
        "/api/ai-apps/app-02/run",
        json={"action": "explain_image", "artwork_id": "mona-lisa", "style": "easy"},
        headers=headers,
    )
    assert exp_nv.status_code == 200
    r_nv = exp_nv.json()["result"]
    assert r_nv["provider"] == "nvidia"
    assert r_nv["vision_model"] == "google/paligemma"
    assert r_nv["artwork"]["title_ko"] == "모나리자"

    # 4) Switch provider to Custom -> uses qwen3-vl-32b
    sw_custom = client.put(
        "/api/ai-settings/me",
        json={
            "provider": "custom",
            "model": "llama3.2",
            "custom_base_url": "http://localhost:11434/v1",
            "temperature": 0.5,
        },
        headers=headers,
    )
    assert sw_custom.status_code == 200

    exp_custom = client.post(
        "/api/ai-apps/app-02/run",
        json={"action": "explain_image", "artwork_id": "great-wave", "style": "expert"},
        headers=headers,
    )
    assert exp_custom.status_code == 200
    r_custom = exp_custom.json()["result"]
    assert r_custom["provider"] == "custom"
    assert r_custom["vision_model"] == "qwen3-vl-32b"
    assert r_custom["artwork"]["title_ko"] == "가나가와 해변의 높은 파도 아래"


def test_art_docent_custom_image_upload_and_validation(client):
    headers = _register_and_login(client, "docent_upload_user")

    # 1x1 valid PNG data URI
    tiny_png = base64.b64encode(
        b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
        b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc`\x00\x00\x00"
        b"\x02\x00\x01H\xaf\xa4q\x00\x00\x00\x00IEND\xaeB`\x82"
    ).decode("ascii")

    res = client.post(
        "/api/ai-apps/app-02/run",
        json={
            "action": "explain_image",
            "image_data_url": f"data:image/png;base64,{tiny_png}",
            "custom_title": "내가 그린 풍경화",
            "style": "story",
        },
        headers=headers,
    )
    assert res.status_code == 200
    data = res.json()["result"]
    assert data["custom_title"] == "내가 그린 풍경화"
    assert "내가 그린 풍경화" in data["explanation"]

    # Invalid artwork_id -> 404
    bad_art = client.post(
        "/api/ai-apps/app-02/run",
        json={"action": "explain_image", "artwork_id": "non-existent"},
        headers=headers,
    )
    assert bad_art.status_code == 404

    # Invalid image payload -> 400
    bad_img = client.post(
        "/api/ai-apps/app-02/run",
        json={"action": "explain_image", "image_data_url": "not-an-image"},
        headers=headers,
    )
    assert bad_img.status_code == 400
