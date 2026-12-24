import base64
from pathlib import Path

from app.ai_modules.reading_club.txt_splitter import MAX_SCAN_BYTES, analyze_and_split_txt


def _register_and_login(client, username: str) -> dict[str, str]:
    res = client.post(
        "/api/auth/register",
        json={
            "username": username,
            "name": "독서유저",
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


def test_deterministic_txt_splitter_with_toc_excludes_contents_and_preface():
    sample_book = (
        "My Test Novel\n\n"
        "CONTENTS\n"
        "Preface .... 1\n"
        "Chapter 1: The Misty Harbor .... 5\n"
        "Chapter 2: The Brass Compass .... 20\n"
        "Chapter 3: Across the Fog .... 45\n\n\n"
        "Preface\n"
        "This preface explains why the author wrote the book and must be excluded from discussions.\n\n"
        "Chapter 1: The Misty Harbor\n"
        "At dawn, Elena stood on the wooden pier watching the silver lighthouse flicker through the autumn fog.\n"
        "She held an old velvet notebook filled with sketches of distant stars.\n\n"
        "Chapter 2: The Brass Compass\n"
        "Inside the quiet antique shop, Marcus handed Elena a heavy brass compass whose needle pointed west.\n"
        "The room smelled of cedar wood, rain, and forgotten voyages.\n\n"
        "Chapter 3: Across the Fog\n"
        "When the ferry departed the harbor, the bells echoed softly across the dark water.\n"
    )
    result = analyze_and_split_txt(sample_book.encode("utf-8"))
    assert result.split_method == "txt_toc"
    assert result.toc_detected is True
    assert result.initial_scan_bytes <= MAX_SCAN_BYTES
    assert any("Preface" in s for s in result.excluded_sections)
    assert len(result.chapters) == 3
    assert "Misty Harbor" in result.chapters[0].title
    assert "velvet notebook" in result.chapters[0].text
    assert all("must be excluded" not in c.text for c in result.chapters)


def test_deterministic_txt_splitter_without_toc_caps_initial_scan_and_splits_under_30kb():
    para_block = (
        "The afternoon rain drummed gently against the library windows while Clara traced the faded ink map. "
        "Every margin held tiny reflections about memory, patience, and courage in uncertain seasons."
    )
    paragraphs = [f"Paragraph {i}: {para_block} (marker_{i})" for i in range(1, 360)]
    full_txt = "서문\n이 서문은 토론에서 제외되어야 합니다.\n\n제1장 시작\n" + "\n\n".join(paragraphs)
    raw = full_txt.encode("utf-8")
    assert len(raw) > 65_000

    result = analyze_and_split_txt(raw)
    assert result.split_method == "txt_chunk_30k"
    assert result.toc_detected is False
    assert result.initial_scan_bytes <= MAX_SCAN_BYTES
    assert len(result.chapters) >= 3
    assert all(ch.byte_size <= MAX_SCAN_BYTES for ch in result.chapters)
    assert any("서문" in s for s in result.excluded_sections)
    assert all("제외되어야 합니다" not in ch.text for ch in result.chapters)


def test_deterministic_txt_splitter_without_toc_splits_pride_and_prejudice_style_chapters(client):
    gutenberg_sample = (
        "The Project Gutenberg eBook of Pride and Prejudice\n"
        "Release date: June 1, 1998 [eBook #1342]\n\n"
        "*** START OF THE PROJECT GUTENBERG EBOOK PRIDE AND PREJUDICE ***\n\n"
        "[Illustration:\n"
        "               _Reading Jane’s Letters._      _Chap 34._\n"
        "]\n\n"
        "PRIDE AND PREJUDICE\n"
        "by Jane Austen\n\n"
        "PREFACE.\n\n"
        "Walt Whitman has somewhere a fine and just distinction regarding Austen's novels.\n"
        "This entire preface must be excluded from the discussion chapters.\n\n"
        "[Illustration: List of Illustrations.]\n\n"
        "Heading to Preface                                                    ix\n"
        "Heading to Chapter I.                                                  1\n"
        "Tailpiece to Chapter V.                                               26\n"
        "Heading to Chapter LXI.                                              472\n\n\n"
        "[Illustration: ·PRIDE AND PREJUDICE·\n\n\n"
        "Chapter I.]\n\n"
        "It is a truth universally acknowledged, that a single man in possession of a good fortune must be in want of a wife.\n"
        "Mrs. Bennet eagerly told Mr. Bennet that Netherfield Park had been let at last.\n\n"
        "CHAPTER II.\n\n"
        "Mr. Bennet was among the earliest of those who waited on Mr. Bingley, surprising his family at breakfast.\n"
        "The girls were thrilled to learn their father had already paid a visit to Netherfield.\n\n"
        "CHAPTER XIII\n\n"
        "Mr. Bennet read aloud a pompous letter from his cousin Mr. Collins announcing his visit to Longbourn.\n"
        "Elizabeth sensed immediately that the clergyman was a mixture of servility and self-importance.\n\n"
        "Chapter XLVI.\n\n"
        "Elizabeth received alarming letters from Jane announcing that Lydia had eloped with Wickham.\n"
        "Mr. Darcy listened in grave silence as she struggled to compose herself at the inn.\n\n"
        "CHAPTER LXI.\n\n"
        "Happy for all her maternal feelings was the day on which Mrs. Bennet got rid of her two most deserving daughters.\n"
        "With the Gardiners, Darcy and Elizabeth remained on the most intimate and grateful terms.\n\n"
        "*** END OF THE PROJECT GUTENBERG EBOOK PRIDE AND PREJUDICE ***\n\n"
        "START: FULL LICENSE\n"
        "Section 1. General Terms of Use and Redistributing Project Gutenberg electronic works.\n"
        "This license text must never appear as a chapter or inside the final chapter.\n"
    )

    result = analyze_and_split_txt(gutenberg_sample.encode("utf-8"))
    assert result.split_method == "txt_chapter_markers"
    assert result.toc_detected is False
    assert result.initial_scan_bytes <= MAX_SCAN_BYTES
    assert [c.title for c in result.chapters] == [
        "Chapter I.",
        "CHAPTER II.",
        "CHAPTER XIII",
        "Chapter XLVI.",
        "CHAPTER LXI.",
    ]
    assert "It is a truth universally acknowledged" in result.chapters[0].text
    assert all("must be excluded" not in c.text for c in result.chapters)
    assert all("General Terms of Use" not in c.text for c in result.chapters)

    # Stateless analyze_txt with EMPTY title auto-derives title from txt_filename & writes ZERO host files!
    headers = _register_and_login(client, "reader_austen_user")
    res = client.post(
        "/api/ai-apps/app-10/run",
        json={
            "action": "analyze_txt",
            "title": "",
            "author": "Jane Austen",
            "txt_filename": "pride_and_prejudice.txt",
            "txt_base64": base64.b64encode(gutenberg_sample.encode("utf-8")).decode("ascii"),
        },
        headers=headers,
    )
    assert res.status_code == 200
    analyzed = res.json()["result"]
    assert analyzed["host_storage_enabled"] is False
    assert analyzed["title"] == "pride_and_prejudice"
    assert analyzed["source_mode"] == "txt_chapter_markers"
    assert len(analyzed["chapters"]) == 5
    assert analyzed["chapters"][0]["title"] == "Chapter I."
    assert analyzed["chapters"][4]["title"] == "CHAPTER LXI."


def test_deterministic_txt_splitter_without_toc_splits_korean_chapter_markers():
    korean_novel = (
        "서문\n\n"
        "이 글은 독서 토론에서 제외되어야 하는 저자의 서문입니다.\n\n"
        "제1장 안개 낀 항구\n\n"
        "새벽 공기가 차갑게 내려앉은 부두 끝에서 서연은 오래된 회중시계를 꺼내 들었다. 멀리서 뱃고동 소리가 울려 퍼졌다.\n\n"
        "제2장 사라진 편지\n\n"
        "오후가 되어 책방 구석에서 발견한 봉투 안에는 십 년 전 날짜가 적힌 짧은 메모 한 장이 접혀 있었다.\n\n"
        "제3장 다시 열리는 문\n\n"
        "비가 그친 저녁, 가로등 불빛 아래서 두 사람은 오랫동안 미뤄 두었던 진심을 조심스럽게 꺼내 놓았다.\n"
    )
    result = analyze_and_split_txt(korean_novel.encode("utf-8"))
    assert result.split_method == "txt_chapter_markers"
    assert result.toc_detected is False
    assert [c.title for c in result.chapters] == [
        "제1장 안개 낀 항구",
        "제2장 사라진 편지",
        "제3장 다시 열리는 문",
    ]
    assert any("서문" in s for s in result.excluded_sections)
    assert all("제외되어야 하는" not in c.text for c in result.chapters)


def test_stateless_reading_club_workflow_zero_host_storage(client, tmp_path, monkeypatch):
    isolated_host_dir = tmp_path / "host_storage_check"
    isolated_host_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("SERVICE_DB_DIR", str(isolated_host_dir))
    monkeypatch.setenv("READING_CLUB_DATA_DIR", str(isolated_host_dir / "local_reading_club"))
    headers = _register_and_login(client, "reader_stateless_user")

    # Verify init reports host_storage_enabled=False
    init_res = client.post("/api/ai-apps/app-10/run", json={"action": "init"}, headers=headers)
    assert init_res.status_code == 200
    assert init_res.json()["result"]["host_storage_enabled"] is False

    # 1) Stateless TXT analysis
    txt_a = (
        "Harbor of Lanterns\n\n"
        "Table of Contents\n"
        "Foreword\n"
        "Chapter 1: Silver Lighthouse\n"
        "Chapter 2: Midnight Letter\n"
        "Chapter 3: Dawn Departure\n\n\n"
        "Foreword\n"
        "Editorial note before the story.\n\n"
        "Chapter 1: Silver Lighthouse\n"
        "Elena walked beside the silver lighthouse carrying her grandfather's turquoise lantern.\n\n"
        "Chapter 2: Midnight Letter\n"
        "At midnight, Elena opened the sealed envelope and remembered the turquoise lantern.\n\n"
        "Chapter 3: Dawn Departure\n"
        "The ship sailed into golden sunlight as Elena smiled with quiet peace.\n"
    )
    analyzed = client.post(
        "/api/ai-apps/app-10/run",
        json={
            "action": "analyze_txt",
            "title": "Harbor of Lanterns",
            "author": "A. Writer",
            "txt_filename": "harbor.txt",
            "txt_base64": base64.b64encode(txt_a.encode("utf-8")).decode("ascii"),
        },
        headers=headers,
    ).json()["result"]
    assert analyzed["source_mode"] == "txt_toc"
    chapters = analyzed["chapters"]
    assert len(chapters) == 3

    book_payload = {
        "title": analyzed["title"],
        "author": analyzed["author"],
        "source_mode": analyzed["source_mode"],
        "language_mode": "en",
    }

    # 2) Start Chapter 1 -> future chapters 2 & 3 blocked; 1-topic opening generated
    s1 = client.post(
        "/api/ai-apps/app-10/run",
        json={
            "action": "start_chapter",
            "book": book_payload,
            "chapter": chapters[0],
            "chapters_meta": chapters,
            "previous_chapters": [],
            "existing_messages": [],
            "same_book_memories": [],
        },
        headers=headers,
    ).json()["result"]
    assert s1["host_storage_enabled"] is False
    assert [c["chapter_index"] for c in s1["spoiler_guard"]["blocked_future_chapters"]] == [2, 3]
    assert s1["opening_message"] is not None
    assert "독서유저" in s1["opening_message"]["text"]  # Automatically uses logged-in Main profile name
    assert s1["chapter_state"]["current_lens"] == "memorable"
    assert "1." not in s1["opening_message"]["text"]

    # 3) Send Korean message in English mode -> KO->EN auto-translation + new embedding memory returned to client
    m1 = client.post(
        "/api/ai-apps/app-10/run",
        json={
            "action": "send_message",
            "book": book_payload,
            "chapter": chapters[0],
            "chapters_meta": chapters,
            "previous_chapters": [],
            "chapter_messages": [s1["opening_message"]],
            "chapter_state": s1["chapter_state"],
            "same_book_memories": [],
            "focus_tag": "memorable",
            "message": "은빛 등대 옆에서 청록색 등불을 들고 걷는 장면과 분위기가 인상 깊었어요.",
        },
        headers=headers,
    ).json()["result"]
    assert m1["user_message"]["was_auto_translated_to_en"] is True
    assert m1["user_message"]["sender_name"] == "독서유저"
    assert "독서유저" in m1["assistant_message"]["text"]
    assert m1["assistant_message"]["language"] == "en"
    assert len(m1["new_memory"]["vector"]) >= 64
    assert m1["chapter_state"]["current_lens"] == "question"

    # 4) On-demand English -> Korean translation (must translate even when English reply contains a Korean reader name!)
    tr = client.post(
        "/api/ai-apps/app-10/run",
        json={"action": "translate_message", "text": m1["assistant_message"]["text"]},
        headers=headers,
    ).json()["result"]
    assert tr["korean_translation"]
    assert tr["korean_translation"] != m1["assistant_message"]["text"]
    assert "[한국어 번역]" in tr["korean_translation"]

    # 5) Move to Chapter 2 -> lazily generates Ch.1 summary, retrieves Ch.1 excerpt, and recalls Ch.1 embedding memory!
    m2 = client.post(
        "/api/ai-apps/app-10/run",
        json={
            "action": "send_message",
            "book": book_payload,
            "chapter": chapters[1],
            "chapters_meta": [
                {**chapters[0], "status": "completed", "has_been_discussed": True},
                chapters[1],
                chapters[2],
            ],
            "previous_chapters": [
                {
                    "chapter_index": 1,
                    "title": chapters[0]["title"],
                    "summary": "",
                    "summary_source_text": chapters[0]["text"],
                    "relevant_excerpt": chapters[0]["text"],
                    "matched_tokens": 3,
                }
            ],
            "chapter_messages": [],
            "chapter_state": {"stage": "discussing_lenses", "covered_lenses": [], "current_lens": "memorable"},
            "same_book_memories": [m1["new_memory"]],
            "focus_tag": "empathy",
            "message": "The silver lighthouse and turquoise lantern atmosphere from earlier felt so deeply moving.",
        },
        headers=headers,
    ).json()["result"]
    assert len(m2["generated_summaries"]) == 1
    assert m2["retrieved_previous_chapters"][0]["chapter_index"] == 1
    assert len(m2["referenced_discussions"]) >= 1
    assert m2["referenced_discussions"][0]["chapter_index"] == 1

    # 6) Strictly verify ZERO host reading_club storage was created!
    assert list(isolated_host_dir.iterdir()) == []


def test_conversational_one_topic_at_a_time_then_ask_additional_and_complete(client):
    headers = _register_and_login(client, "reader_chat_pace_user")
    outline = client.post(
        "/api/ai-apps/app-10/run",
        json={"action": "generate_outline", "title": "The Little Prince", "author": "Saint-Exupery"},
        headers=headers,
    ).json()["result"]
    chapters = outline["chapters"]
    book_payload = {
        "title": outline["title"],
        "author": outline["author"],
        "source_mode": "knowledge",
        "language_mode": "en",
    }

    s0 = client.post(
        "/api/ai-apps/app-10/run",
        json={
            "action": "start_chapter",
            "book": book_payload,
            "chapter": chapters[0],
            "chapters_meta": chapters,
            "previous_chapters": [],
            "existing_messages": [],
            "same_book_memories": [],
        },
        headers=headers,
    ).json()["result"]
    state = s0["chapter_state"]
    msgs = [s0["opening_message"]]
    assert state["stage"] == "discussing_lenses"
    assert state["current_lens"] == "memorable"

    for expected_next, text in [
        ("question", "I loved the whimsical childhood drawing atmosphere."),
        ("empathy", "I wondered why adults could never see the boa constrictor."),
        ("emotion", "I really related to wanting someone to understand my imagination."),
    ]:
        t = client.post(
            "/api/ai-apps/app-10/run",
            json={
                "action": "send_message",
                "book": book_payload,
                "chapter": chapters[0],
                "chapters_meta": chapters,
                "previous_chapters": [],
                "chapter_messages": msgs,
                "chapter_state": state,
                "same_book_memories": [],
                "message": text,
            },
            headers=headers,
        ).json()["result"]
        state = t["chapter_state"]
        msgs.extend([t["user_message"], t["assistant_message"]])
        assert state["current_lens"] == expected_next

    # 4th lens -> asks if anything else to discuss
    t4 = client.post(
        "/api/ai-apps/app-10/run",
        json={
            "action": "send_message",
            "book": book_payload,
            "chapter": chapters[0],
            "chapters_meta": chapters,
            "previous_chapters": [],
            "chapter_messages": msgs,
            "chapter_state": state,
            "same_book_memories": [],
            "message": "It left me feeling nostalgic and gentle.",
        },
        headers=headers,
    ).json()["result"]
    state = t4["chapter_state"]
    msgs.extend([t4["user_message"], t4["assistant_message"]])
    assert state["stage"] == "asking_additional"
    assert t4["auto_completed"] is False

    # User says nothing more in Korean -> auto_completed=True
    t5 = client.post(
        "/api/ai-apps/app-10/run",
        json={
            "action": "send_message",
            "book": book_payload,
            "chapter": chapters[0],
            "chapters_meta": chapters,
            "previous_chapters": [],
            "chapter_messages": msgs,
            "chapter_state": state,
            "same_book_memories": [],
            "message": "추가로 이야기할 내용은 없어요. 마무리해요.",
        },
        headers=headers,
    ).json()["result"]
    assert t5["chapter_state"]["stage"] == "completed"
    assert t5["auto_completed"] is True


def test_unnatural_sentence_clarification_in_english_and_korean(client):
    headers = _register_and_login(client, "reader_clarify_user")
    chapter = {"chapter_index": 1, "title": "Chapter I.", "text": "It is a truth universally acknowledged."}
    state = {"stage": "discussing_lenses", "covered_lenses": [], "current_lens": "memorable"}

    # 1) Natural English -> NO clarification prefix
    nat_en = client.post(
        "/api/ai-apps/app-10/run",
        json={
            "action": "send_message",
            "book": {"title": "Pride and Prejudice", "author": "Jane Austen", "language_mode": "en"},
            "chapter": chapter,
            "chapters_meta": [chapter],
            "previous_chapters": [],
            "chapter_messages": [],
            "chapter_state": state,
            "same_book_memories": [],
            "message": "I really enjoyed the witty opening dialogue between Mr. and Mrs. Bennet.",
        },
        headers=headers,
    ).json()["result"]
    assert "did you mean" not in nat_en["assistant_message"]["text"].lower()

    # 2) Awkward English -> starts with clarification ("Did you mean...") then continues replying
    awk_en = client.post(
        "/api/ai-apps/app-10/run",
        json={
            "action": "send_message",
            "book": {"title": "Pride and Prejudice", "author": "Jane Austen", "language_mode": "en"},
            "chapter": chapter,
            "chapters_meta": [chapter],
            "previous_chapters": [],
            "chapter_messages": [],
            "chapter_state": state,
            "same_book_memories": [],
            "message": "I very like this chapter because he don't give up.",
        },
        headers=headers,
    ).json()["result"]
    assert awk_en["assistant_message"]["text"].startswith("Did you mean to say something like:")
    assert "I really liked" in awk_en["assistant_message"]["text"]

    # 3) Natural Korean (in ko mode) -> NO clarification prefix
    nat_ko = client.post(
        "/api/ai-apps/app-10/run",
        json={
            "action": "send_message",
            "book": {"title": "오만과 편견", "author": "제인 오스틴", "language_mode": "ko"},
            "chapter": chapter,
            "chapters_meta": [chapter],
            "previous_chapters": [],
            "chapter_messages": [],
            "chapter_state": state,
            "same_book_memories": [],
            "message": "베넷 부부의 첫 대화가 재치 있고 시대상이 잘 드러나서 재미있었어요.",
        },
        headers=headers,
    ).json()["result"]
    assert "이런 이야기를 원하시는 것인가요?" not in nat_ko["assistant_message"]["text"]

    # 4) Awkward Korean (jamo typo / broken phrasing) -> starts with "혹시 ... 이런 이야기를 원하시는 것인가요?" then replies
    awk_ko = client.post(
        "/api/ai-apps/app-10/run",
        json={
            "action": "send_message",
            "book": {"title": "오만과 편견", "author": "제인 오스틴", "language_mode": "ko"},
            "chapter": chapter,
            "chapters_meta": [chapter],
            "previous_chapters": [],
            "chapter_messages": [],
            "chapter_state": state,
            "same_book_memories": [],
            "message": "나 이거 좋아ㅏ 왜 그랬어 이유 모르겠다",
        },
        headers=headers,
    ).json()["result"]
    assert awk_ko["assistant_message"]["text"].startswith("혹시 ")
    assert "이런 이야기를 원하시는 것인가요?" in awk_ko["assistant_message"]["text"]


# ---------------------------------------------------------------------------
# Read-aloud (chapter sentence-by-sentence + discussion messages): same TTS path as English study
# ---------------------------------------------------------------------------


def test_reading_club_speak_reads_sentence_in_mock_mode(client):
    headers = _register_and_login(client, "reading_speak_user")
    res = client.post(
        "/api/ai-apps/app-10/run",
        json={"action": "speak", "text": "At dawn, Elena stood on the wooden pier.", "gender": "male"},
        headers=headers,
    )
    assert res.status_code == 200
    data = res.json()["result"]
    assert data["action"] == "speak"
    assert data["language"] == "en"
    assert data["gender"] == "male"
    assert "speech_provider" in data and "speech_model" in data

    ko = client.post(
        "/api/ai-apps/app-10/run",
        json={"action": "speak", "text": "새벽에 엘레나는 부두에 서 있었다."},
        headers=headers,
    ).json()["result"]
    assert ko["language"] == "ko"
    assert ko["gender"] == "female"


def test_reading_club_speak_rejects_empty_text(client):
    headers = _register_and_login(client, "reading_speak_empty")
    res = client.post(
        "/api/ai-apps/app-10/run", json={"action": "speak", "text": "   "}, headers=headers
    )
    assert res.status_code == 400
    assert "읽어줄 문장이 비어" in res.json()["detail"]


def test_reading_club_speech_language_detection():
    from app.ai_modules.reading_club.handler import _detect_speech_language

    assert _detect_speech_language("Hello there.") == "en"
    assert _detect_speech_language("안녕하세요. 반갑습니다.") == "ko"
    assert _detect_speech_language("吾輩は猫である。") == "ja"
    # 영어 토론 메시지 속 한글 이름 때문에 한국어로 바뀌지 않아야 합니다.
    assert _detect_speech_language("홍길동, what do you think Elena felt when she saw the lighthouse?") == "en"
    assert _detect_speech_language("엘레나는 등대를 보며 어떤 기분이었을까요? Elena") == "ko"


def test_reading_club_has_speech_slot():
    from app.core.service_model_specs import SERVICE_MODEL_SPECS

    spec = next(s for s in SERVICE_MODEL_SPECS if s["service_key"] == "app-10")
    assert any(slot["slot_key"] == "speech" for slot in spec["slots"])


def test_reading_club_multi_participant_round_robin_and_targeted_replies(client):
    headers = _register_and_login(client, "reader_group_user")

    init_res = client.post("/api/ai-apps/app-10/run", json={"action": "init"}, headers=headers)
    assert init_res.status_code == 200
    init_data = init_res.json()["result"]
    assert init_data["min_participants"] == 2
    assert init_data["max_participants"] == 5
    assert len(init_data["ai_participants"]) == 4

    chapter = {"chapter_index": 1, "title": "Chapter 1", "text": "Elena watched the dawn mist roll in."}
    book_payload = {
        "title": "Harbor Mist",
        "author": "Test Author",
        "language_mode": "ko",
        "participant_count": 4,
    }

    # Start chapter with 4 participants (1 user + 3 AI chatbots: ai_1, ai_2, ai_3)
    started = client.post(
        "/api/ai-apps/app-10/run",
        json={
            "action": "start_chapter",
            "participant_count": 4,
            "book": book_payload,
            "chapter": chapter,
            "chapters_meta": [chapter],
            "previous_chapters": [],
            "existing_messages": [],
            "same_book_memories": [],
        },
        headers=headers,
    ).json()["result"]
    assert started["participant_count"] == 4
    assert len(started["participants"]) == 3
    assert started["opening_message"]["speaker"]["id"] == "ai_1"
    state = started["chapter_state"]

    # 1) Ask everyone (Turn 1) -> all 3 AI participants answer one by one: ai_1 -> ai_2 -> ai_3
    t1 = client.post(
        "/api/ai-apps/app-10/run",
        json={
            "action": "send_message",
            "participant_count": 4,
            "book": book_payload,
            "chapter": chapter,
            "chapters_meta": [chapter],
            "previous_chapters": [],
            "chapter_messages": [started["opening_message"]],
            "chapter_state": state,
            "same_book_memories": [],
            "message": "여러분, 이 챕터의 분위기가 어땠나요?",
        },
        headers=headers,
    ).json()["result"]
    assert t1["addressed_mode"] == "everyone"
    assert t1["responded_speaker_ids"] == ["ai_1", "ai_2", "ai_3"]
    assert [m["speaker"]["id"] for m in t1["assistant_messages"]] == ["ai_1", "ai_2", "ai_3"]
    state = t1["chapter_state"]
    assert state["next_speaker_index"] == 1

    # 2) Ask everyone (Turn 2) -> speaking order rotates to ai_2 -> ai_3 -> ai_1
    t2 = client.post(
        "/api/ai-apps/app-10/run",
        json={
            "action": "send_message",
            "participant_count": 4,
            "book": book_payload,
            "chapter": chapter,
            "chapters_meta": [chapter],
            "previous_chapters": [],
            "chapter_messages": [started["opening_message"], t1["user_message"], *t1["assistant_messages"]],
            "chapter_state": state,
            "same_book_memories": [],
            "message": "다들 인물 선택에 대해서는 어떻게 생각하세요?",
        },
        headers=headers,
    ).json()["result"]
    assert t2["addressed_mode"] == "everyone"
    assert t2["responded_speaker_ids"] == ["ai_2", "ai_3", "ai_1"]
    state = t2["chapter_state"]

    # 3) Targeted via explicit target_participant_ids (single + multiple)
    t3 = client.post(
        "/api/ai-apps/app-10/run",
        json={
            "action": "send_message",
            "participant_count": 4,
            "target_participant_ids": ["ai_2"],
            "book": book_payload,
            "chapter": chapter,
            "chapters_meta": [chapter],
            "previous_chapters": [],
            "chapter_messages": [],
            "chapter_state": state,
            "same_book_memories": [],
            "message": "아까 그 선택이 왜 의아했는지 더 말해줄래요?",
        },
        headers=headers,
    ).json()["result"]
    assert t3["addressed_mode"] == "targeted"
    assert t3["responded_speaker_ids"] == ["ai_2"]
    assert len(t3["assistant_messages"]) == 1
    assert t3["assistant_messages"][0]["speaker"]["id"] == "ai_2"

    # 4) Targeted via natural name mention in message text (multiple participants)
    t4 = client.post(
        "/api/ai-apps/app-10/run",
        json={
            "action": "send_message",
            "participant_count": 4,
            "book": book_payload,
            "chapter": chapter,
            "chapters_meta": [chapter],
            "previous_chapters": [],
            "chapter_messages": [],
            "chapter_state": state,
            "same_book_memories": [],
            "message": "소라님과 @엠마 두 분은 이 장면에서 어떤 감정이 들었나요?",
        },
        headers=headers,
    ).json()["result"]
    assert t4["addressed_mode"] == "targeted"
    assert set(t4["responded_speaker_ids"]) == {"ai_1", "ai_3"}
    assert len(t4["assistant_messages"]) == 2


def test_reading_club_uses_english_name_for_english_discussion_and_korean_name_for_korean(client):
    reg = client.post(
        "/api/auth/register",
        json={
            "username": "reader_en_name_user",
            "email": "reader_en_name_user@example.com",
            "password": "Password123!",
            "name": "홍길동",
            "name_en": "Alex",
            "gender": "male",
        },
    )
    assert reg.status_code == 201
    login = client.post(
        "/api/auth/login",
        json={"username": "reader_en_name_user", "password": "Password123!"},
    )
    assert login.status_code == 200
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

    chapter = {"chapter_index": 1, "title": "Chapter 1", "text": "Dawn over the harbor."}

    # English discussion -> uses English name ("Alex"), NOT Korean name ("홍길동")
    en_res = client.post(
        "/api/ai-apps/app-10/run",
        json={
            "action": "start_chapter",
            "book": {"title": "Harbor Dawn", "language_mode": "en"},
            "chapter": chapter,
            "chapters_meta": [chapter],
            "previous_chapters": [],
            "existing_messages": [],
            "same_book_memories": [],
        },
        headers=headers,
    ).json()["result"]
    assert "Alex" in en_res["opening_message"]["text"]
    assert "홍길동" not in en_res["opening_message"]["text"]

    # Korean discussion -> uses Korean name ("홍길동")
    ko_res = client.post(
        "/api/ai-apps/app-10/run",
        json={
            "action": "start_chapter",
            "book": {"title": "항구의 새벽", "language_mode": "ko"},
            "chapter": chapter,
            "chapters_meta": [chapter],
            "previous_chapters": [],
            "existing_messages": [],
            "same_book_memories": [],
        },
        headers=headers,
    ).json()["result"]
    assert "홍길동" in ko_res["opening_message"]["text"]


def test_translate_en_to_ko_retries_when_model_echoes_english(monkeypatch):
    import asyncio
    from types import SimpleNamespace
    import pytest
    from fastapi import HTTPException
    from app.ai_modules.reading_club import handler as rc_handler

    monkeypatch.setattr(rc_handler, "get_settings", lambda: SimpleNamespace(OPENAI_MOCK_MODE=False))

    calls = []

    class DummyClient:
        async def chat_completion(self, messages, temperature=0.2):
            calls.append(messages)
            if len(calls) == 1:
                # First call echoes English
                return "Let's chat about Chapter 1 from Pride and Prejudice!"
            return "오만과 편견의 1장에 대해 이야기해 볼까요!"

    translated = asyncio.run(
        rc_handler._translate_en_to_ko(DummyClient(), "Let's chat about Chapter 1 from Pride and Prejudice!")
    )
    assert len(calls) == 2
    assert translated == "오만과 편견의 1장에 대해 이야기해 볼까요!"

    class AlwaysEnglishClient:
        async def chat_completion(self, messages, temperature=0.2):
            return "Still English text only."

    with pytest.raises(HTTPException) as exc_info:
        asyncio.run(rc_handler._translate_en_to_ko(AlwaysEnglishClient(), "Hello world!"))
    assert exc_info.value.status_code == 502


def test_reading_club_custom_selected_participants(client):
    headers = _register_and_login(client, "reader_pick_members")
    chapter = {"chapter_index": 1, "title": "Chapter 1", "text": "The ship left at dawn."}
    book_payload = {
        "title": "Dawn Voyage",
        "language_mode": "ko",
        "participant_count": 3,
        "selected_participant_ids": ["ai_2", "ai_4"],
    }

    started = client.post(
        "/api/ai-apps/app-10/run",
        json={
            "action": "start_chapter",
            "participant_count": 3,
            "selected_participant_ids": ["ai_2", "ai_4"],
            "book": book_payload,
            "chapter": chapter,
            "chapters_meta": [chapter],
            "previous_chapters": [],
            "existing_messages": [],
            "same_book_memories": [],
        },
        headers=headers,
    ).json()["result"]
    assert [p["id"] for p in started["participants"]] == ["ai_2", "ai_4"]
    assert started["opening_message"]["speaker"]["id"] == "ai_2"

    reply = client.post(
        "/api/ai-apps/app-10/run",
        json={
            "action": "send_message",
            "participant_count": 3,
            "selected_participant_ids": ["ai_2", "ai_4"],
            "book": book_payload,
            "chapter": chapter,
            "chapters_meta": [chapter],
            "previous_chapters": [],
            "chapter_messages": [started["opening_message"]],
            "chapter_state": started["chapter_state"],
            "same_book_memories": [],
            "message": "두 분은 이 시작 장면이 어땠나요?",
        },
        headers=headers,
    ).json()["result"]
    assert reply["addressed_mode"] == "everyone"
    assert reply["responded_speaker_ids"] == ["ai_2", "ai_4"]

    # Answering the last speaker's (ai_4) question without naming anyone or asking a new question -> ai_4 replies automatically
    last_msg = reply["assistant_messages"][-1]
    assert last_msg["speaker"]["id"] == "ai_4"
    answer_reply = client.post(
        "/api/ai-apps/app-10/run",
        json={
            "action": "send_message",
            "participant_count": 3,
            "selected_participant_ids": ["ai_2", "ai_4"],
            "book": book_payload,
            "chapter": chapter,
            "chapters_meta": [chapter],
            "previous_chapters": [],
            "chapter_messages": [started["opening_message"], reply["user_message"], *reply["assistant_messages"]],
            "chapter_state": reply["chapter_state"],
            "same_book_memories": [],
            "message": "저는 새벽 항구의 고요한 분위기가 가장 인상 깊었어요.",
        },
        headers=headers,
    ).json()["result"]
    assert answer_reply["addressed_mode"] == "targeted"
    assert answer_reply["responded_speaker_ids"] == ["ai_4"]


def test_reading_club_storage_and_txt_splitter_edge_cases():
    from app.ai_modules.reading_club import storage, txt_splitter

    # storage.cosine_similarity edge cases
    assert storage.cosine_similarity([], [1.0]) == 0.0
    assert storage.cosine_similarity([1.0, 2.0], [1.0]) == 0.0
    assert storage.cosine_similarity([0.0, 0.0], [1.0, 2.0]) == 0.0
    assert round(storage.cosine_similarity([1.0, 0.0], [1.0, 0.0]), 4) == 1.0

    # storage.rank_same_book_related_memories filtering & cross-chapter bonus
    assert storage.rank_same_book_related_memories(
        memories=[], query_vector=[1.0], current_chapter_index=1, allowed_chapter_indices={1}
    ) == []
    memories = [
        "not-a-dict",
        {"chapter_index": 5, "vector": [1.0, 0.0]},  # spoiler blocked
        {"chapter_index": 1, "vector": [0.0, 1.0]},  # below min_score
        {"chapter_index": 2, "memory_id": "m2", "vector": [0.9, 0.1], "summary_text": "ch2"},
        {"chapter_index": 1, "memory_id": "m1", "vector": [0.92, 0.08], "summary_text": "ch1"},
    ]
    ranked = storage.rank_same_book_related_memories(
        memories=memories,
        query_vector=[1.0, 0.0],
        current_chapter_index=1,
        allowed_chapter_indices={1, 2},
        top_k=2,
        min_score=0.2,
    )
    assert [m["memory_id"] for m in ranked] == ["m2", "m1"]

    # storage.extract_relevant_excerpt_from_text & build_current_chapter_context
    assert storage.extract_relevant_excerpt_from_text("", "harbor") == ("", 0)
    assert storage.extract_relevant_excerpt_from_text("some text", "!") == ("", 0)
    assert storage.extract_relevant_excerpt_from_text("alpha beta", "zzzz") == ("", 0)
    excerpt, overlap = storage.extract_relevant_excerpt_from_text(
        "Intro paragraph.\n\nThe harbor dawn ship sailed away.\n\nUnrelated.",
        "harbor ship",
        max_chars=200,
    )
    assert "harbor dawn ship" in excerpt and overlap == 2

    long_text = ("A" * 5000) + "\n\nThe secret lantern glowed near the harbor.\n\n" + ("B" * 4000)
    ctx_rel = storage.build_current_chapter_context(long_text, query_text="secret lantern harbor", max_chars=8000)
    assert "[...Relevant Passage...]" in ctx_rel
    ctx_mid = storage.build_current_chapter_context(long_text, query_text="nonexistent_token_xyz", max_chars=8000)
    assert "[...Middle Excerpt...]" in ctx_mid

    # txt_splitter helpers
    assert txt_splitter._roman_to_int("XIV") == 14
    assert txt_splitter._roman_to_int("INVALID") is None
    assert txt_splitter._roman_to_int("") is None
    assert txt_splitter._clean_chapter_marker_title("[Chapter I.]") == "Chapter I."
    assert txt_splitter._clean_chapter_marker_title("Chapter I.]") == "Chapter I."

    gutenberg = (
        "Header noise\n*** START OF THE PROJECT GUTENBERG EBOOK TEST ***\n"
        "Contents\nChapter 1. Dawn\nChapter 2. Noon\n\n\n"
        "Chapter 1. Dawn\n" + ("Morning story line. " * 20) + "\n"
        "Chapter 2. Noon\n" + ("Noon story line. " * 20) + "\n"
        "*** END OF THE PROJECT GUTENBERG EBOOK TEST ***\nLicense footer"
    )
    cleaned, offset, excluded = txt_splitter._strip_gutenberg_boilerplate(gutenberg)
    assert "Project Gutenberg Header" in excluded
    assert "Project Gutenberg License / Footer" in excluded
    assert offset > 0 and "License footer" not in cleaned

    has_toc, entries, body_off = txt_splitter._extract_toc_from_prefix(cleaned)
    assert has_toc is True and len(entries) >= 2
    positions = txt_splitter._find_heading_positions(cleaned, entries, body_off)
    assert len(positions) == 2

    # Full analyze_and_split_txt via Gutenberg + TOC text
    result = txt_splitter.analyze_and_split_txt(gutenberg.encode("utf-8"))
    assert len(result.chapters) >= 2


def test_reading_club_handler_validation_and_error_branches(client):
    headers = _register_and_login(client, "reader_val_err")

    assert client.post("/api/ai-apps/app-10/run", json={"action": "unknown_action"}, headers=headers).status_code == 400
    assert client.post("/api/ai-apps/app-10/run", json={"action": "split_book", "text": ""}, headers=headers).status_code == 400
    assert client.post("/api/ai-apps/app-10/run", json={"action": "start_chapter"}, headers=headers).status_code == 200
    assert client.post("/api/ai-apps/app-10/run", json={"action": "send_message", "message": ""}, headers=headers).status_code == 400
    assert client.post("/api/ai-apps/app-10/run", json={"action": "speak", "text": ""}, headers=headers).status_code == 400
    assert client.post("/api/ai-apps/app-10/run", json={"action": "translate", "text": ""}, headers=headers).status_code == 400

    # Valid speak & translate in mock mode
    sp = client.post(
        "/api/ai-apps/app-10/run",
        json={"action": "speak", "text": "Hello from reading club!", "speaker_id": "ai_1", "language": "en"},
        headers=headers,
    )
    assert sp.status_code == 200
    tr = client.post(
        "/api/ai-apps/app-10/run",
        json={"action": "translate_message", "text": "Hello from reading club!"},
        headers=headers,
    )
    assert tr.status_code in (200, 400)

    # Init endpoint
    init_res = client.post("/api/ai-apps/app-10/run", json={"action": "init"}, headers=headers)
    assert init_res.status_code == 200


def test_reading_club_participant_persona_customization(client):
    from app.ai_modules.reading_club.handler import (
        _build_group_participant_instruction,
        _get_active_ai_participants,
    )

    headers = _register_and_login(client, "reader_persona")
    init_res = client.post("/api/ai-apps/app-10/run", json={"action": "init"}, headers=headers)
    assert init_res.status_code == 200
    presets = init_res.json()["result"]["persona_presets"]
    assert len(presets) >= 6
    assert any(p["id"] == "humorous" for p in presets)

    overrides = {
        "ai_1": {
            "preset_id": "humorous",
            "role_ko": "유쾌한 드립러",
            "persona_text": "가벼운 농담과 재치 있는 비유로 부담 없이 대화한다.",
        },
        "ai_2": {
            "preset_id": "philosophical",
        },
    }
    active = _get_active_ai_participants(3, ["ai_1", "ai_2"], overrides)
    assert active[0]["role_ko"] == "유쾌한 드립러"
    assert active[0]["preset_id"] == "humorous"
    assert "가벼운 농담" in active[0]["persona_en"]
    assert active[1]["role_ko"] == "철학·주제 탐구자"

    prompt = _build_group_participant_instruction(
        active_ai=active,
        responders=active,
        is_targeted=False,
        reply_lang="ko",
    )
    assert "가벼운 농담" in prompt

    start_res = client.post(
        "/api/ai-apps/app-10/run",
        json={
            "action": "start_chapter",
            "participant_count": 3,
            "selected_participant_ids": ["ai_1", "ai_2"],
            "participant_personas": overrides,
            "book": {"title": "The Little Prince", "language_mode": "ko"},
            "chapter": {"chapter_index": 1, "title": "Chapter 1", "text": "Once upon a time..."},
            "chapters_meta": [{"chapter_index": 1, "title": "Chapter 1", "status": "not_started"}],
        },
        headers=headers,
    )
    assert start_res.status_code == 200
    participants = start_res.json()["result"]["participants"]
    assert participants[0]["role_ko"] == "유쾌한 드립러"
    assert participants[0]["preset_id"] == "humorous"
    assert participants[1]["role_ko"] == "철학·주제 탐구자"


def test_txt_splitter_covers_encodings_marker_families_front_matter_and_oversized_paragraphs():
    from app.ai_modules.reading_club import txt_splitter

    # Encoding fallbacks: CP949 Korean + invalid raw bytes (latin-1 fallback)
    cp949_bytes = "한글 인코딩 테스트입니다.".encode("cp949")
    assert txt_splitter.decode_txt_bytes(cp949_bytes) == "한글 인코딩 테스트입니다."
    assert len(txt_splitter.decode_txt_bytes(b"\xff\xfe\x80\x81")) >= 1

    # Marker validation guards
    assert txt_splitter._is_valid_marker_rest(" was a dark night.", "Chapter 1 was a dark night.") is False
    assert txt_splitter._is_valid_marker_rest(" title,", "Chapter 1 title,") is False
    assert txt_splitter._is_valid_marker_rest(" .... 12", "Chapter 1 .... 12") is False
    assert txt_splitter._is_valid_marker_rest(": Dawn", "Chapter 1: Dawn") is True

    # Tier 2: Korean chapters with front matter
    kr_book = (
        "서문\n" + ("이 책의 머리말입니다. " * 6) + "\n\n"
        "제1장 시작\n" + ("첫 번째 장의 본문 이야기가 길게 이어집니다. " * 6) + "\n\n"
        "제2장 전개\n" + ("두 번째 장의 본문 이야기가 길게 이어집니다. " * 6) + "\n"
    )
    kr_res = txt_splitter.analyze_and_split_txt(kr_book.encode("utf-8"))
    assert kr_res.split_method == "txt_chapter_markers"
    assert len(kr_res.chapters) == 2
    assert any("서문" in s for s in kr_res.excluded_sections)

    # Tier 2: Part/Book, Section, Bare Roman, Bare Arabic
    part_book = (
        "Preface\n" + ("Opening remarks for readers. " * 6) + "\n\n"
        "Part I: Departure\n" + ("Journey begins across the valley. " * 6) + "\n\n"
        "Part II: Arrival\n" + ("The travelers finally reach the coast. " * 6) + "\n"
    )
    assert txt_splitter.analyze_and_split_txt(part_book.encode("utf-8")).split_method == "txt_chapter_markers"

    sec_book = (
        "Section 1\n" + ("First section discussion body text. " * 6) + "\n\n"
        "Section 2\n" + ("Second section discussion body text. " * 6) + "\n"
    )
    assert txt_splitter.analyze_and_split_txt(sec_book.encode("utf-8")).split_method == "txt_chapter_markers"

    roman_book = (
        "Introductory text before chapter one.\n\n"
        "I\n\n" + ("Roman chapter one body paragraph content. " * 6) + "\n\n"
        "II\n\n" + ("Roman chapter two body paragraph content. " * 6) + "\n\n"
        "III\n\n" + ("Roman chapter three body paragraph content. " * 6) + "\n"
    )
    roman_res = txt_splitter.analyze_and_split_txt(roman_book.encode("utf-8"))
    assert roman_res.split_method == "txt_chapter_markers"
    assert [c.title for c in roman_res.chapters] == ["Chapter I", "Chapter II", "Chapter III"]

    arabic_book = (
        "1\n\n" + ("Arabic chapter one body paragraph content. " * 6) + "\n\n"
        "2\n\n" + ("Arabic chapter two body paragraph content. " * 6) + "\n\n"
        "3\n\n" + ("Arabic chapter three body paragraph content. " * 6) + "\n"
    )
    arabic_res = txt_splitter.analyze_and_split_txt(arabic_book.encode("utf-8"))
    assert arabic_res.split_method == "txt_chapter_markers"
    assert len(arabic_res.chapters) == 3

    # Tier 3: Strip leading Preface + split oversized paragraph & sentence safely by max_bytes
    front_text = "Preface\nOpening note.\n1. Story Start\nMain prose paragraph."
    cleaned, excluded = txt_splitter._strip_front_matter_blocks(front_text)
    assert excluded == ["Preface"]
    assert cleaned.startswith("1. Story Start")

    long_sentence = "가나다라마바사아자차카타파하" * 15
    chunks = txt_splitter.split_text_by_30k_paragraphs(
        f"첫 번째 짧은 문장입니다. {long_sentence}. 마지막 문장입니다.",
        max_bytes=120,
    )
    assert len(chunks) >= 4
    assert all(c.byte_size <= 120 for c in chunks)


def test_reading_club_handler_prompts_and_non_mock_llm_flows(client, monkeypatch):
    import json
    from types import SimpleNamespace
    from app.ai_modules.reading_club import handler as rc

    # 1) _extract_json_object variants
    assert rc._extract_json_object("") is None
    assert rc._extract_json_object('```json\n{"k": 1}\n```') == {"k": 1}
    assert rc._extract_json_object('prefix {"k": 2} suffix') == {"k": 2}
    assert rc._extract_json_object("plain text") is None

    # 2) _build_discussion_system_prompt across all directives, languages, and spoiler blocks
    policy = {
        "blocked_future_chapters": [{"chapter_index": 3, "title": "Ch 3"}],
        "allowed_future_chapters": [{"chapter_index": 4, "title": "Ch 4"}],
    }
    for directive in (
        "opening",
        "next_lens:question",
        "ask_additional_or_finish",
        "discuss_additional_and_recheck",
        "close_chapter",
        "other",
    ):
        for lang in ("en", "ko"):
            prompt = rc._build_discussion_system_prompt(
                book_title="The Great Book",
                book_author="Author A",
                chapter_index=2,
                chapter_title="Chapter 2",
                spoiler_policy=policy,
                previous_summaries=[{"chapter_index": 1, "title": "Ch 1", "summary": "Intro summary"}],
                retrieved_prev_excerpts=[{"chapter_index": 1, "title": "Ch 1", "excerpt": "Old quote"}],
                current_chapter_text="Current chapter body.",
                related_memories=[{"chapter_index": 1, "chapter_title": "Ch 1", "similarity_percent": 88, "summary_text": "Note"}],
                reply_lang=lang,
                turn_directive=directive,
                chapter_state={"current_lens": "memorable"},
                reader_name="민수",
            )
            assert "The Great Book" in prompt and "민수" in prompt

    # 3) _build_group_participant_instruction variants
    all_ai = rc._get_active_ai_participants(4)
    assert "YOUR CHARACTER" in rc._build_group_participant_instruction(
        active_ai=[all_ai[0]], responders=[all_ai[0]], is_targeted=False, reply_lang="en"
    )
    assert "specifically addressed YOU" in rc._build_group_participant_instruction(
        active_ai=all_ai, responders=[all_ai[0]], is_targeted=True, reply_lang="en"
    )
    assert "MULTI-PARTICIPANT" in rc._build_group_participant_instruction(
        active_ai=all_ai, responders=all_ai[:2], is_targeted=False, reply_lang="ko"
    )

    # 4) Non-mock LLM flows via injected fake client
    class FakeReadingClient:
        provider = "openai"
        default_model = "fake-chat"
        embedding_provider = "openai"
        embedding_model = "fake-emb"
        speech_provider = "openai"
        speech_model = "fake-tts"

        def __init__(self, responses):
            self._responses = list(responses)

        async def chat_completion(self, **_kwargs):
            nxt = self._responses.pop(0)
            if isinstance(nxt, Exception):
                raise nxt
            return nxt

        async def create_embeddings(self, texts, **_kwargs):
            return {"vectors": [[0.1, 0.2, 0.3] for _ in texts]}

    headers = _register_and_login(client, "reader_nonmock_u")
    monkeypatch.setattr(rc, "get_settings", lambda: SimpleNamespace(OPENAI_MOCK_MODE=False))

    def install(responses):
        fake = FakeReadingClient(responses)
        monkeypatch.setattr(rc, "get_openai_client", lambda *_a, **_kw: fake)

    # generate_outline non-mock (filters Preface, keeps real chapters) + fallback on error
    install([json.dumps(["Preface", "Chapter 1: Dawn", "Chapter 2: Storm"])])
    out_res = client.post(
        "/api/ai-apps/app-10/run",
        json={"action": "generate_outline", "title": "Ocean Tales", "author": "Kim"},
        headers=headers,
    )
    assert out_res.status_code == 200
    assert [c["title"] for c in out_res.json()["result"]["chapters"]] == ["Chapter 1: Dawn", "Chapter 2: Storm"]

    install([RuntimeError("outline err")])
    out_fb = client.post(
        "/api/ai-apps/app-10/run",
        json={"action": "generate_outline", "title": "Ocean Tales"},
        headers=headers,
    )
    assert out_fb.status_code == 200 and len(out_fb.json()["result"]["chapters"]) == 5

    # start_chapter non-mock (summarizes previous chapter + generates opening)
    install([
        "Chapter 1 introduced the seaside town and the protagonist's arrival.",
        "Hello 민수! What image from Chapter 2 stood out most to you?",
    ])
    start_res = client.post(
        "/api/ai-apps/app-10/run",
        json={
            "action": "start_chapter",
            "reader_name": "민수",
            "book": {"title": "Ocean Tales", "author": "Kim", "language_mode": "en", "participant_count": 3},
            "chapter": {"chapter_index": 2, "title": "Chapter 2: Storm", "text": "The storm hit the harbor."},
            "chapters_meta": [
                {"chapter_index": 1, "title": "Chapter 1: Dawn", "status": "completed"},
                {"chapter_index": 2, "title": "Chapter 2: Storm", "status": "in_progress"},
                {"chapter_index": 3, "title": "Chapter 3: Calm", "status": "not_started"},
            ],
            "previous_chapters": [
                {"chapter_index": 1, "title": "Chapter 1: Dawn", "summary": "", "summary_source_text": "Dawn broke quietly over the harbor."}
            ],
        },
        headers=headers,
    )
    assert start_res.status_code == 200
    st_data = start_res.json()["result"]
    assert len(st_data["generated_summaries"]) == 1
    assert "Chapter 2" in st_data["opening_message"]["text"]

    # send_message non-mock (Korean -> English auto-translate + multi-participant JSON replies)
    p1_id, p2_id = st_data["participants"][0]["id"], st_data["participants"][1]["id"]
    install([
        "The storm scene felt intense and vivid.",
        json.dumps({
            "replies": [
                {"speaker_id": p1_id, "text": "I felt the same intensity!"},
                {"speaker_id": p2_id, "text": "Which moment felt most tense to you?"},
            ]
        }),
    ])
    msg_res = client.post(
        "/api/ai-apps/app-10/run",
        json={
            "action": "send_message",
            "reader_name": "민수",
            "book": {"title": "Ocean Tales", "language_mode": "en", "participant_count": 3},
            "chapter": {"chapter_index": 2, "title": "Chapter 2: Storm", "text": "The storm hit the harbor."},
            "chapters_meta": [{"chapter_index": 2, "title": "Chapter 2: Storm", "status": "in_progress"}],
            "message": "폭풍 장면이 정말 생생했어요.",
            "chapter_state": st_data["chapter_state"],
        },
        headers=headers,
    )
    assert msg_res.status_code == 200
    m_data = msg_res.json()["result"]
    assert m_data["user_message"]["text"] == "폭풍 장면이 정말 생생했어요."
    assert len(m_data["assistant_messages"]) == 2

    # translate_message non-mock: success + failure (non-Korean output -> 502)
    install(["폭풍 장면이 매우 강렬했어요."])
    tr_ok = client.post(
        "/api/ai-apps/app-10/run",
        json={"action": "translate_message", "text": "The storm scene was intense."},
        headers=headers,
    )
    assert tr_ok.status_code == 200
    assert "폭풍" in tr_ok.json()["result"]["korean_translation"]

    install(["Still English only", "Still English only"])
    tr_fail = client.post(
        "/api/ai-apps/app-10/run",
        json={"action": "translate_message", "text": "The storm scene was intense."},
        headers=headers,
    )
    assert tr_fail.status_code == 502


def test_reading_club_state_pacing_mock_replies_and_previous_summaries(monkeypatch):
    import asyncio
    from types import SimpleNamespace
    from app.ai_modules.reading_club import handler as rc

    # _advance_chapter_state transitions: asking_additional, completed, lens progression
    st, d = rc._advance_chapter_state(
        {"stage": "asking_additional", "covered_lenses": ["memorable"]},
        focus_tag="",
        raw_user_text="없어요 마무리해요",
        delivered_text="no more topics",
    )
    assert st["stage"] == "completed" and d == "close_chapter"

    st, d = rc._advance_chapter_state(
        {"stage": "asking_additional", "covered_lenses": ["memorable"]},
        focus_tag="",
        raw_user_text="하나 더 이야기하고 싶어요",
        delivered_text="I have another point about the symbol",
    )
    assert st["stage"] == "asking_additional" and d == "discuss_additional_and_recheck"

    st, d = rc._advance_chapter_state(
        {"stage": "completed", "covered_lenses": list(rc.LENS_ORDER)},
        focus_tag="",
        raw_user_text="없어요",
        delivered_text="no thanks",
    )
    assert d == "close_chapter"

    st, d = rc._advance_chapter_state(
        {"stage": "completed", "covered_lenses": list(rc.LENS_ORDER)},
        focus_tag="",
        raw_user_text="추가 질문 있어요",
        delivered_text="Wait I want to discuss the ending again",
    )
    assert st["stage"] == "asking_additional" and d == "discuss_additional_and_recheck"

    st, d = rc._advance_chapter_state(
        {"stage": "discussing_lenses", "covered_lenses": [], "current_lens": None},
        focus_tag="",
        raw_user_text="인상 깊었어요",
        delivered_text="Very memorable",
    )
    assert d.startswith("next_lens:")

    # _build_mock_reply across ko/en and all directives + related_memories / retrieved_prev
    for lang in ("ko", "en"):
        for directive in (
            "close_chapter",
            "ask_additional_or_finish",
            "discuss_additional_and_recheck",
            "next_lens:question",
            "next_lens:empathy",
            "next_lens:emotion",
            "next_lens:memorable",
        ):
            r = rc._build_mock_reply(
                chapter_index=2,
                chapter_title="Ch 2",
                reply_lang=lang,
                turn_directive=directive,
                retrieved_prev=[{"chapter_index": 1, "excerpt": "prev"}],
                related_memories=[{"chapter_index": 1, "summary": "mem"}] if directive.startswith("next_lens") else [],
                reader_name="민수",
            )
            assert isinstance(r, str) and len(r) > 10

    # _summarize_missing_previous_chapters: mock + non-mock (valid, empty, exception)
    prev = [
        "skip_non_dict",
        {"chapter_index": 0, "title": "Invalid"},
        {"chapter_index": 1, "title": "Ch 1", "summary": "Existing summary"},
        {"chapter_index": 2, "title": "Ch 2", "summary_source_text": "The hero set sail at dawn."},
        {"chapter_index": 3, "title": "Ch 3", "summary_source_text": ""},
    ]
    monkeypatch.setattr(rc, "get_settings", lambda: SimpleNamespace(OPENAI_MOCK_MODE=True))
    all_m, gen_m = asyncio.run(
        rc._summarize_missing_previous_chapters(
            client=None, book_title="Sea", previous_chapters=prev, current_chapter_index=4
        )
    )
    assert len(all_m) == 3 and len(gen_m) == 2

    class FakeSummClient:
        def __init__(self, reply=None, fail=False):
            self._reply = reply
            self._fail = fail

        async def chat_completion(self, **_kw):
            if self._fail:
                raise RuntimeError("boom")
            return self._reply

    monkeypatch.setattr(rc, "get_settings", lambda: SimpleNamespace(OPENAI_MOCK_MODE=False))
    _, gen_ok = asyncio.run(
        rc._summarize_missing_previous_chapters(
            client=FakeSummClient("Concise summary."), book_title="Sea", previous_chapters=prev, current_chapter_index=4
        )
    )
    assert gen_ok[0]["summary"] == "Concise summary."

    _, gen_empty = asyncio.run(
        rc._summarize_missing_previous_chapters(
            client=FakeSummClient(""), book_title="Sea", previous_chapters=prev, current_chapter_index=4
        )
    )
    assert "Summary of Ch 2" in gen_empty[0]["summary"]

    _, gen_err = asyncio.run(
        rc._summarize_missing_previous_chapters(
            client=FakeSummClient(fail=True), book_title="Sea", previous_chapters=prev, current_chapter_index=4
        )
    )
    assert "Summary of Ch 2" in gen_err[0]["summary"]






