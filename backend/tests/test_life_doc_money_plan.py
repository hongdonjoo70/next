from copy import deepcopy
from datetime import date, datetime

import pytest

from app.ai_modules.life_doc import money_plan

ANALYZED_ON = "2026-12-22"
PAYMENT_TEXT = "납부 금액: 120,000원"


def test_plain_payment_builds_a_verified_pay_only_plan():
    plan = money_plan.build_money_plan(PAYMENT_TEXT, date.fromisoformat(ANALYZED_ON))

    assert plan["mode"] == "pay_only"
    assert plan["primary"] == "amount"
    assert plan["now_pay"]["status"] == "confirmed"
    assert plan["now_pay"]["value"] == 120_000
    assert plan["gross_cost"]["value"] == 120_000
    assert plan["actual_status"] == "unknown"
    assert money_plan.money_plan_shape_errors(plan) == []


def test_empty_source_never_creates_a_confirmed_amount():
    plan = money_plan.build_money_plan("", date.fromisoformat(ANALYZED_ON))

    assert plan["mode"] == "none"
    assert plan["primary"] is None
    assert plan["now_pay"]["status"] == "none"
    assert plan["now_pay"]["value"] is None
    assert money_plan.verify_money_plan({"money_plan": plan}, "", ANALYZED_ON) == {
        "status": "unavailable",
        "reasons": ["no_text"],
    }


def test_unverified_support_never_reduces_the_confirmed_invoice():
    plan = money_plan.build_money_plan(
        "등록금 1,000,000원 납부, 장학금 30% 지원",
        date.fromisoformat(ANALYZED_ON),
    )

    assert plan["mode"] == "unclear"
    assert plan["relation_status"] == "unverified"
    assert plan["now_pay"]["status"] == "check"
    assert plan["now_pay"]["value"] is None
    assert any(check["field"] == "supports.s1" for check in plan["checks"])


def test_payout_schedule_keeps_only_the_non_negated_date():
    relations = money_plan.analyze_relations(
        "2026년 12월 30일 지급 불가, 2027년 1월 5일 지급 예정",
        date.fromisoformat(ANALYZED_ON),
    )

    assert [schedule["date"] for schedule in relations["doc_payout_schedules"]] == [
        "2027-01-05"
    ]
    assert [note["reason"] for note in relations["doc_payout_schedule_notes"]] == [
        "negated"
    ]


def test_relative_payout_schedule_does_not_infer_a_calendar_date():
    relations = money_plan.analyze_relations(
        "납부 완료 후 14일 이내 지급",
        date.fromisoformat(ANALYZED_ON),
    )

    schedule = relations["doc_payout_schedules"][0]
    assert schedule["type"] == "relative"
    assert schedule["date"] is None
    assert schedule["base_event"] == "납부 완료"
    assert schedule["offset"] == {
        "value": 14,
        "unit": "day",
        "bound": "within",
    }


def test_changed_payout_date_is_not_reported_as_planned():
    relations = money_plan.analyze_relations(
        "지급 예정일: 2026년 12월 30일에서 변경",
        date.fromisoformat(ANALYZED_ON),
    )

    assert relations["doc_payout_schedules"] == []
    assert [note["reason"] for note in relations["doc_payout_schedule_notes"]] == [
        "changed"
    ]


def test_rate_parser_records_candidates_without_verifying_support_relationships():
    candidate = money_plan.clause_rate_candidate(
        "등록금은 50% 지원합니다",
        ["등록금"],
    )["candidate"]
    assert candidate["numerator"] == 50
    assert candidate["denominator"] == 100
    assert candidate["targets"] == ["등록금"]
    assert candidate["relation_verified"] is False

    invalid = money_plan.clause_rate_candidate(
        "출석률 150% 이상 시 지급",
        ["등록금"],
    )
    assert invalid["candidate"] is None
    assert invalid["problems"][0]["reason"] == "condition_range"


def test_rate_record_requires_verified_relationship_and_consistent_source_values():
    evidence = "등록금은 50% 지원합니다"
    candidate = money_plan.clause_rate_candidate(evidence, ["등록금"])["candidate"]

    assert money_plan.rate_record(candidate, evidence) is None

    verified = {**candidate, "relation_verified": True}
    record = money_plan.rate_record(verified, evidence)

    assert record == {
        "text": "50%",
        "value": "50",
        "numerator": 50,
        "denominator": 100,
        "kind": "fixed",
        "basis": "single",
        "targets": ["등록금"],
        "evidence": evidence,
    }
    assert money_plan.rate_record({**verified, "value": "51"}, evidence) is None


@pytest.mark.parametrize(
    ("clause", "expected_reason"),
    [
        ("등록금은 0% 지원합니다", "zero"),
        ("등록금은 100% 지원합니다", None),
        ("등록금은 101% 지원합니다", "over100"),
    ],
)
def test_support_rate_candidates_enforce_inclusive_percentage_bounds(clause, expected_reason):
    result = money_plan.clause_rate_candidate(clause, ["등록금"])

    if expected_reason:
        assert result["candidate"] is None
        assert result["problems"][0]["reason"] == expected_reason
    else:
        assert result["candidate"]["numerator"] == 100
        assert result["candidate"]["denominator"] == 100


def test_rate_parser_preserves_eligibility_conditions_without_treating_them_as_support():
    clause = "중위소득 150% 이하인 가구에 지원합니다"
    result = money_plan.clause_rate_candidate(clause, ["등록금"])

    assert result["candidate"] is None
    assert result["reason"] is None
    assert result["conditions"] == [
        {
            "text": "150% 이하",
            "value": "150",
            "numerator": 150,
            "denominator": 100,
            "role": "condition",
            "kind": None,
            "basis": None,
            "targets": [],
            "condition_type": "eligibility",
            "range_checked": True,
            "relation_verified": False,
            "reason": None,
            "start": 5,
            "clause": clause,
        }
    ]


def test_multi_cost_rate_requires_explicit_per_item_or_total_basis():
    names = ["수강료", "교재비"]
    ambiguous = money_plan.clause_rate_candidate(
        "수강료와 교재비의 50% 지원합니다",
        names,
    )
    per_item = money_plan.clause_rate_candidate(
        "수강료와 교재비 각각 50% 지원합니다",
        names,
    )
    total = money_plan.clause_rate_candidate(
        "수강료와 교재비 전체의 50% 지원합니다",
        names,
    )

    assert ambiguous["candidate"] is None
    assert ambiguous["reason"] == "rate_basis"
    assert per_item["candidate"]["basis"] == "per_item"
    assert per_item["candidate"]["targets"] == names
    assert total["candidate"]["basis"] == "total"
    assert total["candidate"]["targets"] == names
    assert total["needs_targets"] is True


@pytest.mark.parametrize(
    ("token", "expected"),
    [
        ("12.5", (125, 1000)),
        ("0", (0, 100)),
        ("100", (100, 100)),
        ("-2", "negative"),
        ("30~50", "range"),
        ("1,000", "format"),
        ("0002", "format"),
        ("12.12345", "format"),
    ],
)
def test_rate_number_parser_handles_valid_and_malformed_tokens(token, expected):
    assert money_plan._parse_number(token) == expected


@pytest.mark.parametrize(
    ("amount", "expected"),
    [
        ("500,000원", 500_000),
        ("50만 원", 500_000),
        ("1.5만원", 15_000),
        ("12.5원", None),
        ("50,00원", None),
        ("1.23456만원", None),
    ],
)
def test_exact_won_conversion_never_rounds_or_accepts_invalid_grouping(amount, expected):
    assert money_plan._exact_won(amount) == expected


@pytest.mark.parametrize(
    ("cost", "rate", "expected"),
    [
        (100_000, {"numerator": 125, "denominator": 1000}, 12_500),
        (55_555, {"numerator": 125, "denominator": 1000}, None),
        (100_000, {"numerator": 0, "denominator": 100}, None),
        (100_000, {"numerator": 101, "denominator": 100}, None),
        (100_000, {"numerator": 50, "denominator": 3}, None),
        (True, {"numerator": 50, "denominator": 100}, None),
    ],
)
def test_rate_amount_only_returns_exact_won_results(cost, rate, expected):
    assert money_plan._rate_amount(cost, rate) == expected


def test_item_classification_preserves_source_and_marks_unclear_totals():
    items = [
        {"name": "지원금", "kind": "receive"},
        {"name": "등록금", "kind": "pay"},
        {"name": "지원금 합계", "kind": "receive"},
        {"name": "납부 총액", "kind": "pay"},
        {"name": "알 수 없는 금액", "kind": None},
    ]

    classified = money_plan.classify_items(items)

    assert [item["name"] for item in classified["supports"]] == ["지원금"]
    assert [item["name"] for item in classified["pays"]] == ["등록금"]
    assert classified["stated"][0]["stated_kind"] == "total"
    assert [item["reason"] for item in classified["unresolved"]] == [
        "support_total",
        "kind_unclear",
    ]
    assert items[2] == {"name": "지원금 합계", "kind": "receive"}


def test_json_equality_for_saved_plans_checks_nested_value_types():
    assert money_plan._strict_equal({"items": [1, {"ok": True}]}, {"items": [1, {"ok": True}]})
    assert not money_plan._strict_equal(True, 1)
    assert not money_plan._strict_equal({"amount": 100}, {"amount": 100.0})


def test_plan_shape_validation_rejects_bad_types_and_unknown_keys():
    plan = money_plan.build_money_plan(PAYMENT_TEXT, date.fromisoformat(ANALYZED_ON))

    wrong_type = deepcopy(plan)
    wrong_type["actual_status"] = "paid"
    assert "type:actual_status" in money_plan.money_plan_shape_errors(wrong_type)

    extra_key = {**plan, "private_note": "not part of the schema"}
    assert "extra_keys" in money_plan.money_plan_shape_errors(extra_key)
    assert money_plan.money_plan_shape_errors(None) == ["type:plan"]


def test_plan_shape_validation_rejects_mismatched_amount_and_display_text():
    plan = money_plan.build_money_plan(PAYMENT_TEXT, date.fromisoformat(ANALYZED_ON))
    tampered = deepcopy(plan)
    tampered["now_pay"]["amount"] = "999,999원"

    assert "money:plan.now_pay.value" in money_plan.money_plan_shape_errors(tampered)


def test_plan_shape_validation_rejects_duplicate_payment_item_ids():
    plan = money_plan.build_money_plan(PAYMENT_TEXT, date.fromisoformat(ANALYZED_ON))
    duplicated = deepcopy(plan)
    duplicated["pay_items"].append(deepcopy(duplicated["pay_items"][0]))

    assert "duplicate_id" in money_plan.money_plan_shape_errors(duplicated)


def test_saved_plan_is_rebuilt_from_source_and_tampering_is_rejected():
    plan = money_plan.build_money_plan(PAYMENT_TEXT, date.fromisoformat(ANALYZED_ON))
    analysis = {"money_plan": plan}

    assert money_plan.verify_money_plan(analysis, PAYMENT_TEXT, ANALYZED_ON) == {
        "status": "verified",
        "reasons": [],
    }
    assert money_plan.safe_money_plan(analysis, PAYMENT_TEXT, ANALYZED_ON) == plan

    changed_source = "납부 금액: 130,000원"
    assert money_plan.verify_money_plan(analysis, changed_source, ANALYZED_ON) == {
        "status": "mismatch",
        "reasons": ["source_hash"],
    }
    assert money_plan.safe_money_plan(analysis, changed_source, ANALYZED_ON) is None


def test_plan_verification_rejects_a_changed_analysis_date():
    plan = money_plan.build_money_plan(PAYMENT_TEXT, date.fromisoformat(ANALYZED_ON))

    assert money_plan.verify_money_plan(
        {"money_plan": plan},
        PAYMENT_TEXT,
        "2026-12-23",
    ) == {
        "status": "mismatch",
        "reasons": ["analyzed_on"],
    }


def test_plan_verification_rejects_invalid_stored_shape_before_rebuilding(monkeypatch):
    plan = money_plan.build_money_plan(PAYMENT_TEXT, date.fromisoformat(ANALYZED_ON))
    plan["unexpected"] = "value"

    def fail_rebuild(*_args, **_kwargs):
        pytest.fail("invalid stored plans must not be rebuilt")

    monkeypatch.setattr(money_plan, "build_money_plan", fail_rebuild)

    assert money_plan.verify_money_plan(
        {"money_plan": plan},
        PAYMENT_TEXT,
        ANALYZED_ON,
    ) == {
        "status": "invalid",
        "reasons": ["extra_keys"],
    }


def test_plan_verification_requires_the_current_rule_version():
    plan = money_plan.build_money_plan(PAYMENT_TEXT, date.fromisoformat(ANALYZED_ON))
    plan["version"] += 1

    assert money_plan.verify_money_plan(
        {"money_plan": plan},
        PAYMENT_TEXT,
        ANALYZED_ON,
    ) == {
        "status": "unavailable",
        "reasons": ["version"],
    }


def test_plan_verification_fails_closed_when_rebuilding_raises(monkeypatch):
    plan = money_plan.build_money_plan(PAYMENT_TEXT, date.fromisoformat(ANALYZED_ON))

    def fail_rebuild(*_args, **_kwargs):
        raise RuntimeError("rebuild failed")

    monkeypatch.setattr(money_plan, "build_money_plan", fail_rebuild)

    assert money_plan.verify_money_plan(
        {"money_plan": plan},
        PAYMENT_TEXT,
        ANALYZED_ON,
    ) == {
        "status": "error",
        "reasons": ["rebuild"],
    }


def test_plan_verification_requires_a_trusted_analysis_date():
    plan = money_plan.build_money_plan(PAYMENT_TEXT, date.fromisoformat(ANALYZED_ON))

    assert money_plan.verify_money_plan({"money_plan": plan}, PAYMENT_TEXT)["reasons"] == [
        "no_trusted_date"
    ]


def test_plan_verification_rejects_datetime_as_untrusted_analysis_date():
    plan = money_plan.build_money_plan(PAYMENT_TEXT, date.fromisoformat(ANALYZED_ON))

    assert money_plan.verify_money_plan(
        {"money_plan": plan},
        PAYMENT_TEXT,
        datetime.fromisoformat(f"{ANALYZED_ON}T00:00:00"),
    ) == {
        "status": "unavailable",
        "reasons": ["no_trusted_date"],
    }


# ---------------------------------------------------------------------------
# End-to-end verified pre-deduction, reimbursement, conditional, and stated flows
# ---------------------------------------------------------------------------

def _build(text: str) -> dict:
    return money_plan.build_money_plan(text, date.fromisoformat(ANALYZED_ON))


def test_verified_pre_deducted_fixed_support_computes_now_pay_and_steps():
    text = (
        "[납부 안내]\n"
        "납부 기한: 2026년 12월 31일\n"
        "수강료: 500,000원\n"
        "교재비: 100,000원\n"
        "[지원 안내]\n"
        "교육비 지원금: 200,000원\n"
        "수강료에서 지원금을 차감합니다.\n"
    )
    plan = _build(text)

    assert plan["mode"] == "pre_deducted"
    assert plan["primary"] == "amount"
    assert plan["relation_status"] == "verified"
    assert plan["gross_cost"]["status"] == "confirmed"
    assert plan["gross_cost"]["value"] == 600_000
    assert plan["deducted_support"]["status"] == "confirmed"
    assert plan["deducted_support"]["value"] == 200_000
    assert plan["now_pay"]["status"] == "confirmed"
    assert plan["now_pay"]["source"] == "calculated"
    assert plan["now_pay"]["value"] == 400_000
    assert plan["chart_allowed"] is True
    assert [step["kind"] for step in plan["steps"]] == ["gross", "support", "now"]
    assert plan["task_notice"]["type"] == "amount_differs"
    assert money_plan.money_plan_shape_errors(plan) == []
    assert money_plan.verify_money_plan({"money_plan": plan}, text, ANALYZED_ON) == {
        "status": "verified",
        "reasons": [],
    }


def test_verified_pre_deducted_order_basis_with_source_mention():
    text = (
        "[납부 안내]\n"
        "수강료: 500,000원\n"
        "[지원 안내]\n"
        "교육비 지원금: 100,000원\n"
        "수강료 지원은 납부 전 수강료에서 차감합니다.\n"
    )
    plan = _build(text)

    assert plan["mode"] == "pre_deducted"
    assert plan["relation_status"] == "verified"
    assert plan["now_pay"]["status"] == "confirmed"
    assert plan["now_pay"]["value"] == 400_000
    assert plan["deducted_support"]["value"] == 100_000
    assert plan["chart_allowed"] is True
    assert money_plan.money_plan_shape_errors(plan) == []


def test_verified_pre_deducted_single_per_item_total_rates_and_full_support():
    single_rate = _build(
        "수강료: 500,000원\n"
        "수강료에서 50%를 차감합니다.\n"
    )
    assert single_rate["mode"] == "pre_deducted"
    assert single_rate["deducted_support"]["value"] == 250_000
    assert single_rate["now_pay"]["value"] == 250_000
    assert single_rate["chart_allowed"] is True
    assert money_plan.money_plan_shape_errors(single_rate) == []

    per_item_rate = _build(
        "[납부 안내]\n"
        "납부 기한: 2026년 12월 31일\n"
        "수강료: 400,000원\n"
        "교재비: 100,000원\n"
        "[지원 안내]\n"
        "수강료와 교재비 각각 50%를 납부 후 지원합니다.\n"
    )
    assert per_item_rate["mode"] == "reimburse"
    assert per_item_rate["future_support"]["value"] == 250_000
    assert per_item_rate["expected_burden"]["value"] == 250_000
    assert per_item_rate["now_pay"]["value"] == 500_000
    assert money_plan.money_plan_shape_errors(per_item_rate) == []

    total_rate = _build(
        "[납부 안내]\n"
        "납부 기한: 2026년 12월 31일\n"
        "수강료: 400,000원\n"
        "교재비: 100,000원\n"
        "[지원 안내]\n"
        "수강료와 교재비 전체의 50%를 납부 후 지원합니다.\n"
    )
    assert total_rate["mode"] == "reimburse"
    assert total_rate["future_support"]["value"] == 250_000
    assert total_rate["expected_burden"]["value"] == 250_000
    assert total_rate["support_details"][0]["calc"]["status"] == "total_only"
    assert money_plan.money_plan_shape_errors(total_rate) == []

    full_support = _build(
        "[납부 안내]\n"
        "납부 기한: 2026년 12월 31일\n"
        "수강료: 300,000원\n"
        "교재비: 50,000원\n"
        "[지원 안내]\n"
        "수강료는 납부 후 전액 지원합니다.\n"
    )
    assert full_support["mode"] == "reimburse"
    assert full_support["future_support"]["value"] == 300_000
    assert full_support["expected_burden"]["value"] == 50_000
    assert money_plan.money_plan_shape_errors(full_support) == []


def test_verified_reimburse_confirmed_and_range_expected_burden():
    confirmed_text = (
        "[납부 안내]\n"
        "납부 기한: 2026년 12월 31일\n"
        "수강료: 500,000원\n"
        "교재비: 100,000원\n"
        "[지원 안내]\n"
        "교육비 지원금: 200,000원\n"
        "수강료는 납부 후 지원합니다.\n"
        "교재비는 지원 제외입니다.\n"
    )
    confirmed = _build(confirmed_text)

    assert confirmed["mode"] == "reimburse"
    assert confirmed["relation_status"] == "verified"
    assert confirmed["now_pay"]["status"] == "confirmed"
    assert confirmed["now_pay"]["value"] == 600_000
    assert confirmed["future_support"]["status"] == "confirmed"
    assert confirmed["future_support"]["value"] == 200_000
    assert confirmed["expected_burden"]["status"] == "confirmed"
    assert confirmed["expected_burden"]["value"] == 400_000
    assert confirmed["chart_allowed"] is True
    assert any(row["support_status"] == "excluded" for row in confirmed["cost_table"])
    assert money_plan.money_plan_shape_errors(confirmed) == []

    cap_text = (
        "[납부 안내]\n"
        "수강료: 500,000원\n"
        "[지원 안내]\n"
        "교육비 지원금: 최대 200,000원\n"
        "수강료는 납부 후 지원합니다.\n"
    )
    cap_plan = _build(cap_text)

    assert cap_plan["mode"] == "reimburse"
    assert cap_plan["now_pay"]["value"] == 500_000
    assert cap_plan["future_support"]["status"] == "range"
    assert cap_plan["expected_burden"]["status"] == "range"
    assert cap_plan["expected_burden"]["min"]["value"] == 300_000
    assert cap_plan["expected_burden"]["max"]["value"] == 500_000
    assert cap_plan["chart_allowed"] is False
    assert [step["id"] for step in cap_plan["steps"] if step["kind"] == "after"] == [
        "after_min",
        "after_max",
    ]
    assert money_plan.money_plan_shape_errors(cap_plan) == []

    conditional_reimb = _build(
        "[납부 안내]\n"
        "수강료: 500,000원\n"
        "[지원 안내]\n"
        "교육비 지원금: 250,000원\n"
        "수강료는 납부 후 지원합니다.\n"
        "수료 시 지급합니다.\n"
    )
    assert conditional_reimb["mode"] == "reimburse"
    assert conditional_reimb["expected_burden"]["status"] == "range"
    assert conditional_reimb["expected_burden"]["min"]["value"] == 250_000
    assert conditional_reimb["expected_burden"]["max"]["value"] == 500_000
    assert conditional_reimb["expected_burden"]["if_met"]["min"]["value"] == 250_000
    assert money_plan.money_plan_shape_errors(conditional_reimb) == []


def test_cap_exceeding_cost_requires_explicit_actual_cost_limit():
    without_limit = _build(
        "[납부 안내]\n"
        "수강료: 150,000원\n"
        "[지원 안내]\n"
        "교육비 지원금: 최대 200,000원\n"
        "수강료는 납부 후 지원합니다.\n"
    )
    assert without_limit["future_support"]["status"] == "check"
    assert without_limit["expected_burden"]["status"] == "none"

    with_limit = _build(
        "[납부 안내]\n"
        "수강료: 150,000원\n"
        "[지원 안내]\n"
        "교육비 지원금: 최대 200,000원\n"
        "수강료는 납부 후 지원합니다.\n"
        "실제 비용 범위 내에서 지원합니다.\n"
    )
    assert with_limit["mode"] == "reimburse"
    assert with_limit["future_support"]["status"] == "range"
    assert with_limit["expected_burden"]["min"]["value"] == 0
    assert with_limit["expected_burden"]["max"]["value"] == 150_000
    assert money_plan.money_plan_shape_errors(with_limit) == []


def test_conditional_pre_deduction_builds_conditional_pay_and_detects_stated_conflict():
    planned_text = (
        "[납부 안내]\n"
        "수강료: 500,000원\n"
        "[지원 안내]\n"
        "수강료 지원금: 200,000원\n"
        "수강료 지원금은 수강료에서 차감될 예정입니다.\n"
    )
    planned = _build(planned_text)

    assert planned["mode"] == "pre_deducted"
    assert planned["now_pay"]["status"] == "check"
    assert planned["conditional_pay"]["status"] == "conditional"
    assert planned["conditional_pay"]["basis"] == "planned"
    assert planned["conditional_pay"]["value"] == 300_000
    assert planned["chart_allowed"] is False
    assert money_plan.money_plan_shape_errors(planned) == []

    matched_stated = _build(
        planned_text + "차감 후 납부액: 300,000원\n"
    )
    assert matched_stated["conditional_pay"]["status"] == "conditional"
    assert matched_stated["stated_pay"][0]["compare"] == "match"
    assert matched_stated["stated_pay"][0]["target"] == "conditional_pay"
    assert "check_applied" in matched_stated["notices"]
    assert money_plan.money_plan_shape_errors(matched_stated) == []

    conflicting_stated = _build(
        planned_text + "차감 후 납부액: 350,000원\n"
    )
    assert conflicting_stated["conditional_pay"]["status"] == "none"
    assert conflicting_stated["mismatch"][0]["reference"] == "conditional"
    assert conflicting_stated["stated_pay"][0]["compare"] == "mismatch"
    assert "check_applied" in conflicting_stated["notices"]
    assert money_plan.money_plan_shape_errors(conflicting_stated) == []

    cond_text = (
        "[납부 안내]\n"
        "수강료: 500,000원\n"
        "[지원 안내]\n"
        "교육비 지원금: 200,000원\n"
        "수료 시 수강료에서 지원금을 차감합니다.\n"
    )
    cond_plan = _build(cond_text)
    assert cond_plan["conditional_pay"]["status"] == "conditional"
    assert cond_plan["conditional_pay"]["basis"] == "condition"
    assert cond_plan["conditional_pay"]["value"] == 300_000
    assert money_plan.money_plan_shape_errors(cond_plan) == []


def test_support_only_and_stated_only_and_stated_total_modes():
    no_pay = _build("청년 지원금: 300,000원\n납부할 금액 없음\n")
    assert no_pay["mode"] == "support_only"
    assert no_pay["primary"] == "no_payment"
    assert money_plan.money_plan_shape_errors(no_pay) == []

    check_agency = _build("청년 지원금: 300,000원\n")
    assert check_agency["mode"] == "support_only"
    assert check_agency["primary"] == "check_agency"
    assert money_plan.money_plan_shape_errors(check_agency) == []

    pure_stated = _build("본인 납부액: 150,000원\n")
    assert pure_stated["mode"] == "pay_only"
    assert pure_stated["now_pay"]["status"] == "confirmed"
    assert pure_stated["now_pay"]["source"] == "stated"
    assert pure_stated["now_pay"]["value"] == 150_000
    assert money_plan.money_plan_shape_errors(pure_stated) == []

    stated_total = _build("총 납부액: 250,000원\n")
    assert stated_total["mode"] == "pay_only"
    assert stated_total["gross_cost"]["status"] == "confirmed"
    assert stated_total["gross_cost"]["source"] == "stated_total"
    assert stated_total["gross_cost"]["value"] == 250_000
    assert money_plan.money_plan_shape_errors(stated_total) == []

    stated_only = _build(
        "수강료: 500,000원\n"
        "교육비 지원금: 200,000원\n"
        "본인 납부액: 300,000원\n"
    )
    assert stated_only["mode"] == "unclear"
    assert stated_only["now_pay"]["status"] == "confirmed"
    assert stated_only["now_pay"]["source"] == "stated_only"
    assert stated_only["now_pay"]["value"] == 300_000
    assert stated_only["chart_allowed"] is False
    assert money_plan.money_plan_shape_errors(stated_only) == []


def test_stated_amount_mismatches_block_confirmation_and_record_diff():
    pre_mismatch = _build(
        "[납부 안내]\n"
        "수강료: 500,000원\n"
        "[지원 안내]\n"
        "교육비 지원금: 200,000원\n"
        "수강료에서 지원금을 차감합니다.\n"
        "차감 후 납부액: 350,000원\n"
    )
    assert pre_mismatch["now_pay"]["status"] == "check"
    assert pre_mismatch["now_pay"]["reason"] == "mismatch"
    assert pre_mismatch["mismatch"][0]["stated"] == 350_000
    assert pre_mismatch["mismatch"][0]["computed"] == 300_000
    assert pre_mismatch["mismatch"][0]["diff"] == 50_000
    assert pre_mismatch["steps"] == []
    assert pre_mismatch["chart_allowed"] is False
    assert money_plan.money_plan_shape_errors(pre_mismatch) == []

    burden_mismatch = _build(
        "[납부 안내]\n"
        "수강료: 500,000원\n"
        "[지원 안내]\n"
        "교육비 지원금: 200,000원\n"
        "수강료는 납부 후 지원합니다.\n"
        "자부담: 250,000원\n"
    )
    assert burden_mismatch["expected_burden"]["status"] == "check"
    assert burden_mismatch["mismatch"][0]["target"] == "expected_burden"
    assert burden_mismatch["chart_allowed"] is False
    assert money_plan.money_plan_shape_errors(burden_mismatch) == []

    range_burden_mismatch = _build(
        "[납부 안내]\n"
        "수강료: 500,000원\n"
        "[지원 안내]\n"
        "교육비 지원금: 최대 200,000원\n"
        "수강료는 납부 후 지원합니다.\n"
        "자부담: 200,000원\n"
    )
    assert range_burden_mismatch["expected_burden"]["status"] == "check"
    assert range_burden_mismatch["mismatch"][0]["range"] == {"min": 300_000, "max": 500_000}
    assert money_plan.money_plan_shape_errors(range_burden_mismatch) == []

    matched_relation = _build(
        "[납부 안내]\n"
        "수강료: 500,000원\n"
        "[지원 안내]\n"
        "교육비 지원금: 200,000원\n"
        "수강료에서 지원금을 차감합니다.\n"
        "차감 후 납부액: 300,000원\n"
    )
    assert matched_relation["now_pay"]["value"] == 300_000
    assert matched_relation["stated_pay"][0]["compare"] == "match"
    assert matched_relation["stated_pay"][0]["target"] == "now_pay"
    assert money_plan.money_plan_shape_errors(matched_relation) == []


def test_same_support_merges_verified_repeat_announcement_and_blocks_distinct_overlap():
    repeated = _build(
        "[납부 안내]\n"
        "수강료: 500,000원\n"
        "[지원 안내]\n"
        "지원 기관: 서울시청\n"
        "청년교육 지원금: 200,000원\n"
        "수강료는 납부 후 지원합니다.\n"
        "[지원금 재안내]\n"
        "주관 기관: 서울시청\n"
        "상기 청년교육 지원금: 200,000원\n"
        "수강료는 납부 뒤 지원합니다.\n"
    )
    assert repeated["mode"] == "reimburse"
    assert repeated["now_pay"]["value"] == 500_000
    assert repeated["future_support"]["value"] == 200_000
    assert repeated["expected_burden"]["value"] == 300_000
    assert any(d["merged_from"] for d in repeated["support_details"])
    assert money_plan.money_plan_shape_errors(repeated) == []

    overlap_distinct = _build(
        "[납부 안내]\n"
        "수강료: 500,000원\n"
        "[지원 안내]\n"
        "청년교육 지원금: 200,000원\n"
        "수강료에서 지원금을 차감합니다.\n"
        "[지원금 추가]\n"
        "학습장려 지원금: 100,000원\n"
        "수강료에서 지원금을 차감합니다.\n"
    )
    assert overlap_distinct["mode"] == "unclear"
    assert overlap_distinct["now_pay"]["status"] == "check"
    assert money_plan.money_plan_shape_errors(overlap_distinct) == []


def test_support_total_checks_cover_matched_mismatch_standalone_and_unclear():
    matched_rel = money_plan.analyze_relations(
        "[납부 안내]\n"
        "수강료: 500,000원\n"
        "교재비: 100,000원\n"
        "[지원 안내]\n"
        "수강료 지원금: 200,000원\n"
        "교재비 지원금: 50,000원\n"
        "위 지원금 합계: 250,000원\n"
        "수강료 지원금은 납부 후 환급합니다.\n"
        "교재비 지원금은 납부 후 환급합니다.\n",
        date.fromisoformat(ANALYZED_ON),
    )
    matched_calc = money_plan.item_supports(matched_rel)
    assert matched_calc["total_checks"][0]["status"] == "matched"
    assert matched_calc["plan_ready"] is True

    mismatch_rel = money_plan.analyze_relations(
        "[납부 안내]\n"
        "수강료: 500,000원\n"
        "교재비: 100,000원\n"
        "[지원 안내]\n"
        "수강료 지원금: 200,000원\n"
        "교재비 지원금: 50,000원\n"
        "위 지원금 합계: 300,000원\n"
        "수강료 지원금은 납부 후 환급합니다.\n"
        "교재비 지원금은 납부 후 환급합니다.\n",
        date.fromisoformat(ANALYZED_ON),
    )
    mismatch_calc = money_plan.item_supports(mismatch_rel)
    assert mismatch_calc["total_checks"][0]["status"] == "mismatch"
    assert mismatch_calc["plan_ready"] is False

    standalone_rel = money_plan.analyze_relations(
        "수강료: 500,000원\n지원금 합계: 200,000원\n",
        date.fromisoformat(ANALYZED_ON),
    )
    standalone_calc = money_plan.item_supports(standalone_rel)
    assert standalone_calc["total_checks"][0]["status"] == "standalone"
    assert standalone_calc["plan_ready"] is False

    unclear_rel = money_plan.analyze_relations(
        "[납부 안내]\n"
        "수강료: 500,000원\n"
        "[지원 안내]\n"
        "수강료 지원금: 200,000원\n"
        "지원금 합계: 200,000원\n"
        "수강료 지원금은 납부 후 환급합니다.\n",
        date.fromisoformat(ANALYZED_ON),
    )
    unclear_calc = money_plan.item_supports(unclear_rel)
    assert unclear_calc["total_checks"][0]["reason"] == "support_total_unclear"
    assert unclear_calc["plan_ready"] is False


@pytest.mark.parametrize(
    ("clause_line", "expected_code"),
    [
        ("수강료는 지원 대상이 아닌 것은 아닙니다.", "double_negation"),
        ("수강료는 지원하지 않으며 지원합니다.", "mixed_polarity"),
        ("수강료는 전액 지원하지 않습니다.", "support_scope_unclear"),
        ("수강료는 환급하지 않습니다.", "method_negated"),
        ("수강료의 50%는 본인 부담입니다.", "self_share"),
        ("수강료 10% 할인 적용됩니다.", "discount_relation"),
        ("지원금에서 수강료를 차감합니다.", "method_direction_unclear"),
        ("수강료 지원 가능 여부를 확인하세요.", "support_unsure"),
    ],
)
def test_relation_analyzer_flags_negation_discount_and_direction_edge_cases(
    clause_line, expected_code
):
    text = (
        "[납부 안내]\n"
        "수강료: 500,000원\n"
        "교재비: 100,000원\n"
        "[지원 안내]\n"
        "교육비 지원금: 200,000원\n"
        f"{clause_line}\n"
    )
    rel = money_plan.analyze_relations(text, date.fromisoformat(ANALYZED_ON))
    codes = {i["code"] for s in rel["supports"] for i in s["issues"]}
    doc_codes = {i["code"] for i in rel["doc_issues"]}
    assert expected_code in (codes | doc_codes)
    assert all(not s["relation_verified"] for s in rel["supports"])


def test_relation_analyzer_checks_per_person_period_and_method_conflict():
    conflict_rel = money_plan.analyze_relations(
        "[납부 안내]\n"
        "수강료: 500,000원\n"
        "[지원 안내]\n"
        "교육비 지원금: 200,000원\n"
        "수강료에서 지원금을 차감합니다.\n"
        "수강료는 납부 후 환급합니다.\n",
        date.fromisoformat(ANALYZED_ON),
    )
    assert conflict_rel["supports"][0]["method"] == "conflict"
    assert "method_conflict" in {i["code"] for i in conflict_rel["supports"][0]["issues"]}

    per_person_mismatch = money_plan.analyze_relations(
        "[납부 안내]\n"
        "수강료(1인): 500,000원\n"
        "[지원 안내]\n"
        "교육비 지원금: 200,000원\n"
        "수강료에서 지원금을 차감합니다.\n",
        date.fromisoformat(ANALYZED_ON),
    )
    assert "per_person_mismatch" in {
        i["code"] for i in per_person_mismatch["supports"][0]["issues"]
    }

    period_unverified = money_plan.analyze_relations(
        "[납부 안내]\n"
        "수강료: 매월 500,000원\n"
        "[지원 안내]\n"
        "교육비 지원금: 200,000원\n"
        "수강료에서 지원금을 차감합니다.\n",
        date.fromisoformat(ANALYZED_ON),
    )
    assert "period_unverified" in {
        i["code"] for i in period_unverified["supports"][0]["issues"]
    }


def test_plan_rule_errors_catch_tampered_pre_deducted_reimburse_and_new_fields():
    pre_plan = _build(
        "[납부 안내]\n"
        "납부 기한: 2026년 12월 31일\n"
        "수강료: 500,000원\n"
        "교재비: 100,000원\n"
        "[지원 안내]\n"
        "교육비 지원금: 200,000원\n"
        "수강료에서 지원금을 차감합니다.\n"
    )

    bad_now = deepcopy(pre_plan)
    bad_now["now_pay"]["value"] = 450_000
    bad_now["now_pay"]["amount"] = "450,000원"
    errs = money_plan.money_plan_shape_errors(bad_now)
    assert "relation:now_pay" in errs

    bad_step = deepcopy(pre_plan)
    bad_step["steps"][1]["result"] = 199_999
    bad_step["steps"][1]["amount"] = "199,999원"
    assert any(err.startswith("support:steps[") for err in money_plan.money_plan_shape_errors(bad_step))

    bad_chart = deepcopy(pre_plan)
    bad_chart["steps"] = []
    assert "chart_allowed" in money_plan.money_plan_shape_errors(bad_chart)

    bad_totals = deepcopy(pre_plan)
    bad_totals["support_totals"]["confirmed"] = 250_000
    assert "sum:support_totals" in money_plan.money_plan_shape_errors(bad_totals)

    bad_notice = deepcopy(pre_plan)
    bad_notice["notices"] = ["check_applied"]
    assert "notices:check_applied" in money_plan.money_plan_shape_errors(bad_notice)

    reimb_plan = _build(
        "[납부 안내]\n"
        "수강료: 500,000원\n"
        "[지원 안내]\n"
        "교육비 지원금: 최대 200,000원\n"
        "수강료는 납부 후 지원합니다.\n"
    )
    bad_burden = deepcopy(reimb_plan)
    bad_burden["expected_burden"]["min"]["value"] = 250_000
    bad_burden["expected_burden"]["min"]["amount"] = "250,000원"
    assert "sum:expected_burden" in money_plan.money_plan_shape_errors(bad_burden)

    cond_plan = _build(
        "[납부 안내]\n"
        "수강료: 500,000원\n"
        "[지원 안내]\n"
        "수강료 지원금: 200,000원\n"
        "수강료 지원금은 수강료에서 차감될 예정입니다.\n"
    )
    bad_cond = deepcopy(cond_plan)
    bad_cond["conditional_pay"]["value"] = 250_000
    bad_cond["conditional_pay"]["amount"] = "250,000원"
    assert "terms:conditional_pay" in money_plan.money_plan_shape_errors(bad_cond)

    bad_later = deepcopy(pre_plan)
    bad_later["later_support"] = {
        "status": "stated",
        "period": "다음 달",
        "total": {"value": 200_000, "amount": "200,000원"},
        "total_basis": {
            "type": "same_period",
            "supports": ["s1"],
            "evidence": ["다음 달 지급"],
            "combinable": ["함께 지급"],
        },
        "items": [
            {
                "support": "s1",
                "name": "교육비 지원금",
                "value": 200_000,
                "amount": "200,000원",
                "rate": None,
                "period": "다음 달",
                "evidence": ["다음 달 지급"],
            }
        ],
        "evidence": ["다음 달 지급", "함께 지급"],
        "label": "별도 지원금",
    }
    assert "mixed:later_support" in money_plan.money_plan_shape_errors(bad_later)

