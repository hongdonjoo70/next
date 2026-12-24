import json
from datetime import date

import pytest

from app.ai_modules.life_doc import chat_service


def _stub_chat_storage_and_search(monkeypatch):
    stored = []
    document = {
        "text": "보험료 납부 기한은 2026년 12월 25일입니다.",
        "analysis": {},
        "tasks": [],
    }

    monkeypatch.setattr(chat_service.db, "list_messages", lambda doc_id, limit: [])
    monkeypatch.setattr(chat_service.db, "get_document", lambda doc_id: document)
    monkeypatch.setattr(
        chat_service.db,
        "add_message",
        lambda doc_id, role, content, sources=None, actions=None: (
            stored.append(
                {
                    "doc_id": doc_id,
                    "role": role,
                    "content": content,
                    "sources": sources or [],
                    "actions": actions or [],
                }
            )
            or stored[-1]
        ),
    )
    monkeypatch.setattr(
        chat_service.rag,
        "search",
        lambda doc_id, question: [{"idx": 1, "text": document["text"]}],
    )
    monkeypatch.setattr(chat_service.rag, "search_knowledge", lambda question: [])
    monkeypatch.setattr(chat_service, "missing_terms", lambda question, text: [])
    return stored


def test_parse_date_accepts_iso_dates_and_rejects_invalid_values():
    assert chat_service._parse_date(" 2026-12-25 ") == "2026-12-25"
    assert chat_service._parse_date("") is None

    with pytest.raises(ValueError, match="YYYY-MM-DD"):
        chat_service._parse_date("25/12/2026")


def test_execute_tool_trims_task_title_and_validates_deadlines(monkeypatch):
    created = {}

    def create_task(doc_id, title, due_date):
        created.update(doc_id=doc_id, title=title, due_date=due_date)
        return {"id": 7, "title": title, "due_date": due_date}

    monkeypatch.setattr(chat_service.db, "create_task", create_task)

    result = chat_service.execute_tool(
        "create_task",
        {"title": "  " + "A" * 125, "due_date": "2026-12-25"},
        doc_id=3,
    )

    assert result == {
        "ok": True,
        "task": {"id": 7, "title": "A" * 120, "due_date": "2026-12-25"},
    }
    assert created == {"doc_id": 3, "title": "A" * 120, "due_date": "2026-12-25"}
    assert chat_service.execute_tool("create_task", {"title": "   "}, 3) == {
        "error": "title이 비어 있습니다"
    }
    assert chat_service.execute_tool(
        "create_task", {"title": "제출", "due_date": "12월 25일"}, 3
    ) == {"error": "날짜는 YYYY-MM-DD 형식이어야 합니다"}


def test_execute_tool_rejects_tasks_from_other_documents(monkeypatch):
    monkeypatch.setattr(
        chat_service.db,
        "get_task",
        lambda task_id: {"id": task_id, "document_id": 99, "title": "다른 서류"},
    )

    result = chat_service.execute_tool(
        "mark_done", {"task_id": 4, "done": True}, doc_id=3
    )

    assert result == {"error": "이 서류에 task_id 4 할 일이 없습니다"}


def test_execute_tool_lists_tasks_and_updates_the_owned_task(monkeypatch):
    task = {"id": 4, "document_id": 3, "title": "서류 제출", "due_date": None, "done": False}
    updates = []
    monkeypatch.setattr(chat_service.db, "list_document_tasks", lambda doc_id: [task])
    monkeypatch.setattr(chat_service.db, "get_task", lambda task_id: task)
    monkeypatch.setattr(
        chat_service.db,
        "update_task",
        lambda task_id, fields: updates.append((task_id, fields)),
    )

    listed = chat_service.execute_tool("list_tasks", {}, doc_id=3)
    deadline = chat_service.execute_tool(
        "set_deadline", {"task_id": 4, "due_date": "2026-12-25"}, doc_id=3
    )
    done = chat_service.execute_tool(
        "mark_done", {"task_id": 4, "done": False}, doc_id=3
    )

    assert listed == {
        "tasks": [{"id": 4, "title": "서류 제출", "due_date": None, "done": False}]
    }
    assert deadline["task"]["due_date"] == "2026-12-25"
    assert done["task"]["done"] is False
    assert updates == [
        (4, {"due_date": "2026-12-25"}),
        (4, {"done": False}),
    ]
    assert chat_service.execute_tool("delete_document", {}, doc_id=3) == {
        "error": "알 수 없는 도구: delete_document"
    }


def test_topic_intent_separates_payment_method_and_prepayment():
    assert chat_service.question_topics("수강료를 어떻게 내야 해?") == ["method"]
    assert chat_service.question_topics("수강료를 먼저 내야 해?") == ["prepay"]
    assert chat_service.question_topics("얼마를 언제까지 내야 해?") == [
        "amount",
        "deadline",
    ]


def test_guide_caution_marks_examples_missing_dates_and_stale_sources():
    today = date(2026, 12, 22)

    assert chat_service._guide_caution(
        {"title": "예시 안내", "url": "https://example.org", "as_of": "2026-12-20"},
        today,
    ) == "예시 자료예요"
    assert chat_service._guide_caution(
        {"title": "일반 안내", "url": "https://agency.example.kr", "as_of": ""},
        today,
    ) == "예시 자료예요"
    assert chat_service._guide_caution(
        {"title": "일반 안내", "url": "https://agency.go.kr", "as_of": ""},
        today,
    ) == "기준일을 알 수 없어요"
    assert chat_service._guide_caution(
        {"title": "일반 안내", "url": "https://agency.go.kr", "as_of": "2024-01-01"},
        today,
    ) == "기준일이 1년 넘게 지난 자료예요"


def test_run_chat_executes_tool_calls_and_saves_action_metadata(monkeypatch):
    stored = _stub_chat_storage_and_search(monkeypatch)
    monkeypatch.setattr(
        chat_service.db,
        "create_task",
        lambda doc_id, title, due_date: {
            "id": 7,
            "title": title,
            "due_date": due_date,
        },
    )
    replies = iter(
        [
            {
                "tool_calls": [
                    {
                        "id": "call-1",
                        "function": {
                            "name": "create_task",
                            "arguments": json.dumps(
                                {"title": "서류 제출", "due_date": "2026-12-25"}
                            ),
                        },
                    }
                ]
            },
            {"content": "할 일을 추가했어요.", "tool_calls": []},
        ]
    )

    result = chat_service.run_chat(
        3,
        "서류 제출 할 일을 추가해줘",
        llm_fn=lambda messages, tools: next(replies),
        today=date(2026, 12, 22),
    )

    assert result["changed"] is True
    assert result["assistant"]["content"] == "할 일을 추가했어요."
    assert result["assistant"]["actions"] == [
        {
            "tool": "create_task",
            "label": "할 일 추가",
            "ok": True,
            "detail": "서류 제출",
        }
    ]
    assert [message["role"] for message in stored] == ["user", "assistant"]


def test_run_chat_uses_safe_fallback_after_llm_error(monkeypatch):
    stored = _stub_chat_storage_and_search(monkeypatch)
    warnings = []
    monkeypatch.setattr(
        chat_service,
        "_fallback_answer",
        lambda *args: "원문 기반 안내",
    )
    monkeypatch.setattr(
        chat_service.safe_log,
        "warn",
        lambda context, error: warnings.append((context, str(error))),
    )

    def fail(messages, tools):
        raise chat_service.llm.LLMError("provider unavailable")

    result = chat_service.run_chat(
        3, "납부 기한은 언제야?", llm_fn=fail, today=date(2026, 12, 22)
    )

    assert result["assistant"]["content"] == "원문 기반 안내"
    assert result["changed"] is False
    assert warnings == [("chat_service.run_chat", "provider unavailable")]
    assert stored[-1]["sources"][0]["kind"] == "doc"


def test_fallback_refuses_to_substitute_an_unrelated_amount(monkeypatch):
    document = {
        "text": "보험료 정산 금액은 120,000원입니다.",
        "analysis": {
            "key_facts": [
                {"label": "보험료", "value": "120,000원", "money": "pay"}
            ]
        },
        "tasks": [],
    }
    monkeypatch.setattr(chat_service.db, "get_document", lambda doc_id: document)

    answer = chat_service._fallback_answer(
        3,
        "교육비 얼마야?",
        docs=[{"idx": 1, "text": document["text"]}],
        guides=[],
        missing=["교육비"],
        today=date(2026, 12, 22),
    )

    assert "교육비" in answer
    assert "120,000원" not in answer


def test_topic_lines_filters_named_payment_and_does_not_invent_a_total(monkeypatch):
    analysis = {
        "key_facts": [
            {"label": "건강보험료", "value": "120,000원", "money": "pay"},
            {"label": "지원금", "value": "30,000원", "money": "receive"},
            {"label": "국민연금", "value": "80,000원", "money": "pay"},
        ]
    }
    monkeypatch.setattr(
        chat_service.rag,
        "_has_core_match",
        lambda terms, text: any(term in text for term in terms),
    )
    monkeypatch.setattr(chat_service, "shown_payment_total", lambda analysis: None)

    named = chat_service._topic_lines(
        "amount", analysis, [], ["건강보험료"], ""
    )
    general = chat_service._topic_lines("amount", analysis, [], [], "")

    assert named == ["- 내야 할 돈: 건강보험료 120,000원"]
    assert any("실제로 낼 금액의 합계는 안내하지 않아요" in line for line in general)
    assert not any("총 납부액은" in line for line in general)


def test_topic_lines_formats_inferred_deadlines_documents_and_original_procedure():
    analysis = {
        "deadlines": [
            {
                "date": "2026-12-25",
                "label": "납부 기한",
                "year_inferred": True,
            }
        ],
        "required_documents": [
            {"name": "신분증 사본", "requirement": "optional"},
            {"name": "신청서", "requirement": "check"},
        ],
        "procedure": ["기관 홈페이지에서 신청서를 제출합니다."],
        "procedure_source": "document",
    }

    assert chat_service._topic_lines("deadline", analysis, [], [], "") == [
        "- 납부 기한: 12월 25일 (연도 확인 필요)"
    ]
    assert chat_service._topic_lines("documents", analysis, [], [], "") == [
        "- 신분증 사본 (해당 시)",
        "- 신청서 (제출 여부 확인 필요)",
    ]
    assert chat_service._topic_lines("method", analysis, [], [], "") == [
        "1. 기관 홈페이지에서 신청서를 제출합니다."
    ]


def test_topic_lines_requires_original_evidence_for_prepayment():
    assert chat_service._topic_lines(
        "prepay", {}, [], [], "납부 완료 후 신청할 수 있습니다."
    ) == ["- 원문에 이렇게 적혀 있어요: “납부 완료 후 신청할 수 있습니다.”"]
    assert "확인되지 않았어요" in chat_service._topic_lines(
        "prepay", {}, [], [], "신청 방법을 확인해 주세요."
    )[0]


def test_topic_lines_urgent_separates_confirmed_and_unsure_task_dates(monkeypatch):
    monkeypatch.setattr(
        chat_service.rules,
        "task_due_unsure",
        lambda task, deadlines: task["title"] == "기한 확인 필요",
    )
    tasks = [
        {"title": "늦은 일정", "due_date": "2026-12-30", "done": False},
        {"title": "완료한 일정", "due_date": "2026-12-20", "done": True},
        {"title": "기한 확인 필요", "due_date": "2026-12-21", "done": False},
        {"title": "먼저 할 일", "due_date": "2026-12-24", "done": False},
    ]

    result = chat_service._topic_lines(
        "urgent", {"deadlines": []}, tasks, [], ""
    )

    assert result == [
        "- 가장 먼저 할 일: 먼저 할 일 (기한 2026-12-24)",
        "- 기한을 원문에서 확정하지 못한 할 일도 있어요: 기한 확인 필요 (원문에서 날짜를 확인해 주세요)",
    ]


def test_chat_service_extra_branches_fallback_guides_and_tool_loops(monkeypatch):
    # _own_task non-int & set_deadline missing due_date
    assert "올바르지 않습니다" in chat_service.execute_tool("mark_done", {"task_id": "abc"}, 1)["error"]
    monkeypatch.setattr(
        chat_service.db, "get_task", lambda tid: {"id": tid, "document_id": 1, "title": "T"}
    )
    assert "due_date가 필요합니다" in chat_service.execute_tool("set_deadline", {"task_id": 1, "due_date": ""}, 1)["error"]

    # _format_context with missing & guides
    ctx = chat_service._format_context(
        [],
        [{"title": "분할납부", "as_of": "2026-01-01", "url": "https://a.go.kr", "text": "본문"}],
        missing=["교육비"],
    )
    assert "찾지 못한 말: 교육비" in ctx and "[안내 1]" in ctx

    # _date_text edge cases
    assert chat_service._date_text({}) == "날짜 확인 필요"
    assert "(확인 필요)" in chat_service._date_text({"date": "2026-12-25", "time": "18:00", "needs_check": True})

    # _topic_lines: eligibility, contact, empty topics, other money, shown_payment_total
    a = {
        "issuer": "국민건강보험공단",
        "key_facts": [
            {"label": "지원 대상", "value": "지역가입자"},
            {"label": "문의 전화", "value": "1577-1000"},
            {"label": "참고 금액", "value": "50,000원", "money": "other"},
        ],
    }
    assert chat_service._topic_lines("eligibility", a, [], [], "") == ["- 지역가입자"]
    assert len(chat_service._topic_lines("contact", a, [], [], "")) == 2
    assert chat_service._topic_lines("unknown", a, [], [], "") == []
    assert "확인되지 않았어요" in chat_service._topic_lines("amount", {}, [], [], "")[0]
    assert "확인되지 않았어요" in chat_service._topic_lines("deadline", {}, [], [], "")[0]
    assert "적혀 있지 않아요" in chat_service._topic_lines("documents", {}, [], [], "")[0]
    assert "적혀 있지 않아요" in chat_service._topic_lines("method", {}, [], [], "")[0]
    assert "남은 할 일이 없어요" in chat_service._topic_lines("urgent", {}, [], [], "")[0]

    # _fallback_answer with guides, multi-topic, change words, and no-topic term lines
    monkeypatch.setattr(
        chat_service.db,
        "get_document",
        lambda _id: {"text": "건강보험 정산 안내\n가상계좌 납부", "analysis": a, "tasks": []},
    )
    fb1 = chat_service._fallback_answer(
        1,
        "가상계좌 바꿔줘",
        docs=[{"idx": 1, "text": "건강보험 정산 안내\n가상계좌 납부"}],
        guides=[{"title": "분할 안내", "as_of": "2026-06-01", "url": "https://a.go.kr", "idx": 1, "text": "내용"}],
        missing=[],
        today=date(2026, 12, 22),
    )
    assert "가상계좌 납부 [서류 1]" in fb1
    assert "할 일 관리" in fb1
    assert "[안내 1]" in fb1

    fb_empty = chat_service._fallback_answer(1, "안녕", docs=[], guides=[], missing=[], today=date(2026, 12, 22))
    assert "물어봐 주세요" in fb_empty

    # run_chat: empty content reply & MAX_TOOL_ROUNDS exhaustion & bad JSON args
    _stub_chat_storage_and_search(monkeypatch)
    monkeypatch.setattr(chat_service.db, "list_document_tasks", lambda _doc_id: [])
    r_empty = chat_service.run_chat(1, "질문", llm_fn=lambda _m, _t: {"content": "", "tool_calls": []}, today=date(2026, 12, 22))
    assert "답변을 만들지 못했어요" in r_empty["assistant"]["content"]

    r_loop = chat_service.run_chat(
        1,
        "질문",
        llm_fn=lambda _m, _t: {"tool_calls": [{"id": "c1", "function": {"name": "list_tasks", "arguments": "{bad"}}]},
        today=date(2026, 12, 22),
    )
    assert "너무 복잡해서" in r_loop["assistant"]["content"]
