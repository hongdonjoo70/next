"""프랑스어(app-13)·일본어(app-14)·스페인어(app-15) 공부: 영어 공부(app-11)와 같은 장소·상황·그림, 대화 언어만 다름."""

import pytest

from app.ai_modules.english_study.db import reset_english_study_engine
from app.db.seed import get_service_categories

LANG_APPS = [
    ("app-13", "fr", "프랑스어", "Bonjour"),
    ("app-14", "ja", "일본어", "いらっしゃいませ"),
    ("app-15", "es", "스페인어", "Hola"),
]


def _register_and_login(client, username: str) -> dict[str, str]:
    res = client.post(
        "/api/auth/register",
        json={
            "username": username,
            "name": "언어학습자",
            "email": f"{username}@example.com",
            "password": "Password!123",
        },
    )
    assert res.status_code == 201
    login = client.post("/api/auth/login", json={"username": username, "password": "Password!123"})
    assert login.status_code == 200
    return {"Authorization": f"Bearer {login.json()['access_token']}"}


@pytest.fixture
def isolated_review_dbs(tmp_path, monkeypatch):
    for env in (
        "ENGLISH_STUDY_DATABASE_URL",
        "FRENCH_STUDY_DATABASE_URL",
        "JAPANESE_STUDY_DATABASE_URL",
        "SPANISH_STUDY_DATABASE_URL",
    ):
        monkeypatch.setenv(env, f"sqlite:///{(tmp_path / (env.lower() + '.db')).as_posix()}")
    reset_english_study_engine()
    yield
    reset_english_study_engine()


def test_language_study_services_are_in_capability_category():
    for slug, _, _, _ in LANG_APPS:
        assert "역량강화" in get_service_categories(slug)


def test_language_study_init_shares_english_locations_and_situations(client):
    headers = _register_and_login(client, "lang_init_user")
    en = client.post("/api/ai-apps/app-11/run", json={"action": "init"}, headers=headers).json()["result"]
    en_situation_ids = [[s["id"] for s in loc["situations"]] for loc in en["locations"]]

    for slug, code, name_ko, _ in LANG_APPS:
        res = client.post(f"/api/ai-apps/{slug}/run", json={"action": "init"}, headers=headers)
        assert res.status_code == 200
        data = res.json()["result"]
        assert data["language"]["code"] == code
        assert data["language"]["name_ko"] == name_ko
        assert [loc["id"] for loc in data["locations"]] == [loc["id"] for loc in en["locations"]]
        assert [[s["id"] for s in loc["situations"]] for loc in data["locations"]] == en_situation_ids
        airport_date = next(
            s for s in data["locations"][0]["situations"] if s["id"] == "airport_6"
        )
        assert f"{name_ko}로" in airport_date["description_ko"]
        assert "영어" not in airport_date["description_ko"]


def test_language_study_roleplay_uses_target_language_and_same_scene(client, isolated_review_dbs):
    headers = _register_and_login(client, "lang_chat_user")
    situation = {
        "id": "restaurant_2",
        "title_ko": "시그니처 메뉴 추천받기",
        "title_en": "Asking for menu recommendations",
        "partner_role": "Restaurant Server",
    }
    en_started = client.post(
        "/api/ai-apps/app-11/run",
        json={"action": "start_conversation", "location_id": "restaurant", "situation": situation},
        headers=headers,
    ).json()["result"]

    for slug, _, name_ko, greeting in LANG_APPS:
        started = client.post(
            f"/api/ai-apps/{slug}/run",
            json={"action": "start_conversation", "location_id": "restaurant", "situation": situation},
            headers=headers,
        )
        assert started.status_code == 200
        st = started.json()["result"]
        assert st["preset_scene_url"] == en_started["preset_scene_url"]
        assert greeting in st["opening_message"]["text"]
        assert st["recommended_expressions"]

        sent = client.post(
            f"/api/ai-apps/{slug}/run",
            json={
                "action": "send_message",
                "location": st["location"],
                "situation": st["situation"],
                "history": [st["opening_message"]],
                "message": "스테이크 주세요",
            },
            headers=headers,
        ).json()["result"]
        assert sent["feedback"]["is_natural"] is False
        assert name_ko in sent["feedback"]["detected_issue_ko"]
        assert sent["review_saved"] is True
        assert sent["review_count_7d"] == 1

    # 영어 복습 노트와 각 언어 복습 노트는 서로 분리되어 저장됩니다.
    en_review = client.post(
        "/api/ai-apps/app-11/run", json={"action": "get_review_items"}, headers=headers
    ).json()["result"]
    assert en_review["count"] == 0
    for slug, _, _, _ in LANG_APPS:
        rev = client.post(
            f"/api/ai-apps/{slug}/run", json={"action": "get_review_items"}, headers=headers
        ).json()["result"]
        assert rev["count"] == 1
        assert rev["items"][0]["user_sentence"] == "스테이크 주세요"


@pytest.mark.parametrize("slug", ["app-11", "app-13", "app-14", "app-15"])
def test_new_scene_situations_are_auto_drawn_in_curated_art_style(client, slug):
    headers = _register_and_login(client, f"scene_{slug.replace('-', '')}")

    preset = client.post(
        f"/api/ai-apps/{slug}/run",
        json={
            "action": "start_conversation",
            "location_id": "airport",
            "situation": {"id": "airport_1", "title_ko": "체크인", "title_en": "Checking in", "partner_role": "Agent"},
        },
        headers=headers,
    ).json()["result"]
    assert preset["requires_ai_scene_image"] is False  # curated picture

    generated = client.post(
        f"/api/ai-apps/{slug}/run",
        json={"action": "generate_situations", "location_id": "airport"},
        headers=headers,
    ).json()["result"]["situations"]
    custom_sit = {
        "id": "user_1700000000000",
        "title_ko": "공항 라운지 이용 문의",
        "title_en": "Asking about lounge access",
        "partner_role": "Lounge Receptionist",
        "is_custom_situation": True,
    }
    for sit in (generated[0], custom_sit):
        started = client.post(
            f"/api/ai-apps/{slug}/run",
            json={"action": "start_conversation", "location_id": "airport", "situation": sit},
            headers=headers,
        ).json()["result"]
        assert started["requires_ai_scene_image"] is True
        assert started["preset_scene_url"].startswith("/english-scenes/")  # fallback picture

        img = client.post(
            f"/api/ai-apps/{slug}/run",
            json={"action": "generate_scene_image", "location": started["location"], "situation": started["situation"]},
            headers=headers,
        ).json()["result"]
        assert img["image_url"]
        assert "webtoon style" in img["image_prompt"]
        assert "no written text of any language" in img["image_prompt"]
        assert "16:9" in img["image_prompt"]
        assert sit["title_en"] in img["image_prompt"]


def test_scene_image_size_is_landscape_like_curated_pictures():
    from app.ai_modules.english_study.handler import SCENE_DISPLAY_ASPECT
    from app.core.openai_client import fit_image_size_to_display

    assert fit_image_size_to_display("openai", *SCENE_DISPLAY_ASPECT) == "1536x1024"
    assert fit_image_size_to_display("nvidia", *SCENE_DISPLAY_ASPECT) == "1344x768"
