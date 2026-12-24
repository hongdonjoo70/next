import pytest

from app.ai_modules.life_doc import db as life_doc_db


@pytest.fixture(autouse=True)
def isolated_life_doc_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("LIFE_DOC_DB_DIR", str(tmp_path / "life_doc_dbs"))
    monkeypatch.delenv("LIFE_DOC_DB_PATH", raising=False)
    life_doc_db.reset_initialized_cache()
    yield
    life_doc_db.reset_initialized_cache()


def _register_and_login(client, username: str) -> dict[str, str]:
    res = client.post(
        "/api/auth/register",
        json={
            "username": username,
            "name": f"유저_{username}",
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


def test_life_doc_upload_tasks_chat_and_per_user_isolation(client):
    headers_a = _register_and_login(client, "lifedoc_user_a")
    headers_b = _register_and_login(client, "lifedoc_user_b")

    # 1) Portal service registration
    svc = client.get("/api/services/app-17", headers=headers_a)
    assert svc.status_code == 200
    assert svc.json()["name"] == "생활서류 비서"

    run_res = client.post("/api/ai-apps/app-17/run", json={}, headers=headers_a)
    assert run_res.status_code == 200
    assert run_res.json()["result"]["ok"] is True

    # 2) Upload a document via text form field (rule-based analysis under mock mode)
    sample_text = (
        "국민건강보험공단 지역가입자 보험료 정산 안내\n"
        "■ 납부 금액\n"
        "- 정산 보험료: 120,000원\n"
        "■ 납부 기한\n"
        "- 2026년 12월 25일 18:00까지 계좌이체 또는 가상계좌로 납부해 주세요.\n"
        "■ 필요 서류\n"
        "- 신분증 사본 (분할납부 신청 시 필수)\n"
    )
    up = client.post(
        "/api/life-doc/documents",
        data={"text": sample_text},
        headers=headers_a,
    )
    assert up.status_code == 201
    doc = up.json()
    doc_id = doc["id"]
    assert doc["analysis"]["doc_type"]
    assert len(doc["tasks"]) >= 1

    # 3) Per-user isolation: user B cannot see user A's document or tasks
    assert client.get("/api/life-doc/documents", headers=headers_b).json() == []
    assert client.get(f"/api/life-doc/documents/{doc_id}", headers=headers_b).status_code == 404

    # 4) Toggle a task done and chat with the document
    task_id = doc["tasks"][0]["id"]
    patched = client.patch(
        f"/api/life-doc/tasks/{task_id}",
        json={"done": True},
        headers=headers_a,
    )
    assert patched.status_code == 200
    assert patched.json()["done"] is True

    chat_res = client.post(
        f"/api/life-doc/documents/{doc_id}/chat",
        json={"message": "언제까지 얼마를 납부해야 하나요?"},
        headers=headers_a,
    )
    assert chat_res.status_code == 200
    assert chat_res.json()["assistant"]["content"]

    msgs = client.get(f"/api/life-doc/documents/{doc_id}/messages", headers=headers_a)
    assert msgs.status_code == 200
    assert len(msgs.json()) >= 2

    assert client.delete(f"/api/life-doc/documents/{doc_id}/messages", headers=headers_a).status_code == 204
    assert client.delete(f"/api/life-doc/documents/{doc_id}", headers=headers_a).status_code == 204


def test_life_doc_router_edges_and_ai_ctx_providers(client, monkeypatch):
    from types import SimpleNamespace
    from app.ai_modules.life_doc import router as ld_router

    headers = _register_and_login(client, "lifedoc_edge_u")

    # Health endpoint
    h = client.get("/api/life-doc/health", headers=headers)
    assert h.status_code == 200 and h.json()["status"] == "ok"

    # Upload validation errors: empty, too short, >5MB, unsupported extension
    assert client.post("/api/life-doc/documents", headers=headers).status_code == 400
    assert client.post("/api/life-doc/documents", data={"text": "짧음"}, headers=headers).status_code == 400
    assert client.post(
        "/api/life-doc/documents",
        files={"file": ("big.txt", b"a" * (ld_router.MAX_UPLOAD + 1), "text/plain")},
        headers=headers,
    ).status_code == 413
    assert client.post(
        "/api/life-doc/documents",
        files={"file": ("bad.xyz", b"hello world content", "application/octet-stream")},
        headers=headers,
    ).status_code == 400

    # Valid .txt file upload
    txt_bytes = (
        "지방세 정기분 재산세 납부 안내문입니다.\n"
        "납부 금액: 85,000원\n"
        "납부 기한: 2026년 12월 28일까지 가상계좌 납부\n"
    ).encode("utf-8")
    up = client.post(
        "/api/life-doc/documents",
        files={"file": ("tax_notice.txt", txt_bytes, "text/plain")},
        headers=headers,
    )
    assert up.status_code == 201
    doc = up.json()
    doc_id = doc["id"]

    # List documents & list tasks
    docs = client.get("/api/life-doc/documents", headers=headers)
    assert docs.status_code == 200 and len(docs.json()) == 1
    tasks = client.get("/api/life-doc/tasks", headers=headers)
    assert tasks.status_code == 200 and len(tasks.json()) >= 1

    # Patch task due_date valid & invalid & 404
    tid = tasks.json()[0]["id"]
    assert client.patch(f"/api/life-doc/tasks/{tid}", json={"due_date": "bad-date"}, headers=headers).status_code == 400
    ok_patch = client.patch(f"/api/life-doc/tasks/{tid}", json={"due_date": "2026-12-29", "title": "수정 할일"}, headers=headers)
    assert ok_patch.status_code == 200 and ok_patch.json()["title"] == "수정 할일"
    assert client.patch("/api/life-doc/tasks/999999", json={"done": True}, headers=headers).status_code == 404

    # 404 & blank chat guards
    assert client.delete("/api/life-doc/documents/999999", headers=headers).status_code == 404
    assert client.get("/api/life-doc/documents/999999/messages", headers=headers).status_code == 404
    assert client.delete("/api/life-doc/documents/999999/messages", headers=headers).status_code == 404
    assert client.post("/api/life-doc/documents/999999/chat", json={"message": "안녕"}, headers=headers).status_code == 404
    assert client.post(f"/api/life-doc/documents/{doc_id}/chat", json={"message": "   "}, headers=headers).status_code == 400

    # _build_life_doc_ai_ctx for openai, nvidia, custom in non-mock mode
    fake_settings = SimpleNamespace(
        OPENAI_MOCK_MODE=False,
        OPENAI_DEFAULT_MODEL="gpt-4o-mini",
        OPENAI_EMBEDDING_MODEL="text-embedding-3-small",
        OPENAI_API_KEY="sk-test",
        OPENAI_BASE_URL="https://api.openai.com/v1",
        NVIDIA_EMBEDDING_MODEL="nv-emb",
        NVIDIA_API_KEY="nv-key",
        NVIDIA_BASE_URL="https://integrate.api.nvidia.com/v1",
        CUSTOM_AI_EMBEDDING_MODEL="cust-emb",
        CUSTOM_AI_API_KEY="",
        CUSTOM_AI_BASE_URL="http://localhost:11434/v1",
    )
    monkeypatch.setattr(ld_router, "get_settings", lambda: fake_settings)
    for prov in ("openai", "nvidia", "custom"):
        monkeypatch.setattr(
            ld_router,
            "build_active_ai_config",
            lambda _db, _uid, service_key="app-17", p=prov: SimpleNamespace(
                provider=p, model="m", custom_base_url="", slot_models={}
            ),
        )
        ctx = ld_router._build_life_doc_ai_ctx(None, 1)
        assert ctx["mock"] is False
        assert ctx["base_url"]


def test_life_doc_document_search_embeddings_and_knowledge(tmp_path, monkeypatch):
    from app.ai_modules.life_doc import ai_service as ld_ai, document_search as rag

    # chunk_text with oversized line & overlap
    long_line = "가" * 900 + "\n둘째줄입니다\n셋째줄입니다"
    chunks = rag.chunk_text(long_line, size=200)
    assert len(chunks) >= 5

    # parse_knowledge without --- and with metadata header
    assert rag.parse_knowledge("본문만 있음") == ({}, "본문만 있음")
    meta, body = rag.parse_knowledge("제목: 분할납부 안내\n출처: https://example.com\n기준일: 2026-01\n---\n분할납부 신청 방법")
    assert meta["title"] == "분할납부 안내" and meta["url"] == "https://example.com"
    assert "분할납부" in body

    # core_terms synonyms & generic filtering
    assert rag.core_terms("납부 기한이 언제야?") == set()
    assert "분할" in rag.core_terms("분납하려면 어떻게 해?")

    # Knowledge directory indexing + search with vector embeddings and LLMError fallback
    kdir = tmp_path / "knowledge"
    kdir.mkdir()
    (kdir / "_TEMPLATE.txt").write_text("ignored", encoding="utf-8")
    (kdir / "installment.txt").write_text(
        "제목: 건강보험 분할납부 안내\n출처: https://nhis.example\n기준일: 2026-05\n---\n지역가입자 분할납부는 지사 또는 고객센터에서 신청합니다.",
        encoding="utf-8",
    )
    monkeypatch.setenv("LIFE_DOC_KNOWLEDGE_DIR", str(kdir))

    tok = life_doc_db.set_active_user_id(9991)
    try:
        life_doc_db.ensure_initialized()

        # 1) Fake embeddings enabled
        monkeypatch.setattr(ld_ai, "has_key", lambda: True)
        monkeypatch.setattr(ld_ai, "embed", lambda texts: [[1.0, 0.0] for _ in texts])
        assert rag.index_knowledge() == 1
        # Second call hits unchanged hash cache
        assert rag.index_knowledge() == 1

        k_hits = rag.search_knowledge("분납 신청 방법 알려줘")
        assert len(k_hits) == 1 and k_hits[0]["title"] == "건강보험 분할납부 안내"
        assert rag.search_knowledge("납부 기한이 언제야?") == []

        # Document indexing & vector search
        doc_id = life_doc_db.create_document(
            "test.txt",
            "건강보험 분할납부 정산 안내문",
            {"doc_type": "안내", "issuer": "국민건강보험공단", "summary": "분할납부 안내", "tasks": []},
        )
        assert rag.index_document(doc_id, "건강보험 분할납부 정산 안내문") == 1
        assert len(rag.search(doc_id, "분할납부")) == 1
        assert rag._rank("질문", [], 3) == []

        # 2) LLMError during embed falls back to keyword search cleanly
        def fail_embed(_texts):
            raise ld_ai.LLMError("embed fail")

        monkeypatch.setattr(ld_ai, "embed", fail_embed)
        (kdir / "installment.txt").write_text(
            "제목: 건강보험 분할납부 안내\n출처: https://nhis.example\n기준일: 2026-06\n---\n분할납부 신청 서류는 신분증입니다.",
            encoding="utf-8",
        )
        assert rag.index_knowledge() == 1
        assert rag.index_document(doc_id, "신분증 지참하여 분할납부 신청") == 1
        assert len(rag.search(doc_id, "분할납부")) >= 1
        assert len(rag.search_knowledge("분할납부 서류")) >= 1
    finally:
        life_doc_db.reset_active_user_id(tok)
