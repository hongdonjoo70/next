"""Exhaustive unit tests for money_plan validators, rate scanner, payout schedules, and amount_basis."""

import copy
from datetime import date

from app.ai_modules.life_doc import money_plan as mp


TODAY = date(2026, 12, 1)


def _sample_pre_deducted_plan():
    text = (
        "[납부 안내]\n"
        "수강료: 200,000원\n"
        "[지원 안내]\n"
        "수강료 지원금: 50,000원\n"
        "수강료에서 지원금을 차감합니다.\n"
    )
    plan = mp.build_money_plan(text, TODAY)
    assert mp._plan_rule_errors(plan) == []
    assert plan["mode"] == "pre_deducted"
    assert plan["now_pay"]["status"] == "confirmed"
    return plan


def _sample_reimburse_plan():
    text = (
        "[납부 안내]\n"
        "수강료: 200,000원\n"
        "[지원 안내]\n"
        "청년교육 지원금: 50,000원\n"
        "수강료는 납부 후 지원합니다.\n"
    )
    plan = mp.build_money_plan(text, TODAY)
    assert mp._plan_rule_errors(plan) == []
    assert plan["mode"] == "reimburse"
    assert plan["now_pay"]["status"] == "confirmed"
    return plan


def test_scan_rates_covers_all_roles_and_error_reasons():
    costs = ["수강료", "교재비"]
    # invalid format / range / negative / point / zero / over100 / unreadable
    assert any(r["reason"] == "range" for r in mp.scan_rates("수강료의 30~50% 지원", costs))
    assert any(r["reason"] == "negative" for r in mp.scan_rates("수강료의 -10% 지원", costs))
    assert any(r["reason"] == "point" for r in mp.scan_rates("수강료 5%p 지원", costs))
    assert any(r["reason"] == "zero" for r in mp.scan_rates("수강료의 0% 지원", costs))
    assert any(r["reason"] == "over100" for r in mp.scan_rates("수강료의 120% 지원", costs))
    assert any(r["reason"] == "unreadable" for r in mp.scan_rates("수강료의 % 지원", costs))

    # alternative / relation / condition / uncertain / bound / unlinked / candidate(fixed & cap)
    assert any(r["role"] == "alternative" for r in mp.scan_rates("수강료의 50% 또는 30% 지원", costs))
    assert any(r["role"] == "condition" for r in mp.scan_rates("출석률 80% 이상 수료 시 지급", costs))
    assert any(r["role"] == "uncertain" for r in mp.scan_rates("출석률 약 80% 이상", costs))
    assert any(r["role"] == "invalid" for r in mp.scan_rates("출석률 150% 이상", costs))
    assert any(r["role"] == "uncertain" for r in mp.scan_rates("수강료의 약 50% 지원", costs))
    assert any(r["role"] == "bound" for r in mp.scan_rates("수강료의 50% 이상 지원", costs))
    assert any(r["role"] == "unlinked" for r in mp.scan_rates("50% 지원", costs))
    c_fixed = mp.scan_rates("수강료의 50% 지원", costs)
    assert c_fixed[0]["role"] == "candidate" and c_fixed[0]["kind"] == "fixed"
    c_cap = mp.scan_rates("수강료의 최대 50% 지원", costs)
    assert c_cap[0]["role"] == "candidate" and c_cap[0]["kind"] == "cap"


def test_payout_schedule_and_schedule_status_variants():
    def _mk_clause(text):
        return {
            "index": 0,
            "text": text,
            "method_text": text,
            "line": text,
            "section": "지원",
            "line_index": 0,
            "start": 0,
        }

    # No payout verb -> empty
    assert mp._payout_schedule(_mk_clause("수강료 200,000원"), TODAY) == ([], [])

    # Relative offset
    out_rel, notes_rel = mp._payout_schedule(_mk_clause("납부 완료 후 14일 이내 지급합니다"), TODAY)
    assert out_rel and out_rel[0]["type"] == "relative" and notes_rel == []
    assert mp._schedule_status(out_rel, notes_rel) == "stated"

    # Period, approx, after, by, planned, exact
    for sentence, expected_type in [
        ("2026년 12월 20일 ~ 2026년 12월 25일 지급합니다", "period"),
        ("2026년 12월 20일경 지급합니다", "approx"),
        ("2026년 12월 20일 이후 지급합니다", "after"),
        ("2026년 12월 20일까지 지급합니다", "by"),
        ("2026년 12월 20일 지급 예정입니다", "planned"),
        ("2026년 12월 20일 지급합니다", "exact"),
    ]:
        out, notes = mp._payout_schedule(_mk_clause(sentence), TODAY)
        assert out and out[0]["type"] == expected_type, f"failed for {sentence}: {out}"

    # Month-only approximate schedule
    out_m, _ = mp._payout_schedule(_mk_clause("지급 시기: 12월 말 지급 예정"), TODAY)
    assert out_m and out_m[0]["type"] == "approx" and out_m[0]["month"]["month"] == 12

    # Changed / uncertain without date -> note -> unclear status
    out_u, notes_u = mp._payout_schedule(_mk_clause("위 지급일은 사정에 따라 변경될 수 있습니다"), TODAY)
    assert out_u == [] and len(notes_u) == 1
    assert mp._schedule_status(out_u, notes_u) == "unclear"

    # Negated + valid date in same clause
    out_mix, notes_mix = mp._payout_schedule(
        _mk_clause("2026년 12월 20일 지급 불가, 2027년 1월 5일 지급 예정"), TODAY
    )
    assert len(notes_mix) >= 1
    assert mp._schedule_status([], []) == "none"
    # Two distinct schedules -> conflict
    out_a, _ = mp._payout_schedule(_mk_clause("2026년 12월 20일 지급합니다"), TODAY)
    out_b, _ = mp._payout_schedule(_mk_clause("2026년 12월 25일 지급합니다"), TODAY)
    assert mp._schedule_status(out_a + out_b, []) == "conflict"


def test_plan_rule_errors_catches_every_invariant_violation():
    base = _sample_pre_deducted_plan()
    reimb = _sample_reimburse_plan()

    # 1) Duplicate pay_items id & invalid status & value without confirmed
    p = copy.deepcopy(base)
    p["pay_items"].append(copy.deepcopy(p["pay_items"][0]))
    assert "duplicate_id" in mp._plan_rule_errors(p)

    p = copy.deepcopy(base)
    p["now_pay"]["status"] = "bogus"
    assert "status:now_pay" in mp._plan_rule_errors(p)

    p = copy.deepcopy(base)
    p["gross_cost"]["status"] = "check"
    assert "value_without_confirmed:gross_cost" in mp._plan_rule_errors(p)

    p = copy.deepcopy(base)
    p["expected_burden"]["min"] = {"value": 1000, "text": "1,000원"}
    assert "range_without_status:expected_burden" in mp._plan_rule_errors(p)

    p = copy.deepcopy(base)
    p["now_pay"]["source"] = "invalid_src"
    assert "source:now_pay" in mp._plan_rule_errors(p)

    p = copy.deepcopy(base)
    p["now_pay"]["evidence"] = []
    assert "evidence:now_pay" in mp._plan_rule_errors(p)

    # 2) Primary & mode & relation mismatches
    p = copy.deepcopy(base)
    p["primary"] = "items_only"
    errs = mp._plan_rule_errors(p)
    assert "primary:amount" in errs and "primary:mode" in errs

    p = copy.deepcopy(base)
    p["mode"] = "none"
    errs = mp._plan_rule_errors(p)
    assert "primary:none" in errs and "relation:no_support" in errs and "mode:pay_items" in errs

    p = copy.deepcopy(base)
    p["relation_status"] = "unverified"
    assert "relation:mode" in mp._plan_rule_errors(p)

    # 3) Gross cost / now_pay / deducted_support / future_support / expected_burden math guards
    p = copy.deepcopy(base)
    p["gross_cost"]["source"] = "items_sum"
    p["gross_cost"]["value"] = 999999
    assert "sum:gross_cost" in mp._plan_rule_errors(p)

    p = copy.deepcopy(base)
    p["gross_cost"]["source"] = "stated_total"
    assert "item:gross_cost" in mp._plan_rule_errors(p)

    p = copy.deepcopy(base)
    p["now_pay"]["value"] = 123456
    assert "relation:now_pay" in mp._plan_rule_errors(p)

    p = copy.deepcopy(base)
    p["deducted_support"]["value"] = 10000
    assert "relation:deducted_support" in mp._plan_rule_errors(p)

    p = copy.deepcopy(reimb)
    p["future_support"]["value"] = 10000
    assert "sum:future_support" in mp._plan_rule_errors(p)

    p = copy.deepcopy(reimb)
    p["expected_burden"]["value"] = 10000
    assert "sum:expected_burden" in mp._plan_rule_errors(p)

    p = copy.deepcopy(base)
    p["expected_burden"]["status"] = "check"
    assert "mode:expected_burden" in mp._plan_rule_errors(p)

    # 4) Mismatch & dependent guards
    p = copy.deepcopy(base)
    p["mismatch"] = [{"kind": "bad", "target": "bad", "stated": 1, "computed": 1, "diff": 0, "range": None, "stated_ids": []}]
    errs = mp._plan_rule_errors(p)
    assert "kind:mismatch" in errs and "mismatch:dependent" in errs

    p = copy.deepcopy(base)
    p["mismatch"] = [{"kind": "now", "target": "now_pay", "stated": 100, "computed": 50, "diff": 0, "range": None, "stated_ids": []}]
    errs = mp._plan_rule_errors(p)
    assert "diff:mismatch" in errs and "confirmed_with_mismatch:now_pay" in errs

    p = copy.deepcopy(base)
    p["mismatch"] = [{"kind": "now", "target": "now_pay", "reference": "wrong", "stated": 100, "computed": 50, "computed_amount": None, "diff": None, "range": None, "stated_ids": []}]
    assert "reference:mismatch" in mp._plan_rule_errors(p)

    # 5) Steps validation (duplicate id, bad terms, bad ref, bad result, missing steps, stray after)
    p = copy.deepcopy(base)
    p["steps"].append(copy.deepcopy(p["steps"][0]))
    assert "duplicate_id:steps" in mp._plan_rule_errors(p)

    p = copy.deepcopy(base)
    p["steps"][0]["kind"] = "invalid_kind"
    assert any(x.startswith("terms:steps") for x in mp._plan_rule_errors(p))

    p = copy.deepcopy(base)
    p["steps"][0]["terms"][0]["value"] = 999
    assert any(x.startswith("ref:steps") for x in mp._plan_rule_errors(p))

    p = copy.deepcopy(base)
    p["steps"] = []
    assert "steps:missing" in mp._plan_rule_errors(p)

    # 6) Support details, support_items, cost_table, support_totals, chart_allowed, task_notice
    p = copy.deepcopy(base)
    p["support_items"] = []
    assert "support_items" in mp._plan_rule_errors(p)

    p = copy.deepcopy(base)
    p["cost_table"] = []
    assert "cost_table" in mp._plan_rule_errors(p)

    p = copy.deepcopy(base)
    p["support_totals"]["confirmed"] = 999999
    assert "sum:support_totals" in mp._plan_rule_errors(p)

    p = copy.deepcopy(base)
    p["support_details"][0]["amount"] = None
    assert any(x.startswith("amount_status:") for x in mp._plan_rule_errors(p))

    p = copy.deepcopy(base)
    p["task_notice"] = {"type": "unknown", "changes_tasks": True, "task_amounts": [], "now_pay": {"value": None}}
    assert "task_notice" in mp._plan_rule_errors(p)


def test_new_field_errors_covers_conditional_stated_notices_and_later_support():
    base = _sample_pre_deducted_plan()

    # 10) conditional_pay errors
    p = copy.deepcopy(base)
    p["conditional_pay"]["value"] = 100
    assert "status:conditional_pay" in mp._new_field_errors(p)

    p = copy.deepcopy(base)
    p["conditional_pay"] = {
        "status": "conditional",
        "kind": "now",
        "basis": "planned",
        "value": 150000,
        "amount": "150,000원",
        "supports": ["sup_missing"],
        "terms": [{"op": "add", "ref": "pay_1", "label": "수강료", "value": 200000}],
        "conditions": [{"text": "조건"}],
        "evidence": ["ev"],
    }
    errs = mp._new_field_errors(p)
    assert "mixed:conditional_pay" in errs
    assert "terms:conditional_pay" in errs
    assert "support:conditional_pay" in errs

    # 11) stated_pay errors
    p = copy.deepcopy(base)
    p["stated_pay"] = [
        {"id": "sp1", "kind": "bad", "compare": "match", "target": "now_pay", "value": 150000, "amount": "150,000원", "evidence": []},
        {"id": "sp1", "kind": "now", "compare": "match_gross", "target": "gross_cost", "value": 1, "amount": "1원", "evidence": ["x"]},
    ]
    errs = mp._new_field_errors(p)
    assert "duplicate_id:stated_pay" in errs
    assert "evidence:stated_pay[0]" in errs
    assert "kind:stated_pay[0]" in errs
    assert "match_gross:stated_pay[1]" in errs

    # 12) notices errors
    p = copy.deepcopy(base)
    p["notices"] = ["check_applied"]
    assert "notices:check_applied" in mp._new_field_errors(p)

    # 13) later_support errors
    p = copy.deepcopy(base)
    valid_later_st = next(s for s in mp._LATER_STATUS if s != "none")
    p["later_support"] = {
        "status": valid_later_st,
        "items": [
            {"support": base["support_details"][0]["id"], "value": 50000, "amount": "50,000원", "period": "2027년", "evidence": ["e1"]},
            {"support": base["support_details"][0]["id"], "value": 50000, "amount": "50,000원", "period": "2028년", "evidence": ["e2"]},
        ],
        "period": "2027년",
        "total": {"value": 99999, "amount": "99,999원"},
        "total_basis": {"type": "same_period", "supports": ["unknown_sup"], "evidence": ["e_miss"], "combinable": []},
        "evidence": ["e1"],
    }
    errs = mp._new_field_errors(p)
    assert "duplicate_id:later_support" in errs
    assert "period:later_support" in errs
    assert "total_basis:later_support" in errs
    assert "sum:later_support" in errs
    assert "item:later_support" in errs
    assert "mixed:later_support" in errs


def test_amount_basis_edge_documents():
    # Total mismatch (stated total != item sum)
    doc_mismatch = (
        "수강료 납부 안내\n"
        "납부 기한: 2026년 12월 25일\n"
        "- 수강료: 100,000원\n"
        "- 교재비: 50,000원\n"
        "- 총 납부액: 200,000원\n"
    )
    plan_mm = mp.build_money_plan(doc_mismatch, TODAY)
    assert mp._plan_rule_errors(plan_mm) == []

    # Stated total conflict without pay items
    doc_conflict = (
        "납부 안내\n"
        "- 총 납부액: 100,000원\n"
        "- 총 납부액: 150,000원\n"
    )
    plan_cf = mp.build_money_plan(doc_conflict, TODAY)
    assert mp._plan_rule_errors(plan_cf) == []

    # Stated amount exceeding gross cost
    doc_over = (
        "납부 안내\n"
        "납부 기한: 2026년 12월 25일\n"
        "- 수강료: 100,000원\n"
        "- 지금 낼 금액: 180,000원\n"
    )
    plan_over = mp.build_money_plan(doc_over, TODAY)
    assert mp._plan_rule_errors(plan_over) == []

    # Stated-only plan (no pay_items, no supports, clear stated now_pay)
    doc_stated = "납부 안내\n- 지금 낼 금액: 75,000원\n"
    plan_st = mp.build_money_plan(doc_stated, TODAY)
    assert mp._plan_rule_errors(plan_st) == []


def test_money_plan_rate_supports_conditional_pay_and_relations():
    # Rate-based pre-deduction (conditional on attendance)
    doc_cond = (
        "교육비 납부 안내\n"
        "납부 기한: 2026년 12월 25일\n"
        "- 수강료: 200,000원\n"
        "- 교육지원금: 50,000원 (출석률 80% 이상 시 수강료에서 납부 전 차감 예정)\n"
    )
    plan_cond = mp.build_money_plan(doc_cond, TODAY)
    assert mp._plan_rule_errors(plan_cond) == []

    # Rate-based reimbursement (fixed 50% and cap 50%)
    doc_rate_reimb = (
        "응시료 지원 안내\n"
        "납부 기한: 2026년 12월 25일\n"
        "- 응시료: 100,000원\n"
        "- 응시료의 50%를 납부 후 지원합니다.\n"
    )
    plan_rr = mp.build_money_plan(doc_rate_reimb, TODAY)
    assert mp._plan_rule_errors(plan_rr) == []

    doc_rate_cap = (
        "응시료 지원 안내\n"
        "납부 기한: 2026년 12월 25일\n"
        "- 응시료: 100,000원\n"
        "- 응시료의 최대 50%를 납부 후 지원합니다.\n"
    )
    plan_rc = mp.build_money_plan(doc_rate_cap, TODAY)
    assert mp._plan_rule_errors(plan_rc) == []

    # Negated / discount / self-pay rate -> unverified rate relation
    doc_rate_bad = (
        "응시료 안내\n"
        "납부 기한: 2026년 12월 25일\n"
        "- 응시료: 100,000원\n"
        "- 응시료의 50%는 본인 부담입니다.\n"
        "- 수강료의 50%와 교육지원금 30,000원\n"
    )
    plan_rb = mp.build_money_plan(doc_rate_bad, TODAY)
    assert mp._plan_rule_errors(plan_rb) == []

    # Conditional pay blocked by unlinked condition / pay way
    doc_cond_block = (
        "교육비 납부 안내\n"
        "납부 기한: 2026년 12월 25일\n"
        "- 수강료: 200,000원\n"
        "- 교육지원금: 50,000원 (수료 시 수강료에서 납부 전 차감 예정)\n"
        "- 분할 납부 가능\n"
        "- 만 19세 이상 신청 가능\n"
    )
    plan_cb = mp.build_money_plan(doc_cond_block, TODAY)
    assert mp._plan_rule_errors(plan_cb) == []
