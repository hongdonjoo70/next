from datetime import datetime, timedelta, timezone

from app.ai_modules.english_study.db import (
    EnglishReviewNote,
    get_english_study_session,
    reset_english_study_engine,
)
from app.core.service_model_specs import resolve_default_slot_model


def _register_and_login(client, username: str) -> dict[str, str]:
    res = client.post(
        "/api/auth/register",
        json={
            "username": username,
            "name": "영어학습자",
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


def test_english_study_default_models_match_reading_club_and_picture_diary_across_providers():
    for provider in ("openai", "nvidia", "custom"):
        # Chat text model defaults match 독서 토론 (app-10)
        assert resolve_default_slot_model("app-11", "text", provider) == resolve_default_slot_model(
            "app-10", "text", provider
        )
        # Scene image model defaults match 그림일기 (app-09)
        assert resolve_default_slot_model("app-11", "image", provider) == resolve_default_slot_model(
            "app-09", "image", provider
        )


def test_english_study_init_has_22_locations_and_6_situations_with_date_each(client):
    headers = _register_and_login(client, "eng_init_user")
    res = client.post("/api/ai-apps/app-11/run", json={"action": "init"}, headers=headers)
    assert res.status_code == 200
    data = res.json()["result"]

    expected_locations = [
        "공항",
        "버스정류장",
        "택시정류장",
        "길 물어보기",
        "관광지",
        "식당",
        "술집",
        "호텔",
        "버스",
        "택시",
        "비행기",
        "놀이동산",
        "영화관",
        "체육관",
        "공원",
        "마트",
        "백화점",
        "병원",
        "약국",
        "렌트카",
        "부동산",
        "사용자 지정",
    ]
    locations = data["locations"]
    assert [loc["name_ko"] for loc in locations] == expected_locations
    assert all(len(loc["situations"]) == 6 for loc in locations)
    assert all(
        any("데이트" in s["title_ko"] for s in loc["situations"])
        for loc in locations
    )
    assert data["learner_name"] == "영어학습자"

    # Active default text model matches app-10 (독서 토론) and default image model matches app-09 (그림일기)
    rc_init = client.post("/api/ai-apps/app-10/run", json={"action": "init"}, headers=headers).json()["result"]
    assert data["provider"] == rc_init["provider"]
    assert data["model"] == rc_init["model"]
    assert data["image_model"] == resolve_default_slot_model("app-09", "image", data["image_provider"])


def test_english_study_generate_situations_and_roleplay_with_natural_examples(client):
    headers = _register_and_login(client, "eng_chat_user")

    # 1) Generate AI additional situations for a custom location
    gen = client.post(
        "/api/ai-apps/app-11/run",
        json={
            "action": "generate_situations",
            "location_id": "custom",
            "custom_location_name": "도서관",
            "existing_titles": [],
            "user_hint": "책 대출",
        },
        headers=headers,
    )
    assert gen.status_code == 200
    gen_res = gen.json()["result"]
    assert gen_res["location_name_ko"] == "도서관"
    assert len(gen_res["situations"]) >= 3
    assert all(s.get("is_ai_generated") is True for s in gen_res["situations"])

    # 2) Start conversation at Airport
    started = client.post(
        "/api/ai-apps/app-11/run",
        json={
            "action": "start_conversation",
            "location_id": "airport",
            "situation": {
                "title_ko": "체크인·수하물 위탁 및 좌석 변경 요청",
                "title_en": "Checking in and requesting a window seat",
                "partner_role": "Airline Check-in Agent",
            },
            "difficulty": "intermediate",
        },
        headers=headers,
    )
    assert started.status_code == 200
    s_data = started.json()["result"]
    assert s_data["opening_message"]["text"]
    assert "영어학습자" in s_data["opening_message"]["text"]
    assert s_data["preset_scene_url"] == "/english-scenes/airport_checkin.jpg"
    assert s_data["requires_ai_scene_image"] is False

    # Check situation-specific curated photo resolution (e.g. airport_2 immigration)
    imm = client.post(
        "/api/ai-apps/app-11/run",
        json={
            "action": "start_conversation",
            "location_id": "airport",
            "situation": {
                "id": "airport_2",
                "title_ko": "입국 심사 질문 답변하기",
                "title_en": "Answering immigration officer questions",
                "partner_role": "Immigration Officer",
            },
            "difficulty": "intermediate",
        },
        headers=headers,
    )
    assert imm.status_code == 200
    assert imm.json()["result"]["preset_scene_url"] == "/english-scenes/airport_immigration.jpg"

    # Check pub_bar curated scenes (smalltalk & payment)
    pub_talk = client.post(
        "/api/ai-apps/app-11/run",
        json={
            "action": "start_conversation",
            "location_id": "pub_bar",
            "situation": {
                "id": "pub_bar_4",
                "title_ko": "옆자리 현지인과 스몰토크 나누기",
                "title_en": "Making friendly small talk with a local",
                "partner_role": "Friendly Local at the Bar",
            },
            "difficulty": "intermediate",
        },
        headers=headers,
    )
    assert pub_talk.status_code == 200
    assert pub_talk.json()["result"]["preset_scene_url"] == "/english-scenes/pub_bar_smalltalk.jpg"

    pub_pay = client.post(
        "/api/ai-apps/app-11/run",
        json={
            "action": "start_conversation",
            "location_id": "pub_bar",
            "situation": {
                "id": "pub_bar_5",
                "title_ko": "탭 열어두기 및 계산 마무리",
                "title_en": "Opening a bar tab and closing out",
                "partner_role": "Bartender",
            },
            "difficulty": "intermediate",
        },
        headers=headers,
    )
    assert pub_pay.status_code == 200
    assert pub_pay.json()["result"]["preset_scene_url"] == "/english-scenes/pub_bar_payment.jpg"

    # Check movie_theater scenes (tickets, snacks, auditorium)
    mv_snack = client.post(
        "/api/ai-apps/app-11/run",
        json={
            "action": "start_conversation",
            "location_id": "movie_theater",
            "situation": {
                "id": "movie_theater_2",
                "title_ko": "매점에서 팝콘·음료 콤보 주문 및 사이즈·버터·리필 문의하기",
                "title_en": "Ordering a popcorn and drink combo",
                "partner_role": "Concession Stand Staff",
            },
            "difficulty": "intermediate",
        },
        headers=headers,
    )
    assert mv_snack.status_code == 200
    assert mv_snack.json()["result"]["preset_scene_url"] == "/english-scenes/movie_theater_snacks.jpg"

    # Check gym scenes (frontdesk, workout, studio)
    gym_studio = client.post(
        "/api/ai-apps/app-11/run",
        json={
            "action": "start_conversation",
            "location_id": "gym",
            "situation": {
                "id": "gym_4",
                "title_ko": "그룹 수업(요가·필라테스·스피닝) 시간표 확인 및 체험 예약하기",
                "title_en": "Checking group fitness class schedules and booking a trial session",
                "partner_role": "Fitness Class Instructor",
            },
            "difficulty": "intermediate",
        },
        headers=headers,
    )
    assert gym_studio.status_code == 200
    assert gym_studio.json()["result"]["preset_scene_url"] == "/english-scenes/gym_studio.jpg"

    # Check park & supermarket scenes
    park_rent = client.post(
        "/api/ai-apps/app-11/run",
        json={
            "action": "start_conversation",
            "location_id": "park",
            "situation": {
                "id": "park_2",
                "title_ko": "자전거·피크닉 돗자리 대여소에서 요금과 반납 시간 문의하기",
                "title_en": "Renting a bike or picnic mat",
                "partner_role": "Park Rental Shop Staff",
            },
            "difficulty": "intermediate",
        },
        headers=headers,
    )
    assert park_rent.status_code == 200
    assert park_rent.json()["result"]["preset_scene_url"] == "/english-scenes/park_rental.jpg"

    mart_pay = client.post(
        "/api/ai-apps/app-11/run",
        json={
            "action": "start_conversation",
            "location_id": "supermarket",
            "situation": {
                "id": "supermarket_4",
                "title_ko": "계산대·셀프 계산대에서 봉투 요청, 결제 및 영수증 확인하기",
                "title_en": "Checking out and paying by card",
                "partner_role": "Supermarket Cashier",
            },
            "difficulty": "intermediate",
        },
        headers=headers,
    )
    assert mart_pay.status_code == 200
    assert mart_pay.json()["result"]["preset_scene_url"] == "/english-scenes/supermarket_checkout.jpg"

    # Check department_store date scene
    dept_date = client.post(
        "/api/ai-apps/app-11/run",
        json={
            "action": "start_conversation",
            "location_id": "department_store",
            "situation": {
                "id": "department_store_6",
                "title_ko": "💕 이성친구와 백화점 데이트: 서로 어울리는 옷·선물 골라주며 쇼핑하기",
                "title_en": "Shopping date at the department store",
                "partner_role": "Date Partner",
            },
            "difficulty": "intermediate",
        },
        headers=headers,
    )
    assert dept_date.status_code == 200
    assert dept_date.json()["result"]["preset_scene_url"] == "/english-scenes/department_store_date.jpg"

    # Check restaurant & movie_theater dedicated date scenes
    rest_date = client.post(
        "/api/ai-apps/app-11/run",
        json={
            "action": "start_conversation",
            "location_id": "restaurant",
            "situation": {
                "id": "restaurant_6",
                "title_ko": "💕 이성친구와 레스토랑 데이트",
                "title_en": "Romantic dinner date",
                "partner_role": "Date Partner",
            },
            "difficulty": "intermediate",
        },
        headers=headers,
    )
    assert rest_date.status_code == 200
    assert rest_date.json()["result"]["preset_scene_url"] == "/english-scenes/restaurant_date.jpg"
    assert len(s_data["recommended_expressions"]) >= 3
    assert all(
        expr.get("en") and expr.get("ko") and expr.get("nuance")
        for expr in s_data["recommended_expressions"]
    )
    assert len(s_data["suggested_replies"]) >= 2

    # 3) Send an AWKWARD English sentence -> returns separate natural_examples & Korean explanation
    awk = client.post(
        "/api/ai-apps/app-11/run",
        json={
            "action": "send_message",
            "location": s_data["location"],
            "situation": s_data["situation"],
            "difficulty": "intermediate",
            "history": [s_data["opening_message"]],
            "message": "I want change seat to window please.",
        },
        headers=headers,
    )
    assert awk.status_code == 200
    awk_res = awk.json()["result"]
    assert awk_res["feedback"]["is_natural"] is False
    assert len(awk_res["feedback"]["natural_examples"]) >= 1
    assert awk_res["feedback"]["explanation_ko"]
    assert awk_res["assistant_message"]["text"]

    # 4) Send a NATURAL English sentence -> is_natural is True with praise
    nat = client.post(
        "/api/ai-apps/app-11/run",
        json={
            "action": "send_message",
            "location": s_data["location"],
            "situation": s_data["situation"],
            "difficulty": "intermediate",
            "history": [
                s_data["opening_message"],
                awk_res["user_message"],
                awk_res["assistant_message"],
            ],
            "message": "Could I switch to a window seat if one is available?",
        },
        headers=headers,
    )
    assert nat.status_code == 200
    nat_res = nat.json()["result"]
    assert nat_res["feedback"]["is_natural"] is True
    assert nat_res["feedback"]["natural_examples"] == []
    assert nat_res["feedback"]["praise_ko"]
    alt_list = nat_res["feedback"].get("alternative_expressions") or []
    assert len(alt_list) >= 1
    assert any("window seat" in item["en"].lower() for item in alt_list)
    assert len(nat_res.get("recommended_expressions") or []) >= 3

    # 5) Start conversation with custom location -> requires AI scene image & generate_scene_image succeeds
    custom_start = client.post(
        "/api/ai-apps/app-11/run",
        json={
            "action": "start_conversation",
            "location_id": "custom",
            "custom_location_name": "도서관",
            "situation": {
                "title_ko": "희귀 도서 대출 기간 연장 문의하기",
                "title_en": "Extending the loan period for a rare book",
                "partner_role": "Librarian",
            },
            "difficulty": "intermediate",
        },
        headers=headers,
    )
    assert custom_start.status_code == 200
    c_data = custom_start.json()["result"]
    assert c_data["requires_ai_scene_image"] is True
    assert c_data["preset_scene_url"] == ""
    assert len(c_data["recommended_expressions"]) >= 3

    img_res = client.post(
        "/api/ai-apps/app-11/run",
        json={
            "action": "generate_scene_image",
            "location": c_data["location"],
            "situation": c_data["situation"],
        },
        headers=headers,
    )
    assert img_res.status_code == 200
    img_data = img_res.json()["result"]
    assert img_data["image_url"]
    assert img_data["image_model"] == resolve_default_slot_model(
        "app-09", "image", img_data["image_provider"]
    )

    # 6) Apply mid-conversation special condition (e.g., no adjacent seats at movie theater)
    sp = client.post(
        "/api/ai-apps/app-11/run",
        json={
            "action": "apply_special_condition",
            "location": {"id": "movie_theater", "name_ko": "영화관", "name_en": "Movie Theater"},
            "situation": {
                "id": "movie_theater_1",
                "title_ko": "매표소에서 영화 티켓 구매",
                "title_en": "Buying movie tickets",
                "partner_role": "Box Office Ticket Clerk",
            },
            "difficulty": "intermediate",
            "history": [],
            "special_condition": "2자리를 요청했지만 연속된 좌석이 없음",
        },
        headers=headers,
    )
    assert sp.status_code == 200
    sp_data = sp.json()["result"]
    assert "연속된 좌석이 없음" in sp_data["assistant_message"]["text"]
    assert len(sp_data["recommended_expressions"]) >= 3

    # 7) Translate English reply (including Korean learner name) to Korean
    tr = client.post(
        "/api/ai-apps/app-11/run",
        json={"action": "translate_message", "text": s_data["opening_message"]["text"]},
        headers=headers,
    )
    assert tr.status_code == 200
    assert tr.json()["result"]["korean_translation"] != s_data["opening_message"]["text"]


def test_english_study_review_notes_save_and_filter_within_7_days(client, tmp_path, monkeypatch):
    monkeypatch.setenv("ENGLISH_STUDY_DATABASE_URL", f"sqlite:///{(tmp_path / 'eng_review.db').as_posix()}")
    reset_english_study_engine()
    try:
        headers = _register_and_login(client, "eng_review_user")

        # Start conversation and send 1 awkward + 1 natural sentence -> both auto-saved for review
        started = client.post(
            "/api/ai-apps/app-11/run",
            json={
                "action": "start_conversation",
                "location_id": "restaurant",
                "situation": {
                    "id": "restaurant_2",
                    "title_ko": "시그니처 메뉴 추천받기",
                    "title_en": "Asking for menu recommendations",
                    "partner_role": "Restaurant Server",
                },
                "difficulty": "intermediate",
            },
            headers=headers,
        ).json()["result"]

        awk = client.post(
            "/api/ai-apps/app-11/run",
            json={
                "action": "send_message",
                "location": started["location"],
                "situation": started["situation"],
                "difficulty": "intermediate",
                "history": [started["opening_message"]],
                "message": "I want eat steak and give me water.",
            },
            headers=headers,
        ).json()["result"]
        assert awk["review_saved"] is True
        assert awk["review_count_7d"] >= 1

        nat = client.post(
            "/api/ai-apps/app-11/run",
            json={
                "action": "send_message",
                "location": started["location"],
                "situation": started["situation"],
                "difficulty": "intermediate",
                "history": [started["opening_message"], awk["user_message"], awk["assistant_message"]],
                "message": "Could I have a medium-rare steak, please?",
            },
            headers=headers,
        ).json()["result"]
        assert nat["review_saved"] is True
        assert nat["review_count_7d"] == 2

        # Insert an 10-day-old note directly to verify 7-day window exclusion
        db = get_english_study_session()
        try:
            old_note = EnglishReviewNote(
                user_id=db.query(EnglishReviewNote).first().user_id,
                location_name_ko="공항",
                situation_title_ko="오래된 테스트",
                kind="correction",
                user_sentence="Old sentence older than 7 days",
                recommended_expressions_json='[{"en": "Old example", "ko": "", "nuance": "old"}]',
                explanation_ko="10일 전 코멘트",
                detected_issue_ko="old",
                created_at=datetime.now(timezone.utc) - timedelta(days=10),
            )
            db.add(old_note)
            db.commit()
        finally:
            db.close()

        rev = client.post(
            "/api/ai-apps/app-11/run",
            json={"action": "get_review_items", "days": 7},
            headers=headers,
        )
        assert rev.status_code == 200
        rev_data = rev.json()["result"]
        assert rev_data["count"] == 2
        sentences = {item["user_sentence"] for item in rev_data["items"]}
        assert "Old sentence older than 7 days" not in sentences
        assert "I want eat steak and give me water." in sentences
        assert "Could I have a medium-rare steak, please?" in sentences
    finally:
        reset_english_study_engine()


def test_bus_stop_1_starts_with_ticket_seller(client):
    headers = _register_and_login(client, "bus_ticket_user")

    init_res = client.post(
        "/api/ai-apps/app-11/run",
        json={"action": "init"},
        headers=headers,
    )
    assert init_res.status_code == 200
    locations = {loc["id"]: loc for loc in init_res.json()["result"]["locations"]}
    bus_stop_1 = next(
        s for s in locations["bus_stop"]["situations"] if s["id"] == "bus_stop_1"
    )
    assert bus_stop_1["title_ko"] == "버스 번호·노선 묻기"
    assert bus_stop_1["partner_role"] == "Ticket Seller"
    assert "티켓판매원" in bus_stop_1["description_ko"]

    start_res = client.post(
        "/api/ai-apps/app-11/run",
        json={
            "action": "start_conversation",
            "location_id": "bus_stop",
            "situation": bus_stop_1,
            "difficulty": "intermediate",
        },
        headers=headers,
    )
    assert start_res.status_code == 200
    result = start_res.json()["result"]
    assert result["situation"]["partner_role"] == "Ticket Seller"
    assert result["preset_scene_url"] == "/english-scenes/bus_stop_tickets.jpg"
    assert "Ticket Seller" in result["opening_message"]["text"]


def test_default_partner_role_is_location_resident_or_staff(client):
    headers = _register_and_login(client, "resident_role_user")

    init_res = client.post(
        "/api/ai-apps/app-11/run",
        json={"action": "init"},
        headers=headers,
    )
    assert init_res.status_code == 200
    for loc in init_res.json()["result"]["locations"]:
        assert "park visitor" not in loc["default_partner_role"].lower()
        for sit in loc["situations"]:
            assert "park visitor" not in sit["partner_role"].lower()
    locs_by_id = {loc["id"]: loc for loc in init_res.json()["result"]["locations"]}
    park_1 = next(s for s in locs_by_id["park"]["situations"] if s["id"] == "park_1")
    assert park_1["partner_role"] == "Friendly Local at the Park"
    assert locs_by_id["custom"]["default_partner_role"] == "Local Staff / Host at the Location"

    # Custom location without explicit partner_role defaults to local staff/host at that place
    custom_start = client.post(
        "/api/ai-apps/app-11/run",
        json={
            "action": "start_conversation",
            "location_id": "custom",
            "custom_location_name": "Bakery",
            "situation": {
                "id": "user_custom_1",
                "title_ko": "빵 추천 묻기",
                "title_en": "Asking for bread recommendations",
            },
            "difficulty": "beginner",
        },
        headers=headers,
    )
    assert custom_start.status_code == 200
    custom_res = custom_start.json()["result"]
    assert custom_res["situation"]["partner_role"] == "Local Staff / Host at Bakery"
    assert "Local Staff / Host at Bakery" in custom_res["opening_message"]["text"]


def test_english_study_speech_follows_openai_default_and_custom_cosyvoice(client, monkeypatch):
    # Without an NVIDIA key the speech slot follows the global provider (OpenAI / Custom TTS).
    # NVIDIA Magpie TTS behaviour is covered in tests/test_speech_format.py.
    from app.core.config import get_settings as _get_settings

    monkeypatch.setenv("NVIDIA_API_KEY", "")
    _get_settings.cache_clear()
    headers = _register_and_login(client, "speech_user")

    # 1. Default provider is openai -> speech slot uses OpenAI's default TTS model (gpt-4o-mini-tts)
    settings_res = client.get("/api/ai-settings/me", headers=headers)
    assert settings_res.status_code == 200
    specs = {s["service_key"]: s for s in settings_res.json()["service_specs"]}
    app11_slots = {sl["slot_key"]: sl for sl in specs["app-11"]["slots"]}
    assert "speech" in app11_slots
    assert app11_slots["speech"]["kind"] == "speech"
    assert app11_slots["speech"]["effective_provider"] == "openai"
    assert app11_slots["speech"]["effective_model"] == "gpt-4o-mini-tts"

    init_res = client.post(
        "/api/ai-apps/app-11/run",
        json={"action": "init"},
        headers=headers,
    )
    assert init_res.status_code == 200
    init_data = init_res.json()["result"]
    assert init_data["speech_provider"] == "openai"
    assert init_data["speech_model"] == "gpt-4o-mini-tts"

    # Mock mode speak under openai returns playable WAV data URI
    speak_openai_res = client.post(
        "/api/ai-apps/app-11/run",
        json={"action": "speak", "text": "Hello! Which bus goes to City Hall?"},
        headers=headers,
    )
    assert speak_openai_res.status_code == 200
    sp_oai = speak_openai_res.json()["result"]
    assert sp_oai["speech_provider"] == "openai"
    assert sp_oai["speech_model"] == "gpt-4o-mini-tts"
    assert sp_oai["audio_url"].startswith("data:audio/wav;base64,")
    assert sp_oai["is_mock"] is True

    # 2. Switch app-11 speech slot to custom -> automatically defaults to cosyvoice3-0.5b
    upd_res = client.put(
        "/api/ai-settings/me",
        headers=headers,
        json={
            "provider": "openai",
            "model": "gpt-6-luna",
            "service_models": {
                "app-11": {
                    "speech": {"provider": "custom"},
                }
            },
        },
    )
    assert upd_res.status_code == 200
    upd_specs = {s["service_key"]: s for s in upd_res.json()["service_specs"]}
    upd_speech_slot = next(
        sl for sl in upd_specs["app-11"]["slots"] if sl["slot_key"] == "speech"
    )
    assert upd_speech_slot["effective_provider"] == "custom"
    assert upd_speech_slot["effective_model"] == "cosyvoice3-0.5b"

    # 3. Non-mock path (mocked SDK transport) targets Custom base_url + cosyvoice3-0.5b
    from unittest.mock import AsyncMock, MagicMock, patch
    from app.core.config import get_settings

    monkeypatch.setenv("OPENAI_MOCK_MODE", "false")
    monkeypatch.setenv("CUSTOM_AI_API_KEY", "custom-test-key-0001")
    monkeypatch.setenv("CUSTOM_AI_BASE_URL", "https://open.hasa.re.kr/v1")
    get_settings.cache_clear()

    fake_audio = MagicMock()
    fake_audio.content = b"ID3\x04\x00\x00\x00\x00\x00\x00mockmp3bytes"
    mock_speech_create = AsyncMock(return_value=fake_audio)

    captured_clients = []

    class FakeAsyncOpenAI:
        def __init__(self, **kwargs):
            captured_clients.append(kwargs)
            self.audio = MagicMock()
            self.audio.speech = MagicMock()
            self.audio.speech.create = mock_speech_create

    try:
        with patch("app.core.openai_client.AsyncOpenAI", side_effect=FakeAsyncOpenAI):
            live_res = client.post(
                "/api/ai-apps/app-11/run",
                json={"action": "speak", "text": "Two tickets, please."},
                headers=headers,
            )
        assert live_res.status_code == 200
        live_data = live_res.json()["result"]
        assert live_data["speech_provider"] == "custom"
        assert live_data["speech_model"] == "cosyvoice3-0.5b"
        assert live_data["base_url"] == "https://open.hasa.re.kr/v1"
        assert live_data["mime_type"] == "audio/mpeg"
        assert live_data["audio_url"].startswith("data:audio/mpeg;base64,")
        assert live_data["is_fallback"] is False
        assert any(c.get("base_url") == "https://open.hasa.re.kr/v1" for c in captured_clients)
        assert mock_speech_create.await_args.kwargs["model"] == "cosyvoice3-0.5b"
        assert mock_speech_create.await_args.kwargs["input"] == "Two tickets, please."

        # 4. Also verify non-mock OpenAI provider calls OpenAI TTS model (gpt-4o-mini-tts)
        client.put(
            "/api/ai-settings/me",
            headers=headers,
            json={"provider": "openai", "model": "gpt-6-luna", "service_models": {}},
        )
        mock_speech_create.reset_mock()
        with patch("app.core.openai_client.AsyncOpenAI", side_effect=FakeAsyncOpenAI):
            oai_live_res = client.post(
                "/api/ai-apps/app-11/run",
                json={"action": "speak", "text": "One coffee, please."},
                headers=headers,
            )
        assert oai_live_res.status_code == 200
        oai_live = oai_live_res.json()["result"]
        assert oai_live["speech_provider"] == "openai"
        assert oai_live["speech_model"] == "gpt-4o-mini-tts"
        assert mock_speech_create.await_args.kwargs["model"] == "gpt-4o-mini-tts"
    finally:
        monkeypatch.setenv("OPENAI_MOCK_MODE", "true")
        get_settings.cache_clear()


def test_english_study_gender_voice_selection_for_immigration_and_default(client):
    headers = _register_and_login(client, "gender_voice_user")

    init_res = client.post(
        "/api/ai-apps/app-11/run",
        json={"action": "init"},
        headers=headers,
    )
    assert init_res.status_code == 200
    locs = {loc["id"]: loc for loc in init_res.json()["result"]["locations"]}

    # Immigration Officer (airport_2) -> male
    airport_2 = next(s for s in locs["airport"]["situations"] if s["id"] == "airport_2")
    assert airport_2["partner_gender"] == "male"

    start_imm = client.post(
        "/api/ai-apps/app-11/run",
        json={
            "action": "start_conversation",
            "location_id": "airport",
            "situation": airport_2,
            "difficulty": "intermediate",
        },
        headers=headers,
    )
    assert start_imm.status_code == 200
    assert start_imm.json()["result"]["situation"]["partner_gender"] == "male"

    speak_male = client.post(
        "/api/ai-apps/app-11/run",
        json={
            "action": "speak",
            "text": "What is the purpose of your visit?",
            "gender": "male",
        },
        headers=headers,
    )
    assert speak_male.status_code == 200
    assert speak_male.json()["result"]["gender"] == "male"
    assert speak_male.json()["result"]["voice"] == "onyx"

    # Other roles (e.g., bus_stop_1 Ticket Seller) -> default female
    bus_stop_1 = next(s for s in locs["bus_stop"]["situations"] if s["id"] == "bus_stop_1")
    start_bus = client.post(
        "/api/ai-apps/app-11/run",
        json={
            "action": "start_conversation",
            "location_id": "bus_stop",
            "situation": bus_stop_1,
            "difficulty": "intermediate",
        },
        headers=headers,
    )
    assert start_bus.status_code == 200
    assert start_bus.json()["result"]["situation"]["partner_gender"] == "female"

    speak_female = client.post(
        "/api/ai-apps/app-11/run",
        json={
            "action": "speak",
            "text": "Bus 102 goes straight to City Hall.",
            "gender": "female",
        },
        headers=headers,
    )
    assert speak_female.status_code == 200
    assert speak_female.json()["result"]["gender"] == "female"
    assert speak_female.json()["result"]["voice"] == "nova"


def test_english_study_date_scenario_uses_warm_intimate_voice_and_tone(client, monkeypatch):
    # Without an NVIDIA key the speech slot follows the global provider (OpenAI / Custom TTS).
    # NVIDIA Magpie TTS behaviour is covered in tests/test_speech_format.py.
    from app.core.config import get_settings as _get_settings

    monkeypatch.setenv("NVIDIA_API_KEY", "")
    _get_settings.cache_clear()
    headers = _register_and_login(client, "date_voice_user")

    init_res = client.post(
        "/api/ai-apps/app-11/run",
        json={"action": "init"},
        headers=headers,
    )
    assert init_res.status_code == 200
    locs = {loc["id"]: loc for loc in init_res.json()["result"]["locations"]}
    restaurant_6 = next(
        s for s in locs["restaurant"]["situations"] if s["id"] == "restaurant_6"
    )

    start_date = client.post(
        "/api/ai-apps/app-11/run",
        json={
            "action": "start_conversation",
            "location_id": "restaurant",
            "situation": restaurant_6,
            "difficulty": "intermediate",
        },
        headers=headers,
    )
    assert start_date.status_code == 200
    assert start_date.json()["result"]["situation"]["partner_tone"] == "date"

    # Mock mode uses warm date voice (shimmer for female, echo for male)
    speak_date_female = client.post(
        "/api/ai-apps/app-11/run",
        json={
            "action": "speak",
            "text": "This place looks so cozy! What would you like to share?",
            "gender": "female",
            "tone": "date",
        },
        headers=headers,
    )
    assert speak_date_female.status_code == 200
    assert speak_date_female.json()["result"]["tone"] == "date"
    assert speak_date_female.json()["result"]["voice"] == "shimmer"

    speak_date_male = client.post(
        "/api/ai-apps/app-11/run",
        json={
            "action": "speak",
            "text": "Anything you like — I'm just glad we're here together.",
            "gender": "male",
            "tone": "date",
        },
        headers=headers,
    )
    assert speak_date_male.status_code == 200
    assert speak_date_male.json()["result"]["tone"] == "date"
    assert speak_date_male.json()["result"]["voice"] == "echo"

    # Non-mock OpenAI gpt-4o-mini-tts passes warm instructions + speed=0.95
    from unittest.mock import AsyncMock, MagicMock, patch
    from app.core.config import get_settings

    monkeypatch.setenv("OPENAI_MOCK_MODE", "false")
    get_settings.cache_clear()

    fake_audio = MagicMock()
    fake_audio.content = b"ID3\x04\x00\x00\x00\x00\x00\x00mockdateaudio"
    mock_speech_create = AsyncMock(return_value=fake_audio)

    class FakeAsyncOpenAI:
        def __init__(self, **kwargs):
            self.audio = MagicMock()
            self.audio.speech = MagicMock()
            self.audio.speech.create = mock_speech_create

    try:
        with patch("app.core.openai_client.AsyncOpenAI", side_effect=FakeAsyncOpenAI):
            live_date = client.post(
                "/api/ai-apps/app-11/run",
                json={
                    "action": "speak",
                    "text": "You look wonderful tonight.",
                    "gender": "female",
                    "tone": "date",
                },
                headers=headers,
            )
        assert live_date.status_code == 200
        kwargs = mock_speech_create.await_args.kwargs
        assert kwargs["voice"] == "shimmer"
        assert kwargs["speed"] == 0.95
        assert "warm, affectionate" in kwargs["instructions"]
    finally:
        monkeypatch.setenv("OPENAI_MOCK_MODE", "true")
        get_settings.cache_clear()


def test_english_study_learner_voice_gender_matches_scene_illustration(client):
    headers = _register_and_login(client, "learner_gender_user")

    init_res = client.post(
        "/api/ai-apps/app-11/run",
        json={"action": "init"},
        headers=headers,
    )
    assert init_res.status_code == 200
    locs = {loc["id"]: loc for loc in init_res.json()["result"]["locations"]}

    # Scene depicting male traveler (e.g., airport_1 check-in, restaurant_1) -> learner_gender == 'male'
    airport_1 = next(s for s in locs["airport"]["situations"] if s["id"] == "airport_1")
    start_male_scene = client.post(
        "/api/ai-apps/app-11/run",
        json={
            "action": "start_conversation",
            "location_id": "airport",
            "situation": airport_1,
            "difficulty": "intermediate",
        },
        headers=headers,
    )
    assert start_male_scene.status_code == 200
    male_res = start_male_scene.json()["result"]
    assert male_res["preset_scene_url"] == "/english-scenes/airport_checkin.jpg"
    assert male_res["situation"]["partner_gender"] == "female"
    assert male_res["situation"]["learner_gender"] == "male"

    # Scenes depicting female traveler/shopper (airport_3 delay, airport_5 duty-free) -> learner_gender == 'female'
    for sit_id, expected_url in (
        ("airport_3", "/english-scenes/airport_delay.jpg"),
        ("airport_5", "/english-scenes/airport_dutyfree.jpg"),
    ):
        sit = next(s for s in locs["airport"]["situations"] if s["id"] == sit_id)
        start_female_scene = client.post(
            "/api/ai-apps/app-11/run",
            json={
                "action": "start_conversation",
                "location_id": "airport",
                "situation": sit,
                "difficulty": "intermediate",
            },
            headers=headers,
        )
        assert start_female_scene.status_code == 200
        female_res = start_female_scene.json()["result"]
        assert female_res["preset_scene_url"] == expected_url
        assert female_res["situation"]["learner_gender"] == "female"

