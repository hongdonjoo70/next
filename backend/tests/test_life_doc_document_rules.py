from datetime import date

from app.ai_modules.life_doc import document_rules


TODAY = date(2026, 12, 22)


def test_date_spans_inherit_year_across_new_year_range_and_parse_time():
    spans = document_rules.date_spans(
        "2026년 12월 28일 ~ 1월 5일 18:30",
        TODAY,
    )

    assert [
        (span["date"].isoformat(), span["year_src"], span["inferred"], span["time"])
        for span in spans
    ] == [
        ("2026-12-28", "written", False, None),
        ("2027-01-05", "inherited", False, "18:30"),
    ]


def test_line_dates_separates_application_start_from_deadline():
    dates = document_rules.line_dates(
        "신청 시작 2026년 12월 7일, 마감 2026년 12월 18일",
        TODAY,
        heading="신청 기간",
        category="period",
    )

    assert [(item["label"], item["role"]) for item in dates] == [
        ("신청 시작", "start"),
        ("신청 마감", "deadline"),
    ]


def test_conflicting_document_instructions_require_confirmation():
    text = (
        "■ 제출 서류\n"
        "- 신분증 사본\n"
        "■ 유의 사항\n"
        "- 신분증 사본은 제출하지 않아도 됩니다."
    )
    sections = document_rules.split_sections(text)

    required, excluded = document_rules.extract_required_documents(sections)

    assert len(required) == 1
    assert required[0]["name"] == "신분증 사본"
    assert required[0]["requirement"] == "check"
    assert required[0]["needs_check"] is True
    assert "제출하지 않아도" in required[0]["note"]
    assert excluded == []


PAYMENT_TEXT = (
    "■ 납부 금액\n"
    "- 등록금: 100,000원\n"
    "- 접수 수수료: 20,000원\n"
    "■ 납부 기한\n"
    "- 2026년 12월 25일까지 납부해 주세요."
)


def test_payment_total_sums_distinct_payments_with_one_explicit_shared_deadline():
    total = document_rules.payment_total(PAYMENT_TEXT, TODAY)

    assert total == {
        "amount": "120,000원",
        "items": [
            {"name": "등록금", "amount": "100,000원", "due_date": "2026-12-25"},
            {"name": "접수 수수료", "amount": "20,000원", "due_date": "2026-12-25"},
        ],
        "basis": "items_sum",
    }


def test_payment_total_does_not_sum_when_an_item_is_conditional():
    text = PAYMENT_TEXT + "\n■ 유의 사항\n- 접수 수수료는 해당자만 납부합니다."

    assert document_rules.payment_total(text, TODAY) is None


def test_safe_payment_total_accepts_consistent_pay_facts_and_rejects_unsafe_cases():
    valid = {
        "key_facts": [
            {"label": "등록금", "value": "100,000원", "money": "pay"},
            {"label": "접수 수수료", "value": "20,000원", "money": "pay"},
            {"label": "납부 기한", "value": "2026-12-25"},
        ],
        "payment_total": {
            "amount": "120,000원",
            "items": [
                {"name": "등록금", "amount": "100,000원"},
                {"name": "접수 수수료", "amount": "20,000원"},
            ],
        },
    }
    assert document_rules.safe_payment_total(valid) == valid["payment_total"]

    assert document_rules.safe_payment_total(None) is None
    assert document_rules.safe_payment_total({"payment_total": {"amount": " "}}) is None

    with_receive = {
        **valid,
        "key_facts": valid["key_facts"] + [{"label": "장학금", "value": "50,000원", "money": "receive"}],
    }
    assert document_rules.safe_payment_total(with_receive) is None

    unclassified = {
        **valid,
        "key_facts": [
            {"label": "등록금", "value": "100,000원"},
            {"label": "접수 수수료", "value": "20,000원", "money": "pay"},
        ],
    }
    assert document_rules.safe_payment_total(unclassified) is None

    conditional = {
        **valid,
        "key_facts": [
            {"label": "등록금(1인당)", "value": "100,000원", "money": "pay"},
            {"label": "접수 수수료", "value": "20,000원", "money": "pay"},
        ],
    }
    assert document_rules.safe_payment_total(conditional) is None

    wrong_sum = {
        **valid,
        "payment_total": {**valid["payment_total"], "amount": "130,000원"},
    }
    assert document_rules.safe_payment_total(wrong_sum) is None

    single_item = {
        **valid,
        "payment_total": {
            "amount": "100,000원",
            "items": [{"name": "등록금", "amount": "100,000원"}],
        },
    }
    assert document_rules.safe_payment_total(single_item) is None


def test_task_category_and_display_title_classify_correctly():
    assert document_rules.task_category("합격 결과 확인") == "result"
    assert document_rules.task_category("등록금 100,000원 납부") == "payment"
    assert document_rules.task_category("신분증 사본 준비") == "prepare"
    assert document_rules.task_category("재직증명서 발급") == "prepare"
    assert document_rules.task_category("수강 신청서 제출") == "apply"
    assert document_rules.task_category("오리엔테이션 참석") == "other"

    text = "2026년 청년 교육 안내문\n■ 신청 기간\n- 2026년 12월 25일까지"
    sections = document_rules.split_sections(text)
    assert document_rules.display_title(text, sections) == "2026년 청년 교육 안내문"

    money_only = "납부 금액: 120,000원"
    assert document_rules.display_title(money_only, document_rules.split_sections(money_only)) == ""


def test_analyze_structure_derives_tasks_optional_and_excluded_documents():
    text = (
        "청년 교육 프로그램 안내\n"
        "■ 신청 기간\n"
        "- 2026년 12월 20일 ~ 2026년 12월 25일 18:00\n"
        "■ 납부 안내\n"
        "- 수강료: 100,000원 (2026년 12월 26일까지)\n"
        "■ 제출 서류\n"
        "- 주민등록등본\n"
        "- 자격증 사본 (해당자만 제출)\n"
        "- 가족관계증명서는 제출 불필요\n"
        "■ 결과 발표\n"
        "- 2026년 12월 30일 발표\n"
    )
    analyzed = document_rules.analyze_structure(text, TODAY)

    req_by_name = {d["name"]: d for d in analyzed["required_documents"]}
    assert "주민등록등본" in req_by_name
    assert req_by_name["자격증 사본"]["requirement"] == "optional"
    assert any("가족관계증명서" in d["name"] for d in analyzed["excluded_documents"])

    tasks = document_rules.derive_tasks(
        analyzed["doc_type"],
        text,
        analyzed["deadlines"],
        analyzed["required_documents"],
        analyzed["key_facts"],
        TODAY,
    )
    categories = {document_rules.task_category(t["title"]) for t in tasks}
    assert {"payment", "prepare", "apply", "result"} <= categories
    assert document_rules.payment_total(text, TODAY) is None

