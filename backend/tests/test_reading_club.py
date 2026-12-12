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


def test_magpie_without_korean_voice_falls_back_to_browser_voice():
    import asyncio

    from app.core.openai_client import ActiveAIConfig, OpenAIClientWrapper

    wrapper = OpenAIClientWrapper(ActiveAIConfig(provider="custom", model="gpt-oss-120b", service_key="app-10"))
    res = asyncio.run(wrapper._synthesize_magpie(text="안녕하세요", language="ko", gender="female", tone="calm"))
    assert res["is_fallback"] is True
    assert res["audio_url"] is None
    assert "브라우저 기본 음성" in res["fallback_notice"]
