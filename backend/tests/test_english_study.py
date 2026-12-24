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


def test_english_study_speech_is_always_local_kokoro(client):
    # Speech is fixed to local Kokoro TTS (no OpenAI / NVIDIA / CosyVoice speech any more).
    headers = _register_and_login(client, "speech_user")

    settings_res = client.get("/api/ai-settings/me", headers=headers)
    assert settings_res.status_code == 200
    specs = {s["service_key"]: s for s in settings_res.json()["service_specs"]}
    speech_slot = next(sl for sl in specs["app-11"]["slots"] if sl["slot_key"] == "speech")
    assert speech_slot["kind"] == "speech"
    assert speech_slot["effective_provider"] == "kokoro"
    assert speech_slot["effective_model"] == "kokoro-v1.0"

    init_data = client.post("/api/ai-apps/app-11/run", json={"action": "init"}, headers=headers).json()["result"]
    assert init_data["speech_provider"] == "kokoro"
    assert init_data["speech_model"] == "kokoro-v1.0"

    spoken = client.post(
        "/api/ai-apps/app-11/run",
        json={"action": "speak", "text": "Two tickets, please.", "gender": "female"},
        headers=headers,
    ).json()["result"]
    assert spoken["speech_provider"] == "kokoro"
    assert spoken["audio_url"].startswith("data:audio/wav;base64,")  # mock chime in tests

    # A saved speech override (e.g. from the old OpenAI/CosyVoice days) is ignored
    saved = client.put(
        "/api/ai-settings/me",
        json={
            "provider": "openai",
            "model": "gpt-4o-mini",
            "service_models": {"app-11": {"speech": {"provider": "custom", "model": "cosyvoice3-0.5b"}}},
        },
        headers=headers,
    )
    assert saved.status_code == 200
    assert "app-11" not in saved.json()["service_models"]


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
    assert speak_male.json()["result"]["voice"] == "am_michael"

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
    assert speak_female.json()["result"]["voice"] == "af_heart"


def test_english_study_date_scenario_uses_warm_intimate_voice_and_tone(client):
    # Kokoro keeps the same voices for a date and speaks slightly slower (see tests/test_kokoro_tts.py)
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
    assert speak_date_female.json()["result"]["voice"] == "af_heart"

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
    assert speak_date_male.json()["result"]["voice"] == "am_michael"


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


def test_english_study_date_partner_prompt_and_opening_are_natural(client):
    from app.ai_modules.english_study.handler import (
        _build_role_boundary_instruction,
        _describe_partner_persona,
    )

    assert _describe_partner_persona("Date Partner", "female", "date") == "the learner's girlfriend"
    assert _describe_partner_persona("Date Partner", "male", "date") == "the learner's boyfriend"
    assert _describe_partner_persona("Check-in Agent", "female", "default") == "a female 'Check-in Agent'"

    date_rule = _build_role_boundary_instruction(
        "Date Partner", "Airport", "공항", partner_gender="female", partner_tone="date"
    )
    assert "girlfriend" in date_rule
    assert "NEVER say 'Date Partner'" in date_rule
    assert "How can I help you today?" in date_rule

    headers = _register_and_login(client, "date_prompt_user")
    init_res = client.post("/api/ai-apps/app-11/run", json={"action": "init"}, headers=headers)
    assert init_res.status_code == 200
    airport_loc = next(l for l in init_res.json()["result"]["locations"] if l["id"] == "airport")
    airport_date = next(s for s in airport_loc["situations"] if s["id"] == "airport_6")

    started = client.post(
        "/api/ai-apps/app-11/run",
        json={
            "action": "start_conversation",
            "location_id": "airport",
            "situation": airport_date,
            "difficulty": "intermediate",
        },
        headers=headers,
    )
    assert started.status_code == 200
    opening_text = started.json()["result"]["opening_message"]["text"]
    assert "date partner" not in opening_text.lower()
    assert "how can i help you" not in opening_text.lower()


def test_english_study_validation_and_additional_actions(client):
    headers = _register_and_login(client, "eng_extra_u")

    # Unknown action & missing required inputs
    assert client.post("/api/ai-apps/app-11/run", json={"action": "bad_action"}, headers=headers).status_code == 400
    assert client.post("/api/ai-apps/app-11/run", json={"action": "translate_message", "text": ""}, headers=headers).status_code == 400
    assert client.post("/api/ai-apps/app-11/run", json={"action": "speak", "text": ""}, headers=headers).status_code == 400

    # Delete nonexistent review note (idempotent delete)
    del_res = client.post(
        "/api/ai-apps/app-11/run",
        json={"action": "delete_review_item", "note_id": 99999},
        headers=headers,
    )
    assert del_res.status_code == 200

    # Review notes query succeeds
    rev = client.post("/api/ai-apps/app-11/run", json={"action": "get_review_items", "days": 7}, headers=headers)
    assert rev.status_code == 200
    assert isinstance(rev.json()["result"]["count"], int)

    # send_message validation with empty message
    assert client.post(
        "/api/ai-apps/app-11/run",
        json={
            "action": "send_message",
            "location": {"id": "airport", "name_ko": "공항", "name_en": "Airport"},
            "situation": {"id": "airport_1", "title_ko": "체크인", "title_en": "Check-in"},
            "message": "   ",
        },
        headers=headers,
    ).status_code == 400


def test_english_study_helpers_and_non_mock_llm_branches(client, monkeypatch):
    import asyncio
    import json
    from types import SimpleNamespace
    from app.ai_modules.english_study import handler as eng

    # 1) Pure helpers
    norm = eng._normalize_recommended_expressions([
        {"en": "Could I get a window seat?", "ko": "창가 자리 가능할까요?", "nuance": "정중함"},
        {"expression": "Window seat, please.", "meaning_ko": "창가 자리 주세요.", "tag": "간단"},
        "Any aisle seat available?",
        {"en": ""},
    ])
    assert len(norm) == 3
    assert eng._normalize_recommended_expressions("not-a-list") == []

    assert eng._extract_json_object('```json\n{"a": 1}\n```') == {"a": 1}
    assert eng._extract_json_object("no json") is None
    assert eng._extract_json_array('```json\n[{"x": 1}]\n```') == [{"x": 1}]
    assert eng._extract_json_array("no array") is None

    second = eng._speaker_dict("second", "Manager", "male", "매니저")
    main_sp = eng._speaker_dict("main", "Clerk", "female", "직원")
    msgs = eng._history_to_llm_messages(
        [
            {"role": "assistant", "text": "Hello", "speaker": {"key": "main"}},
            {"role": "assistant", "text": "Can I help?", "speaker": {"key": "second"}},
            {"role": "user", "content": "Yes please"},
            {"role": "system", "text": "ignored"},
        ],
        limit=10,
        max_chars=100,
        second_partner=second,
    )
    assert msgs[0]["content"] == "[MAIN PARTNER]: Hello"
    assert msgs[1]["content"] == "[Manager]: Can I help?"
    assert msgs[2]["role"] == "user"

    parsed_3way = eng._parse_three_way_replies(
        {
            "replies": [
                {"speaker": "main", "text": "Welcome!", "korean_translation": "환영해요!"},
                {"speaker": "second", "text": "Right this way.", "korean_translation": "이쪽으로 오세요."},
            ]
        },
        main_sp,
        second,
    )
    assert len(parsed_3way) == 2
    assert parsed_3way[1]["speaker"]["key"] == "second"
    fallback_3way = eng._parse_three_way_replies({"reply": "Hi there", "korean_translation": "안녕"}, main_sp, second)
    assert len(fallback_3way) == 1

    # _localize_prompt across en and ja
    tok = eng._CURRENT_LANG.set("ja")
    try:
        ja_prompt = eng._localize_prompt("Speak natural English.")
        assert "Japanese" in ja_prompt and "です/ます" in ja_prompt
    finally:
        eng._CURRENT_LANG.reset(tok)

    # 2) Non-mock branches using injected fake client
    class FakeStudyClient:
        provider = "openai"
        default_model = "fake-chat"
        image_provider = "openai"
        image_model = "fake-img"
        speech_provider = "openai"
        speech_model = "fake-tts"

        def __init__(self, responses):
            self._responses = list(responses)

        async def chat_completion(self, **_kwargs):
            return self._responses.pop(0)

    headers = _register_and_login(client, "eng_nonmock_u")
    monkeypatch.setattr(eng, "get_settings", lambda: SimpleNamespace(OPENAI_MOCK_MODE=False))

    def install_queue(responses):
        fake = FakeStudyClient(responses)
        monkeypatch.setattr(eng, "get_openai_client", lambda *_a, **_kw: fake)

    # _translate_en_to_ko non-mock
    install_queue(["안녕하세요!"])
    assert asyncio.run(eng._translate_en_to_ko(eng.get_openai_client(), "Hello!")) == "안녕하세요!"

    # generate_situations non-mock
    install_queue([
        json.dumps([
            {
                "title_ko": "수하물 분실 신고",
                "title_en": "Reporting lost luggage",
                "partner_role": "Baggage Agent",
                "opening_prompt": "My suitcase is missing.",
            }
        ])
    ])
    gen_res = client.post(
        "/api/ai-apps/app-11/run",
        json={"action": "generate_situations", "location_id": "airport", "existing_titles": [], "user_hint": "분실"},
        headers=headers,
    )
    assert gen_res.status_code == 200
    assert gen_res.json()["result"]["situations"][0]["title_ko"] == "수하물 분실 신고"

    # start_conversation non-mock
    install_queue([
        json.dumps({
            "reply": "Welcome to the counter! May I see your passport?",
            "korean_translation": "카운터에 오신 걸 환영합니다! 여권을 보여주시겠어요?",
            "recommended_expressions": [{"en": "Here is my passport.", "ko": "여기 제 여권입니다.", "nuance": "기본"}],
        })
    ])
    start_res = client.post(
        "/api/ai-apps/app-11/run",
        json={
            "action": "start_conversation",
            "location_id": "airport",
            "situation": {"id": "airport_1", "title_ko": "체크인", "title_en": "Check-in", "partner_role": "Agent"},
            "difficulty": "intermediate",
        },
        headers=headers,
    )
    assert start_res.status_code == 200
    assert "passport" in start_res.json()["result"]["opening_message"]["text"].lower()

    # apply_special_condition non-mock
    install_queue([
        json.dumps({
            "reply": "I'm sorry, your flight has been delayed by an hour.",
            "korean_translation": "죄송하지만 항공편이 1시간 지연되었습니다.",
            "recommended_expressions": [{"en": "Will I miss my connection?", "ko": "환승을 놓치게 될까요?", "nuance": "질문"}],
        })
    ])
    cond_res = client.post(
        "/api/ai-apps/app-11/run",
        json={
            "action": "apply_special_condition",
            "location": {"id": "airport", "name_ko": "공항", "name_en": "Airport"},
            "situation": {"id": "airport_1", "title_ko": "체크인", "title_en": "Check-in", "partner_role": "Agent"},
            "special_condition": "항공편 지연",
            "history": [{"role": "assistant", "text": "Welcome!"}],
        },
        headers=headers,
    )
    assert cond_res.status_code == 200
    assert "delayed" in cond_res.json()["result"]["assistant_message"]["text"].lower()

    # add_second_partner non-mock
    install_queue([
        json.dumps({
            "second_partner": {"role": "Supervisor", "role_ko": "매니저", "gender": "male"},
            "reply": "Hi, I'm the supervisor. Let me help rebook you.",
            "korean_translation": "안녕하세요, 매니저입니다. 재예약을 도와드릴게요.",
            "recommended_expressions": [{"en": "Thank you so much.", "ko": "정말 감사합니다.", "nuance": "감사"}],
        })
    ])
    sp_res = client.post(
        "/api/ai-apps/app-11/run",
        json={
            "action": "add_second_partner",
            "location": {"id": "airport", "name_ko": "공항", "name_en": "Airport"},
            "situation": {"id": "airport_1", "title_ko": "체크인", "title_en": "Check-in", "partner_role": "Agent"},
            "interruption": "뒤에 서 있던 승객이 급하다고 끼어듦",
            "history": [{"role": "assistant", "text": "Welcome!"}],
        },
        headers=headers,
    )
    assert sp_res.status_code == 200
    second_partner = sp_res.json()["result"]["second_partner"]
    assert second_partner["role"] == "Supervisor"

    # send_message non-mock (3-way conversation + evaluation with review note)
    install_queue([
        json.dumps({
            "is_natural": False,
            "score": 78,
            "grammar_feedback": "관사 'a'를 넣으면 더 자연스러워요.",
            "natural_version": "Can I get a window seat, please?",
            "better_expressions": [{"en": "Could I have a window seat?", "ko": "창가 자리 가능할까요?", "nuance": "정중함"}],
            "replies": [
                {"speaker": "main", "text": "Let me check availability.", "korean_translation": "좌석을 확인해 볼게요."},
                {"speaker": "second", "text": "I can assign 14A for you.", "korean_translation": "14A 좌석으로 배정해 드릴게요."},
            ],
            "recommended_expressions": [{"en": "14A works great!", "ko": "14A 아주 좋아요!", "nuance": "응답"}],
        })
    ])
    msg_res = client.post(
        "/api/ai-apps/app-11/run",
        json={
            "action": "send_message",
            "location": {"id": "airport", "name_ko": "공항", "name_en": "Airport"},
            "situation": {"id": "airport_1", "title_ko": "체크인", "title_en": "Check-in", "partner_role": "Agent"},
            "message": "Can I get window seat please?",
            "history": [{"role": "assistant", "text": "Welcome!"}],
            "second_partner": second_partner,
        },
        headers=headers,
    )
    assert msg_res.status_code == 200
    assert len(msg_res.json()["result"]["assistant_messages"]) == 2



