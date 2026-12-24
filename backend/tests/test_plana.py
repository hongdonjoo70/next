import pytest

from app.ai_modules.plana.db import reset_plana_engine


@pytest.fixture(autouse=True)
def isolated_plana_db(tmp_path, monkeypatch):
    db_file = tmp_path / "test_plana.db"
    monkeypatch.setenv("PLANA_DATABASE_URL", f"sqlite:///{db_file.as_posix()}")
    reset_plana_engine()
    yield
    reset_plana_engine()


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


def test_plana_service_registered_and_isolated_per_user(client):
    headers_a = _register_and_login(client, "plana_user_a")
    headers_b = _register_and_login(client, "plana_user_b")

    # 1) Portal service registration & app-16 run endpoint
    svc = client.get("/api/services/app-16", headers=headers_a)
    assert svc.status_code == 200
    assert svc.json()["name"] == "PLANA"

    run_res = client.post("/api/ai-apps/app-16/run", json={}, headers=headers_a)
    assert run_res.status_code == 200
    assert run_res.json()["result"]["ok"] is True

    # 2) Generate project in mock mode
    gen = client.post(
        "/api/plana/projects/generate",
        json={"idea": "신규 사내 업무 자동화 도입 기획"},
        headers=headers_a,
    )
    assert gen.status_code == 200
    proj = gen.json()
    assert proj["id"] > 0
    assert "자동화" in proj["idea"]

    # 3) Per-user isolation: user B cannot see or edit user A's project
    list_b = client.get("/api/plana/projects", headers=headers_b)
    assert list_b.status_code == 200
    assert list_b.json() == []

    # 4) Polish, Tutor Chat, Assist, and Analysis in mock mode
    polish = client.post(
        "/api/plana/projects/polish",
        json={
            "methods": ["spelling", "spacing"],
            "items": [{"key": "overview", "text": "할수 있는 업무를 몇일 안에 진행되요."}],
        },
        headers=headers_a,
    )
    assert polish.status_code == 200
    assert polish.json()["results"][0]["changed"] is True

    chat = client.post(
        "/api/plana/tutor/chat",
        json={
            "project_id": proj["id"],
            "open_id": proj["id"],
            "message": "일정 알려줘",
            "history": [],
        },
        headers=headers_a,
    )
    assert chat.status_code == 200
    assert chat.json()["reply"]

    assist = client.post(
        "/api/plana/tutor/assist",
        json={"project_id": proj["id"], "kind": "direction"},
        headers=headers_a,
    )
    assert assist.status_code == 200
    assert assist.json()["ok"] is True

    analysis = client.post(
        "/api/plana/tutor/analysis/run",
        json={"project_id": proj["id"], "force": True},
        headers=headers_a,
    )
    assert analysis.status_code == 200
    assert analysis.json()["ok"] is True


def test_tutor_does_not_edit_a_project_that_is_not_open(client):
    headers = _register_and_login(client, "plana_tutor_closed_project")
    generated = client.post(
        "/api/plana/projects/generate",
        json={"idea": "신규 업무 운영 개선"},
        headers=headers,
    )
    assert generated.status_code == 200
    project_id = generated.json()["id"]
    before = client.get(
        f"/api/plana/projects/{project_id}", headers=headers
    ).json()

    response = client.post(
        "/api/plana/tutor/chat",
        json={
            "project_id": project_id,
            "message": "7주차에 임원 보고 추가",
            "history": [],
        },
        headers=headers,
    )

    assert response.status_code == 200
    assert response.json()["updated"] is False
    assert "지금 열려 있지 않아서 여기서는 고치지 않아요." in response.json()["reply"]
    after = client.get(
        f"/api/plana/projects/{project_id}", headers=headers
    ).json()
    assert after["schedule"] == before["schedule"]


def test_tutor_saved_chats_are_private_and_cannot_be_deleted_by_another_user(client):
    owner = _register_and_login(client, "plana_chat_owner")
    other_user = _register_and_login(client, "plana_chat_other")
    saved = client.put(
        "/api/plana/tutor/chats",
        headers=owner,
        json={
            "title": "내 상담",
            "messages": [{"sender": "user", "text": "일정 우선순위를 정리해 주세요."}],
        },
    )

    assert saved.status_code == 200
    chat_id = saved.json()["id"]

    other_read = client.get(f"/api/plana/tutor/chats/{chat_id}", headers=other_user)
    other_delete = client.delete(f"/api/plana/tutor/chats/{chat_id}", headers=other_user)
    owner_read = client.get(f"/api/plana/tutor/chats/{chat_id}", headers=owner)
    other_list = client.get("/api/plana/tutor/chats", headers=other_user)

    assert other_read.status_code == 404
    assert other_delete.status_code == 404
    assert owner_read.status_code == 200
    assert owner_read.json()["title"] == "내 상담"
    assert owner_read.json()["messages"] == [
        {"sender": "user", "text": "일정 우선순위를 정리해 주세요."}
    ]
    assert other_list.json() == {"chats": []}


def test_tutor_chat_owner_can_delete_saved_chat(client):
    headers = _register_and_login(client, "plana_chat_delete_owner")
    saved = client.put(
        "/api/plana/tutor/chats",
        headers=headers,
        json={
            "title": "삭제할 상담",
            "messages": [{"sender": "user", "text": "저장 후 삭제"}],
        },
    )
    assert saved.status_code == 200
    chat_id = saved.json()["id"]

    deleted = client.delete(f"/api/plana/tutor/chats/{chat_id}", headers=headers)
    detail = client.get(f"/api/plana/tutor/chats/{chat_id}", headers=headers)
    listing = client.get("/api/plana/tutor/chats", headers=headers)

    assert deleted.status_code == 200
    assert deleted.json() == {"ok": True}
    assert detail.status_code == 404
    assert listing.json() == {"chats": []}


def test_saving_with_another_users_chat_id_creates_a_separate_chat(client):
    owner = _register_and_login(client, "plana_chat_id_owner")
    other_user = _register_and_login(client, "plana_chat_id_other")
    original = client.put(
        "/api/plana/tutor/chats",
        headers=owner,
        json={
            "title": "원본 상담",
            "messages": [{"sender": "user", "text": "원본 질문"}],
        },
    ).json()

    copied = client.put(
        "/api/plana/tutor/chats",
        headers=other_user,
        json={
            "id": original["id"],
            "title": "수정 시도",
            "messages": [{"sender": "user", "text": "다른 사용자 질문"}],
        },
    )

    assert copied.status_code == 200
    assert copied.json()["id"] != original["id"]
    original_read = client.get(
        f"/api/plana/tutor/chats/{original['id']}",
        headers=owner,
    )
    copied_read = client.get(
        f"/api/plana/tutor/chats/{copied.json()['id']}",
        headers=other_user,
    )
    assert original_read.json()["title"] == "원본 상담"
    assert original_read.json()["messages"][0]["text"] == "원본 질문"
    assert copied_read.json()["title"] == "수정 시도"
    assert copied_read.json()["messages"][0]["text"] == "다른 사용자 질문"


def test_saving_chat_without_user_messages_does_not_overwrite_existing_chat(client):
    headers = _register_and_login(client, "plana_chat_empty_update")
    original = client.put(
        "/api/plana/tutor/chats",
        headers=headers,
        json={
            "title": "보존할 상담",
            "messages": [{"sender": "user", "text": "기존 질문"}],
        },
    ).json()

    update = client.put(
        "/api/plana/tutor/chats",
        headers=headers,
        json={
            "id": original["id"],
            "title": "빈 업데이트",
            "messages": [
                {"sender": "ai", "text": "AI 응답만 있음"},
                {"sender": "user", "text": "안내 문구", "plain": True},
            ],
        },
    )
    saved = client.get(
        f"/api/plana/tutor/chats/{original['id']}",
        headers=headers,
    )

    assert update.status_code == 200
    assert update.json() == {"id": original["id"]}
    assert saved.json()["title"] == "보존할 상담"
    assert saved.json()["messages"] == [{"sender": "user", "text": "기존 질문"}]


def test_tutor_chat_retention_keeps_newest_hundred_per_user(client):
    owner = _register_and_login(client, "plana_chat_retention_owner")
    other_user = _register_and_login(client, "plana_chat_retention_other")
    other_chat = client.put(
        "/api/plana/tutor/chats",
        headers=other_user,
        json={
            "title": "다른 사용자 상담",
            "messages": [{"sender": "user", "text": "별도 질문"}],
        },
    ).json()

    saved_ids = []
    for index in range(101):
        response = client.put(
            "/api/plana/tutor/chats",
            headers=owner,
            json={
                "title": f"상담 {index}",
                "messages": [{"sender": "user", "text": f"질문 {index}"}],
            },
        )
        assert response.status_code == 200
        saved_ids.append(response.json()["id"])

    owner_chats = client.get("/api/plana/tutor/chats", headers=owner).json()["chats"]
    other_chats = client.get("/api/plana/tutor/chats", headers=other_user).json()["chats"]
    owner_ids = {chat["id"] for chat in owner_chats}

    assert len(owner_chats) == 100
    assert saved_ids[0] not in owner_ids
    assert saved_ids[-1] in owner_ids
    assert len(other_chats) == 1
    assert other_chats[0]["id"] == other_chat["id"]


def test_tutor_chat_save_limits_message_count_and_text_length(client):
    headers = _register_and_login(client, "plana_chat_message_limits")
    messages = [{"sender": "user", "text": f"question-{index}"} for index in range(61)]
    messages[-1]["text"] = "x" * 4001

    saved = client.put(
        "/api/plana/tutor/chats",
        headers=headers,
        json={"title": "저장 제한", "messages": messages},
    )
    assert saved.status_code == 200

    conversation = client.get(
        f"/api/plana/tutor/chats/{saved.json()['id']}",
        headers=headers,
    ).json()

    assert len(conversation["messages"]) == 60
    assert conversation["messages"][0]["text"] == "question-1"
    assert len(conversation["messages"][-1]["text"]) == 4000


def test_tutor_chat_does_not_link_or_reveal_another_users_project(client):
    project_owner = _register_and_login(client, "plana_chat_project_owner")
    chat_owner = _register_and_login(client, "plana_chat_project_other")
    project = client.post(
        "/api/plana/projects/generate",
        headers=project_owner,
        json={"idea": "비공개 프로젝트 제목"},
    ).json()

    saved = client.put(
        "/api/plana/tutor/chats",
        headers=chat_owner,
        json={
            "project_id": project["id"],
            "messages": [{"sender": "user", "text": "기획서와 연결해 주세요."}],
        },
    )
    assert saved.status_code == 200
    chat_id = saved.json()["id"]
    detail = client.get(f"/api/plana/tutor/chats/{chat_id}", headers=chat_owner).json()
    listing = client.get("/api/plana/tutor/chats", headers=chat_owner).json()["chats"]

    assert detail["project_id"] is None
    assert listing[0]["project_id"] is None
    assert listing[0]["idea"] == ""


def test_plana_project_update_cleans_schedule_and_aligns_team_fields(client):
    headers = _register_and_login(client, "plana_update_user")
    generated = client.post(
        "/api/plana/projects/generate",
        json={"idea": "신규 업무 운영 개선"},
        headers=headers,
    )
    assert generated.status_code == 200
    project_id = generated.json()["id"]

    updated = client.put(
        f"/api/plana/projects/{project_id}",
        json={
            "schedule": "1주차: 계획 수립 | 기획팀\n2주차: 시범 운영 | 운영팀",
            "sch_status": ["done"],
            "sch_start": "2026-12-01",
            "sch_end": "2026-12-31",
            "team_members": [{"name": "민지", "role": "담당"}],
            "team_assign": ["민지", "삭제된 담당자"],
            "team_rr": [{"task": "계획 수립", "cells": ["검토", "불필요"]}],
        },
        headers=headers,
    )

    assert updated.status_code == 200
    project = updated.json()
    assert project["schedule"] == "1주차: 계획 수립\n2주차: 시범 운영"
    assert project["team"] == "담당: 민지"
    assert project["org"]["sch_status"] == ["done", "todo"]
    assert project["org"]["team_assign"] == ["민지", ""]
    assert project["org"]["team_rr"] == [{"task": "계획 수립", "cells": ["검토"]}]


def test_plana_project_update_rejects_invalid_date_range_without_saving_changes(client):
    headers = _register_and_login(client, "plana_invalid_update_user")
    generated = client.post(
        "/api/plana/projects/generate",
        json={"idea": "운영 절차 개선"},
        headers=headers,
    )
    assert generated.status_code == 200
    original = generated.json()
    project_id = original["id"]

    response = client.put(
        f"/api/plana/projects/{project_id}",
        json={
            "title": "저장되면 안 되는 제목",
            "sch_start": "2026-12-20",
            "sch_end": "2026-12-19",
        },
        headers=headers,
    )

    assert response.status_code == 400
    current = client.get(f"/api/plana/projects/{project_id}", headers=headers).json()
    assert current["idea"] == original["idea"]
    assert current["schedule"] == original["schedule"]


def test_plana_projects_helpers_and_validation_edges(client, monkeypatch):
    import json
    from types import SimpleNamespace
    from app.ai_modules.plana import projects as proj_mod

    # Pure helpers
    assert proj_mod.clean_approvers("invalid") == list(proj_mod.DEFAULT_APPROVERS)
    assert proj_mod.clean_approvers(["담당", "담당", "팀장", ""]) == ["담당", "팀장"]
    assert proj_mod.clean_title('"업무 개선 기획서"', "대체 제목") == "업무 개선"
    assert proj_mod.clean_title("  ", "대체 제목 본문") == "대체 제목 본문"

    assert proj_mod.safe_polished("원문 10건", None, ["spelling"]) == "원문 10건"
    assert proj_mod.safe_polished("원문 10건", "  ", ["spelling"]) == "원문 10건"
    assert proj_mod.safe_polished("줄1\n줄2", "한줄만", ["spelling"]) == "줄1\n줄2"
    assert proj_mod.safe_polished("목표 10건", "목표 20건", ["spelling"]) == "목표 10건"
    assert proj_mod.safe_polished("짧은 글", "너무 길어진 문장입니다 " * 5, ["spelling"]) == "짧은 글"

    headers = _register_and_login(client, "plana_edges_user")

    # Generate validation & non-mock injected client
    assert client.post("/api/plana/projects/generate", json={"idea": "   "}, headers=headers).status_code == 400
    assert client.post("/api/plana/projects/generate", json={"idea": "가" * 501}, headers=headers).status_code == 400

    ai_payload = {
        "title": "클라우드 비용 최적화 기획서",
        "overview": "클라우드 사용 비용을 15% 절감합니다.",
        "market_analysis": "■ 내부 현황: 유휴 자원 존재",
        "schedule": "1주차: 자원 점검 | 인프라팀\n2주차: 정리 실행",
        "expected_effect": "- 월 15% 비용 절감",
        "approvers": ["담당", "팀장", "임원"],
    }

    class FakeClient:
        def __init__(self, content=None, fail=False):
            self._content = content
            self._fail = fail
            self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

        def _create(self, **_kw):
            if self._fail:
                raise RuntimeError("upstream error")
            return SimpleNamespace(
                choices=[SimpleNamespace(message=SimpleNamespace(content=self._content))]
            )

    monkeypatch.setattr(
        proj_mod,
        "get_plana_ai_runtime",
        lambda *_a: SimpleNamespace(mock=False, client=FakeClient(json.dumps(ai_payload)), model="fake"),
    )
    gen = client.post("/api/plana/projects/generate", json={"idea": "클라우드 비용 절감"}, headers=headers)
    assert gen.status_code == 200
    pid = gen.json()["id"]
    assert gen.json()["idea"] == "클라우드 비용 최적화"
    assert gen.json()["schedule"] == "1주차: 자원 점검\n2주차: 정리 실행"

    # Polish validation & non-mock success + 502 error
    assert client.post("/api/plana/projects/polish", json={"methods": ["bad"], "items": [{"key": "a", "text": "글"}]}, headers=headers).status_code == 400
    assert client.post("/api/plana/projects/polish", json={"methods": ["spelling"], "items": []}, headers=headers).status_code == 400
    assert client.post(
        "/api/plana/projects/polish",
        json={"methods": ["spelling"], "items": [{"key": "a", "text": "하나"}, {"key": "a", "text": "둘"}]},
        headers=headers,
    ).status_code == 400

    monkeypatch.setattr(
        proj_mod,
        "get_plana_ai_runtime",
        lambda *_a: SimpleNamespace(
            mock=False,
            client=FakeClient(json.dumps({"results": [{"key": "k1", "text": "진행돼요."}]})),
            model="fake",
        ),
    )
    pol_ok = client.post(
        "/api/plana/projects/polish",
        json={"methods": ["spelling"], "items": [{"key": "k1", "text": "진행되요."}]},
        headers=headers,
    )
    assert pol_ok.status_code == 200
    assert pol_ok.json()["results"][0] == {"key": "k1", "text": "진행돼요.", "changed": True}

    monkeypatch.setattr(
        proj_mod,
        "get_plana_ai_runtime",
        lambda *_a: SimpleNamespace(mock=False, client=FakeClient(fail=True), model="fake"),
    )
    pol_fail = client.post(
        "/api/plana/projects/polish",
        json={"methods": ["spelling"], "items": [{"key": "k1", "text": "진행되요."}]},
        headers=headers,
    )
    assert pol_fail.status_code == 502

    # Update validations + metadata/comm/layouts + delete
    assert client.put("/api/plana/projects/999999", json={"title": "없음"}, headers=headers).status_code == 404
    assert client.put(f"/api/plana/projects/{pid}", json={"title": "  "}, headers=headers).status_code == 400
    assert client.put(f"/api/plana/projects/{pid}", json={"written": "bad-date"}, headers=headers).status_code == 400
    assert client.put(f"/api/plana/projects/{pid}", json={"overview": "   "}, headers=headers).status_code == 400
    assert client.put(f"/api/plana/projects/{pid}", json={"approvers": []}, headers=headers).status_code == 400
    assert client.put(f"/api/plana/projects/{pid}", json={"sch_status": ["invalid"]}, headers=headers).status_code == 400
    assert client.put(
        f"/api/plana/projects/{pid}",
        json={"team_members": [{"name": "민지"}, {"name": "민지"}]},
        headers=headers,
    ).status_code == 400
    assert client.put(
        f"/api/plana/projects/{pid}",
        json={"team_rr": [{"task": "", "cells": ["담당"]}]},
        headers=headers,
    ).status_code == 400

    rich_update = client.put(
        f"/api/plana/projects/{pid}",
        json={
            "written": "2026-12-22",
            "company": "넥스트",
            "dept": "전략팀",
            "author": "민지",
            "approvers": ["담당", "팀장"],
            "doc_no": "DOC-2026-01",
            "summary": {"goal": "비용 15% 절감", "effect": "효율 향상", "period": "8주"},
            "team_doc_no": "TEAM-01",
            "team_comm": [{"kind": "주간회의", "cycle": "매주", "target": "전원", "content": "진척 공유"}],
            "layouts": {"plan": {}},
        },
        headers=headers,
    )
    assert rich_update.status_code == 200
    assert rich_update.json()["org"]["company"] == "넥스트"
    assert rich_update.json()["org"]["doc_no"] == "DOC-2026-01"

    assert client.delete(f"/api/plana/projects/{pid}", headers=headers).json() == {"ok": True}
    assert client.delete(f"/api/plana/projects/{pid}", headers=headers).json()["ok"] is False


def test_plana_tutor_assist_covers_all_kinds_and_non_mock_paths(client, monkeypatch):
    from types import SimpleNamespace
    from app.ai_modules.plana import tutor_assist

    assert tutor_assist.parse_json('```json\n{"title": "답변", "text": "내용"}\n```') == {
        "title": "답변",
        "text": "내용",
    }
    assert tutor_assist.parse_json("not json at all") is None
    assert tutor_assist.parse_json("[1, 2, 3]") is None

    headers = _register_and_login(client, "plana_assist_all")
    pid = client.post("/api/plana/projects/generate", json={"idea": "업무 표준화"}, headers=headers).json()["id"]

    # Validation errors
    assert client.post("/api/plana/tutor/assist", json={"project_id": pid, "kind": "unknown"}, headers=headers).json()["ok"] is False
    assert client.post("/api/plana/tutor/assist", json={"project_id": pid, "kind": "direction_apply"}, headers=headers).json()["ok"] is False
    assert client.post("/api/plana/tutor/assist", json={"project_id": pid, "kind": "answer"}, headers=headers).json()["ok"] is False

    # All 6 kinds in mock mode
    for payload in (
        {"project_id": pid, "kind": "direction"},
        {"project_id": pid, "kind": "direction_apply", "choice": "빠른 실행형", "detail": "시범 우선"},
        {"project_id": pid, "kind": "questions"},
        {"project_id": pid, "kind": "answer", "question": "예산 근거는?"},
        {"project_id": pid, "kind": "risks"},
        {"project_id": pid, "kind": "steps"},
    ):
        res = client.post("/api/plana/tutor/assist", json=payload, headers=headers).json()
        assert res["ok"] is True, payload

    # Non-mock path with fake injected client (success, invalid JSON, exception)
    class FakeClient:
        def __init__(self, content=None, fail=False):
            self._content = content
            self._fail = fail
            self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

        def _create(self, **_kw):
            if self._fail:
                raise RuntimeError("boom")
            return SimpleNamespace(
                choices=[SimpleNamespace(message=SimpleNamespace(content=self._content))]
            )

    monkeypatch.setattr(tutor_assist, "over_limit", lambda _u: False)
    monkeypatch.setattr(
        tutor_assist,
        "get_plana_ai_runtime",
        lambda *_a: SimpleNamespace(
            mock=False,
            client=FakeClient('{"risks":[{"title":"일정 지연","detail":"검토 소요","fix":"버퍼 확보","level":"high"}]}'),
            model="fake",
        ),
    )
    ok_res = client.post("/api/plana/tutor/assist", json={"project_id": pid, "kind": "risks"}, headers=headers).json()
    assert ok_res["ok"] is True and ok_res["mock"] is False

    monkeypatch.setattr(
        tutor_assist,
        "get_plana_ai_runtime",
        lambda *_a: SimpleNamespace(mock=False, client=FakeClient("bad-json"), model="fake"),
    )
    bad_res = client.post("/api/plana/tutor/assist", json={"project_id": pid, "kind": "risks"}, headers=headers).json()
    assert bad_res["ok"] is False

    monkeypatch.setattr(
        tutor_assist,
        "get_plana_ai_runtime",
        lambda *_a: SimpleNamespace(mock=False, client=FakeClient(fail=True), model="fake"),
    )
    err_res = client.post("/api/plana/tutor/assist", json={"project_id": pid, "kind": "risks"}, headers=headers).json()
    assert err_res["ok"] is False


def test_plana_tutor_analysis_rules_ai_and_endpoints(client, monkeypatch):
    import json
    from types import SimpleNamespace
    from app.ai_modules.plana import tutor_analysis as ta

    owner = _register_and_login(client, "plana_ta_owner")
    other = _register_and_login(client, "plana_ta_other")

    proj = client.post(
        "/api/plana/projects/generate",
        json={"idea": "팀원 5명이 참여하는 사내 AI 업무 자동화"},
        headers=owner,
    ).json()
    pid = proj["id"]

    upd = client.put(
        f"/api/plana/projects/{pid}",
        json={
            "overview": "팀원 5명 참여 짧은 개요",
            "expected_effect": "업무 효율이 크게 좋아집니다",
            "market_analysis": "짧은 현황",
            "schedule": "1단계: 준비\n2단계: 실행",
            "team_members": [{"name": "철수", "role": "담당"}],
            "team_assign": ["철수", ""],
        },
        headers=owner,
    )
    assert upd.status_code == 200

    # Unanalyzed read
    r0 = client.get(f"/api/plana/tutor/analysis/{pid}", headers=owner)
    assert r0.status_code == 200 and r0.json()["analyzed"] is False

    # Other user denied across all endpoints
    assert client.get(f"/api/plana/tutor/analysis/{pid}", headers=other).json()["ok"] is False
    assert client.post("/api/plana/tutor/analysis/run", json={"project_id": pid}, headers=other).json()["ok"] is False
    assert client.post("/api/plana/tutor/analysis/seen", json={"project_id": pid}, headers=other).json()["ok"] is False
    assert client.post("/api/plana/tutor/analysis/dismiss", json={"project_id": pid, "item_id": "x"}, headers=other).json()["ok"] is False
    assert client.post("/api/plana/tutor/analysis/restore", json={"project_id": pid}, headers=other).json()["ok"] is False

    class FakeClient:
        def __init__(self, content=None, fail=False):
            self._content = content
            self._fail = fail
            self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

        def _create(self, **_kw):
            if self._fail:
                raise RuntimeError("llm fail")
            return SimpleNamespace(
                choices=[SimpleNamespace(message=SimpleNamespace(content=self._content))]
            )

    ai_json = json.dumps(
        {
            "items": [
                {"severity": "high", "title": "예산 누락", "detail": "예산 항목이 없습니다.", "evidence": "팀원 5명 참여"},
                {"severity": "badsev", "title": "근거 없음", "detail": "무시됨", "evidence": ""},
            ]
        },
        ensure_ascii=False,
    )
    ta._used.clear()
    monkeypatch.setattr(
        ta,
        "get_plana_ai_runtime",
        lambda *_a, **_kw: SimpleNamespace(mock=False, model="m", client=FakeClient(content=ai_json)),
    )

    run1 = client.post("/api/plana/tutor/analysis/run", json={"project_id": pid}, headers=owner).json()
    assert run1["ok"] is True and run1["analyzed"] is True
    ids = {i["id"] for i in run1["items"]}
    assert "people_mismatch" in ids
    assert "overview_short" in ids
    assert "effect_no_number" in ids
    assert any(i["ai"] for i in run1["items"])

    # Cached run (same hash, force=False)
    run_cached = client.post("/api/plana/tutor/analysis/run", json={"project_id": pid, "force": False}, headers=owner).json()
    assert run_cached["analyzed"] is True

    # Mark seen, dismiss one item, restore
    seen_res = client.post("/api/plana/tutor/analysis/seen", json={"project_id": pid}, headers=owner).json()
    assert seen_res["unseen"] == 0

    first_id = run1["items"][0]["id"]
    dis_res = client.post("/api/plana/tutor/analysis/dismiss", json={"project_id": pid, "item_id": first_id}, headers=owner).json()
    assert dis_res["ignored"] == 1

    rest_res = client.post("/api/plana/tutor/analysis/restore", json={"project_id": pid}, headers=owner).json()
    assert rest_res["ignored"] == 0 and rest_res["unseen"] == len(rest_res["items"])

    # AI exception & daily limit & ghost_assignee helper
    monkeypatch.setattr(
        ta,
        "get_plana_ai_runtime",
        lambda *_a, **_kw: SimpleNamespace(mock=False, model="m", client=FakeClient(fail=True)),
    )
    run_force = client.post("/api/plana/tutor/analysis/run", json={"project_id": pid, "force": True}, headers=owner).json()
    assert run_force["ok"] is True

    fake_proj_ghost = SimpleNamespace(
        overview="충분히 긴 개요입니다. " * 10,
        expected_effect="매출 20% 증가",
        market_analysis="충분히 긴 현황 분석입니다. " * 6,
        schedule="1단계 | 유령담당",
        team="담당: 철수",
        org_info=json.dumps({"team_members": [{"name": "철수", "role": "담당"}], "team_assign": ["유령담당"]}),
    )
    ghost_ids = {i["id"] for i in ta.rule_items(fake_proj_ghost)}
    assert "ghost_assignee" in ghost_ids

    assert ta.loads("{bad", []) == []
    assert ta.loads("{}", []) == []
    ta._used[(99999, "1999-01-01")] = 1
    assert ta.over_limit(99999) is False
    ta._used[(99998, ta.date.today().isoformat())] = ta.DAILY_LIMIT
    assert ta.over_limit(99998) is True

