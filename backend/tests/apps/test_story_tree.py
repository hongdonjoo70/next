import os
import sqlite3
from pathlib import Path
import pytest

from app.ai_modules.story_tree.db import reset_story_tree_engine


@pytest.fixture(autouse=True)
def isolated_story_tree_db(tmp_path, monkeypatch):
    db_file = tmp_path / "story_tree_pytest.db"
    monkeypatch.setenv("STORY_TREE_DATABASE_URL", f"sqlite:///{db_file.as_posix()}")
    reset_story_tree_engine()
    yield db_file
    reset_story_tree_engine()
    if db_file.exists():
        db_file.unlink(missing_ok=True)


def _register_and_login(client, username: str, email: str) -> dict[str, str]:
    reg = client.post(
        "/api/auth/register",
        json={
            "username": username,
            "name": f"사용자_{username}",
            "email": email,
            "password": "Password!123",
        },
    )
    assert reg.status_code == 201
    login = client.post(
        "/api/auth/login",
        json={"username": username, "password": "Password!123"},
    )
    assert login.status_code == 200
    token = login.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def test_story_tree_full_workflow_and_db_physical_isolation(
    client, isolated_story_tree_db
):
    headers_a = _register_and_login(client, "writer_a", "writer_a@example.com")
    headers_b = _register_and_login(client, "writer_b", "writer_b@example.com")

    # 1) Split draft text
    draft = (
        "비 내리는 밤 민수가 폐쇄된 등대 앞에 섰다.\n\n"
        "문을 열자 나선형 계단 끝에서 푸른 빛이 내려왔다.\n\n"
        "꼭대기에서 내일 날짜가 적힌 항해 일지를 발견했다."
    )
    split_res = client.post(
        "/api/ai-apps/app-01/run",
        json={"action": "split_text", "text": draft, "mode": "auto"},
        headers=headers_a,
    )
    assert split_res.status_code == 200
    segments = split_res.json()["result"]["segments"]
    assert len(segments) == 3

    # 2) Create project with initial root nodes
    create_res = client.post(
        "/api/ai-apps/app-01/run",
        json={
            "action": "create_project",
            "title": "등대의 비밀",
            "source_text": draft,
            "segments": segments,
            "auto_expand": False,
        },
        headers=headers_a,
    )
    assert create_res.status_code == 200
    proj_data = create_res.json()["result"]
    project_id = proj_data["project"]["project_id"]
    roots = proj_data["nodes"]
    assert len(roots) == 3
    assert all(n["parent_id"] is None and n["action_type"] == "원본" and n["status"] == "대기" for n in roots)

    # Verify physical DB separation: story tables exist ONLY in story_tree DB, NOT in core user DB
    core_db_path = Path(__file__).resolve().parents[1] / "pytest_test.db"
    core_conn = sqlite3.connect(core_db_path)
    core_tables = {
        row[0]
        for row in core_conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()
    }
    core_conn.close()
    assert "users" in core_tables
    assert "story_projects" not in core_tables
    assert "story_nodes" not in core_tables

    svc_conn = sqlite3.connect(isolated_story_tree_db)
    svc_tables = {
        row[0]
        for row in svc_conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()
    }
    svc_conn.close()
    assert "story_projects" in svc_tables
    assert "story_nodes" in svc_tables
    assert "users" not in svc_tables

    # 3) Batch 1st-level AI expand_all
    expand_all_res = client.post(
        "/api/ai-apps/app-01/run",
        json={"action": "expand_all", "project_id": project_id},
        headers=headers_a,
    )
    assert expand_all_res.status_code == 200
    all_nodes = expand_all_res.json()["result"]["nodes"]
    assert len(all_nodes) == 6
    first_expanded = [n for n in all_nodes if n["parent_id"] == roots[0]["node_id"]][0]
    assert first_expanded["action_type"] == "확장"
    assert first_expanded["status"] == "생성됨"

    # 4) Keep node (유지 확정)
    keep_res = client.post(
        "/api/ai-apps/app-01/run",
        json={
            "action": "keep_node",
            "project_id": project_id,
            "node_id": first_expanded["node_id"],
            "keep": True,
        },
        headers=headers_a,
    )
    assert keep_res.status_code == 200
    kept_node = next(
        n for n in keep_res.json()["result"]["nodes"] if n["node_id"] == first_expanded["node_id"]
    )
    assert kept_node["status"] == "유지 확정"

    # 5) Expand node (문장 늘리기 -> child node)
    expand_node_res = client.post(
        "/api/ai-apps/app-01/run",
        json={
            "action": "expand_node",
            "project_id": project_id,
            "node_id": first_expanded["node_id"],
            "user_prompt": "파도 소리와 차가운 빗방울 묘사 추가",
        },
        headers=headers_a,
    )
    assert expand_node_res.status_code == 200
    expanded_child_id = expand_node_res.json()["result"]["active_node_id"]
    expanded_child = next(
        n for n in expand_node_res.json()["result"]["nodes"] if n["node_id"] == expanded_child_id
    )
    assert expanded_child["parent_id"] == first_expanded["node_id"]
    assert expanded_child["action_type"] == "확장"
    assert expanded_child["user_prompt"] == "파도 소리와 차가운 빗방울 묘사 추가"

    # 6) Modify node (manual + AI rewrite)
    mod_manual_res = client.post(
        "/api/ai-apps/app-01/run",
        json={
            "action": "modify_node",
            "project_id": project_id,
            "node_id": expanded_child_id,
            "mode": "manual",
            "title": "직접 다듬은 장면",
            "story_text": "민수는 빗속에서 녹슨 열쇠를 꽉 쥐었다.",
        },
        headers=headers_a,
    )
    assert mod_manual_res.status_code == 200
    mod_node = next(
        n for n in mod_manual_res.json()["result"]["nodes"] if n["node_id"] == expanded_child_id
    )
    assert mod_node["action_type"] == "변경"
    assert mod_node["title"] == "직접 다듬은 장면"

    mod_ai_res = client.post(
        "/api/ai-apps/app-01/run",
        json={
            "action": "modify_node",
            "project_id": project_id,
            "node_id": expanded_child_id,
            "mode": "ai",
            "user_prompt": "긴장감 넘치는 스릴러 분위기",
        },
        headers=headers_a,
    )
    assert mod_ai_res.status_code == 200
    mod_ai_node = next(
        n for n in mod_ai_res.json()["result"]["nodes"] if n["node_id"] == expanded_child_id
    )
    assert mod_ai_node["action_type"] == "변경"
    assert "스릴러" in mod_ai_node["story_text"]

    # 7) Modify & Expand (새 분기 자식 노드 생성)
    branch_res = client.post(
        "/api/ai-apps/app-01/run",
        json={
            "action": "modify_and_expand_node",
            "project_id": project_id,
            "node_id": expanded_child_id,
            "user_prompt": "반전: 문 뒤에서 누군가 민수의 이름을 부른다",
        },
        headers=headers_a,
    )
    assert branch_res.status_code == 200
    branch_child_id = branch_res.json()["result"]["active_node_id"]
    branch_child = next(
        n for n in branch_res.json()["result"]["nodes"] if n["node_id"] == branch_child_id
    )
    assert branch_child["parent_id"] == expanded_child_id
    assert branch_child["action_type"] == "변경 후 확장"
    assert "반전" in branch_child["user_prompt"]

    # 8) Delete node removes node AND its child subtree
    del_res = client.post(
        "/api/ai-apps/app-01/run",
        json={
            "action": "delete_node",
            "project_id": project_id,
            "node_id": expanded_child_id,
        },
        headers=headers_a,
    )
    assert del_res.status_code == 200
    deleted_ids = set(del_res.json()["result"]["deleted_node_ids"])
    assert expanded_child_id in deleted_ids
    assert branch_child_id in deleted_ids
    remaining_ids = {n["node_id"] for n in del_res.json()["result"]["nodes"]}
    assert expanded_child_id not in remaining_ids
    assert branch_child_id not in remaining_ids

    # 9) Compile story preview
    compile_res = client.post(
        "/api/ai-apps/app-01/run",
        json={
            "action": "compile_story",
            "project_id": project_id,
            "mode": "prefer_kept",
        },
        headers=headers_a,
    )
    assert compile_res.status_code == 200
    compiled = compile_res.json()["result"]
    assert first_expanded["node_id"] in compiled["selected_node_ids"]
    assert len(compiled["compiled_text"]) > 20

    # 10) User B cannot access User A's project (404, not 502)
    other_res = client.post(
        "/api/ai-apps/app-01/run",
        json={"action": "get_project", "project_id": project_id},
        headers=headers_b,
    )
    assert other_res.status_code == 404

    # 11) Invalid payload returns 422 (not 502)
    bad_res = client.post(
        "/api/ai-apps/app-01/run",
        json={"action": "split_text", "text": ""},
        headers=headers_a,
    )
    assert bad_res.status_code == 422


def test_story_tree_recursive_sentence_expansion_loop(client):
    headers = _register_and_login(client, "loop_writer", "loop_writer@example.com")

    # 1) Create 1-root story
    create_res = client.post(
        "/api/ai-apps/app-01/run",
        json={
            "action": "create_project",
            "title": "반복 문장 확장 테스트",
            "source_text": "민수는 어두운 숲 입구에 섰다.",
            "segments": [{"title": "숲 입구", "story_text": "민수는 어두운 숲 입구에 섰다."}],
            "auto_expand": False,
        },
        headers=headers,
    )
    assert create_res.status_code == 200
    project_id = create_res.json()["result"]["project"]["project_id"]
    root_id = create_res.json()["result"]["nodes"][0]["node_id"]

    # 2) Expand root with split_sentences=True -> expanded node + sentence children created
    exp1 = client.post(
        "/api/ai-apps/app-01/run",
        json={
            "action": "expand_node",
            "project_id": project_id,
            "node_id": root_id,
            "split_sentences": True,
        },
        headers=headers,
    )
    assert exp1.status_code == 200
    exp1_res = exp1.json()["result"]
    sent_ids_lvl1 = exp1_res["created_sentence_node_ids"]
    assert len(sent_ids_lvl1) >= 2
    nodes_lvl1 = {n["node_id"]: n for n in exp1_res["nodes"]}
    assert all(nodes_lvl1[sid]["action_type"] == "문장 분리" for sid in sent_ids_lvl1)

    # 3) Expand 1st sentence node (2nd-level expansion)
    exp2 = client.post(
        "/api/ai-apps/app-01/run",
        json={
            "action": "expand_node",
            "project_id": project_id,
            "node_id": sent_ids_lvl1[0],
            "user_prompt": "바람 소리 강조",
        },
        headers=headers,
    )
    assert exp2.status_code == 200
    expanded_sent_id = exp2.json()["result"]["active_node_id"]

    # 4) Recursively split that 2nd-level expanded node into sentences + auto_expand all
    loop_res = client.post(
        "/api/ai-apps/app-01/run",
        json={
            "action": "split_node_to_sentences",
            "project_id": project_id,
            "node_id": expanded_sent_id,
            "auto_expand": True,
        },
        headers=headers,
    )
    assert loop_res.status_code == 200
    loop_data = loop_res.json()["result"]
    assert len(loop_data["created_sentence_node_ids"]) >= 2
    assert len(loop_data["created_expanded_node_ids"]) == len(
        loop_data["created_sentence_node_ids"]
    )

    # 5) Compile latest_branch stitches ALL sequential sentence branches in order
    comp = client.post(
        "/api/ai-apps/app-01/run",
        json={
            "action": "compile_story",
            "project_id": project_id,
            "mode": "latest_branch",
        },
        headers=headers,
    )
    assert comp.status_code == 200
    compiled = comp.json()["result"]
    # Includes deeper expanded sentences AND the remaining unexpanded sibling sentence(s)
    assert len(compiled["selected_node_ids"]) >= len(sent_ids_lvl1)
    assert sent_ids_lvl1[-1] in compiled["selected_node_ids"]


def test_story_tree_side_by_side_anti_duplication_and_commit_loop(client):
    headers = _register_and_login(client, "side_writer", "side_writer@example.com")

    source_text = (
        "비 내리는 밤 민수가 오래된 등대 앞에 섰다.\n"
        "비 내리는 밤 민수가 오래된 등대 앞에 섰다!\n"
        "아!\n"
        "등대 꼭대기에서 푸른 빛이 새어 나오고 있었다."
    )
    create_res = client.post(
        "/api/ai-apps/app-01/run",
        json={
            "action": "create_project",
            "title": "좌우 대응 테스트",
            "source_text": source_text,
            "segments": [{"title": "초안", "story_text": source_text}],
            "auto_expand": False,
        },
        headers=headers,
    )
    assert create_res.status_code == 200
    project_id = create_res.json()["result"]["project"]["project_id"]

    # Round 1 expand request -> splits into 4 sentences, blocks duplicate (#1) and too-short (#2)
    r1 = client.post(
        "/api/ai-apps/app-01/run",
        json={"action": "request_round_expand", "project_id": project_id},
        headers=headers,
    )
    assert r1.status_code == 200
    r1_data = r1.json()["result"]
    items = r1_data["round_items"]
    assert len(items) == 4
    assert items[0]["expansion_status"] == "expanded"
    assert items[1]["expansion_status"] == "skipped"
    assert "유사" in (items[1]["skip_reason"] or "")
    assert items[2]["expansion_status"] == "skipped"
    assert items[3]["expansion_status"] == "expanded"

    # Attempting to pick use_expanded on skipped item is rejected with 400
    bad_choice = client.post(
        "/api/ai-apps/app-01/run",
        json={
            "action": "update_round_item",
            "project_id": project_id,
            "item_id": items[1]["item_id"],
            "choice": "use_expanded",
        },
        headers=headers,
    )
    assert bad_choice.status_code == 400

    # Per-item selections: #0 keep expanded, #1 delete duplicate, #2 keep original, #3 modify manually
    assert (
        client.post(
            "/api/ai-apps/app-01/run",
            json={
                "action": "update_round_item",
                "project_id": project_id,
                "item_id": items[1]["item_id"],
                "choice": "deleted",
            },
            headers=headers,
        ).status_code
        == 200
    )
    assert (
        client.post(
            "/api/ai-apps/app-01/run",
            json={
                "action": "update_round_item",
                "project_id": project_id,
                "item_id": items[3]["item_id"],
                "choice": "use_modified",
                "mode": "manual",
                "modified_text": "등대 꼭대기 창문에서 푸른 신호가 천천히 깜빡였다.",
            },
            headers=headers,
        ).status_code
        == 200
    )

    # Commit round -> updates LEFT base document (source_text) with finalized choices
    commit_res = client.post(
        "/api/ai-apps/app-01/run",
        json={"action": "commit_round", "project_id": project_id},
        headers=headers,
    )
    assert commit_res.status_code == 200
    committed = commit_res.json()["result"]
    assert committed["round_items"] == []
    assert "등대 꼭대기 창문에서 푸른 신호가 천천히 깜빡였다." in committed["project"]["source_text"]
    assert committed["used_sentence_count"] >= 2

    # Round 2 expand request -> previously expanded sentence #0 MUST now be blocked/skipped!
    r2 = client.post(
        "/api/ai-apps/app-01/run",
        json={"action": "request_round_expand", "project_id": project_id},
        headers=headers,
    )
    assert r2.status_code == 200
    r2_items = r2.json()["result"]["round_items"]
    assert r2_items[0]["original_sentence"] == "비 내리는 밤 민수가 오래된 등대 앞에 섰다."
    assert r2_items[0]["expansion_status"] == "skipped"
    assert "이미 사용" in (r2_items[0]["skip_reason"] or "")
    # Newly introduced modified sentence IS expanded cleanly
    mod_item = next(
        it for it in r2_items if "깜빡였다" in it["original_sentence"]
    )
    assert mod_item["expansion_status"] == "expanded"


def test_story_tree_reference_info_and_context_expansion(
    client, isolated_story_tree_db
):
    headers = _register_and_login(client, "ref_writer", "ref_writer@example.com")

    source_text = (
        "안개가 짙게 깔린 부두에서 유진은 낡은 회중시계를 꺼냈다.\n"
        "멀리서 마지막 여객선의 기적 소리가 울려 퍼졌다."
    )
    create_res = client.post(
        "/api/ai-apps/app-01/run",
        json={
            "action": "create_project",
            "title": "안개 부두의 비밀",
            "source_text": source_text,
            "segments": [{"title": "부두", "story_text": source_text}],
            "auto_expand": False,
        },
        headers=headers,
    )
    assert create_res.status_code == 200
    project_id = create_res.json()["result"]["project"]["project_id"]

    # 1) Add project-wide reference info (saved strictly in story_tree.db, not core DB)
    add_ref_res = client.post(
        "/api/ai-apps/app-01/run",
        json={
            "action": "add_reference",
            "project_id": project_id,
            "category": "인물 설정",
            "title": "유진의 회중시계",
            "content": "아버지가 실종 전 남긴 은빛 회중시계로 자정에 멈춰 있다.",
        },
        headers=headers,
    )
    assert add_ref_res.status_code == 200
    refs = add_ref_res.json()["result"]["references"]
    assert len(refs) == 1
    ref_id = refs[0]["reference_id"]
    assert refs[0]["is_enabled"] is True
    assert refs[0]["category"] == "인물 설정"

    # Confirm story_references table exists in isolated story_tree.db and NOT in core pytest_test.db
    svc_conn = sqlite3.connect(isolated_story_tree_db)
    try:
        tables = {
            row[0]
            for row in svc_conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
        assert "story_references" in tables
        ref_count = svc_conn.execute("SELECT COUNT(*) FROM story_references").fetchone()[0]
        assert ref_count == 1
    finally:
        svc_conn.close()

    core_db_path = Path(__file__).resolve().parents[1] / "pytest_test.db"
    assert core_db_path.exists()
    core_conn = sqlite3.connect(core_db_path)
    try:
        core_tables = {
            row[0]
            for row in core_conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
        assert "story_references" not in core_tables
    finally:
        core_conn.close()

    # 2) Request round expansion with enabled reference + round extra_context
    r1 = client.post(
        "/api/ai-apps/app-01/run",
        json={
            "action": "request_round_expand",
            "project_id": project_id,
            "extra_context": "1920년대 개항장 항구의 습한 바닷바람",
        },
        headers=headers,
    )
    assert r1.status_code == 200
    items = r1.json()["result"]["round_items"]
    assert len(items) == 2
    assert items[0]["expansion_status"] == "expanded"
    assert "은빛 회중시계" in items[0]["expanded_text"]
    assert "1920년대 개항장" in items[0]["expanded_text"]

    # 3) Re-expand specific sentence with per-sentence extra_context
    re_exp = client.post(
        "/api/ai-apps/app-01/run",
        json={
            "action": "re_expand_round_item",
            "project_id": project_id,
            "item_id": items[0]["item_id"],
            "extra_context": "시계 뒷면에 암호 숫자가 새겨져 있음",
        },
        headers=headers,
    )
    assert re_exp.status_code == 200
    updated_items = re_exp.json()["result"]["round_items"]
    assert "암호 숫자" in updated_items[0]["expanded_text"]
    assert updated_items[0]["choice"] == "use_expanded"

    # 4) Toggle reference OFF -> subsequent expansion excludes disabled reference
    toggle_res = client.post(
        "/api/ai-apps/app-01/run",
        json={
            "action": "toggle_reference",
            "project_id": project_id,
            "reference_id": ref_id,
            "is_enabled": False,
        },
        headers=headers,
    )
    assert toggle_res.status_code == 200
    assert toggle_res.json()["result"]["references"][0]["is_enabled"] is False

    r2 = client.post(
        "/api/ai-apps/app-01/run",
        json={"action": "request_round_expand", "project_id": project_id},
        headers=headers,
    )
    assert r2.status_code == 200
    r2_items = r2.json()["result"]["round_items"]
    assert "은빛 회중시계" not in (r2_items[0]["expanded_text"] or "")

    # 5) Delete reference removes it cleanly
    del_res = client.post(
        "/api/ai-apps/app-01/run",
        json={
            "action": "delete_reference",
            "project_id": project_id,
            "reference_id": ref_id,
        },
        headers=headers,
    )
    assert del_res.status_code == 200
    assert del_res.json()["result"]["references"] == []


def test_story_tree_per_sentence_note_expansion(client):
    headers = _register_and_login(client, "note_writer", "note_writer@example.com")

    source_text = "작은 상자가 있다.\n창밖에는 비가 내리고 있었다."
    create_res = client.post(
        "/api/ai-apps/app-01/run",
        json={
            "action": "create_project",
            "title": "상자 비고 테스트",
            "source_text": source_text,
            "segments": [{"title": "초안", "story_text": source_text}],
            "auto_expand": False,
        },
        headers=headers,
    )
    assert create_res.status_code == 200
    project_id = create_res.json()["result"]["project"]["project_id"]

    # Expand with per-sentence note ONLY on sentence #0 ("작은 상자가 있다.")
    r1 = client.post(
        "/api/ai-apps/app-01/run",
        json={
            "action": "request_round_expand",
            "project_id": project_id,
            "sentence_notes": {
                "0": "해당 상자는 장난감 상자이고 크기가 크다",
            },
        },
        headers=headers,
    )
    assert r1.status_code == 200
    items = r1.json()["result"]["round_items"]
    assert len(items) == 2
    assert items[0]["expansion_status"] == "expanded"
    assert items[0]["note"] == "해당 상자는 장난감 상자이고 크기가 크다"
    assert "장난감 상자" in items[0]["expanded_text"]
    assert "크기가 크다" in items[0]["expanded_text"]

    # Sentence #1 had no note -> MUST NOT be polluted by sentence #0's note
    assert items[1]["expansion_status"] == "expanded"
    assert items[1]["note"] is None
    assert "장난감 상자" not in items[1]["expanded_text"]

    # Re-expand sentence #0 with updated note -> persists updated note & reflects in expansion
    re_res = client.post(
        "/api/ai-apps/app-01/run",
        json={
            "action": "re_expand_round_item",
            "project_id": project_id,
            "item_id": items[0]["item_id"],
            "extra_context": "빨간 리본이 묶인 대형 나무 장난감 상자",
        },
        headers=headers,
    )
    assert re_res.status_code == 200
    updated = re_res.json()["result"]["round_items"][0]
    assert updated["note"] == "빨간 리본이 묶인 대형 나무 장난감 상자"
    assert "빨간 리본" in updated["expanded_text"]


def test_story_tree_auto_3stage_dedup_and_provider_image_models(
    client, isolated_story_tree_db
):
    from app.ai_modules.story_tree.ai_engine import is_near_duplicate

    headers = _register_and_login(client, "auto3_writer", "auto3_writer@example.com")

    # Source text intentionally includes a near-identical duplicate sentence to verify removal
    source_text = (
        "작은 상자가 있다.\n"
        "작은 상자가 있다!\n"
        "창밖에는 비가 내리고 있었다."
    )
    create_res = client.post(
        "/api/ai-apps/app-01/run",
        json={
            "action": "create_project",
            "title": "영도 부두의 장난감 상자",
            "source_text": source_text,
            "segments": [{"title": "초안", "story_text": source_text}],
            "auto_expand": False,
        },
        headers=headers,
    )
    assert create_res.status_code == 200
    project_id = create_res.json()["result"]["project"]["project_id"]

    # 1) Default OpenAI provider (text model gpt-6-luna -> image model MUST be gpt-image-2.5-flare)
    auto_res = client.post(
        "/api/ai-apps/app-01/run",
        json={
            "action": "auto_expand_story",
            "project_id": project_id,
            "location_info": "부산 영도 안개 낀 부두",
            "time_info": "비가 쏟아지는 깊은 자정",
            "related_info": "해당 상자는 장난감 상자이고 크기가 크다",
            "target_stages": 3,
            "generate_image": True,
        },
        headers=headers,
    )
    assert auto_res.status_code == 200
    exp = auto_res.json()["result"]["auto_expansion"]
    assert exp is not None
    assert exp["target_stages"] == 3
    assert exp["removed_duplicates_count"] >= 1
    assert exp["image_provider"] == "openai"
    assert exp["image_model"] == "gpt-image-2.5-flare"
    assert exp["image_model"] != "gpt-6-luna"
    assert (exp["image_url"] or "").startswith("data:image/svg+xml;base64,")
    # Image prompt MUST be translated into pure English (no Korean Hangul characters)
    import re as _re
    assert exp["image_prompt"]
    assert not _re.search(r"[가-힣]", exp["image_prompt"])
    assert "toy box" in exp["image_prompt"].lower()
    assert "harbor pier" in exp["image_prompt"].lower()

    staged = exp["staged_sentences"]
    stages_present = {s["stage"] for s in staged}
    assert stages_present == {0, 1, 2, 3}

    # Verify location, time, and related info are woven into stages 1..3
    full_text = " ".join(s["text"] for s in staged)
    assert "부산 영도 안개 낀 부두" in full_text
    assert "비가 쏟아지는 깊은 자정" in full_text
    assert "장난감 상자" in full_text

    # Verify zero near-duplicate sentences survive in staged output
    for i in range(len(staged)):
        for j in range(i + 1, len(staged)):
            assert not is_near_duplicate(staged[j]["text"], [staged[i]["text"]])

    # Verify physical DB separation: story_auto_expansions exists ONLY in story_tree.db
    svc_conn = sqlite3.connect(isolated_story_tree_db)
    try:
        svc_tables = {
            row[0]
            for row in svc_conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
        assert "story_auto_expansions" in svc_tables
    finally:
        svc_conn.close()

    core_db_path = Path(__file__).resolve().parents[1] / "pytest_test.db"
    core_conn = sqlite3.connect(core_db_path)
    try:
        core_tables = {
            row[0]
            for row in core_conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
        assert "story_auto_expansions" not in core_tables
    finally:
        core_conn.close()

    # 2) Switch active provider to NVIDIA -> image generation routes to Custom Qwen-Image
    nv_set = client.put(
        "/api/ai-settings/me",
        json={
            "provider": "nvidia",
            "model": "meta/llama-3.1-70b-instruct",
            "temperature": 0.7,
        },
        headers=headers,
    )
    assert nv_set.status_code == 200
    nv_regen = client.post(
        "/api/ai-apps/app-01/run",
        json={"action": "regenerate_story_image", "project_id": project_id},
        headers=headers,
    )
    assert nv_regen.status_code == 200
    nv_exp = nv_regen.json()["result"]["auto_expansion"]
    assert nv_exp["image_provider"] == "custom"
    assert nv_exp["image_model"] == "Qwen-Image"

    # 3) Switch active provider to Custom -> image model MUST also use Qwen-Image
    custom_set = client.put(
        "/api/ai-settings/me",
        json={
            "provider": "custom",
            "model": "llama3.2",
            "custom_base_url": "http://localhost:11434/v1",
            "temperature": 0.7,
        },
        headers=headers,
    )
    assert custom_set.status_code == 200
    custom_regen = client.post(
        "/api/ai-apps/app-01/run",
        json={"action": "regenerate_story_image", "project_id": project_id},
        headers=headers,
    )
    assert custom_regen.status_code == 200
    custom_exp = custom_regen.json()["result"]["auto_expansion"]
    assert custom_exp["image_provider"] == "custom"
    assert custom_exp["image_model"] == "Qwen-Image"


@pytest.mark.asyncio
async def test_generate_story_illustration_translates_korean_via_model_before_drawing(
    monkeypatch,
):
    from types import SimpleNamespace
    from app.ai_modules.story_tree import ai_engine

    call_log: list[tuple[str, str]] = []

    class FakeClient:
        async def chat_completion(self, messages, **_kwargs):
            user_msg = messages[-1]["content"]
            call_log.append(("translate", user_msg))
            return (
                "A giant colorful wooden toy box resting on a misty Busan harbor pier "
                "under falling midnight rain, cinematic storybook illustration, rich lighting, "
                "no text or letters in the image."
            )

        async def generate_image(self, prompt, **_kwargs):
            call_log.append(("image", prompt))
            return {
                "image_url": "https://example.com/mock-generated.png",
                "image_model": "gpt-image-2.5-flare",
                "provider": "openai",
                "image_prompt": prompt,
                "is_fallback": False,
                "fallback_notice": None,
            }

    monkeypatch.setattr(
        ai_engine,
        "get_settings",
        lambda: SimpleNamespace(OPENAI_MOCK_MODE=False),
    )
    monkeypatch.setattr(ai_engine, "get_openai_client", lambda: FakeClient())

    result = await ai_engine.generate_story_illustration(
        title="영도 부두의 장난감 상자",
        staged_sentences=[{"stage": 0, "text": "작은 상자가 있다."}],
        location_info="부산 영도 안개 낀 부두",
        time_info="비가 내리는 깊은 자정",
        related_info="해당 상자는 장난감 상자이고 크기가 크다",
    )

    # 1) Model translation ran FIRST with Korean input
    assert len(call_log) == 2
    assert call_log[0][0] == "translate"
    assert "장난감 상자" in call_log[0][1]
    # 2) Image generation ran SECOND with the exact translated English prompt
    assert call_log[1][0] == "image"
    assert "giant colorful wooden toy box" in call_log[1][1]
    assert result["image_prompt"] == call_log[1][1]
    assert result["image_model"] == "gpt-image-2.5-flare"


@pytest.mark.asyncio
async def test_story_tree_ai_engine_non_mock_paths_and_guardrails(monkeypatch):
    import json
    from types import SimpleNamespace
    from app.ai_modules.story_tree import ai_engine

    # resolve_story_text_model & _extract_json_block & _split_rule_based variants
    assert ai_engine.resolve_story_text_model(SimpleNamespace(provider="custom")) == "solar-open-100b"
    assert ai_engine.resolve_story_text_model(SimpleNamespace(provider="openai", default_model="gpt-5")) == "gpt-5"
    assert ai_engine._extract_json_block('```json\n{"a": 1}\n```') == {"a": 1}
    assert ai_engine._extract_json_block('서문 {"a": 2} 후문') == {"a": 2}
    assert ai_engine._extract_json_block("not-json") is None
    assert ai_engine.summarize_line("") == "제목 없는 장면"
    assert len(ai_engine._split_rule_based("첫 문장. 둘째 문장. 셋째 문장. 넷째 문장.", mode="auto")) == 2
    assert len(ai_engine._split_rule_based("첫째 줄\n둘째 줄", mode="auto")) == 2
    assert len(ai_engine._split_rule_based("문장 하나. 문장 둘.", mode="sentence")) == 2

    class QueuedClient:
        def __init__(self, responses):
            self.provider = "openai"
            self.default_model = "fake-model"
            self._responses = list(responses)

        async def chat_completion(self, **_kwargs):
            nxt = self._responses.pop(0)
            if isinstance(nxt, Exception):
                raise nxt
            return nxt

    monkeypatch.setattr(ai_engine, "get_settings", lambda: SimpleNamespace(OPENAI_MOCK_MODE=False))

    def use_queue(responses):
        client = QueuedClient(responses)
        monkeypatch.setattr(ai_engine, "get_openai_client", lambda: client)

    # 1) split_story_text in AI mode (valid JSON & fallback on bad JSON)
    use_queue([
        json.dumps({"segments": [{"title": "장면 1", "story_text": "안개가 짙게 깔렸다."}]}),
        "not valid json",
    ])
    ai_segs = await ai_engine.split_story_text("안개가 짙게 깔렸다.", mode="ai")
    assert ai_segs == [{"title": "장면 1", "story_text": "안개가 짙게 깔렸다."}]
    fb_segs = await ai_engine.split_story_text("첫 문단.\n\n둘째 문단.", mode="ai")
    assert len(fb_segs) == 2

    # 2) expand_single_sentence_guarded (can_expand=False, filtered duplicate, valid expansion, force short)
    too_short = await ai_engine.expand_single_sentence_guarded("짧음", [], [], force_allow_reexpand=True)
    assert too_short["can_expand"] is False

    use_queue([
        json.dumps({"can_expand": False, "reason": "이미 완결"}),
        json.dumps({
            "can_expand": True,
            "expanded_text": "오래된 등대 문이 열렸다. 이미 쓰인 문장입니다. 차가운 바닷바람이 계단을 감쌌다.",
        }),
        "오래된 등대 문이 열렸다.",
    ])
    stop_res = await ai_engine.expand_single_sentence_guarded("오래된 등대 문이 열렸다.", [], [])
    assert stop_res["can_expand"] is False and "이미 완결" in stop_res["reason"]

    ok_res = await ai_engine.expand_single_sentence_guarded(
        "오래된 등대 문이 열렸다.",
        used_sentences=["이미 쓰인 문장입니다."],
        current_round_seen=[],
        sentence_note="녹슨 철문",
    )
    assert ok_res["can_expand"] is True
    assert "이미 쓰인 문장입니다." not in ok_res["expanded_text"]
    assert "차가운 바닷바람" in ok_res["expanded_text"]

    same_res = await ai_engine.expand_single_sentence_guarded("오래된 등대 문이 열렸다.", [], [])
    assert same_res["can_expand"] is False

    # 3) generate_expanded_story, generate_modified_story, generate_modified_and_expanded_story
    use_queue([
        json.dumps({"title": "확장 제목", "story_text": "더 길어진 이야기 본문입니다."}),
        "원문 그대로 확장된 텍스트",
        json.dumps({"title": "변경 제목", "story_text": "분위기가 바뀐 이야기입니다."}),
        "변경된 텍스트 폴백",
        json.dumps({"title": "분기 확장", "story_text": "새 방향으로 펼쳐진 이야기입니다."}),
        "분기 폴백 텍스트",
    ])
    assert (await ai_engine.generate_expanded_story("기본 본문", ["이전 맥락"]))["title"] == "확장 제목"
    assert "원문 그대로" in (await ai_engine.generate_expanded_story("기본 본문", []))["story_text"]
    assert (await ai_engine.generate_modified_story("기본 본문", ["이전"], "어둡게"))["title"] == "변경 제목"
    assert "변경된 텍스트 폴백" in (await ai_engine.generate_modified_story("기본 본문", [], "밝게"))["story_text"]
    assert (await ai_engine.generate_modified_and_expanded_story("기본 본문", ["이전"], "반전"))["title"] == "분기 확장"
    assert "분기 폴백" in (await ai_engine.generate_modified_and_expanded_story("기본 본문", [], "반전"))["story_text"]

    # 4) auto_expand_story_stages non-mock + duplicate filtering
    use_queue([
        json.dumps({"sentences": ["비 내리는 밤 등대에 도착했다.", "젖은 돌계단 위로 짠 바닷바람이 스쳤다."]}),
        "불빛 너머로 누군가의 낮은 목소리가 들려왔다.",
    ])
    staged = await ai_engine.auto_expand_story_stages(
        source_text="비 내리는 밤 등대에 도착했다. 비 내리는 밤 등대에 도착했다.",
        location_info="영도 등대",
        time_info="자정",
        target_stages=2,
    )
    assert staged["removed_duplicates_count"] >= 2
    assert len(staged["staged_sentences"]) == 3

    # 5) translate_story_to_english_image_prompt strips stray Hangul and falls back on exception
    use_queue([
        "```text\nA misty lighthouse 등대 pier at midnight, cinematic storybook illustration.\n```",
        RuntimeError("translation failed"),
    ])
    tr1 = await ai_engine.translate_story_to_english_image_prompt("등대", [{"text": "밤 바다"}])
    assert "등대" not in tr1 and "lighthouse" in tr1

    tr2 = await ai_engine.translate_story_to_english_image_prompt(
        "등대", [{"text": "밤 바다 안개"}], custom_image_prompt="watercolor 1920s"
    )
    assert "lighthouse" in tr2 and "watercolor" in tr2

    # 6) auto_expand_story_stages(target_stages=1) in mock and non-mock modes (JSON & plain text fallback)
    monkeypatch.setattr(ai_engine, "get_settings", lambda: SimpleNamespace(OPENAI_MOCK_MODE=True))
    m1 = await ai_engine.auto_expand_story_stages(
        source_text="새벽 안개가 항구를 감쌌다.",
        location_info="인천항",
        time_info="새벽 5시",
        related_info="오래된 배",
        target_stages=1,
    )
    assert len(m1["staged_sentences"]) >= 2

    monkeypatch.setattr(ai_engine, "get_settings", lambda: SimpleNamespace(OPENAI_MOCK_MODE=False))
    use_queue([
        json.dumps({"sentences": ["새벽 안개가 항구를 감쌌다.", "낡은 등불이 부두 끝에서 흔들렸다.", "선장의 발걸음이 가까워졌다."]}),
        "갑판 위로 찬 바닷바람이 불어왔다. 멀리서 기적 소리가 울렸다.",
    ])
    nm1 = await ai_engine.auto_expand_story_stages(
        source_text="새벽 안개가 항구를 감쌌다.",
        location_info="인천항",
        time_info="새벽 5시",
        related_info="오래된 배",
        project_references_context="참고 노트",
        target_stages=1,
    )
    assert nm1["removed_duplicates_count"] >= 1
    assert any("낡은 등불" in s["text"] for s in nm1["staged_sentences"])

    nm1_plain = await ai_engine.auto_expand_story_stages(
        source_text="새벽 안개가 항구를 감쌌다.",
        target_stages=1,
    )
    assert any("찬 바닷바람" in s["text"] for s in nm1_plain["staged_sentences"])


def test_story_tree_handler_edge_actions_and_expansion_lifecycle(client):
    headers = _register_and_login(client, "story_edge_u", "story_edge_u@example.com")

    # Empty action probe & unknown action
    probe = client.post("/api/ai-apps/app-01/run", json={}, headers=headers)
    assert probe.status_code == 200 and probe.json()["result"]["status"] == "ready"
    assert client.post("/api/ai-apps/app-01/run", json={"action": "unknown_act"}, headers=headers).status_code == 400

    # create_project with auto_expand=True
    created = client.post(
        "/api/ai-apps/app-01/run",
        json={
            "action": "create_project",
            "title": "자동확장 동화",
            "source_text": "깊은 숲속에 작은 오두막이 있었다.",
            "segments": [{"title": "", "story_text": "깊은 숲속에 작은 오두막이 있었다."}],
            "auto_expand": True,
        },
        headers=headers,
    )
    assert created.status_code == 200
    pid = created.json()["result"]["project"]["project_id"]
    assert len(created.json()["result"]["nodes"]) >= 2

    # get_project + 404 before auto_expand_story
    assert client.post("/api/ai-apps/app-01/run", json={"action": "get_project", "project_id": pid}, headers=headers).status_code == 200
    assert client.post("/api/ai-apps/app-01/run", json={"action": "regenerate_story_image", "project_id": pid}, headers=headers).status_code == 404
    assert client.post("/api/ai-apps/app-01/run", json={"action": "apply_auto_expansion_to_base", "project_id": pid}, headers=headers).status_code == 404

    # auto_expand_story -> regenerate_story_image(with expansion_id) -> apply_auto_expansion_to_base -> delete_project
    exp = client.post(
        "/api/ai-apps/app-01/run",
        json={"action": "auto_expand_story", "project_id": pid, "target_stages": 1},
        headers=headers,
    )
    assert exp.status_code == 200
    exp_id = exp.json()["result"]["auto_expansion"]["expansion_id"]

    regen = client.post(
        "/api/ai-apps/app-01/run",
        json={"action": "regenerate_story_image", "project_id": pid, "expansion_id": exp_id, "custom_image_prompt": "oil painting"},
        headers=headers,
    )
    assert regen.status_code == 200

    applied = client.post(
        "/api/ai-apps/app-01/run",
        json={"action": "apply_auto_expansion_to_base", "project_id": pid, "expansion_id": exp_id},
        headers=headers,
    )
    assert applied.status_code == 200

    deleted = client.post("/api/ai-apps/app-01/run", json={"action": "delete_project", "project_id": pid}, headers=headers)
    assert deleted.status_code == 200 and deleted.json()["result"]["deleted_project_id"] == pid

