import json
from datetime import date
from types import SimpleNamespace

from app.ai_modules.plana import tutor, tutor_assist
from app.ai_modules.plana.models import load_org
from app.ai_modules.plana.schemas import ChatTurn, SavedMsg


def test_finish_orders_points_and_extracts_two_distinct_follow_up_questions():
    text = (
        "검토 결과입니다.\n"
        "[낮음] 일정 :: 주차별 내용을 보완해요.\n"
        "[높음] 담당자 :: 담당자를 지정해요.\n"
        "[보통] 목표 :: 수치 목표를 적어요.\n"
        "▶ 다음 질문: 담당자는 누구인가요?\n"
        "▶ 담당자는 누구인가요?\n"
        "▶ 예산은 얼마인가요?"
    )

    answer, next_questions = tutor.finish(text)

    assert answer == (
        "검토 결과입니다.\n"
        "[높음] 담당자 :: 담당자를 지정해요.\n"
        "[보통] 목표 :: 수치 목표를 적어요.\n"
        "[낮음] 일정 :: 주차별 내용을 보완해요."
    )
    assert next_questions == ["담당자는 누구인가요?", "예산은 얼마인가요?"]


def test_tidy_points_preserves_mixed_list_format():
    text = "[낮음] 일정 :: 보완\n일반 문장\n[높음] 담당자 :: 지정"

    assert tutor.tidy_points(text) == text


def test_clean_history_keeps_recent_turns_maps_roles_and_truncates_text():
    history = [ChatTurn(text=f"turn-{i}") for i in range(12)]
    history[10] = ChatTurn(sender="ai", text="x" * 800)

    cleaned = tutor.clean_history(history)

    assert len(cleaned) == 10
    assert cleaned[0] == {"role": "user", "content": "turn-2"}
    assert cleaned[-2] == {"role": "assistant", "content": "x" * 700 + "…"}
    assert cleaned[-1] == {"role": "user", "content": "turn-11"}


def test_resolve_plan_prefers_longest_exact_title():
    shorter = SimpleNamespace(id=1, idea="업무 자동화")
    longer = SimpleNamespace(id=2, idea="업무 자동화 확대")

    kind, project = tutor.resolve_plan(
        [shorter, longer], "업무 자동화 확대 진행 상황을 알려줘", project_id=shorter.id
    )

    assert kind == "ok"
    assert project is longer


def test_resolve_plan_asks_when_message_matches_multiple_titles():
    first = SimpleNamespace(id=1, idea="업무 개선")
    second = SimpleNamespace(id=2, idea="업무 자동화")

    kind, candidates = tutor.resolve_plan(
        [first, second], "업무 개선과 업무 자동화 기획서 진행 상황", project_id=None
    )

    assert kind == "ask"
    assert candidates == [first, second]


def test_resolve_plan_reports_a_named_but_missing_project():
    kind, title = tutor.resolve_plan([], "해외 진출 기획서 진행 상황을 알려줘", project_id=None)

    assert (kind, title) == ("none", "해외 진출")


def test_run_tool_handles_malformed_arguments_and_unknown_tools():
    message = "요청을 이해하지 못했어요. 주차와 내용을 함께 말씀해 주세요."

    assert tutor.run_tool(None, 1, "add_schedule_item", {}) == message
    assert tutor.run_tool(
        None, 1, "add_schedule_item", {"week": "not-a-week", "task": "임원 보고"}
    ) == message
    assert tutor.run_tool(None, 1, "unknown_tool", {}) == "알 수 없는 도구예요."


def test_clean_saved_skips_plain_empty_and_oversized_data_messages():
    messages = [
        SavedMsg(sender="user", text=" 안내 메시지 ", plain=True),
        SavedMsg(sender="ai", text="   "),
        SavedMsg(sender="ai", data={"payload": "x" * 20_001}),
        SavedMsg(sender="user", text=" 질문 ", tag=" " + "기획서" * 30, kind="k" * 40),
    ]

    assert tutor.clean_saved(messages) == [
        {
            "sender": "user",
            "text": " 질문 ",
            "tag": " " + "기획서" * 30,
            "kind": "k" * 30,
        }
    ]


def test_load_msgs_handles_corrupt_and_non_list_saved_payloads():
    for payload in ("{broken", '{"message": "not a list"}', "null", "42", None):
        assert tutor.load_msgs(payload) == []

    assert tutor.load_msgs('[{"sender":"user","text":"질문"}]') == [
        {"sender": "user", "text": "질문"}
    ]


def test_assist_clean_questions_normalizes_roles_levels_and_order():
    cleaned = tutor_assist.clean_questions(
        {
            "questions": [
                {"q": "낮은 우선순위", "who": "외부인", "level": "low"},
                {"q": "중간 우선순위", "who": "팀장", "level": "unknown"},
                {"q": "높은 우선순위", "who": "재무", "level": "high"},
            ]
        }
    )

    assert cleaned == {
        "questions": [
            {"q": "높은 우선순위", "who": "재무", "level": "high"},
            {"q": "중간 우선순위", "who": "팀장", "level": "mid"},
            {"q": "낮은 우선순위", "who": "팀장", "level": "low"},
        ]
    }


def test_assist_clean_apply_keeps_only_unique_supported_targets():
    cleaned = tutor_assist.clean_apply(
        {
            "suggestions": [
                {"target": "overview", "label": "개요", "text": "개요를 보완합니다."},
                {"target": "overview", "label": "중복", "text": "중복은 제외합니다."},
                {"target": "schedule", "label": "일정", "text": "지원하지 않는 항목입니다."},
                {"target": "expected_effect", "label": "효과", "text": "효과를 보완합니다."},
            ]
        }
    )

    assert [item["target"] for item in cleaned["suggestions"]] == [
        "overview",
        "expected_effect",
    ]


def test_assist_clean_steps_filters_invalid_lines_and_sorts_weeks():
    cleaned = tutor_assist.clean_steps(
        {
            "steps": [{"title": "실행", "detail": "작게 시작합니다."}],
            "schedule": [
                "8주차：성과를 정리합니다.",
                "잘못된 일정",
                "2주차: 현황을 파악합니다.",
            ],
        }
    )

    assert cleaned["schedule"] == [
        "2주차: 현황을 파악합니다.",
        "8주차: 성과를 정리합니다.",
    ]


def test_assist_daily_limit_is_per_user_and_expires_previous_days(monkeypatch):
    class FixedDate:
        current = date(2026, 12, 22)

        @classmethod
        def today(cls):
            return cls.current

    monkeypatch.setattr(tutor_assist, "date", FixedDate)
    monkeypatch.setattr(
        tutor_assist,
        "_used",
        {
            ("old-user", "2026-12-21"): tutor_assist.DAILY_LIMIT,
            ("user-a", "2026-12-22"): tutor_assist.DAILY_LIMIT - 1,
        },
    )

    assert tutor_assist.over_limit("user-a") is False
    assert tutor_assist.over_limit("user-a") is True
    assert tutor_assist.over_limit("user-b") is False
    assert ("old-user", "2026-12-21") not in tutor_assist._used

    FixedDate.current = date(2026, 12, 23)
    assert tutor_assist.over_limit("user-a") is False
    assert tutor_assist._used[("user-a", "2026-12-23")] == 1


def test_assist_daily_limit_blocks_ai_request(monkeypatch):
    project = SimpleNamespace(id=7, idea="업무 개선")

    class FakeDb:
        def get(self, model, project_id):
            assert project_id == project.id
            return project

    class NeverCall:
        def __getattr__(self, name):
            raise AssertionError(f"AI client must not be accessed: {name}")

    monkeypatch.setattr(tutor_assist, "my_project", lambda *_args: True)
    monkeypatch.setattr(
        tutor_assist,
        "get_plana_ai_runtime",
        lambda *_args: SimpleNamespace(mock=False, client=NeverCall()),
    )
    monkeypatch.setattr(tutor_assist, "over_limit", lambda _user_id: True)

    result = tutor_assist.assist(
        tutor_assist.AssistRequest(kind="direction", project_id=project.id),
        FakeDb(),
        object(),
        SimpleNamespace(id=3),
    )

    assert result == {
        "ok": False,
        "error": f"오늘은 AI 도우미를 {tutor_assist.DAILY_LIMIT}번 모두 썼어요. 내일 다시 이용해 주세요.",
    }


def test_add_schedule_item_keeps_status_and_assignee_with_their_rows():
    project = SimpleNamespace(
        id=1,
        schedule="2주차: 초안 작성\n1주차: 현황 파악",
        org_info=json.dumps(
            {"sch_status": ["done", "doing"], "team_assign": ["민지", "준호"]}
        ),
    )

    class FakeDb:
        commits = 0

        def get(self, model, project_id):
            assert project_id == project.id
            return project

        def commit(self):
            self.commits += 1

    db = FakeDb()

    result = tutor.add_schedule_item(db, project.id, 1, "킥오프 | 전략팀")

    assert result == "1주차 일정에 '킥오프'를 추가했어요."
    assert project.schedule == "1주차: 현황 파악\n1주차: 킥오프\n2주차: 초안 작성"
    org = load_org(project.org_info)
    assert org["sch_status"] == ["doing", "todo", "done"]
    assert org["team_assign"] == ["준호", "", "민지"]
    assert db.commits == 1


def test_remove_schedule_item_keeps_remaining_status_and_assignee_aligned():
    project = SimpleNamespace(
        id=1,
        schedule="1주차: 현황 파악\n1주차: 킥오프\n2주차: 초안 작성",
        org_info=json.dumps(
            {"sch_status": ["doing", "todo", "done"], "team_assign": ["준호", "민지", "민지"]}
        ),
    )

    class FakeDb:
        commits = 0

        def get(self, model, project_id):
            assert project_id == project.id
            return project

        def commit(self):
            self.commits += 1

    db = FakeDb()

    result = tutor.remove_schedule_item(db, project.id, 1, "킥오프")

    assert result == "1주차 일정에서 1개 항목을 삭제했어요."
    assert project.schedule == "1주차: 현황 파악\n2주차: 초안 작성"
    org = load_org(project.org_info)
    assert org["sch_status"] == ["doing", "done"]
    assert org["team_assign"] == ["준호", "민지"]
    assert db.commits == 1


def test_add_team_role_adds_blank_role_grid_cell_for_new_member():
    project = SimpleNamespace(
        id=1,
        team="기획: 민지",
        org_info=json.dumps(
            {
                "team_members": [{"name": "민지", "role": "기획"}],
                "team_rr": [{"task": "시장 조사", "cells": ["자료 수집"]}],
                "team_assign": ["민지"],
            }
        ),
    )

    class FakeDb:
        commits = 0

        def get(self, model, project_id):
            assert project_id == project.id
            return project

        def commit(self):
            self.commits += 1

    db = FakeDb()

    result = tutor.add_team_role(db, project.id, "재무", "준호")

    assert result == "담당자에 '재무: 준호'을(를) 추가했어요."
    org = load_org(project.org_info)
    assert [member["name"] for member in org["team_members"]] == ["민지", "준호"]
    assert org["team_rr"] == [{"task": "시장 조사", "cells": ["자료 수집", ""]}]
    assert project.team == "기획: 민지\n재무: 준호"
    assert db.commits == 1


def test_remove_team_member_preserves_all_members_when_partial_name_is_ambiguous():
    original_org = {
        "team_members": [{"name": "김민수", "role": "기획"}, {"name": "박민수", "role": "운영"}],
        "team_rr": [{"task": "검토", "cells": ["자료", "승인"]}],
        "team_assign": ["김민수", "박민수"],
    }
    project = SimpleNamespace(
        id=1,
        team="기획: 김민수\n운영: 박민수",
        org_info=json.dumps(original_org),
    )

    class FakeDb:
        commits = 0

        def get(self, model, project_id):
            assert project_id == project.id
            return project

        def commit(self):
            self.commits += 1

    db = FakeDb()

    result = tutor.remove_team_member(db, project.id, "민수")

    assert result == "'민수'에 해당하는 담당자가 여러 명이에요 (김민수, 박민수). 정확한 이름으로 말씀해 주세요."
    assert project.team == "기획: 김민수\n운영: 박민수"
    assert json.loads(project.org_info) == original_org
    assert db.commits == 0


def test_build_doc_and_mock_answer_and_mock_next_cover_project_sections():
    from datetime import datetime

    project = SimpleNamespace(
        id=10,
        idea="사내 지식 검색 고도화",
        created_at=datetime(2026, 12, 22, 9, 0),
        department="DX전략팀",
        overview="사내 문서를 빠르게 검색할 수 있는 도구를 구축합니다.",
        market_analysis="기존 검색 소요 시간이 길어 업무 효율이 낮습니다.",
        expected_effect="검색 시간 단축",
        schedule="1주차: 요구사항 정리\n2주차: 프로토타입 구현",
        team="기획: 민지\n개발: 준호",
        org_info=json.dumps(
            {
                "dept": "DX전략팀",
                "author": "민지",
                "summary": {"goal": "검색 개선", "effect": "시간 절감", "period": "4주"},
                "sch_status": ["done", "doing"],
                "team_assign": ["민지", "준호"],
                "team_members": [
                    {"name": "민지", "dept": "전략팀", "rank": "과장", "role": "기획", "task": "총괄"},
                    {"name": "준호", "dept": "개발팀", "rank": "대리", "role": "개발", "task": "백엔드"},
                ],
                "team_rr": [{"task": "설계", "cells": ["리드", "검토"]}],
                "team_comm": [{"kind": "주간회의", "cycle": "매주", "target": "전원", "content": "진척 공유"}],
            }
        ),
    )

    doc = tutor.build_doc(project)
    assert "[기획서 제목] 사내 지식 검색 고도화" in doc
    assert "핵심 요약: 목표 검색 개선" in doc
    assert "[역할 분담표]" in doc
    assert "설계: 민지=리드, 준호=검토" in doc
    assert "[소통 계획]" in doc

    assert "담당자는 2명이에요." in tutor.mock_answer(project, "담당자 알려줘")
    assert "추진 일정이에요." in tutor.mock_answer(project, "일정 현황 알려줘")
    assert "기대 효과에 숫자가 없어요" in tutor.mock_answer(project, "부족한 점 점검해줘")
    assert "추진 일정 2건 중 1건이 완료됐고" in tutor.mock_answer(project, "요약해줘")
    assert "테스트 모드예요." in tutor.mock_answer(project, "그냥 인사")

    assert tutor.mock_next("담당자 알려줘") == ["일정 알려줘", "부족한 점을 알려줘"]
    assert tutor.mock_next("일정 알려줘") == ["담당자 알려줘", "부족한 점을 알려줘"]
    assert tutor.mock_next("부족한 점") == ["일정 알려줘", "담당자 알려줘"]
    assert tutor.mock_next("안녕") == ["일정 알려줘", "담당자 알려줘"]

    empty_proj = SimpleNamespace(
        id=11,
        idea="빈 기획서",
        overview="충분히 긴 개요입니다. " * 10,
        expected_effect="매출 20% 증가",
        schedule="",
        team="",
        org_info="",
    )
    assert "아직 적혀 있지 않아요" in tutor.mock_answer(empty_proj, "담당자 누구야")
    assert "아직 적혀 있지 않아요" in tutor.mock_answer(empty_proj, "일정 언제야")


def test_remove_team_member_and_set_department_update_project_fields():
    project = SimpleNamespace(
        id=5,
        department="기존팀",
        team="기획: 김민수\n운영: 박지영",
        org_info=json.dumps(
            {
                "dept": "기존팀",
                "team_members": [
                    {"name": "김민수", "role": "기획"},
                    {"name": "박지영", "role": "운영"},
                ],
                "team_rr": [{"task": "검토", "cells": ["초안", "승인"]}],
                "team_assign": ["김민수", "박지영"],
            }
        ),
    )

    class FakeDb:
        commits = 0

        def get(self, model, project_id):
            return project if project_id == project.id else None

        def commit(self):
            self.commits += 1

    db = FakeDb()

    assert tutor.clean_dept("  전략기획·재무팀.  ") == "전략기획팀"
    assert tutor.clean_dept("인사") == "인사팀"
    dept_reply = tutor.set_department(db, project.id, "신사업팀")
    assert "신사업팀" in dept_reply
    assert project.department == "신사업팀"
    assert load_org(project.org_info)["dept"] == "기존팀"

    removed = tutor.remove_team_member(db, project.id, "김민수")
    assert "김민수" in removed
    org = load_org(project.org_info)
    assert [m["name"] for m in org["team_members"]] == ["박지영"]
    assert org["team_rr"] == [{"task": "검토", "cells": ["승인"]}]
    assert org["team_assign"] == ["", "박지영"]
    assert db.commits == 2


def test_tutor_chat_handles_validation_mock_edits_ai_tools_and_chat_persistence(monkeypatch):
    from app.ai_modules.plana.db import get_plana_db, reset_plana_engine
    from app.ai_modules.plana.models import Project, TutorChat
    from app.ai_modules.plana.schemas import ChatRequest, ChatSave

    monkeypatch.setenv("PLANA_DATABASE_URL", "sqlite:///:memory:")
    reset_plana_engine()
    user = SimpleNamespace(id=9901)
    other_user = SimpleNamespace(id=9902)
    gen = get_plana_db()
    db = next(gen)
    try:
        proj = Project(
            user_id=user.id,
            idea="고객 응대 자동화",
            department="CS팀",
            overview="응대 품질을 높입니다.",
            market_analysis="문의가 늘고 있습니다.",
            expected_effect="응답 시간 30% 단축",
            schedule="1주차: 현황 파악",
            team="기획: 민지",
            org_info=json.dumps(
                {
                    "dept": "CS팀",
                    "sch_status": ["todo"],
                    "team_assign": ["민지"],
                    "team_members": [{"name": "민지", "role": "기획"}],
                }
            ),
        )
        db.add(proj)
        db.commit()
        db.refresh(proj)

        monkeypatch.setattr(
            tutor,
            "get_plana_ai_runtime",
            lambda *_args: SimpleNamespace(mock=True, client=None, model="mock"),
        )

        # Validation guards
        assert tutor.tutor(ChatRequest(message="   "), db, None, user)["updated"] is False
        assert "까지 쓸 수 있어요" in tutor.tutor(
            ChatRequest(message="가" * (tutor.MAX_Q + 1)), db, None, user
        )["reply"]
        assert "내 기획서가 아니에요" in tutor.tutor(
            ChatRequest(message="요약해줘", project_id=proj.id), db, None, other_user
        )["reply"]

        # Unopened project blocks edits in mock mode
        blocked = tutor.tutor(
            ChatRequest(message="담당 부서를 AI팀으로 바꿔줘", project_id=proj.id, open_id=None),
            db,
            None,
            user,
        )
        assert blocked["updated"] is False
        assert "열려 있지 않아서" in blocked["reply"]

        # Opened project applies mock edits
        dept_ok = tutor.tutor(
            ChatRequest(message="담당 부서를 AI팀으로 바꿔줘", project_id=proj.id, open_id=proj.id),
            db,
            None,
            user,
        )
        assert dept_ok["updated"] is True
        add_ok = tutor.tutor(
            ChatRequest(message="2주차에 시범 운영 추가해줘", project_id=proj.id, open_id=proj.id),
            db,
            None,
            user,
        )
        assert add_ok["updated"] is True
        qa_ok = tutor.tutor(
            ChatRequest(message="일정 알려줘", project_id=proj.id, open_id=proj.id),
            db,
            None,
            user,
        )
        assert qa_ok["updated"] is False
        assert "시범 운영" in qa_ok["reply"]

        # Non-mock mode with injected fake OpenAI client (normal reply + tool call)
        class FakeClient:
            def __init__(self, message_obj):
                self.chat = SimpleNamespace(
                    completions=SimpleNamespace(
                        create=lambda **_kw: SimpleNamespace(
                            choices=[SimpleNamespace(message=message_obj)]
                        )
                    )
                )

        monkeypatch.setattr(tutor, "build_knowledge", lambda *_a, **_kw: "")
        ai_text_msg = SimpleNamespace(
            tool_calls=None,
            content="핵심 검토입니다.\n▶ 일정은 어떻게 되나요?",
        )
        monkeypatch.setattr(
            tutor,
            "get_plana_ai_runtime",
            lambda *_args: SimpleNamespace(mock=False, client=FakeClient(ai_text_msg), model="fake"),
        )
        ai_res = tutor.tutor(
            ChatRequest(message="검토해줘", project_id=proj.id, open_id=proj.id),
            db,
            None,
            user,
        )
        assert ai_res["updated"] is False
        assert ai_res["reply"] == "핵심 검토입니다."
        assert ai_res["next"] == ["일정은 어떻게 되나요?"]

        tool_call = SimpleNamespace(
            function=SimpleNamespace(
                name="add_schedule_item",
                arguments=json.dumps({"week": 3, "task": "성과 공유"}),
            )
        )
        ai_tool_msg = SimpleNamespace(tool_calls=[tool_call], content=None)
        monkeypatch.setattr(
            tutor,
            "get_plana_ai_runtime",
            lambda *_args: SimpleNamespace(mock=False, client=FakeClient(ai_tool_msg), model="fake"),
        )
        tool_res = tutor.tutor(
            ChatRequest(message="3주차 추가", project_id=proj.id, open_id=proj.id),
            db,
            None,
            user,
        )
        assert tool_res["updated"] is True
        assert "성과 공유" in tool_res["reply"]

        # Save, list, get, update, and delete tutor chat
        saved = tutor.save_chat(
            ChatSave(
                project_id=proj.id,
                messages=[
                    SavedMsg(sender="user", text="일정 알려줘"),
                    SavedMsg(sender="ai", text="1주차 현황 파악입니다."),
                ],
            ),
            db,
            user,
        )
        chat_id = saved["id"]
        assert chat_id is not None

        listed = tutor.list_chats(db, user)
        assert any(c["id"] == chat_id and c["count"] == 2 for c in listed["chats"])

        fetched = tutor.get_chat(chat_id, db, user)
        assert fetched["title"] == "일정 알려줘"
        assert len(fetched["messages"]) == 2

        tutor.delete_chat(chat_id, db, user)
        assert db.get(TutorChat, chat_id) is None
    finally:
        gen.close()
        reset_plana_engine()


def test_plana_tutor_tools_matching_and_edge_cases(tmp_path, monkeypatch):
    """Cover tutor tool helpers, plan matching, build_doc, tidy_points, AI/mock edge branches, and chat limits."""
    import pytest
    from fastapi import HTTPException
    from app.ai_modules.plana.db import get_plana_db, reset_plana_engine
    from app.ai_modules.plana.models import Project, TutorChat
    from app.ai_modules.plana.schemas import ChatRequest, ChatSave, SavedMsg

    monkeypatch.setenv("PLANA_DATABASE_URL", f"sqlite:///{(tmp_path / 'plana_edge.db').as_posix()}")
    reset_plana_engine()

    user = SimpleNamespace(id=902, username="edge_tester")
    other = SimpleNamespace(id=999, username="other_tester")

    gen = get_plana_db()
    db = next(gen)
    try:
        # Pure helper coverage: seed_members, tidy_points, split_next, named_phrase, clean_saved, load_msgs
        seeded = tutor.seed_members("PM: 김철수\n김철수\n개발：이영희\n\n: \n박민수")
        assert [m["name"] for m in seeded] == ["김철수", "이영희", "박민수"]
        assert seeded[1]["role"] == "개발"

        assert tutor.tidy_points("[높음] A :: 내용\n중간 글\n[낮음] B :: 내용").startswith("[높음] A")
        assert tutor.tidy_points("소개\n[낮음] B :: 둘\n[높음] A :: 하나\n마무리").splitlines()[1].startswith("[높음]")
        assert tutor.named_phrase("해외 진출 기획서 알려줘") == "해외 진출"
        assert tutor.named_phrase("이 기획서 알려줘") == ""
        assert tutor.load_msgs("{bad json") == []
        assert tutor.load_msgs('{"not": "list"}') == []
        assert tutor.chat_title([{"sender": "ai", "text": "안녕"}]) == "새 대화"

        # Seed projects with rich org_info (summary, rr, comm)
        org_rich = {
            "dept": "전략팀",
            "author": "홍길동",
            "summary": {"goal": "매출 20% 증대", "effect": "연 5억 절감", "period": "6주"},
            "sch_status": ["done", "doing"],
            "team_assign": ["김민수", ""],
            "team_members": None,  # trigger seed_members fallback
            "team_rr": [{"task": "기획", "cells": ["R"]}],
            "team_comm": [{"kind": "주간회의", "cycle": "매주", "target": "전원", "content": "진행 공유"}],
        }
        p1 = Project(
            user_id=user.id,
            idea="사내 AI 업무 자동화",
            department="전략팀",
            overview="짧은 개요",
            market_analysis="시장 분석 내용",
            expected_effect="효율 향상",
            schedule="1주차: 현황 파악\n2주차: 설계",
            team="PM: 김민수\n개발: 김민준",
            org_info=json.dumps(org_rich, ensure_ascii=False),
        )
        p2 = Project(
            user_id=user.id,
            idea="사내 AI 업무 자동화 2단계",
            department="개발팀",
            overview="2단계 개요",
            schedule="",
            team="",
        )
        p3 = Project(
            user_id=user.id,
            idea="물류 재고 관리",
            department="운영팀",
        )
        p_other = Project(user_id=other.id, idea="남의 기획서")
        db.add_all([p1, p2, p3, p_other])
        db.commit()
        for p in (p1, p2, p3, p_other):
            db.refresh(p)

        # build_doc with summary, rr, comm, seeded members
        doc = tutor.build_doc(p1)
        assert "핵심 요약" in doc and "[역할 분담표]" in doc and "[소통 계획]" in doc

        # match_plans: exact (longer hides shorter), keyword scoring, non-matching
        assert tutor.match_plans("사내 AI 업무 자동화 2단계 알려줘", [p1, p2, p3]) == [p2]
        assert tutor.match_plans("물류 재고 기획서 봐줘", [p1, p2, p3]) == [p3]
        assert tutor.match_plans("아무 말이나 해줘", [p1, p2, p3]) == []

        # resolve_plan: ask (multiple equal hits), none (named missing), ok
        p_dup1 = Project(user_id=user.id, idea="신규 채용 개선")
        p_dup2 = Project(user_id=user.id, idea="신규 채용 확대")
        db.add_all([p_dup1, p_dup2])
        db.commit()
        assert tutor.resolve_plan([p_dup1, p_dup2], "신규 채용 기획서 보여줘", None)[0] == "ask"
        assert tutor.resolve_plan([p1], "우주 여행 기획서 보여줘", p1.id) == ("none", "우주 여행")

        # Tool functions: missing project, empty inputs, ambiguous/missing member, max members, run_tool dispatch
        assert "찾을 수 없어요" in tutor.add_schedule_item(db, 99999, 1, "테스트")
        assert "추가할 일정" in tutor.add_schedule_item(db, p1.id, 1, "   ")
        assert "찾을 수 없어요" in tutor.remove_schedule_item(db, 99999, 1, "")
        assert "없어요" in tutor.remove_schedule_item(db, p1.id, 9, "")
        assert "찾지 못했어요" in tutor.remove_schedule_item(db, p1.id, 1, "없는키워드")

        assert "찾을 수 없어요" in tutor.add_team_role(db, 99999, "역할", "이름")
        assert "이름을 알려 주세요" in tutor.add_team_role(db, p1.id, "역할", " ")
        assert "이미 담당자" in tutor.add_team_role(db, p1.id, "PM", "김민수")
        assert "추가했어요" in tutor.add_team_role(db, p1.id, "", "박지성")
        assert "찾을 수 없어요" in tutor.remove_team_member(db, 99999, "김민수")
        assert "이름을 알려 주세요" in tutor.remove_team_member(db, p1.id, "")
        assert "여러 명" in tutor.remove_team_member(db, p1.id, "김민")
        assert "찾지 못했어요" in tutor.remove_team_member(db, p1.id, "없는사람")
        assert "삭제했어요" in tutor.remove_team_member(db, p1.id, "김민수")

        assert "찾을 수 없어요" in tutor.set_department(db, 99999, "인사")
        assert "부서 이름을 알려 주세요" in tutor.set_department(db, p1.id, "   ")

        # run_tool all branches + invalid args + unknown tool
        assert "추가했어요" in tutor.run_tool(db, p1.id, "add_schedule_item", {"week": 4, "task": "최종 발표"})
        assert "삭제했어요" in tutor.run_tool(db, p1.id, "remove_schedule_item", {"week": 4, "task": ""})
        assert "추가했어요" in tutor.run_tool(db, p1.id, "add_team_role", {"role": "QA", "name": "최유리"})
        assert "삭제했어요" in tutor.run_tool(db, p1.id, "remove_team_member", {"name": "최유리"})
        assert "바꿨어요" in tutor.run_tool(db, p1.id, "set_department", {"department": "재무"})
        assert "이해하지 못했어요" in tutor.run_tool(db, p1.id, "add_schedule_item", {"week": "abc", "task": "x"})
        assert "알 수 없는 도구" in tutor.run_tool(db, p1.id, "unknown_tool", {})

        # Max team cap
        for i in range(tutor.MAX_TEAM + 2):
            res_add = tutor.add_team_role(db, p3.id, "팀원", f"멤버{i}")
        assert f"{tutor.MAX_TEAM}명까지" in res_add

        # tutor() endpoint edge branches in mock mode
        monkeypatch.setattr(
            tutor,
            "get_plana_ai_runtime",
            lambda *_args: SimpleNamespace(mock=True, client=None, model="mock"),
        )
        assert tutor.tutor(ChatRequest(message="   "), db, None, user)["reply"] == "질문을 입력해 주세요."
        assert "까지 쓸 수 있어요" in tutor.tutor(ChatRequest(message="가" * 505), db, None, user)["reply"]
        assert "내 기획서가 아니에요" in tutor.tutor(ChatRequest(message="안녕", project_id=p_other.id), db, None, user)["reply"]

        ask_res = tutor.tutor(ChatRequest(message="신규 채용 기획서 알려줘"), db, None, user)
        assert "candidates" in ask_res and len(ask_res["candidates"]) == 2

        none_res = tutor.tutor(ChatRequest(message="우주 여행 기획서 알려줘"), db, None, user)
        assert "찾지 못했어요" in none_res["reply"] and "candidates" in none_res

        # None with empty user projects
        empty_user = SimpleNamespace(id=903, username="empty_user")
        none_empty = tutor.tutor(ChatRequest(message="우주 여행 기획서 알려줘"), db, None, empty_user)
        assert "아직 만든 기획서가 없어요" in none_empty["reply"]

        # No project selected in mock mode
        no_proj = tutor.tutor(ChatRequest(message="안녕"), db, None, empty_user)
        assert "먼저 기획서를 만들거나" in no_proj["reply"]

        # Mock edit commands on non-open project -> other_note
        closed_edit = tutor.tutor(
            ChatRequest(message="담당 부서를 마케팅으로 바꿔줘", project_id=p1.id, open_id=p2.id),
            db,
            None,
            user,
        )
        assert closed_edit["updated"] is False and "열려 있지 않아서" in closed_edit["reply"]

        # Mock edit commands on open project: dept, remove schedule, add/remove member, empty answers
        assert tutor.tutor(ChatRequest(message="담당 부서를 기획실로 변경해줘", project_id=p1.id, open_id=p1.id), db, None, user)["updated"] is True
        assert tutor.tutor(ChatRequest(message="1주차 현황 삭제해줘", project_id=p1.id, open_id=p1.id), db, None, user)["updated"] is True
        assert tutor.tutor(ChatRequest(message="보안 담당으로 한가인 추가해줘", project_id=p1.id, open_id=p1.id), db, None, user)["updated"] is True
        assert tutor.tutor(ChatRequest(message="한가인 담당자에서 제외해줘", project_id=p1.id, open_id=p1.id), db, None, user)["updated"] is True
        assert "담당자가 아직 적혀 있지" in tutor.mock_answer(p2, "담당자 누구야?")
        assert "추진 일정이 아직 적혀 있지" in tutor.mock_answer(p2, "일정 알려줘")
        assert "테스트 모드예요" in tutor.mock_answer(p2, "그냥 인사")

        # Real AI mode branches: no project, tool call without proj, tool call on closed proj, bad JSON args
        class FakeClient:
            def __init__(self, msg):
                self._msg = msg
                self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

            def _create(self, **_kwargs):
                return SimpleNamespace(choices=[SimpleNamespace(message=self._msg)])

        bad_tool = SimpleNamespace(function=SimpleNamespace(name="set_department", arguments="{bad"))
        monkeypatch.setattr(
            tutor,
            "get_plana_ai_runtime",
            lambda *_args: SimpleNamespace(mock=False, client=FakeClient(SimpleNamespace(tool_calls=[bad_tool], content=None)), model="fake"),
        )
        assert "먼저 기획서를 생성" in tutor.tutor(ChatRequest(message="바꿔줘"), db, None, empty_user)["reply"]
        assert "열려 있지 않아서" in tutor.tutor(ChatRequest(message="바꿔줘", project_id=p1.id, open_id=p2.id), db, None, user)["reply"]
        bad_json_res = tutor.tutor(ChatRequest(message="바꿔줘", project_id=p1.id, open_id=p1.id), db, None, user)
        assert bad_json_res["updated"] is True and "부서 이름을 알려 주세요" in bad_json_res["reply"]

        # save_chat edge cases: no user msg, foreign chat_id, plain/tag/kind/data, 404 on foreign my_chat
        no_user_save = tutor.save_chat(ChatSave(messages=[SavedMsg(sender="ai", text="인사", plain=True)]), db, user)
        assert no_user_save["id"] is None

        foreign_chat = TutorChat(user_id=other.id, title="남의 대화", messages="[]")
        db.add(foreign_chat)
        db.commit()
        db.refresh(foreign_chat)
        with pytest.raises(HTTPException):
            tutor.get_chat(foreign_chat.id, db, user)

        # Saving with foreign chat id creates a new chat instead of overwriting
        new_saved = tutor.save_chat(
            ChatSave(
                id=foreign_chat.id,
                project_id=p1.id,
                messages=[
                    SavedMsg(sender="user", text="질문", tag="태그", kind="card", data={"k": 1}),
                    SavedMsg(sender="ai", text="무시", plain=True),
                ],
            ),
            db,
            user,
        )
        assert new_saved["id"] != foreign_chat.id
    finally:
        gen.close()
        reset_plana_engine()


