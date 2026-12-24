from datetime import date

from app.ai_modules.life_doc import document_analyzer


TODAY = date(2026, 12, 22)
SOURCE = (
    "국민건강보험공단 안내\n"
    "납부 금액: 120,000원\n"
    "납부 기한: 2026년 12월 25일까지"
)


def test_normalize_flags_unsupported_ai_dates_and_drops_invented_details():
    raw = {
        "doc_type": "고지서",
        "issuer": "가짜 환급 기관",
        "summary": "2027년 1월 1일에 900,000원을 환급합니다.",
        "deadlines": [
            {
                "label": "환급일",
                "date": "2027-01-01",
                "role": "event",
                "evidence": "2027년 1월 1일에 환급합니다.",
            }
        ],
        "key_facts": [
            {
                "label": "환급 금액",
                "value": "900,000원",
                "evidence": "2027년 1월 1일에 환급합니다.",
            }
        ],
        "required_documents": [
            {"name": "통장 사본", "evidence": "통장 사본을 제출하세요."}
        ],
        "tasks": [
            {
                "title": "900,000원 환급 신청",
                "due_date": "2027-01-01",
                "evidence": "2027년 1월 1일에 환급합니다.",
            }
        ],
        "procedure": ["2027년 1월 1일에 환급을 신청하세요."],
        "cautions": ["환급은 확정됩니다."],
    }

    result = document_analyzer.normalize(raw, SOURCE, TODAY, from_ai=True)

    assert result["issuer"] == ""
    assert result["deadlines"][0]["date"] == "2027-01-01"
    assert result["deadlines"][0]["verified"] is False
    assert result["deadlines"][0]["needs_check"] is True
    assert result["key_facts"] == []
    assert result["required_documents"] == []
    assert not any("900,000원" in task["title"] for task in result["tasks"])
    assert "2027년 1월 1일에 900,000원을 환급합니다." not in result["summary"]
    assert result["summary"] == document_analyzer.rule_summary(SOURCE)
    assert result["procedure_source"] != "original"
    assert result["cautions"] == []


def test_analyze_falls_back_to_rules_when_ai_response_shape_is_invalid(monkeypatch):
    monkeypatch.setattr(
        document_analyzer,
        "_call_openai",
        lambda *_args: {"deadlines": "not-a-list"},
    )

    result = document_analyzer.analyze(SOURCE, TODAY)

    assert result["engine"] == "rule_based"
    assert result["warning"] == document_analyzer.RULE_WARNING
    assert result["summary"] == document_analyzer.rule_summary(SOURCE)


def test_due_status_days_left_and_find_dates_handle_boundaries():
    from datetime import datetime

    kst = document_analyzer.KST
    now_morning = datetime(2026, 12, 22, 10, 0, tzinfo=kst)
    now_evening = datetime(2026, 12, 22, 18, 5, tzinfo=kst)

    assert document_analyzer.due_status("2026-12-22", needs_check=True, now=now_morning) == "check"
    assert document_analyzer.due_status(None, now=now_morning) == "none"
    assert document_analyzer.due_status("not-a-date", now=now_morning) == "check"
    assert document_analyzer.due_status("2026-12-21", now=now_morning) == "overdue"
    assert document_analyzer.due_status("2026-12-22", time="18:00", now=now_morning) == "today"
    assert document_analyzer.due_status("2026-12-22", time="18:00", now=now_evening) == "overdue"
    assert document_analyzer.due_status("2026-12-24", now=now_morning) == "soon"
    assert document_analyzer.due_status("2026-12-30", now=now_morning) == "normal"

    assert document_analyzer.days_left("2026-12-25", TODAY) == 3
    assert document_analyzer.days_left("bad-iso", TODAY) is None
    assert document_analyzer.days_left(None, TODAY) is None

    dates = document_analyzer.find_dates("2026-12-28 및 1월 5일, 1/10", TODAY)
    assert dates == [date(2026, 12, 28), date(2027, 1, 5), date(2027, 1, 10)]


def test_validate_ai_rejects_malformed_and_empty_payloads():
    import pytest

    with pytest.raises(ValueError):
        document_analyzer.validate_ai(["not-a-dict"])
    with pytest.raises(ValueError):
        document_analyzer.validate_ai({"tasks": "not-a-list"})
    with pytest.raises(ValueError):
        document_analyzer.validate_ai({"summary": 123})
    with pytest.raises(ValueError):
        document_analyzer.validate_ai({"doc_type": "안내문"})

    valid = {"summary": "요약 내용"}
    assert document_analyzer.validate_ai(valid) is valid


def test_cross_check_adds_missed_items_fixes_roles_and_filters_excluded_docs():
    ai = {
        "deadlines": [
            {
                "label": "신청 마감",
                "date": "2026-12-25",
                "role": "start",
                "evidence": "2026년 12월 25일까지 신청 마감",
            },
            {
                "label": "발표일",
                "date": "2026-12-30",
                "role": "unknown_role",
                "evidence": "2026년 12월 30일 발표",
            },
        ],
        "required_documents": [
            {"name": "가족관계증명서", "evidence": "가족관계증명서는 제출 불필요"},
            {"name": "자격증 사본", "evidence": "자격증 사본 (선택)"},
        ],
        "key_facts": [
            {"label": "납부 금액", "value": "100,000원", "evidence": "납부 금액: 100,000원"},
        ],
        "checks": [],
    }
    rb = {
        "deadlines": [
            {
                "label": "신청 마감",
                "date": "2026-12-25",
                "role": "deadline",
                "evidence": "2026년 12월 25일까지 신청 마감",
                "context": "신청 기간",
            },
            {
                "label": "발표일",
                "date": "2026-12-30",
                "role": "event",
                "evidence": "2026년 12월 30일 발표",
                "context": "발표",
            },
            {
                "label": "납부 기한",
                "date": "2026-12-26",
                "role": "deadline",
                "evidence": "2026년 12월 26일까지 납부",
                "context": "납부",
            },
        ],
        "required_documents": [
            {"name": "자격증 사본", "requirement": "optional", "note": "해당자만", "evidence": "자격증 사본 (선택)"},
            {"name": "신분증 사본", "requirement": "required", "note": "", "evidence": "신분증 사본"},
        ],
        "excluded_documents": [
            {"name": "가족관계증명서", "evidence": "가족관계증명서는 제출 불필요"},
        ],
        "key_facts": [
            {"label": "납부 금액", "value": "100,000원", "evidence": "납부 금액: 100,000원"},
            {"label": "문의처", "value": "02-1234-5678", "evidence": "문의처: 02-1234-5678"},
        ],
    }

    merged = document_analyzer.cross_check(ai, rb)

    by_date = {d["date"]: d for d in merged["deadlines"]}
    assert by_date["2026-12-25"]["role"] == "deadline"
    assert by_date["2026-12-25"]["needs_check"] is True
    assert by_date["2026-12-30"]["role"] == "event"
    assert "2026-12-26" in by_date

    doc_names = [d["name"] for d in merged["required_documents"]]
    assert "가족관계증명서" not in doc_names
    assert "신분증 사본" in doc_names
    cert = next(d for d in merged["required_documents"] if d["name"] == "자격증 사본")
    assert cert["requirement"] == "optional"
    assert any(f["label"] == "문의처" for f in merged["key_facts"])
    assert len(merged["checks"]) >= 4


def test_normalize_merges_duplicate_ai_and_rule_payment_tasks():
    raw = {
        "doc_type": "고지서",
        "issuer": "국민건강보험공단",
        "summary": "국민건강보험공단 안내 납부 금액 120,000원을 2026년 12월 25일까지 납부하세요.",
        "deadlines": [
            {
                "label": "납부 기한",
                "date": "2026-12-25",
                "role": "deadline",
                "evidence": "납부 기한: 2026년 12월 25일까지",
            }
        ],
        "key_facts": [
            {"label": "납부 금액", "value": "120,000원", "evidence": "납부 금액: 120,000원"}
        ],
        "required_documents": [],
        "tasks": [
            {
                "title": "납부 금액 120,000원 납부",
                "due_date": "2026-12-25",
                "evidence": "납부 금액: 120,000원",
            }
        ],
        "procedure": [],
        "cautions": [],
    }
    normalized = document_analyzer.normalize(raw, SOURCE, TODAY, from_ai=True)
    pay_tasks = [t for t in normalized["tasks"] if "120,000원" in t["title"]]
    assert len(pay_tasks) == 1
    assert pay_tasks[0]["due_date"] == "2026-12-25"


def test_document_analyzer_edge_helpers_cross_check_and_ai_path(monkeypatch):
    """Cover due_status, days_left, verify_summary, _same_payment, validate_ai, cross_check, and analyze AI path."""
    from datetime import datetime
    import json
    import pytest
    from app.ai_modules.life_doc import ai_service

    # days_left & due_status branches
    assert document_analyzer.days_left(None, TODAY) is None
    assert document_analyzer.days_left("not-a-date", TODAY) is None
    assert document_analyzer.days_left("2026-12-25", TODAY) == 3

    now = datetime(2026, 12, 22, 18, 5, tzinfo=document_analyzer.KST)
    assert document_analyzer.due_status("2026-12-25", needs_check=True, now=now) == "check"
    assert document_analyzer.due_status(None, now=now) == "none"
    assert document_analyzer.due_status("bad", now=now) == "check"
    assert document_analyzer.due_status("2026-12-21", now=now) == "overdue"
    assert document_analyzer.due_status("2026-12-22", time="18:00", now=now) == "overdue"
    assert document_analyzer.due_status("2026-12-22", time="20:00", now=now) == "today"
    assert document_analyzer.due_status("2026-12-24", now=now) == "soon"
    assert document_analyzer.due_status("2026-12-30", now=now) == "normal"

    # find_dates invalid dates & past-180d wrap to next year
    wrapped = document_analyzer.find_dates("2026-02-31 안내 1월 10일 및 13월 40일", date(2026, 12, 22))
    assert date(2027, 1, 10) in wrapped

    # verify_summary dropping hallucinated sentences
    kept, dropped = document_analyzer.verify_summary(
        "국민건강보험공단 안내입니다. 서울시청에서 500,000원을 줍니다. 만 19세 이상입니다.",
        SOURCE,
        TODAY,
    )
    assert "국민건강보험공단" in kept and dropped == 2
    assert document_analyzer.verify_summary("   ", SOURCE, TODAY) == ("", 0)

    # _same_payment & _merge_payment_tasks
    assert document_analyzer._same_payment(
        {"title": "수강료 100,000원 납부", "due_date": "2026-12-25"},
        {"title": "수강료 200,000원 납부", "due_date": "2026-12-25"},
    ) is False
    assert document_analyzer._same_payment(
        {"title": "수강료 100,000원 납부", "due_date": "2026-12-25"},
        {"title": "수수료 100,000원 납부", "due_date": "2026-12-25"},
    ) is False
    assert document_analyzer._same_payment(
        {"title": "수강료 100,000원 납부", "due_date": "2026-12-25"},
        {"title": "수강료 100,000원 납부", "due_date": "2026-12-26"},
    ) is False
    checks = []
    merged = document_analyzer._merge_payment_tasks(
        [
            {"title": "서류 준비", "kind": "action"},
            {"title": "수수료 999,000원 납부", "kind": "payment", "due_date": "2026-12-25"},
        ],
        [{"title": "납부 금액 120,000원 납부", "kind": "payment", "due_date": "2026-12-25"}],
        checks,
    )
    assert len(merged) == 2 and any("999,000원" in c for c in checks)

    # validate_ai error cases
    with pytest.raises(ValueError):
        document_analyzer.validate_ai("not-dict")
    with pytest.raises(ValueError):
        document_analyzer.validate_ai({"deadlines": "not-list"})
    with pytest.raises(ValueError):
        document_analyzer.validate_ai({"summary": 123})
    with pytest.raises(ValueError):
        document_analyzer.validate_ai({"doc_type": "안내문"})

    # cross_check: role mismatch, excluded doc removal, missing doc/fact added
    ai_raw = {
        "doc_type": "안내문",
        "summary": "요약",
        "deadlines": [{"label": "발표일", "date": "2026-12-25", "role": "deadline", "evidence": "결과 발표일: 2026년 12월 25일"}],
        "required_documents": [
            {"name": "주민등록등본", "evidence": "주민등록등본 제출 불필요"},
            {"name": "신분증", "evidence": "신분증"},
        ],
        "key_facts": [],
    }
    rb = {
        "deadlines": [
            {"label": "발표일", "date": "2026-12-25", "role": "announce", "evidence": "결과 발표일: 2026년 12월 25일"},
            {"label": "시작일", "date": "2026-12-20", "role": "start", "evidence": "신청 시작: 2026년 12월 20일"},
        ],
        "required_documents": [
            {"name": "신분증", "requirement": "optional", "note": "", "evidence": "신분증(해당 시)"},
            {"name": "신청서", "requirement": "required", "note": "", "evidence": "신청서"},
        ],
        "excluded_documents": [{"name": "주민등록등본", "requirement": "not_required", "evidence": "제출 불필요"}],
        "key_facts": [{"label": "지원 금액", "value": "300,000원", "evidence": "지원 금액 300,000원"}],
    }
    cc = document_analyzer.cross_check(ai_raw, rb)
    assert len(cc["deadlines"]) == 2
    assert any(d["role"] == "announce" and d.get("needs_check") for d in cc["deadlines"])
    assert all(d["name"] != "주민등록등본" for d in cc["required_documents"])
    assert any(d["name"] == "신청서" for d in cc["required_documents"])
    assert any(f["label"] == "지원 금액" for f in cc["key_facts"])

    # _call_openai + analyze AI path via monkeypatched _runtime & _post (zero real network)
    monkeypatch.setattr(ai_service, "_runtime", lambda: {"mock": True, "api_key": "", "model": "gpt-4o-mini"})
    with pytest.raises(ai_service.LLMError):
        document_analyzer._call_openai(SOURCE, TODAY)

    fake_ai_json = {
        "doc_type": "고지서",
        "issuer": "국민건강보험공단",
        "summary": "국민건강보험공단 안내입니다.",
        "deadlines": [{"label": "납부 기한", "date": "2026-12-25", "role": "deadline", "evidence": "납부 기한: 2026년 12월 25일까지"}],
        "key_facts": [{"label": "납부 금액", "value": "120,000원", "evidence": "납부 금액: 120,000원"}],
        "required_documents": [],
        "tasks": [],
        "procedure": [],
        "cautions": [],
    }
    monkeypatch.setattr(ai_service, "_runtime", lambda: {"mock": False, "api_key": "sk-fake", "model": "gpt-4o-mini"})
    monkeypatch.setattr(
        ai_service,
        "_post",
        lambda _path, _body, timeout=60: {"choices": [{"message": {"content": json.dumps(fake_ai_json, ensure_ascii=False)}}]},
    )
    res = document_analyzer.analyze(SOURCE, TODAY)
    assert res["engine"] == "openai" and res["warning"] is None


