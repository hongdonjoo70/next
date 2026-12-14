"""금액 계획(money_plan) 회귀 테스트 — 3-1차 2-1단계 7단위

검증 범위 (승인된 회귀 테스트 계획)
  A. 가상 관계 자료(합성 rel·basis)로 5단위 금액 계획을 정확한 기대값과 비교
     - 선차감·환급·조건부 한도·항목별 비율·전체 기준 비율·받는 돈만 있는 서류·관계 미검증·조건부 선차감
     - 계산 과정 재검증 실패(failed) / 재검증하지 못함(unchecked)과 독립적으로 검증된 정보의 유지
     - 원문 금액 충돌(mismatch)
  B. 3단위 항목별 지원금 계산 (지원 비율·대상·제외·조건·한도·반올림 금지·겹침)
  C. 6단위 형식 검사: 개별 금액 조작·계산 설명 조작·범위 오류·계산 단계 누락·자료형 오류
  D. 6단위 원문 재검증 (가상의 실제 서류 원문으로 다시 분석 — 모의 객체 없음)
  E. 가상 서류 묶음의 공통 불변 조건 (정상 결과가 형식 검사에서 잘못 차단되지 않는지 포함)
  F. 기존 payment_total·safe_payment_total과 서로 영향을 주지 않는지
  G. 1단위 지원 비율 추출·2단위 지원 관계 판단·4단위 원문 가림과 납부액 근거를 실제 가상 서류 원문으로 검사
     (모의 객체 없음 — 정상 선차감·환급·항목별 비율 환급 서류는 None 허용 없이 정확한 금액과 분석 결과로 비교)
     - 정상 선차감: 지원금이 이미 적용되었다는 원문 근거('지원금 차감 후 납부액')를 포함
     - 차감 예정 서류는 별도 테스트: 아직 적용되지 않은 지원금으로 지금 낼 금액을 확정하지 않음
     - 지원금 줄이 첫 줄·중간 줄·마지막 줄에 있는 경우를 각각 같은 정상 기대값으로 검사 (마지막 줄도 회피하지 않음)
  H. 7단위 추가 회귀 테스트 (확정 정책 P1~P8·D1~D8, 승인 계획 사례 + B안 차단 + 안전성 사례 S1·S2)
     - 기대값은 확정 정책 기준입니다. 아직 구현되지 않은 기능(신규 저장 필드 등)은 현재 코드에서 실패가 예상됩니다.
     - 확정 금액 칸(now_pay·차감·환급·부담금·계산 단계 등)과 조건부 예상 금액(conditional_pay)을 섞지 않는지 검사합니다.
       (원문 명시 금액 stated_pay는 조건부 예상 금액과 같아도 정상 기록으로 허용)
     - 모든 H 영역 서류는 형식 검사·원문 재검증·payment_total 독립성을 함께 검사합니다.
     - 다른 테스트의 날짜를 가져오지 않습니다. (날짜가 없는 서류는 날짜 없이 검사)

원칙
- 모든 서류 원문은 테스트용 가상 문서입니다. 실제 개인정보·기관 정보는 쓰지 않습니다.
- DB·.env·외부 네트워크·OpenAI API를 쓰지 않습니다. (run_safe_tests.py가 임시 DB·네트워크 차단 환경에서 실행)
- A·B·C의 합성 자료는 analyze_relations·amount_basis만 모의 객체로 바꾸고 나머지는 실제 코드를 그대로 씁니다.
  형식 검사(money_plan_shape_errors)는 모의 객체를 모두 해제한 뒤 실행합니다.

실행 (backend 폴더에서): .venv\\Scripts\\python.exe -B run_safe_tests.py 2
"""
import contextlib
import copy
import re
import sys
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app import document_rules as rules  # noqa: E402
from app import money_plan as mp  # noqa: E402

TODAY = date(2026, 12, 7)
# 오류 코드·재검증 이유는 영문 코드·알려진 칸 이름·번호만 (원문·금액·이름·개인정보가 들어가면 안 됨)
CODE_RE = re.compile(r"^[a-z_:.\[\]0-9?]+$")

# 기존 회귀 테스트와 같은 가상 서류 (지원금 없음, 따로 내는 납부 2개 → 520,000원)
TEXT_D = """[교육 과정 납부 안내]
- 신청 수수료 20,000원 (2026년 12월 18일까지)
- 수강료 500,000원 (2026년 12월 20일까지)"""

# 실제 원문 재분석용 가상 서류 묶음 (기대값은 기존 승인 기준: 확정하지 못하면 None, 지원금으로 납부액을 늘리지 않음)
CORPUS = {
    "pay_two": TEXT_D,
    "pay_single": "[건강보험료 납부 안내]\n- 건강보험료 125,000원 (2026년 12월 25일까지)",
    "pay_late": ("[건강보험료 납부 안내]\n- 건강보험료 125,000원 (2026년 12월 25일까지)\n"
                 "- 납부기한 경과 시 연체금이 부과됩니다."),
    "support_unlinked": ("[청년 교육 지원 안내]\n- 교육비 지원금 500,000원\n"
                         "- 신청 수수료 20,000원 (2026년 12월 18일까지)\n- 수강료 500,000원 (2026년 12월 20일까지)"),
    "refund": ("[자격시험 응시료 안내]\n- 응시료 40,000원 (2026년 12월 20일까지)\n"
               "- 시험에 응시하면 납부한 응시료 전액을 환급해 드립니다."),
    "deduct": ("[교육 과정 수강료 안내]\n- 수강료 300,000원 (2026년 12월 20일까지)\n"
               "- 수강료 지원금 100,000원은 수강료에서 차감됩니다."),
    "support_only": "[청년 교육 지원 안내]\n- 교육 지원금 300,000원\n- 납부할 금액은 없습니다.",
    "no_money": "[주민센터 방문 안내]\n- 방문 기한: 2026년 12월 15일까지\n- 신분증을 지참해 주세요.",
}
# 받는 돈만 있는 서류에 '납부할 금액 없음'이 직접 적힌 원문 (합성 자료 S6용)
NO_PAY_TEXT = "[청년 교육 지원 안내]\n- 납부할 금액은 없습니다."


# ==========================================
# 합성 자료 만들기 (2·4단위 결과 형식 그대로)
# ==========================================
def where(line):
    """원문 위치 (가상 문서의 0번 항목, line번째 줄)"""
    return {"section": 0, "line_index": line}


def pay(pid, name, amount, line):
    """납부 항목 하나 (2단위 pays 형식)"""
    return {"id": pid, "name": name, "amount": amount, "amount_text": f"{amount:,}원",
            "evidence": f"- {name}: {amount:,}원", "section": 0, "line_ref": [0, line],
            "cost_ref": name, "per_person": False, "period": False, "dates": [], "conditions": []}


def support(sid, name, line, targets, *, source="item", amount=None, kind="fixed", method="deduct",
            excluded=(), rate=None, full=False, conditional=False, cost_limit=False, verified=True):
    """지원금 하나 (2단위 _support 기록에 관계 판단 결과를 채운 것)
    rate: (표시 값, 분자, 분모, kind, basis) — 대상 이름은 targets에서 가져옴"""
    if source == "item":
        ev = f"- {name}: {amount:,}원"
    elif source == "rate":
        ev = f"- {name}: {rate[0]}%"
    else:
        ev = f"- {name}: 전액"
    s = mp._support(sid, source, ev, 0, [])
    rec = None
    if rate is not None:
        value, num, den, rkind, basis = rate
        rec = {"text": f"{value}%", "value": value, "numerator": num, "denominator": den, "kind": rkind,
               "basis": basis, "targets": [p["name"] for p in targets], "evidence": ev}
    s.update(name=name, line_ref=[0, line], method=method, relation_verified=verified, rate=rec, full=full)
    if source == "item":
        s.update(amount=amount, amount_text=f"{amount:,}원", amount_kind=kind)
    s["targets"] = [p["id"] for p in targets]
    s["target_names"] = [p["name"] for p in targets]
    s["target_evidence"] = [{"pay": p["id"], "name": p["name"], "where": where(line), "role": "direct"}
                            for p in targets]
    s["excluded"] = [p["id"] for p in excluded]
    s["excluded_names"] = [p["name"] for p in excluded]
    s["excluded_evidence"] = [{"pay": p["id"], "name": p["name"], "where": where(line + 1), "reason": "excluded"}
                              for p in excluded]
    if method:
        s["method_evidence"] = [{"method": method, "basis": "order", "text": ev, "where": where(line)}]
    if conditional:
        # 지급 조건 (내는 돈에 관한 말이 없는 조건 — 납부액 확정을 막지 않음)
        s["conditions"] = [{"text": "수료 시 지급", "type": "payout", "range_checked": True,
                            "evidence": "- 수료 시 지급", "where": where(line + 2)}]
        s["payout_condition"] = "conditional"
    if cost_limit:
        s["cost_limit"] = [{"text": "실제 납부한 금액까지", "evidence": ev, "where": where(line)}]
    for k in [k for k in s if k.startswith("_")]:
        del s[k]  # 판단 중에만 쓰는 칸은 2단위 결과에 남지 않음
    return s


def rel_of(pays, supports=(), stated=()):
    """2단위 analyze_relations 결과 형식"""
    return {"sections": [], "items": [], "pays": list(pays), "stated": list(stated), "unresolved": [],
            "supports": list(supports), "clauses": [], "doc_issues": [], "doc_conditions": [],
            "doc_payout_schedules": [], "doc_payout_schedule_notes": [], "confirmed_blocked": False,
            "providers": [], "recipients": []}


def basis_of(pays, *, supports=True, stated_now=None, stated_burden=None, candidates=()):
    """4단위 amount_basis 결과 형식 (전체 비용: 항목 2개 이상 items_sum / 1개 single)"""
    role = "component" if supports else "listed"
    gross = None
    if pays:
        total = sum(p["amount"] for p in pays)
        gross = {"amount": total, "text": f"{total:,}원", "source": "items_sum" if len(pays) >= 2 else "single",
                 "items": [{"pay": p["id"], "name": p["name"], "amount": p["amount"], "evidence": p["evidence"],
                            "due_date": None, "role": role} for p in pays]}
    return {"gross_cost": gross, "gross_status": "confirmed" if gross else "none", "gross_reason": None,
            "masked_lines": [], "pay_roles": {p["id"]: role for p in pays},
            "pay_role_basis": {p["id"]: ["item_structure" if len(pays) >= 2 else "single_item"] for p in pays},
            "cost_components": [p["id"] for p in pays], "extra_pays": [], "unclear_pays": [],
            "stated_now": stated_now, "stated_status": "stated" if stated_now else "none",
            "stated_burden": stated_burden, "burden_status": "stated" if stated_burden else "none",
            "stated_candidates": list(candidates), "now_pay": None,
            "now_pay_status": "compare" if stated_now else "none", "now_pay_blocks": [], "checks": []}


# ----- 시나리오 (가상 관계 자료) -----
def case_s1():
    """S1 선차감·정액: 수강료 300,000 대상, 교재비 50,000 지원 제외, 지원금 100,000 차감"""
    p1, p2 = pay("p1", "수강료", 300000, 1), pay("p2", "교재비", 50000, 2)
    s1 = support("s1", "수강료 지원금", 10, [p1], amount=100000, method="deduct", excluded=[p2])
    return rel_of([p1, p2], [s1]), basis_of([p1, p2])


def case_s2(stated_burden=None):
    """S2 환급 확정: 수강료 200,000 대상 정액 100,000 환급, 교재비 50,000 지원 언급 없음"""
    p1, p2 = pay("p1", "수강료", 200000, 1), pay("p2", "교재비", 50000, 2)
    s1 = support("s1", "수강료 지원금", 10, [p1], amount=100000, method="reimburse")
    return rel_of([p1, p2], [s1]), basis_of([p1, p2], stated_burden=stated_burden)


def case_s3():
    """S3 환급·조건부 금액 한도: 수강료 300,000 하나, 최대 100,000 (수료 시 지급)"""
    p1 = pay("p1", "수강료", 300000, 1)
    s1 = support("s1", "수강료 지원금", 10, [p1], amount=100000, kind="cap", method="reimburse", conditional=True)
    return rel_of([p1], [s1]), basis_of([p1])


def case_s4():
    """S4 선차감·항목별 50%: 교재비 40,000 / 실습비 60,000"""
    p1, p2 = pay("p1", "교재비", 40000, 1), pay("p2", "실습비", 60000, 2)
    s1 = support("s1", "교재비 실습비 지원", 10, [p1, p2], source="rate",
                 rate=("50", 50, 100, "fixed", "per_item"), method="deduct")
    return rel_of([p1, p2], [s1]), basis_of([p1, p2])


def case_s5():
    """S5 환급·전체 기준 최대 50%: 교재비 40,000 + 실습비 60,000 (항목별로 나누지 않음)"""
    p1, p2 = pay("p1", "교재비", 40000, 1), pay("p2", "실습비", 60000, 2)
    s1 = support("s1", "교재비 실습비 지원", 10, [p1, p2], source="rate",
                 rate=("50", 50, 100, "cap", "total"), method="reimburse")
    return rel_of([p1, p2], [s1]), basis_of([p1, p2])


def case_s6():
    """S6 받는 돈만 있는 서류 (납부 항목 없음, 지원 관계 미검증)"""
    s1 = support("s1", "교육 지원금", 1, [], amount=300000, method=None, verified=False)
    return rel_of([], [s1]), basis_of([])


def case_s7():
    """S7 지원 관계 미검증: 수강료 300,000, 지원금 100,000 (관계 검증 실패)"""
    p1 = pay("p1", "수강료", 300000, 1)
    s1 = support("s1", "수강료 지원금", 10, [p1], amount=100000, method="deduct", verified=False)
    return rel_of([p1], [s1]), basis_of([p1])


def case_s9():
    """S9 조건부 정액 선차감: 조건부 지원금은 확정 선차감에 쓰지 않음"""
    p1 = pay("p1", "수강료", 300000, 1)
    s1 = support("s1", "수강료 지원금", 10, [p1], amount=100000, method="deduct", conditional=True)
    return rel_of([p1], [s1]), basis_of([p1])


def case_s10():
    """S10 환급 지원금 2개: 수강료 200,000(정액 100,000) / 교재비 50,000(정액 20,000)"""
    p1, p2 = pay("p1", "수강료", 200000, 1), pay("p2", "교재비", 50000, 2)
    s1 = support("s1", "수강료 지원금", 10, [p1], amount=100000, method="reimburse")
    s2 = support("s2", "교재비 지원금", 11, [p2], amount=20000, method="reimburse")
    return rel_of([p1, p2], [s1, s2]), basis_of([p1, p2])


def case_two_deduct():
    """선차감 지원금 2개: 수강료 200,000(정액 100,000) / 교재비 50,000(정액 20,000)"""
    p1, p2 = pay("p1", "수강료", 200000, 1), pay("p2", "교재비", 50000, 2)
    s1 = support("s1", "수강료 지원금", 10, [p1], amount=100000, method="deduct")
    s2 = support("s2", "교재비 지원금", 11, [p2], amount=20000, method="deduct")
    return rel_of([p1, p2], [s1, s2]), basis_of([p1, p2])


def case_s11():
    """S11 원문 '지금 낼 금액' 290,000 vs 계산 300,000 (지원금 없는 납부 서류)"""
    p1 = pay("p1", "수강료", 300000, 1)
    ev = "- 납부하실 금액: 290,000원"
    stated_now = {"amount": 290000, "text": "290,000원", "name": "납부하실 금액", "kind": "now", "ids": ["t1"],
                  "evidence": [ev], "line_ref": [0, 3], "relation_free": True, "confirmed": False}
    cand = {"id": "t1", "kind": "now", "name": "납부하실 금액", "amount": 290000, "amount_text": "290,000원",
            "evidence": ev, "line_ref": [0, 3], "reasons": ["needs_compare"]}
    rel = rel_of([p1], [], stated=[{"id": "t1", "kind": "now", "name": "납부하실 금액", "amount": 290000,
                                    "evidence": ev}])
    return rel, basis_of([p1], supports=False, stated_now=stated_now, candidates=[cand])


def stated_burden_140k():
    """원문 본인 부담금 140,000 (S2 계산 150,000과 다름)"""
    return {"amount": 140000, "text": "140,000원", "name": "본인 부담금",
            "evidence": ["- 본인 부담금: 140,000원"], "line_ref": [0, 4]}


ALL_NORMAL_CASES = (case_s1, case_s2, case_s3, case_s4, case_s5, case_s6, case_s7, case_s9, case_s10,
                    case_two_deduct, case_s11)


# ----- 실행 도우미 -----
def plan_of(case, *patches, text="", today=TODAY):
    """합성 rel·basis로 실제 build_money_plan 실행 (호출마다 새 사본 — 결과끼리 객체를 공유하지 않음)"""
    rel, basis = case
    with contextlib.ExitStack() as st:
        st.enter_context(mock.patch.object(mp, "analyze_relations", side_effect=lambda t, d: copy.deepcopy(rel)))
        st.enter_context(mock.patch.object(mp, "amount_basis", side_effect=lambda *a: copy.deepcopy(basis)))
        for p in patches:
            st.enter_context(p)
        return mp.build_money_plan(text, today)


def stored(case_fn, *patches):
    """저장 형식(JSON 왕복) 금액 계획 — 조작 테스트용 새 사본"""
    return mp._as_stored(plan_of(case_fn(), *patches))


_ORIG_STEP = mp._step
_ORIG_SUPPORT_STEPS = mp._support_steps


def fail_step(sid):
    """그 ID의 계산 단계(전체 비용·현재 납부액·부담금)만 생성 실패로 만듦"""
    return mock.patch.object(mp, "_step", side_effect=lambda i, *a, **k: None if i == sid else _ORIG_STEP(i, *a, **k))


def fail_support_steps(sup_id):
    """그 지원금의 계산 단계 재검증만 실패로 만듦"""
    return mock.patch.object(mp, "_support_steps", side_effect=lambda r, s, pays: (
        None if r["id"] == sup_id else _ORIG_SUPPORT_STEPS(r, s, pays)))


def regen_support_step(st, lo, hi):
    """지원금 계산 단계의 결과·범위·설명 문장을 조작된 값에 맞춰 다시 만듦 (5단위와 같은 설명 함수)"""
    st.update(result=hi, amount=f"{hi:,}원", range=None if lo == hi else {"min": lo, "max": hi})
    st["text"] = mp._support_step_text(st["terms"], st["calc"], st["label"], lo, hi)


def regen_step(p, idx, conditional=False):
    """일반 계산 단계를 조작된 항목으로 5단위 생성 함수(_step)를 써서 다시 만듦"""
    s = p["steps"][idx]
    p["steps"][idx] = mp._as_stored(mp._step(s["id"], s["kind"], s["label"], s["terms"], conditional))


def set_money(obj, value):
    obj.update(value=value, amount=f"{value:,}원")


def walk(x):
    """모든 중첩 값"""
    yield x
    if isinstance(x, dict):
        for v in x.values():
            yield from walk(v)
    elif isinstance(x, list):
        for v in x:
            yield from walk(v)


class Base(unittest.TestCase):
    def errs(self, plan):
        """형식 검사 오류 — 코드 형식(원문·금액·이름 없음)도 함께 확인"""
        out = mp.money_plan_shape_errors(plan)
        for code in out:
            self.assertRegex(code, CODE_RE)
        return out

    def assertErr(self, plan, code):
        out = self.errs(plan)
        self.assertIn(code, out)
        return out

    def assertClean(self, plan):
        self.assertEqual(self.errs(plan), [])
        self.assertEqual(self.errs(mp._as_stored(plan)), [])  # 저장(JSON 왕복) 후에도 정상

    def ids(self, plan):
        return [s["id"] for s in plan["steps"]]

    def money(self, obj):
        return obj["status"], obj["value"], obj["amount"]


# ==========================================
# A-1. 정상 금액 계획 (가상 관계 자료)
# ==========================================
class SyntheticPlanTests(Base):
    def test_s1_pre_deducted_fixed_with_excluded_item(self):
        p = plan_of(case_s1())
        self.assertEqual((p["mode"], p["relation_status"], p["primary"]), ("pre_deducted", "verified", "amount"))
        g = p["gross_cost"]
        self.assertEqual((g["status"], g["value"], g["source"]), ("confirmed", 350000, "items_sum"))
        self.assertEqual(self.money(p["now_pay"]), ("confirmed", 250000, "250,000원"))
        self.assertEqual(p["now_pay"]["source"], "calculated")
        ded = p["deducted_support"]
        self.assertEqual(self.money(ded), ("confirmed", 100000, "100,000원"))
        self.assertEqual([it["support"] for it in ded["items"]], ["s1"])
        self.assertEqual(ded["items"][0]["amount_type"], "confirmed_basis")
        self.assertEqual(ded["items"][0]["actual_status"], "unknown")
        self.assertEqual(p["future_support"]["status"], "none")
        self.assertEqual(p["expected_burden"]["status"], "none")
        self.assertEqual(self.ids(p), ["gross", "support:s1:p1", "now"])
        self.assertEqual(p["steps"][1]["text"], "수강료 300,000원 에 대한 원문 지원 금액 = 수강료 지원금 100,000원")
        self.assertEqual(p["steps"][2]["text"],
                         "전체 비용 350,000원 - 수강료 지원금 100,000원 = 지금 납부해야 하는 금액 250,000원")
        self.assertTrue(p["chart_allowed"])
        tn = p["task_notice"]
        self.assertEqual((tn["type"], tn["changes_tasks"], tn["now_pay"]["value"]), ("amount_differs", False, 250000))
        self.assertEqual([x["value"] for x in tn["task_amounts"]], [300000, 50000])  # 할 일 금액은 원문 그대로
        self.assertEqual(p["support_totals"], {"confirmed": 100000, "max_possible": 100000, "conditional": []})
        self.assertClean(p)

    def test_s1_excluded_item_has_no_support(self):
        p = plan_of(case_s1())
        d = p["support_details"][0]
        self.assertEqual([(i["cost"], i["role"], i["support_status"]) for i in d["items"]],
                         [("p1", "target", "calculated"), ("p2", "excluded", "excluded")])
        self.assertIsNone(d["items"][1]["support"])
        self.assertEqual(d["items"][0]["support"]["max"]["value"], 100000)
        self.assertEqual((p["cost_table"][1]["support_status"], p["cost_table"][1]["support"]), ("excluded", None))
        self.assertEqual(p["cost_table"][0]["support"]["min"]["value"], 100000)
        si = p["support_items"][0]
        self.assertEqual((si["targets"], si["excluded"], si["method"]), (["p1"], ["p2"], "deduct"))
        self.assertEqual(d["payout"]["pre_deduct"], True)
        self.assertEqual(d["stated_amount"]["value"], 100000)

    def test_s2_reimburse_confirmed(self):
        p = plan_of(case_s2())
        self.assertEqual(p["mode"], "reimburse")
        self.assertEqual(self.money(p["now_pay"]), ("confirmed", 250000, "250,000원"))
        self.assertEqual(p["now_pay"]["source"], "items_sum")  # 환급은 지금 내는 돈을 줄이지 않음
        self.assertEqual(self.money(p["future_support"]), ("confirmed", 100000, "100,000원"))
        self.assertEqual(p["future_support"]["items"][0]["label"], "예상 환급금")
        self.assertEqual(self.money(p["expected_burden"]), ("confirmed", 150000, "150,000원"))
        self.assertEqual(self.ids(p), ["gross", "now", "support:s1:p1", "after"])
        self.assertEqual(p["steps"][3]["text"],
                         "전체 비용 250,000원 - 수강료 지원금 100,000원 = 지원금 수령 후 예상 부담금 150,000원")
        self.assertEqual(p["deducted_support"]["status"], "none")
        self.assertTrue(p["chart_allowed"])
        self.assertIsNone(p["task_notice"])  # 지금 낼 금액 = 원문 항목 합계
        self.assertEqual(p["cost_table"][1]["support_status"], "not_mentioned")
        self.assertEqual(p["support_details"][0]["payout"]["reimburse"], True)
        self.assertClean(p)

    def test_s3_reimburse_conditional_cap(self):
        p = plan_of(case_s3())
        self.assertEqual((p["mode"], p["primary"]), ("reimburse", "amount"))
        self.assertEqual(p["now_pay"]["source"], "single_item")
        self.assertEqual(p["gross_cost"]["source"], "single_item")
        self.assertEqual(self.money(p["now_pay"]), ("confirmed", 300000, "300,000원"))
        fut = p["future_support"]
        self.assertEqual((fut["status"], fut["value"]), ("range", None))
        ref = fut["items"][0]
        self.assertEqual(ref["amount_type"], "max_only")
        self.assertEqual((ref["possible"]["min"]["value"], ref["possible"]["max"]["value"]), (0, 100000))
        self.assertEqual((ref["if_met"]["min"]["value"], ref["if_met"]["max"]["value"]), (0, 100000))
        b = p["expected_burden"]
        self.assertEqual((b["status"], b["value"]), ("range", None))
        self.assertEqual((b["min"]["value"], b["max"]["value"]), (200000, 300000))
        self.assertEqual((b["if_met"]["min"]["value"], b["if_met"]["max"]["value"]), (200000, 300000))
        self.assertEqual(self.ids(p), ["now", "support:s1:p1", "after_min", "after_max"])
        self.assertEqual(p["steps"][1]["range"], {"min": 0, "max": 100000})
        self.assertTrue(p["steps"][1]["conditional"])
        self.assertFalse(p["chart_allowed"])  # 확정 금액이 아니면 그래프 없음
        self.assertEqual(p["support_totals"], {"confirmed": None, "max_possible": 100000, "conditional": [
            {"support": "s1", "if_met": {"min": 0, "max": 100000}, "possible": {"min": 0, "max": 100000}}]})
        self.assertClean(p)

    def test_s3_conditions_and_limits_are_kept(self):
        p = plan_of(case_s3())
        d = p["support_details"][0]
        self.assertEqual([c["text"] for c in d["conditions"]["payout"]], ["수료 시 지급"])
        self.assertEqual(d["payout_condition"], "conditional")
        self.assertEqual(p["support_items"][0]["conditions"]["payout"], ["수료 시 지급"])
        self.assertEqual((d["limit"]["amount_cap"]["value"], d["limit"]["status"]), (100000, "stated"))
        self.assertEqual(d["stated_amount"]["kind"], "cap")
        self.assertTrue(any(c["type"] == "conditional" and c["field"] == "supports.s1" for c in p["checks"]))
        self.assertEqual(d["actual_status"], "unknown")

    def test_s4_pre_deducted_per_item_rate(self):
        p = plan_of(case_s4())
        self.assertEqual(p["mode"], "pre_deducted")
        self.assertEqual(self.money(p["now_pay"]), ("confirmed", 50000, "50,000원"))
        self.assertEqual(self.money(p["deducted_support"]), ("confirmed", 50000, "50,000원"))
        d = p["support_details"][0]
        self.assertEqual([i["support"]["min"]["value"] for i in d["items"]], [20000, 30000])
        self.assertEqual([i["support"]["rate"] for i in d["items"]], ["50%", "50%"])
        self.assertEqual((d["rate"]["status"], d["rate"]["numerator"], d["rate"]["denominator"], d["rate"]["basis"]),
                         ("verified", 50, 100, "per_item"))
        self.assertEqual(self.ids(p), ["gross", "support:s1:p1", "support:s1:p2", "now"])
        self.assertEqual(p["steps"][1]["text"], "교재비 40,000원 × 50/100 = 교재비 실습비 지원 20,000원")
        self.assertEqual(p["steps"][2]["result"], 30000)
        self.assertTrue(p["chart_allowed"])
        self.assertClean(p)

    def test_s5_reimburse_total_cap_rate_not_split(self):
        p = plan_of(case_s5())
        d = p["support_details"][0]
        self.assertEqual(d["calc"]["status"], "total_only")
        self.assertEqual([(i["support"], i["support_status"]) for i in d["items"]],
                         [(None, "total_only"), (None, "total_only")])  # 임의 배분하지 않음
        self.assertEqual((d["amount"]["if_met"]["min"]["value"], d["amount"]["if_met"]["max"]["value"]), (0, 50000))
        self.assertEqual(self.ids(p), ["gross", "now", "support:s1", "after_min", "after_max"])
        st = p["steps"][2]
        self.assertEqual([t["ref"] for t in st["terms"]], ["p1", "p2"])
        self.assertEqual(st["range"], {"min": 0, "max": 50000})
        self.assertEqual(st["text"], "교재비 40,000원 + 실습비 60,000원 × 50/100 (최대 비율) = 교재비 실습비 지원 0원~50,000원")
        b = p["expected_burden"]
        self.assertEqual((b["status"], b["min"]["value"], b["max"]["value"]), ("range", 50000, 100000))
        self.assertEqual([r["support_status"] for r in p["cost_table"]], ["total_only", "total_only"])
        self.assertEqual([r["support"] for r in p["cost_table"]], [None, None])
        self.assertClean(p)

    def test_s6_support_only_states_no_payment(self):
        p = plan_of(case_s6(), text=NO_PAY_TEXT)
        self.assertEqual((p["mode"], p["primary"]), ("support_only", "no_payment"))
        self.assertEqual(self.money(p["now_pay"]), ("none", None, None))
        fut = p["future_support"]
        self.assertEqual((fut["status"], fut["value"], fut["label"]), ("check", None, "지원금 지급 여부는 기관 확인 필요"))
        self.assertIsNone(p["task_notice"])
        self.assertEqual(p["pay_items"], [])
        self.assertIsNone(p["support_details"][0]["amount"])
        self.assertEqual(p["support_details"][0]["stated_amount"]["value"], 300000)  # 원문 금액은 보존
        self.assertClean(p)

    def test_s6_without_no_payment_text_is_not_zero(self):
        p = plan_of(case_s6(), text="")
        self.assertEqual(p["primary"], "check_agency")  # '납부 정보 없음'을 0원으로 보지 않음
        self.assertIsNone(p["now_pay"]["value"])
        self.assertClean(p)

    def test_s7_relation_unverified(self):
        p = plan_of(case_s7())
        self.assertEqual((p["mode"], p["relation_status"], p["primary"]), ("unclear", "unverified", "check_agency"))
        now = p["now_pay"]
        self.assertEqual((now["status"], now["value"], now["source"], now["reason"]),
                         ("check", None, None, "relation_unclear"))
        tn = p["task_notice"]
        self.assertEqual((tn["type"], tn["now_pay"]["value"], tn["changes_tasks"]), ("amount_unconfirmed", None, False))
        self.assertEqual((p["cost_table"][0]["support"], p["cost_table"][0]["support_status"]), (None, "unverified"))
        d = p["support_details"][0]
        self.assertEqual((d["amount"], d["relation_status"], d["stated_amount"]["value"]), (None, "unverified", 100000))
        self.assertEqual(p["future_support"]["label"], "지원금 지급 여부는 기관 확인 필요")
        self.assertEqual((p["steps"], p["chart_allowed"]), ([], False))
        self.assertTrue(any(c["field"] == "mode" and c["type"] == "unverified" for c in p["checks"]))
        self.assertClean(p)

    def test_s9_conditional_support_not_pre_deducted(self):
        p = plan_of(case_s9())
        self.assertEqual(p["mode"], "pre_deducted")
        now = p["now_pay"]
        self.assertEqual((now["status"], now["value"], now["reason"]), ("check", None, "support_conditional"))
        ded = p["deducted_support"]
        self.assertEqual((ded["status"], ded["value"], ded["items"]), ("check", None, []))
        d = p["support_details"][0]
        self.assertEqual(d["amount"]["amount_type"], "conditional_expected")
        self.assertEqual((d["amount"]["possible"]["min"]["value"], d["amount"]["possible"]["max"]["value"]), (0, 100000))
        self.assertEqual((d["amount"]["if_met"]["min"]["value"], d["amount"]["if_met"]["max"]["value"]),
                         (100000, 100000))
        self.assertEqual((p["steps"], p["chart_allowed"], p["primary"]), ([], False, "check_agency"))
        self.assertTrue(any(c["field"] == "now_pay" and c["type"] == "conditional" for c in p["checks"]))
        self.assertEqual(p["task_notice"]["type"], "amount_unconfirmed")
        self.assertClean(p)

    def test_s10_two_refunds_success(self):
        p = plan_of(case_s10())
        self.assertEqual(self.ids(p), ["gross", "now", "support:s1:p1", "support:s2:p2", "after"])
        self.assertEqual(self.money(p["future_support"]), ("confirmed", 120000, "120,000원"))
        self.assertEqual(self.money(p["expected_burden"]), ("confirmed", 130000, "130,000원"))
        self.assertClean(p)

    def test_two_deduct_success(self):
        p = plan_of(case_two_deduct())
        self.assertEqual(self.money(p["now_pay"]), ("confirmed", 130000, "130,000원"))
        self.assertEqual(self.ids(p), ["gross", "support:s1:p1", "support:s2:p2", "now"])
        self.assertClean(p)

    def test_all_normal_plans_pass_shape_check(self):
        """정상적인 지원금 분석 결과가 형식 검사에서 잘못 차단되지 않음 (저장 전후 모두)"""
        for fn in ALL_NORMAL_CASES:
            with self.subTest(case=fn.__name__):
                self.assertClean(plan_of(fn()))
        self.assertClean(plan_of(case_s2(stated_burden_140k())))
        self.assertClean(plan_of(case_s6(), text=NO_PAY_TEXT))

    def test_no_actual_status_and_no_float_anywhere(self):
        for fn in ALL_NORMAL_CASES:
            with self.subTest(case=fn.__name__):
                p = plan_of(fn())
                self.assertEqual(p["actual_status"], "unknown")
                for x in walk(p):
                    self.assertNotIsInstance(x, float)
                    if isinstance(x, dict) and "actual_status" in x:
                        self.assertEqual(x["actual_status"], "unknown")

    def test_plan_has_28_keys(self):
        """기존 24칸 + 신규 4칸 (칸 이름은 코드와 따로 적어 비교 — 기존 24칸의 상대 순서도 유지)"""
        old_24 = ("version", "analyzed_on", "source_hash", "mode", "primary", "relation_status", "pay_items",
                  "support_items", "support_details", "document_recipients", "cost_table", "support_totals",
                  "gross_cost", "stated_candidates", "now_pay", "deducted_support", "future_support",
                  "expected_burden", "steps", "mismatch", "chart_allowed", "checks", "task_notice", "actual_status")
        new_4 = ("conditional_pay", "stated_pay", "later_support", "notices")
        self.assertEqual(len(set(old_24 + new_4)), 28)
        p = plan_of(case_s1())
        self.assertEqual(len(p), 28)
        self.assertEqual(sorted(p), sorted(old_24 + new_4))
        self.assertEqual(sorted(mp._PLAN_KEYS), sorted(old_24 + new_4))
        self.assertEqual([k for k in p if k in old_24], list(old_24))  # 기존 칸의 상대 순서


# ==========================================
# A-2. 3단위 항목별 지원금 계산 (지원 비율·대상·제외·조건·한도)
# ==========================================
class ItemSupportCalcTests(Base):
    def calc_one(self, *pays_, **kw):
        sup = support("s1", "수강료 지원금", 10, list(pays_), **kw)
        return mp.item_supports(rel_of(list(pays_), [sup]))

    def test_per_item_rate_rows(self):
        calc = mp.item_supports(case_s4()[0])
        r = calc["supports"][0]
        self.assertEqual(r["status"], "itemized")
        self.assertEqual([(x["cost"], x["min"], x["max"]) for x in r["rows"]], [("p1", 20000, 20000), ("p2", 30000, 30000)])
        self.assertTrue(calc["plan_ready"])
        self.assertEqual(calc["support_totals"]["confirmed"], 50000)

    def test_rate_rounding_is_not_calculated(self):
        p1 = pay("p1", "교재비", 55555, 1)
        calc = self.calc_one(p1, source="rate", rate=("12.5", 125, 1000, "fixed", "single"))
        r = calc["supports"][0]
        self.assertEqual((r["status"], r["reason"], r["min"], r["max"]), ("unverified", "rounding", None, None))
        self.assertFalse(calc["plan_ready"])
        self.assertTrue(any(c["type"] == "rounding" for c in calc["checks"]))
        self.assertEqual(mp.usable_supports(calc), [])

    def test_fixed_amount_over_cost(self):
        calc = self.calc_one(pay("p1", "수강료", 300000, 1), amount=400000)
        self.assertEqual(calc["supports"][0]["reason"], "over")
        self.assertTrue(any(c["type"] == "over" for c in calc["checks"]))
        self.assertEqual(calc["support_totals"], {"confirmed": None, "conditional": [], "max_possible": None})

    def test_cap_over_cost_without_limit_basis(self):
        calc = self.calc_one(pay("p1", "수강료", 300000, 1), amount=400000, kind="cap")
        self.assertEqual((calc["supports"][0]["status"], calc["supports"][0]["reason"]), ("unverified", "cap_over_cost"))
        self.assertFalse(calc["plan_ready"])

    def test_cap_over_cost_with_limit_basis(self):
        calc = self.calc_one(pay("p1", "수강료", 300000, 1), amount=400000, kind="cap", cost_limit=True)
        r = calc["supports"][0]
        self.assertEqual((r["status"], r["min"], r["max"], r["amount_type"]), ("itemized", 0, 300000, "max_only"))
        self.assertEqual(r["rows"][0]["cost_limit_evidence"], ["실제 납부한 금액까지"])

    def test_full_support(self):
        calc = self.calc_one(pay("p1", "수강료", 300000, 1), source="full", full=True)
        r = calc["supports"][0]
        self.assertEqual((r["scope"], r["min"], r["max"], r["amount_type"]), ("full", 300000, 300000, "confirmed_basis"))

    def test_relation_unverified_keeps_stated_amount(self):
        calc = self.calc_one(pay("p1", "수강료", 300000, 1), amount=100000, verified=False)
        r = calc["supports"][0]
        self.assertEqual((r["status"], r["reason"]), ("unverified", "relation_unverified"))
        self.assertEqual((r["stated_amount"], r["amount_text"]), (100000, "100,000원"))
        self.assertEqual((r["min"], r["max"], r["possible"], r["usable"]), (None, None, None, False))
        self.assertEqual(r["actual_status"], "unknown")
        self.assertEqual(calc["costs"][0]["status"], "unclear")

    def test_conditional_expected_min_zero(self):
        calc = self.calc_one(pay("p1", "수강료", 300000, 1), amount=100000, conditional=True)
        r = calc["supports"][0]
        self.assertEqual((r["amount_type"], r["min"], r["max"]), ("conditional_expected", 100000, 100000))
        self.assertEqual(r["possible"], {"min": 0, "max": 100000})
        self.assertEqual((calc["support_totals"]["confirmed"], calc["support_totals"]["max_possible"]), (None, 100000))

    def test_two_conditional_supports_not_summed(self):
        p1, p2 = pay("p1", "수강료", 300000, 1), pay("p2", "교재비", 50000, 2)
        s1 = support("s1", "수강료 지원금", 10, [p1], amount=100000, conditional=True)
        s2 = support("s2", "교재비 지원금", 11, [p2], amount=20000, conditional=True)
        calc = mp.item_supports(rel_of([p1, p2], [s1, s2]))
        t = calc["support_totals"]
        self.assertTrue(calc["plan_ready"])
        self.assertEqual((t["confirmed"], t["max_possible"]), (None, None))
        self.assertEqual([c["support"] for c in t["conditional"]], ["s1", "s2"])

    def test_overlapping_supports_block_plan(self):
        p1 = pay("p1", "수강료", 300000, 1)
        s1 = support("s1", "수강료 지원금", 10, [p1], amount=100000)
        s2 = support("s2", "수강료 지원금", 11, [p1], amount=100000)
        s1["overlaps"], s2["overlaps"] = ["s2"], ["s1"]
        calc = mp.item_supports(rel_of([p1], [s1, s2]))
        self.assertEqual([(r["status"], r["reason"]) for r in calc["supports"]], [("unclear", "overlap")] * 2)
        self.assertFalse(calc["plan_ready"])
        self.assertEqual(calc["costs"][0]["status"], "unclear")
        self.assertEqual(mp.usable_supports(calc), [])

    def test_rate_scope_mismatch(self):
        calc = self.calc_one(pay("p1", "교재비", 40000, 1), source="rate", rate=("50", 50, 100, "fixed", "per_item"))
        self.assertEqual(calc["supports"][0]["reason"], "rate_scope")

    def test_excluded_and_not_mentioned_costs(self):
        calc = mp.item_supports(case_s1()[0])
        self.assertEqual([c["status"] for c in calc["costs"]], ["supported", "excluded"])
        calc2 = mp.item_supports(case_s2()[0])
        self.assertEqual([c["status"] for c in calc2["costs"]], ["supported", "not_mentioned"])

    def test_valid_rate_rejects_bool_float_and_text_mismatch(self):
        base = {"text": "50%", "value": "50", "numerator": 50, "denominator": 100, "kind": "fixed",
                "basis": "single", "targets": ["교재비"], "evidence": "- 교재비 50%"}
        self.assertTrue(mp._valid_rate(base))
        for k, v in (("numerator", True), ("numerator", 50.0), ("text", "5%"), ("denominator", 99)):
            with self.subTest(field=k, value=v):
                self.assertFalse(mp._valid_rate(dict(base, **{k: v})))

    def test_rate_amount_exact_only(self):
        r = {"numerator": 125, "denominator": 1000}
        self.assertEqual(mp._rate_amount(100000, r), 12500)
        self.assertIsNone(mp._rate_amount(55555, r))  # 반올림하지 않음
        self.assertIsNone(mp._rate_amount(-1, r))
        self.assertIsNone(mp._rate_amount(True, r))

    def test_stated_conflict(self):
        self.assertEqual(mp.stated_conflict({"amount": 290000}, 300000),
                         {"stated": 290000, "computed": 300000, "diff": -10000})
        self.assertIsNone(mp.stated_conflict({"amount": 300000}, 300000))
        self.assertIsNone(mp.stated_conflict({"amount": True}, 1))


# ==========================================
# A-3. 계산 과정 재검증 실패(failed)·재검증하지 못함(unchecked)과 독립 정보 유지
# ==========================================
class StepFailureTests(Base):
    def test_first_refund_fails_rest_unchecked(self):
        p = plan_of(case_s10(), fail_support_steps("s1"))
        self.assertEqual(self.money(p["now_pay"]), ("confirmed", 250000, "250,000원"))  # 독립 검증된 현재 납부액 유지
        self.assertEqual(self.ids(p), ["gross", "now"])
        fut, b = p["future_support"], p["expected_burden"]
        self.assertEqual((fut["status"], fut["value"], fut["items"]), ("check", None, []))
        self.assertEqual((b["status"], b["value"], b["min"], b["max"]), ("check", None, None, None))
        self.assertEqual((p["support_totals"]["confirmed"], p["support_totals"]["max_possible"]), (None, None))
        d1, d2 = p["support_details"]
        self.assertEqual((d1["amount_status"], d2["amount_status"]), ("steps_unverified", "steps_unchecked"))
        self.assertEqual((d1["amount"], d2["amount"]), (None, None))
        self.assertIn("steps_unverified", d1["checks"])
        self.assertIn("steps_unchecked", d2["checks"])
        # 원문 금액·대상·지급 방식·근거는 유지
        self.assertEqual((d1["stated_amount"]["value"], d2["stated_amount"]["value"]), (100000, 20000))
        self.assertEqual([i["cost"] for i in d1["items"] if i["role"] == "target"], ["p1"])
        self.assertEqual(d1["payout"]["method"]["value"], "reimburse")
        self.assertEqual(d1["evidence"][0]["text"], "- 수강료 지원금: 100,000원")
        self.assertEqual(d1["relation_status"], "verified")
        self.assertEqual([r["support"] for r in p["cost_table"]], [None, None])
        self.assertEqual([r["support_status"] for r in p["cost_table"]], ["unverified", "unverified"])
        self.assertEqual([s["amount_status"] for s in p["support_items"]], ["steps_unverified", "steps_unchecked"])
        self.assertEqual(p["gross_cost"]["value"], 250000)
        self.assertFalse(p["chart_allowed"])
        self.assertClean(p)

    def test_gross_step_failure_marks_refunds_unchecked(self):
        p = plan_of(case_s10(), fail_step("gross"))
        now = p["now_pay"]
        self.assertEqual((now["status"], now["value"], now["reason"]), ("check", None, "steps_unverified"))
        self.assertEqual([d["amount_status"] for d in p["support_details"]], ["steps_unchecked", "steps_unchecked"])
        self.assertEqual(p["primary"], "check_agency")
        self.assertEqual(p["task_notice"]["type"], "amount_unconfirmed")
        self.assertEqual((p["steps"], p["future_support"]["status"]), ([], "check"))
        self.assertEqual(p["gross_cost"]["status"], "confirmed")  # 전체 비용 자체(4단위 결과)는 유지
        self.assertClean(p)

    def test_now_step_failure_pre_deducted(self):
        p = plan_of(case_s1(), fail_step("now"))
        self.assertEqual(p["support_details"][0]["amount_status"], "steps_unverified")
        self.assertEqual((p["now_pay"]["status"], p["now_pay"]["value"]), ("check", None))
        ded = p["deducted_support"]
        self.assertEqual((ded["status"], ded["value"], ded["items"]), ("check", None, []))
        self.assertEqual((p["steps"], p["chart_allowed"]), ([], False))
        self.assertEqual((p["cost_table"][0]["support"], p["cost_table"][0]["support_status"]), (None, "unverified"))
        self.assertIsNone(p["support_totals"]["confirmed"])
        self.assertClean(p)

    def test_gross_step_failure_pre_deducted_is_unchecked(self):
        p = plan_of(case_s1(), fail_step("gross"))
        self.assertEqual(p["support_details"][0]["amount_status"], "steps_unchecked")
        self.assertNotEqual(p["support_details"][0]["amount_status"], "usable")
        self.assertClean(p)

    def test_after_step_failure_keeps_now(self):
        p = plan_of(case_s2(), fail_step("after"))
        self.assertEqual(self.money(p["now_pay"]), ("confirmed", 250000, "250,000원"))
        self.assertEqual(self.ids(p), ["gross", "now"])
        self.assertEqual(p["expected_burden"]["status"], "check")
        self.assertEqual((p["future_support"]["status"], p["future_support"]["items"]), ("check", []))
        self.assertEqual(p["support_details"][0]["amount_status"], "steps_unverified")
        self.assertClean(p)

    def test_first_deduct_support_fails(self):
        p = plan_of(case_two_deduct(), fail_support_steps("s1"))
        self.assertEqual([d["amount_status"] for d in p["support_details"]], ["steps_unverified", "steps_unchecked"])
        self.assertEqual((p["now_pay"]["status"], p["deducted_support"]["status"]), ("check", "check"))
        self.assertClean(p)

    def _direct(self, *patches, now_value=130000):
        rel, basis = case_two_deduct()
        calc = mp.item_supports(rel)
        usable = mp.usable_supports(calc)
        burden = {"status": "none", "value": None, "amount": None, "min": None, "max": None, "if_met": None}
        with contextlib.ExitStack() as st:
            for p in patches:
                st.enter_context(p)
            return mp._plan_steps("pre_deducted", basis["gross_cost"], now_value, usable, [], burden, rel)

    def test_plan_steps_direct_success(self):
        out = self._direct()
        self.assertEqual((out["now_ok"], out["failed"], out["unchecked"]), (True, [], []))
        self.assertEqual([s["id"] for s in out["steps"]], ["gross", "support:s1:p1", "support:s2:p2", "now"])

    def test_plan_steps_direct_first_fails(self):
        out = self._direct(fail_support_steps("s1"))
        self.assertEqual((out["steps"], out["now_ok"]), ([], False))
        self.assertEqual((out["failed"], out["unchecked"]), (["s1"], ["s2"]))

    def test_plan_steps_direct_gross_fails_all_unchecked(self):
        out = self._direct(fail_step("gross"))
        self.assertEqual((out["failed"], out["unchecked"]), ([], ["s1", "s2"]))

    def test_plan_steps_direct_now_mismatch_all_failed(self):
        out = self._direct(now_value=129999)
        self.assertEqual((out["failed"], out["unchecked"], out["now_ok"]), (["s1", "s2"], [], False))


# ==========================================
# A-4. 원문 금액 충돌 (mismatch)
# ==========================================
class MismatchTests(Base):
    def test_stated_now_mismatch(self):
        p = plan_of(case_s11())
        self.assertEqual(p["mode"], "pay_only")
        now = p["now_pay"]
        self.assertEqual((now["status"], now["value"], now["reason"]), ("check", None, "mismatch"))
        m = p["mismatch"][0]
        self.assertEqual((m["kind"], m["target"], m["stated"], m["computed"], m["diff"]),
                         ("now", "now_pay", 290000, 300000, -10000))
        self.assertEqual((p["steps"], p["chart_allowed"], p["primary"]), ([], False, "check_agency"))
        self.assertEqual(p["task_notice"]["type"], "amount_unconfirmed")
        self.assertTrue(any(c["type"] == "mismatch" for c in p["checks"]))
        self.assertClean(p)

    def test_stated_burden_mismatch_keeps_independent_now(self):
        p = plan_of(case_s2(stated_burden_140k()))
        self.assertEqual(self.money(p["now_pay"]), ("confirmed", 250000, "250,000원"))
        m = p["mismatch"][0]
        self.assertEqual((m["kind"], m["target"], m["diff"]), ("burden", "expected_burden", -10000))
        self.assertEqual(p["steps"], [])
        self.assertEqual((p["future_support"]["status"], p["expected_burden"]["status"]), ("check", "check"))
        self.assertIsNone(p["expected_burden"]["value"])
        self.assertFalse(p["chart_allowed"])
        self.assertClean(p)


# ==========================================
# B-1. 형식 검사: 최상위 칸·자료형
# ==========================================
class ShapeTopLevelTests(Base):
    def test_not_dict(self):
        self.assertEqual(mp.money_plan_shape_errors([]), ["type:plan"])

    def test_missing_and_extra_keys(self):
        p = stored(case_s1)
        del p["steps"]
        self.assertEqual(self.errs(p), ["missing:steps"])
        p = stored(case_s1)
        p["주민등록번호"] = "900101"
        self.assertEqual(self.errs(p), ["extra_keys"])  # 키 이름을 기록하지 않음

    def test_top_level_values(self):
        cases = (("version", True), ("version", 0), ("analyzed_on", "2026/12/07"), ("analyzed_on", "2026-02-30"),
                 ("source_hash", "A" * 64), ("source_hash", "abc"), ("actual_status", "paid"),
                 ("chart_allowed", 1), ("mode", "other"), ("relation_status", None), ("primary", "x"))
        for key, value in cases:
            with self.subTest(key=key, value=value):
                p = stored(case_s1)
                p[key] = value
                self.assertErr(p, f"type:{key}")

    def test_list_and_dict_types(self):
        p = stored(case_s1)
        p["steps"] = {}
        self.assertErr(p, "type:steps")
        p = stored(case_s1)
        p["now_pay"] = []
        self.assertErr(p, "type:now_pay")


# ==========================================
# B-2. 형식 검사: 금액 자료형·표시 문자열·범위 구조
# ==========================================
class ShapeAmountTests(Base):
    def test_amount_type_errors(self):
        for value in (250000.0, True, -1, "250000"):
            with self.subTest(value=value):
                p = stored(case_s1)
                p["now_pay"]["value"] = value
                self.assertErr(p, "type:plan.now_pay.value")

    def test_value_and_text_mismatch(self):
        p = stored(case_s1)
        p["now_pay"]["amount"] = "250,001원"
        self.assertErr(p, "money:plan.now_pay.value")

    def test_nested_bad_types(self):
        p = stored(case_s1)
        p["support_details"][0]["items"][0]["support"]["max"]["value"] = 100000.0
        self.assertErr(p, "type:plan.support_details[0].items[0].support.max.value")

    def test_walk_ranges(self):
        bad = ({"min": {"value": -10, "amount": "x"}, "max": {"value": -1, "amount": "y"}},
               {"min": True, "max": True}, {"min": 1}, {"max": 1},
               {"min": {"value": 1}, "max": {"value": 2, "amount": "2원"}},
               {"min": {"value": None, "amount": None}, "max": {"value": None, "amount": None}},
               {"min": None, "max": 5}, {"min": 5, "max": None}, {"min": 5, "max": 3})
        for obj in bad:
            with self.subTest(obj=obj):
                errs = []
                mp._shape_walk(obj, "plan", errs)
                self.assertIn("range:plan", errs)
        errs = []
        mp._shape_walk({"min": None, "max": None}, "plan", errs)  # 범위가 없는 칸은 허용
        self.assertEqual(errs, [])
        errs = []
        mp._shape_walk({"min": {"value": 0, "amount": "0원"}, "max": {"value": 5, "amount": "5원"}}, "plan", errs)
        self.assertEqual(errs, [])

    def test_walk_float_and_unknown_key(self):
        errs = []
        mp._shape_walk({"per_person": 1.5, "홍길동 900101": 2.5}, "plan", errs)
        self.assertEqual(errs, ["float:plan.per_person", "float:plan.?"])
        p = stored(case_s1)
        p["pay_items"][0]["주민번호"] = 1.5
        self.assertErr(p, "float:plan.pay_items[0].?")

    def test_nested_actual_status(self):
        p = stored(case_s1)
        p["support_details"][0]["actual_status"] = "paid"
        self.assertErr(p, "actual_status:plan.support_details[0]")

    def test_burden_range_errors(self):
        p = stored(case_s3)
        set_money(p["expected_burden"]["min"], 310000)  # 최소 > 최대
        self.assertErr(p, "range:plan.expected_burden")
        p = stored(case_s3)
        im = p["expected_burden"]["if_met"]
        im["min"], im["max"] = im["max"], im["min"]
        self.assertErr(p, "range:plan.expected_burden.if_met")


# ==========================================
# B-3. 형식 검사: 금액 관계 (개별 금액 조작)
# ==========================================
class PlanRuleTamperTests(Base):
    def test_now_pay_changed(self):
        p = stored(case_s1)
        set_money(p["now_pay"], 240000)
        self.assertErr(p, "relation:now_pay")

    def test_deducted_changed(self):
        p = stored(case_s1)
        set_money(p["deducted_support"], 90000)
        self.assertErr(p, "relation:deducted_support")

    def test_burden_changed(self):
        p = stored(case_s2)
        set_money(p["expected_burden"], 140000)
        self.assertErr(p, "sum:expected_burden")

    def test_gross_item_differs_from_pay(self):
        p = stored(case_s1)
        p["gross_cost"]["items"][0]["amount"] = 300001
        self.assertErr(p, "item:gross_cost")

    def test_support_totals_off_by_one(self):
        p = stored(case_s1)
        p["support_totals"]["confirmed"] = 100001
        self.assertErr(p, "sum:support_totals")

    def test_value_without_confirmed(self):
        p = stored(case_s11)
        set_money(p["now_pay"], 300000)
        self.assertErr(p, "value_without_confirmed:now_pay")

    def test_primary_rules(self):
        p = stored(case_s1)
        p["primary"] = "check_agency"
        self.assertErr(p, "primary:amount")
        p = stored(case_s1)
        p["primary"] = None
        self.assertErr(p, "primary:none")
        p = mp._as_stored(plan_of(case_s6(), text=NO_PAY_TEXT))
        p["primary"] = "items_only"
        self.assertErr(p, "primary:mode")

    def test_relation_not_verified_in_calculated_mode(self):
        p = stored(case_s1)
        p["relation_status"] = "partial"
        self.assertErr(p, "relation:mode")

    def test_steps_not_allowed_when_now_unconfirmed(self):
        p = stored(case_s1)
        p["now_pay"].update(status="check", value=None, amount=None, source=None)
        self.assertErr(p, "steps:not_allowed")

    def test_chart_rules(self):
        p = stored(case_s11)
        p["chart_allowed"] = True
        out = self.assertErr(p, "chart_allowed")
        self.assertIn("mismatch:dependent", out)
        p = stored(case_s10, fail_support_steps("s1"))
        p["chart_allowed"] = True
        self.assertErr(p, "chart_allowed")

    def test_support_items_changed(self):
        p = stored(case_s1)
        p["support_items"][0]["method"] = "reimburse"
        self.assertErr(p, "support_items")

    def test_excluded_item_given_support(self):
        p = stored(case_s1)
        items = p["support_details"][0]["items"]
        items[1]["support"] = copy.deepcopy(items[0]["support"])
        self.assertErr(p, "item:support_details[0].items[1]")

    def test_item_support_over_cost(self):
        p = stored(case_s1)
        set_money(p["support_details"][0]["items"][0]["support"]["max"], 400000)
        self.assertErr(p, "item:support_details[0].items[0]")

    def test_failed_support_given_amount(self):
        p = stored(case_s10, fail_support_steps("s1"))
        p["support_details"][0]["amount"] = copy.deepcopy(stored(case_s2)["support_details"][0]["amount"])
        self.assertErr(p, "amount_status:support_details[0]")

    def test_cost_table_support_on_unverified(self):
        p = stored(case_s10, fail_support_steps("s1"))
        row = p["cost_table"][0]
        row["support"] = copy.deepcopy(stored(case_s2)["cost_table"][0]["support"])
        row["support_status"] = "supported"
        self.assertErr(p, "support:cost_table[0]")

    def test_task_notice_changes_tasks(self):
        p = stored(case_s1)
        p["task_notice"]["changes_tasks"] = True
        self.assertErr(p, "task_notice")

    def test_mismatch_diff_wrong(self):
        p = stored(case_s11)
        p["mismatch"][0]["diff"] = -1
        self.assertErr(p, "diff:mismatch")


# ==========================================
# B-4. 형식 검사: 계산 단계 (항목 금액·설명 문장·누락)
# ==========================================
class StepTamperTests(Base):
    def test_gross_terms_tampered_and_regenerated(self):
        """40,000/60,000 → 10,000/90,000: 합계·설명 문장이 맞게 다시 만들어져도 항목 금액 조작으로 차단"""
        p = stored(case_s4)
        t = p["steps"][0]["terms"]
        set_money(t[0], 10000)
        set_money(t[1], 90000)
        regen_step(p, 0)
        out = self.assertErr(p, "ref:steps[0]")
        self.assertNotIn("result:steps[0]", out)

    def test_subtract_term_tampered(self):
        p = stored(case_s1)
        set_money(p["steps"][2]["terms"][1], 90000)
        regen_step(p, 2)
        self.assertErr(p, "ref:steps[2]")

    def test_gross_term_in_now_step_tampered(self):
        p = stored(case_s1)
        set_money(p["steps"][2]["terms"][0], 340000)
        regen_step(p, 2)
        self.assertErr(p, "ref:steps[2]")

    def test_after_min_term_tampered(self):
        p = stored(case_s3)
        set_money(p["steps"][2]["terms"][1], 90000)
        regen_step(p, 2, conditional=True)
        self.assertErr(p, "ref:steps[2]")

    def test_step_text_tampered(self):
        p = stored(case_s1)
        p["steps"][0]["text"] = "임의 설명"
        self.assertErr(p, "result:steps[0]")
        p = stored(case_s1)
        p["steps"][1]["text"] = "임의 설명"
        self.assertErr(p, "support:steps[1]")

    def test_step_structure(self):
        p = stored(case_s1)
        p["steps"][0]["terms"][1]["op"] = "multiply"
        self.assertErr(p, "terms:steps[0]")
        p = stored(case_s1)
        p["steps"][0]["terms"][0]["op"] = "subtract"
        self.assertErr(p, "terms:steps[0]")

    def test_support_step_deleted(self):
        p = stored(case_s1)
        del p["steps"][1]
        self.assertErr(p, "steps:missing")

    def test_step_result_changed(self):
        p = stored(case_s1)
        p["steps"][2].update(result=240000, amount="240,000원")
        self.assertErr(p, "result:steps[2]")


class SupportStepTamperTests(Base):
    def test_support_term_amount_tampered(self):
        p = stored(case_s4)
        st = p["steps"][1]
        set_money(st["terms"][0], 10000)
        regen_support_step(st, 5000, 5000)
        out = self.assertErr(p, "ref:steps[1]")
        self.assertIn("support:steps[1]", out)

    def test_rate_numerator_changed(self):
        p = stored(case_s4)
        st = p["steps"][1]
        st["calc"]["rate"]["numerator"] = 60
        regen_support_step(st, 24000, 24000)
        self.assertErr(p, "support:steps[1]")

    def test_rate_kind_changed(self):
        p = stored(case_s4)
        st = p["steps"][1]
        st["calc"]["rate"]["kind"] = "cap"
        regen_support_step(st, 0, 20000)
        self.assertErr(p, "support:steps[1]")

    def test_scope_changed(self):
        p = stored(case_s1)
        st = p["steps"][1]
        st["calc"].update(scope="full", value=None)
        regen_support_step(st, 300000, 300000)
        self.assertErr(p, "support:steps[1]")

    def test_cost_limited_changed(self):
        p = stored(case_s1)
        p["steps"][1]["calc"]["cost_limited"] = True
        self.assertErr(p, "support:steps[1]")

    def test_cost_swapped_in_step_id(self):
        p = stored(case_s4)
        p["steps"][1]["id"] = "support:s1:p2"
        self.assertErr(p, "support:steps[1]")

    def test_range_added_to_fixed_step(self):
        p = stored(case_s1)
        p["steps"][1]["range"] = {"min": 100000, "max": 100000}
        self.assertErr(p, "support:steps[1]")

    def test_conditional_and_label_changed(self):
        p = stored(case_s1)
        p["steps"][1]["conditional"] = True
        self.assertErr(p, "support:steps[1]")
        p = stored(case_s1)
        p["steps"][1]["label"] = "다른 지원금"
        self.assertErr(p, "support:steps[1]")

    def test_total_only_split_into_items(self):
        """전체 기준 지원금을 항목별 단계로 나누면 차단"""
        p = stored(case_s5)
        p["steps"][2]["id"] = "support:s1:p1"
        self.assertErr(p, "support:steps[2]")


# ==========================================
# B-5. 형식 검사: 필수 칸·구조 오류
# ==========================================
class SchemaTests(Base):
    def test_missing_nested_field(self):
        p = stored(case_s1)
        del p["now_pay"]["blocks"]
        self.assertErr(p, "missing:plan.now_pay.blocks")

    def test_wrong_nested_type(self):
        p = stored(case_s1)
        p["support_details"][0]["calc"] = []
        self.assertErr(p, "type:plan.support_details[0].calc")

    def test_missing_term_ref(self):
        p = stored(case_s1)
        del p["steps"][0]["terms"][0]["ref"]
        self.assertErr(p, "missing:plan.steps[0].terms[0].ref")

    def test_deep_nesting_is_structure_error(self):
        p = stored(case_s1)
        nested = []
        for _ in range(5000):
            nested = [nested]
        p["pay_items"][0]["conditions"] = nested
        self.assertIn("structure", mp.money_plan_shape_errors(p))


# ==========================================
# C. 원문 재검증 (가상 서류 원문으로 실제 재분석 — 모의 객체 없음)
# ==========================================
class ReverifyTests(Base):
    def setUp(self):
        self.plan = mp.build_money_plan(TEXT_D, TODAY)
        self.saved = mp._as_stored(self.plan)

    def verify(self, plan=None, text=TEXT_D, day=TODAY):
        res = mp.verify_money_plan({"money_plan": self.saved if plan is None else plan}, text, day)
        for r in res["reasons"]:
            self.assertRegex(r, CODE_RE)
        self.assertLessEqual(len(res["reasons"]), 20)
        return res

    def test_text_d_plan(self):
        p = self.plan
        self.assertEqual((p["mode"], p["primary"], p["relation_status"]), ("pay_only", "amount", "not_needed"))
        self.assertEqual(self.money(p["now_pay"]), ("confirmed", 520000, "520,000원"))
        self.assertEqual(p["now_pay"]["source"], "items_sum")
        self.assertEqual(self.ids(p), ["gross"])
        self.assertIsNone(p["task_notice"])
        self.assertClean(p)
        self.assertEqual(rules.payment_total(TEXT_D, TODAY)["amount"], "520,000원")  # 기존 결과 유지

    def test_verified_and_safe_plan(self):
        self.assertEqual(self.verify(), {"status": "verified", "reasons": []})
        self.assertEqual(self.verify(day="2026-12-07")["status"], "verified")
        safe = mp.safe_money_plan({"money_plan": self.saved}, TEXT_D, TODAY)
        self.assertEqual(safe, self.saved)
        self.assertIsNot(safe, self.saved)  # 저장된 객체를 그대로 넘기지 않음

    def test_unavailable(self):
        self.assertEqual(mp.verify_money_plan({}, TEXT_D, TODAY), {"status": "unavailable", "reasons": ["no_plan"]})
        self.assertEqual(mp.verify_money_plan(None, TEXT_D, TODAY)["reasons"], ["no_plan"])
        self.assertEqual(self.verify(text="")["reasons"], ["no_text"])
        self.assertEqual(self.verify(text=None)["reasons"], ["no_text"])
        self.assertEqual(self.verify(day=None)["reasons"], ["no_trusted_date"])
        self.assertEqual(self.verify(day=datetime(2026, 12, 7, 9, 0))["reasons"], ["no_trusted_date"])
        self.assertEqual(self.verify(day="2026/12/07")["reasons"], ["no_trusted_date"])
        p = copy.deepcopy(self.saved)
        p["version"] = 2
        self.assertEqual(self.verify(p), {"status": "unavailable", "reasons": ["version"]})

    def test_mismatch_date_and_text(self):
        self.assertEqual(self.verify(day=TODAY + timedelta(days=1)), {"status": "mismatch", "reasons": ["analyzed_on"]})
        self.assertEqual(self.verify(text=TEXT_D + "\n- 교재비 10,000원"),
                         {"status": "mismatch", "reasons": ["source_hash"]})

    def test_shape_valid_tamper_is_not_verified(self):
        """형식이 정상이어도 원문 재분석 결과와 다르면 verified가 아님"""
        p = copy.deepcopy(self.saved)
        set_money(p["cost_table"][0]["cost_amount"], 30000)
        self.assertEqual(self.errs(p), [])
        res = self.verify(p)
        self.assertEqual(res["status"], "mismatch")
        self.assertTrue(res["reasons"][0].startswith("diff:plan.cost_table[0]"))
        self.assertIsNone(mp.safe_money_plan({"money_plan": p}, TEXT_D, TODAY))

    def test_type_only_change_is_mismatch(self):
        p = copy.deepcopy(self.saved)
        p["pay_items"][0]["per_person"] = int(p["pay_items"][0]["per_person"])  # False → 0
        self.assertEqual(self.verify(p), {"status": "mismatch", "reasons": ["diff:plan.pay_items[0].per_person"]})

    def test_label_text_change_is_mismatch(self):
        p = copy.deepcopy(self.saved)
        p["gross_cost"]["label"] = "임의 문구"
        self.assertEqual(self.verify(p), {"status": "mismatch", "reasons": ["diff:plan.gross_cost.label"]})

    def test_invalid(self):
        p = copy.deepcopy(self.saved)
        p["now_pay"]["value"] = 520000.0
        self.assertEqual(self.verify(p)["status"], "invalid")
        p = copy.deepcopy(self.saved)
        del p["mode"]
        self.assertEqual(self.verify(p), {"status": "invalid", "reasons": ["missing:mode"]})
        self.assertIsNone(mp.safe_money_plan({"money_plan": p}, TEXT_D, TODAY))

    def test_rebuild_error_is_logged_without_sensitive_text(self):
        boom = ValueError("수강료 300,000원 홍길동 900101-1234567")
        with mock.patch.object(mp, "build_money_plan", side_effect=boom), \
                self.assertLogs("lifedoc", level="WARNING") as cm:
            res = self.verify()
            safe = mp.safe_money_plan({"money_plan": self.saved}, TEXT_D, TODAY)
        self.assertEqual(res, {"status": "error", "reasons": ["rebuild"]})
        self.assertIsNone(safe)
        log = "\n".join(cm.output)
        for word in ("수강료", "300,000", "홍길동", "900101"):
            self.assertNotIn(word, log)

    def test_rebuild_shape_error(self):
        with mock.patch.object(mp, "build_money_plan", return_value={"bad": 1}):
            self.assertEqual(self.verify(), {"status": "error", "reasons": ["rebuild_shape"]})

    def test_internal_error(self):
        with mock.patch.object(mp, "_verify", side_effect=RuntimeError("홍길동")), \
                self.assertLogs("lifedoc", level="WARNING") as cm:
            res = mp.verify_money_plan({"money_plan": self.saved}, TEXT_D, TODAY)
            safe = mp.safe_money_plan({"money_plan": self.saved}, TEXT_D, TODAY)
        self.assertEqual((res, safe), ({"status": "error", "reasons": ["internal"]}, None))
        self.assertNotIn("홍길동", "\n".join(cm.output))

    def test_strict_diff_paths(self):
        self.assertIsNone(mp._strict_diff({"value": 1}, {"value": 1}))
        self.assertEqual(mp._strict_diff({"value": 1}, {"value": 1.0}), "plan.value")
        self.assertEqual(mp._strict_diff(True, 1), "plan")
        self.assertEqual(mp._strict_diff({"홍길동": 1}, {"홍길동": 2}), "plan.?")  # 키의 개인정보를 기록하지 않음


# ==========================================
# D. 가상 서류 묶음 공통 불변 조건 (모의 객체 없음)
# ==========================================
class CorpusInvariantTests(Base):
    def test_every_document(self):
        for name, text in CORPUS.items():
            with self.subTest(doc=name):
                p = mp.build_money_plan(text, TODAY)
                self.assertClean(p)  # 정상 분석 결과가 형식 검사에서 잘못 차단되지 않음
                self.assertEqual(mp._as_stored(p), mp._as_stored(mp.build_money_plan(text, TODAY)))  # 같은 결과
                res = mp.verify_money_plan({"money_plan": mp._as_stored(p)}, text, TODAY)
                self.assertEqual(res, {"status": "verified", "reasons": []})
                for x in walk(p):
                    self.assertNotIsInstance(x, float)
                    if isinstance(x, dict) and "actual_status" in x:
                        self.assertEqual(x["actual_status"], "unknown")
                for key in ("now_pay", "gross_cost", "deducted_support", "future_support", "expected_burden"):
                    if p[key]["status"] != "confirmed":
                        self.assertIsNone(p[key]["value"])  # 확정하지 못한 금액은 0원이 아니라 None
                if p["now_pay"]["status"] == "confirmed":
                    self.assertEqual(p["primary"], "amount")

    def test_expected_values(self):
        p = mp.build_money_plan(CORPUS["pay_single"], TODAY)
        self.assertEqual(self.money(p["now_pay"]), ("confirmed", 125000, "125,000원"))
        self.assertEqual((p["now_pay"]["source"], p["steps"]), ("single_item", []))
        self.assertIn(mp.build_money_plan(CORPUS["pay_late"], TODAY)["now_pay"]["value"], (None, 125000))
        p = mp.build_money_plan(CORPUS["support_unlinked"], TODAY)
        self.assertEqual((p["mode"], p["primary"], p["now_pay"]["value"]), ("unclear", "check_agency", None))
        self.assertEqual((p["steps"], p["chart_allowed"]), ([], False))
        # 환급 서류: 지금 낼 금액을 지원금만큼 줄이지 않음 / 선차감 서류: 확정하면 계산값만
        self.assertIn(mp.build_money_plan(CORPUS["refund"], TODAY)["now_pay"]["value"], (None, 40000))
        self.assertIn(mp.build_money_plan(CORPUS["deduct"], TODAY)["now_pay"]["value"], (None, 200000))
        self.assertNotEqual(mp.build_money_plan(CORPUS["support_only"], TODAY)["now_pay"]["status"], "confirmed")
        p = mp.build_money_plan(CORPUS["no_money"], TODAY)
        self.assertEqual((p["mode"], p["primary"], p["now_pay"]["status"]), ("none", None, "none"))


# ==========================================
# G. 1·2·4단위를 실제 가상 서류 원문으로 검사 (모의 객체 없음)
# ==========================================
# 기대값은 승인된 기준을 코드 흐름에 따라 손으로 추적해 정한 값입니다. (첫 실행에서 확인)
HEAD = "[교육 과정 납부 안내]"
PAY_LINE = "- 수강료: 300,000원"
# 선차감 지원금 줄 (방법 표현은 쉼표로 나눈 별도 구절)
DEDUCT_LINE = "- 수강료 지원금: 100,000원, 납부 전 차감"
# 지원금이 이미 적용되었다는 원문 근거: 원문이 직접 적은 '차감 후 납부액' (계산값과 비교만 — 그것만으로 확정하지 않음)
APPLIED_LINE = "- 지원금 차감 후 납부액: 200,000원"
# 차감 예정 (아직 적용되지 않음) — 지금 낼 금액을 차감 후 금액으로 확정하지 않아야 함
PLANNED_LINE = "- 수강료 지원금: 100,000원, 납부 전 차감 예정"
REFUND_LINE = "- 수강료 지원금: 100,000원, 납부 후 지급"
RATE_LINE = "- 교재비와 실습비 각각 50% 지원, 납부 후 지급"
BOOK_LINE = "- 교재비 40,000원 (2026년 12월 18일까지)"
LAB_LINE = "- 실습비 60,000원 (2026년 12월 20일까지)"
# 금액·날짜·관계 말이 없는 안내 줄 (지원금 줄을 중간에 두기 위한 앞뒤 줄)
NOTE_LINE = "- 교육 장소: 시민회관 강의실"


def doc(*lines):
    """제목 줄 + 본문 줄 (마지막 줄 뒤에 줄바꿈 없음 — 실제 붙여넣은 원문과 같은 형태)"""
    return "\n".join((HEAD,) + lines)


# 위치별 서류: (원문, 지원금 줄 번호, 그 밖의 줄 번호…) — 줄 번호는 제목 아래 본문 기준 (line_ref [1, 번호])
DEDUCT_DOCS = {  # (원문, 지원금 줄, 차감 후 납부액 줄, 수강료 줄)
    "first": (doc(DEDUCT_LINE, APPLIED_LINE, PAY_LINE), 0, 1, 2),
    "middle": (doc(APPLIED_LINE, DEDUCT_LINE, PAY_LINE), 1, 0, 2),
    "last": (doc(PAY_LINE, APPLIED_LINE, DEDUCT_LINE), 2, 1, 0),
}
REFUND_DOCS = {  # (원문, 지원금 줄, 수강료 줄)
    "first": (doc(REFUND_LINE, PAY_LINE), 0, 1),
    "middle": (doc(PAY_LINE, REFUND_LINE, NOTE_LINE), 1, 0),
    "last": (doc(PAY_LINE, REFUND_LINE), 1, 0),
}
RATE_DOCS = {  # (원문, 비율 줄, 교재비 줄, 실습비 줄)
    "first": (doc(RATE_LINE, BOOK_LINE, LAB_LINE), 0, 1, 2),
    # 중간 줄: 납부 항목 두 줄은 이어서 두고 (원문 항목 구조 기준 유지) 그 뒤·안내 줄 앞에 비율 줄
    "middle": (doc(BOOK_LINE, LAB_LINE, RATE_LINE, NOTE_LINE), 2, 0, 1),
    "last": (doc(BOOK_LINE, LAB_LINE, RATE_LINE), 2, 0, 1),
}
DOC_DEDUCT_PLANNED = doc(PLANNED_LINE, PAY_LINE)
# 지원 관계가 아닌 비율 표현 (할인·본인 부담·부정·불확실) — 지원금으로 검증되면 안 됨
NEGATIVE_RATE_LINES = (
    "- 교재비와 실습비 각각 50% 할인",
    "- 교재비와 실습비 각각 50%는 본인 부담",
    "- 교재비와 실습비 각각 50% 지원하지 않습니다",
    "- 교재비와 실습비 각각 약 50% 지원, 납부 후 지급",
)


def analyze(text):
    """2단위 → 3단위 → 4단위를 실제 코드 그대로 실행"""
    rel = mp.analyze_relations(text, TODAY)
    calc = mp.item_supports(rel)
    return rel, calc, mp.amount_basis(text, TODAY, rel, calc)


class Unit1RateTests(Base):
    """1단위: 구절 안의 지원 비율 후보 (관계 검증 전이므로 항상 relation_verified False)"""

    def test_single_rate_candidate(self):
        r = mp.clause_rate_candidate("응시료의 50%를 환급합니다", ["응시료"])
        c = r["candidate"]
        self.assertEqual((c["role"], c["text"], c["value"], c["numerator"], c["denominator"], c["kind"],
                          c["basis"], c["targets"]),
                         ("candidate", "50%", "50", 50, 100, "fixed", "single", ["응시료"]))
        self.assertIs(c["relation_verified"], False)  # 1단위 결과만으로는 계산에 쓸 수 없음
        self.assertEqual((r["reason"], r["needs_targets"], r["conditions"], r["problems"]), (None, False, [], []))

    def test_per_item_rate_candidate_from_document_clause(self):
        """RATE_LINE의 첫 구절: 항목별 50% (대상 두 비용)"""
        r = mp.clause_rate_candidate("교재비와 실습비 각각 50% 지원", ["교재비", "실습비"])
        c = r["candidate"]
        self.assertEqual((c["numerator"], c["denominator"], c["kind"], c["basis"], c["targets"]),
                         (50, 100, "fixed", "per_item", ["교재비", "실습비"]))
        self.assertIs(c["relation_verified"], False)
        self.assertEqual((r["reason"], r["needs_targets"]), (None, False))

    def test_rate_value_is_read_from_text(self):
        """비율 값은 원문에서 읽음 (특정 비율 고정 아님) — 실수 없이 정수 분수"""
        for clause, value, num, den in (("응시료의 30%를 환급합니다", "30", 30, 100),
                                        ("응시료의 12.5%를 환급합니다", "12.5", 125, 1000)):
            with self.subTest(clause=clause):
                c = mp.clause_rate_candidate(clause, ["응시료"])["candidate"]
                self.assertEqual((c["text"], c["value"], c["numerator"], c["denominator"]),
                                 (f"{value}%", value, num, den))
                self.assertIsInstance(c["numerator"], int)

    def test_problem_rates_have_no_candidate(self):
        cases = (("응시료의 약 50% 환급", ["응시료"], "rate_uncertain"),
                 ("응시료의 50% 또는 30% 환급", ["응시료"], "rate_multiple"),
                 ("응시료의 50~70% 환급", ["응시료"], "rate_invalid"),
                 ("응시료의 150% 환급", ["응시료"], "rate_invalid"),
                 ("응시료의 50% 이상 환급", ["응시료"], "rate_bound"),
                 ("50% 환급", [], "rate_unlinked"))
        for clause, names, reason in cases:
            with self.subTest(clause=clause):
                r = mp.clause_rate_candidate(clause, names)
                self.assertIsNone(r["candidate"])
                self.assertEqual(r["reason"], reason)

    def test_condition_rate_is_not_support_rate(self):
        clause = "출석률 80% 이상 시 응시료의 50% 환급"
        ev = "- " + clause
        r = mp.clause_rate_candidate(clause, ["응시료"])
        self.assertEqual(len(r["conditions"]), 1)
        cond = r["conditions"][0]
        self.assertEqual((cond["text"], cond["condition_type"], cond["range_checked"]), ("80% 이상", "payout", True))
        c = r["candidate"]
        self.assertEqual((c["numerator"], c["denominator"], c["basis"], c["targets"]), (50, 100, "single", ["응시료"]))
        self.assertIsNone(r["reason"])
        self.assertEqual(mp.condition_rate_record(cond, ev),
                         {"text": "80% 이상", "type": "payout", "range_checked": True, "evidence": ev})
        self.assertIsNone(mp.rate_record(cond, ev))  # 조건 비율은 지원 비율로 저장하지 않음

    def test_rate_record_only_after_relation_verified(self):
        ev = "- 응시료의 50%를 환급합니다"
        c = mp.clause_rate_candidate("응시료의 50%를 환급합니다", ["응시료"])["candidate"]
        self.assertIsNone(mp.rate_record(c, ev))  # 관계 검증 전
        ok = dict(c, relation_verified=True)
        self.assertEqual(mp.rate_record(ok, ev),
                         {"text": "50%", "value": "50", "numerator": 50, "denominator": 100, "kind": "fixed",
                          "basis": "single", "targets": ["응시료"], "evidence": ev})
        for bad in (dict(c, relation_verified=1), dict(c, relation_verified="true"), dict(ok, role="condition"),
                    dict(ok, targets="응시료")):
            with self.subTest(bad=bad["relation_verified"]):
                self.assertIsNone(mp.rate_record(bad, ev))
        self.assertIsNone(mp.rate_record(ok, None))
        self.assertIsNone(mp.rate_record(None, ev))


class Unit2RelationTests(Base):
    """2단위: 실제 원문에서 지원 대상·방법·조건·관계 검증"""

    def one_support(self, rel):
        self.assertEqual(len(rel["supports"]), 1)
        return rel["supports"][0]

    def assertDocClean(self, rel):
        self.assertEqual((rel["doc_issues"], rel["confirmed_blocked"], rel["unresolved"]), ([], False, []))

    def test_deduct_applied_every_position(self):
        for pos, (text, si, ai, pi) in DEDUCT_DOCS.items():
            with self.subTest(position=pos):
                rel = mp.analyze_relations(text, TODAY)
                self.assertEqual([(p["id"], p["name"], p["amount"], p["line_ref"]) for p in rel["pays"]],
                                 [("p1", "수강료", 300000, [1, pi])])
                s = self.one_support(rel)
                self.assertEqual((s["id"], s["source"], s["name"], s["amount"], s["amount_kind"], s["line_ref"]),
                                 ("s1", "item", "수강료 지원금", 100000, "fixed", [1, si]))
                self.assertEqual(s["method"], "deduct")
                self.assertEqual({(m["method"], m["basis"]) for m in s["method_evidence"]}, {("deduct", "order")})
                self.assertEqual((s["targets"], s["target_names"], s["excluded"]), (["p1"], ["수강료"], []))
                self.assertEqual((s["conditions"], s["payout_condition"], s["issues"], s["rate"], s["full"]),
                                 ([], "not_stated", [], None, False))
                self.assertIs(s["relation_verified"], True)
                self.assertEqual(s["actual_status"], "unknown")
                self.assertDocClean(rel)
                # 이미 적용되었다는 원문 근거 = 원문 '차감 후 납부액' (지원금에 연결하지 않고 따로 보존)
                self.assertEqual([(t["id"], t["kind"], t["name"], t["amount"], t["line_ref"]) for t in rel["stated"]],
                                 [("t1", "relation", "지원금 차감 후 납부액", 200000, [1, ai])])

    def test_refund_every_position(self):
        for pos, (text, si, pi) in REFUND_DOCS.items():
            with self.subTest(position=pos):
                rel = mp.analyze_relations(text, TODAY)
                self.assertEqual([(p["id"], p["name"], p["amount"], p["line_ref"]) for p in rel["pays"]],
                                 [("p1", "수강료", 300000, [1, pi])])
                s = self.one_support(rel)
                self.assertEqual((s["source"], s["name"], s["amount"], s["line_ref"]),
                                 ("item", "수강료 지원금", 100000, [1, si]))
                self.assertEqual(s["method"], "reimburse")
                self.assertEqual({(m["method"], m["basis"]) for m in s["method_evidence"]}, {("reimburse", "order")})
                self.assertEqual((s["targets"], s["target_names"], s["conditions"], s["issues"]),
                                 (["p1"], ["수강료"], [], []))
                self.assertIs(s["relation_verified"], True)
                self.assertDocClean(rel)
                self.assertEqual(rel["stated"], [])

    def test_rate_refund_every_position(self):
        for pos, (text, si, bi, li) in RATE_DOCS.items():
            with self.subTest(position=pos):
                rel = mp.analyze_relations(text, TODAY)
                self.assertEqual([(p["id"], p["name"], p["amount"], p["line_ref"]) for p in rel["pays"]],
                                 [("p1", "교재비", 40000, [1, bi]), ("p2", "실습비", 60000, [1, li])])
                s = self.one_support(rel)
                self.assertEqual((s["id"], s["source"], s["name"], s["amount"]), ("s1", "rate", None, None))
                rate = dict(s["rate"])
                self.assertIn("50%", rate.pop("evidence"))
                self.assertEqual(rate, {"text": "50%", "value": "50", "numerator": 50, "denominator": 100,
                                        "kind": "fixed", "basis": "per_item", "targets": ["교재비", "실습비"]})
                self.assertEqual(s["method"], "reimburse")
                self.assertEqual({(m["method"], m["basis"]) for m in s["method_evidence"]}, {("reimburse", "order")})
                self.assertEqual((s["targets"], s["target_names"], s["issues"], s["rate_candidate"]),
                                 (["p1", "p2"], ["교재비", "실습비"], [], None))
                self.assertIs(s["relation_verified"], True)
                self.assertDocClean(rel)

    def test_unlinked_support_is_not_verified(self):
        rel = mp.analyze_relations(CORPUS["support_unlinked"], TODAY)
        self.assertEqual([p["amount"] for p in rel["pays"]], [20000, 500000])
        self.assertTrue(rel["supports"])
        for s in rel["supports"]:
            self.assertIs(s["relation_verified"], False)
            self.assertIsNone(s["rate"])

    def test_negative_rate_wording_is_not_verified(self):
        """할인·본인 부담·부정·불확실 비율은 지원금으로 검증되지 않고, 지금 낼 금액을 줄이지 않음"""
        for line in NEGATIVE_RATE_LINES:
            with self.subTest(line=line):
                text = doc(line, BOOK_LINE, LAB_LINE)
                rel = mp.analyze_relations(text, TODAY)
                self.assertFalse(any(s["relation_verified"] for s in rel["supports"]))
                self.assertTrue(all(s["rate"] is None for s in rel["supports"]))
                p = mp.build_money_plan(text, TODAY)
                self.assertIn(p["now_pay"]["value"], (None, 100000))  # 50,000원으로 줄이지 않음
                for key in ("deducted_support", "future_support"):
                    self.assertIsNone(p[key]["value"])
                self.assertFalse(p["chart_allowed"])
                self.assertClean(p)


class Unit4BasisTests(Base):
    """4단위: 관계가 확인된 지원금 줄·원문 납부액 줄만 가리고 전체 비용·원문 금액 상태를 정함
    ※ 마지막 줄 지원금도 첫 줄·중간 줄과 같은 정상 기대값으로 검사합니다 (회피하지 않음)"""

    def check_deduct(self, key):
        text, *_ = DEDUCT_DOCS[key]
        rel, calc, b = analyze(text)
        self.assertIs(calc["plan_ready"], True)
        self.assertEqual((b["gross_status"], b["gross_reason"]), ("confirmed", None))
        self.assertEqual(b["masked_lines"], sorted([DEDUCT_LINE, APPLIED_LINE]))  # 지원금 줄·차감 후 납부액 줄
        g = b["gross_cost"]
        self.assertEqual((g["amount"], g["source"]), (300000, "single"))
        self.assertEqual([(i["pay"], i["amount"], i["role"]) for i in g["items"]], [("p1", 300000, "component")])
        self.assertEqual((b["pay_roles"], b["pay_role_basis"]), ({"p1": "component"}, {"p1": ["single_item"]}))
        # 차감 후 납부액만 있음 → 독립 납부액으로 확정하지 않고 5단위 계산값과 비교만
        self.assertEqual((b["stated_status"], b["stated_now"], b["now_pay"], b["now_pay_status"], b["now_pay_blocks"]),
                         ("relation_only", None, None, "relation_only", []))
        self.assertEqual([(c["id"], c["kind"], c["amount"], c["reasons"]) for c in b["stated_candidates"]],
                         [("t1", "relation", 200000, ["relation_dependent"])])

    def test_deduct_support_first_line(self):
        self.check_deduct("first")

    def test_deduct_support_middle_line(self):
        self.check_deduct("middle")

    def test_deduct_support_last_line(self):
        self.check_deduct("last")

    def check_refund(self, key):
        text, *_ = REFUND_DOCS[key]
        rel, calc, b = analyze(text)
        self.assertIs(calc["plan_ready"], True)
        self.assertEqual((b["gross_status"], b["gross_reason"], b["masked_lines"]), ("confirmed", None, [REFUND_LINE]))
        g = b["gross_cost"]
        self.assertEqual((g["amount"], g["source"]), (300000, "single"))
        self.assertEqual((b["pay_roles"], b["pay_role_basis"]), ({"p1": "component"}, {"p1": ["single_item"]}))
        self.assertEqual((b["stated_status"], b["now_pay"], b["now_pay_status"], b["stated_candidates"]),
                         ("none", None, "none", []))

    def test_refund_support_first_line(self):
        self.check_refund("first")

    def test_refund_support_middle_line(self):
        self.check_refund("middle")

    def test_refund_support_last_line(self):
        self.check_refund("last")

    def check_rate(self, key):
        text, *_ = RATE_DOCS[key]
        rel, calc, b = analyze(text)
        self.assertIs(calc["plan_ready"], True)
        self.assertEqual((b["gross_status"], b["gross_reason"], b["masked_lines"]), ("confirmed", None, [RATE_LINE]))
        g = b["gross_cost"]
        self.assertEqual((g["amount"], g["source"]), (100000, "items_sum"))
        self.assertEqual([(i["pay"], i["amount"], i["role"]) for i in g["items"]],
                         [("p1", 40000, "component"), ("p2", 60000, "component")])
        self.assertEqual(b["pay_role_basis"], {"p1": ["item_structure"], "p2": ["item_structure"]})
        self.assertEqual((b["stated_status"], b["now_pay"], b["now_pay_status"]), ("none", None, "none"))

    def test_rate_support_first_line(self):
        self.check_rate("first")

    def test_rate_support_middle_line(self):
        self.check_rate("middle")

    def test_rate_support_last_line(self):
        self.check_rate("last")

    def test_unverified_support_is_not_masked(self):
        rel, calc, b = analyze(CORPUS["support_unlinked"])
        self.assertEqual((b["gross_status"], b["gross_reason"], b["gross_cost"], b["masked_lines"]),
                         ("items_only", "items_only", None, []))
        self.assertIsNone(b["now_pay"])

    def test_basis_does_not_change_inputs(self):
        text = DEDUCT_DOCS["first"][0]
        rel = mp.analyze_relations(text, TODAY)
        calc = mp.item_supports(rel)
        rel0, calc0 = copy.deepcopy(rel), copy.deepcopy(calc)
        mp.amount_basis(text, TODAY, rel, calc)
        self.assertEqual((rel, calc), (rel0, calc0))  # 가린 사본만 쓰고 2·3단위 결과는 바꾸지 않음


class RealDocumentExactTests(Base):
    """5단위 최종 금액 계획을 실제 가상 서류로 정확히 비교 (None 허용 없음)
    ※ 마지막 줄 지원금도 같은 정상 기대값 — 현재 코드에서 실패하면 4단위 수정 필요 사항으로 따로 보고"""

    def plan(self, text):
        p = mp.build_money_plan(text, TODAY)
        self.assertClean(p)
        self.assertEqual(mp.verify_money_plan({"money_plan": mp._as_stored(p)}, text, TODAY),
                         {"status": "verified", "reasons": []})
        for x in walk(p):
            self.assertNotIsInstance(x, float)
            if isinstance(x, dict) and "actual_status" in x:
                self.assertEqual(x["actual_status"], "unknown")
        return p

    def check_deduct(self, key):
        p = self.plan(DEDUCT_DOCS[key][0])
        self.assertEqual((p["mode"], p["relation_status"], p["primary"]), ("pre_deducted", "verified", "amount"))
        g = p["gross_cost"]
        self.assertEqual((g["status"], g["value"], g["source"]), ("confirmed", 300000, "single_item"))
        self.assertEqual(self.money(p["now_pay"]), ("confirmed", 200000, "200,000원"))
        self.assertEqual(p["now_pay"]["source"], "calculated")
        self.assertEqual(p["mismatch"], [])  # 원문 '차감 후 납부액' 200,000원 = 계산값
        ded = p["deducted_support"]
        self.assertEqual(self.money(ded), ("confirmed", 100000, "100,000원"))
        self.assertEqual([it["support"] for it in ded["items"]], ["s1"])
        self.assertEqual((p["future_support"]["status"], p["expected_burden"]["status"]), ("none", "none"))
        self.assertEqual(self.ids(p), ["support:s1:p1", "now"])
        self.assertEqual(p["steps"][0]["text"], "수강료 300,000원 에 대한 원문 지원 금액 = 수강료 지원금 100,000원")
        # 납부 항목이 하나뿐이면 '전체 비용' 단계 없이 그 항목 이름으로 설명 (5단위 gross_term 설계)
        self.assertEqual(p["steps"][1]["text"],
                         "수강료 300,000원 - 수강료 지원금 100,000원 = 지금 납부해야 하는 금액 200,000원")
        self.assertTrue(p["chart_allowed"])
        tn = p["task_notice"]
        self.assertEqual((tn["type"], tn["changes_tasks"], tn["now_pay"]["value"]), ("amount_differs", False, 200000))
        self.assertEqual([x["value"] for x in tn["task_amounts"]], [300000])  # 할 일 금액은 원문 그대로
        self.assertEqual([(c["id"], c["kind"], c["amount"]) for c in p["stated_candidates"]],
                         [("t1", "relation", 200000)])
        self.assertTrue(p["support_details"][0]["payout"]["pre_deduct"])

    def test_deduct_applied_support_first_line(self):
        self.check_deduct("first")

    def test_deduct_applied_support_middle_line(self):
        self.check_deduct("middle")

    def test_deduct_applied_support_last_line(self):
        self.check_deduct("last")

    def test_deduct_planned_is_not_confirmed(self):
        """차감 예정 (이미 적용되었다는 근거 없음) → 차감 후 금액을 지금 낼 금액으로 확정하지 않음
        [D1-B 승인 변경] 조건부 예상 금액 200,000원은 conditional_pay에만 허용 (확정 칸에는 여전히 없음)"""
        p = self.plan(DOC_DEDUCT_PLANNED)
        # [유지] 확정 칸은 비어 있어야 함
        self.assertNotEqual(p["now_pay"]["status"], "confirmed")
        self.assertIsNone(p["now_pay"]["value"])
        self.assertNotEqual(p["deducted_support"]["status"], "confirmed")
        self.assertIsNone(p["deducted_support"]["value"])
        self.assertEqual((p["steps"], p["chart_allowed"], p["primary"]), ([], False, "check_agency"))
        self.assertEqual([(i["id"], i["value"]) for i in p["pay_items"]], [("p1", 300000)])  # 원문 항목 금액 유지
        # [신규] D1-B: 조건부 예상 금액은 conditional_pay에만 — 계산 근거와 적용 조건까지 확인
        c = p["conditional_pay"]
        self.assertEqual((c["status"], c["kind"], c["basis"]), ("conditional", "now", "planned"))
        self.assertEqual((c["value"], c["amount"], c["supports"]), (200000, "200,000원", ["s1"]))
        self.assertEqual([(t["ref"], t["value"], t["op"]) for t in c["terms"]],
                         [("p1", 300000, "add"), ("s1", 100000, "subtract")])  # 계산 근거: 원문 항목 - 원문 지원금
        self.assertTrue(any("차감 예정" in x["text"] for x in c["conditions"]))  # 적용 조건: 원문의 '차감 예정'
        self.assertIn(PLANNED_LINE, c["evidence"])
        # [변경] '어디에도 200000 없음' → 'conditional_pay 밖에는 200000 없음' (검사 범위만 좁힘)
        rest = {k: v for k, v in p.items() if k != "conditional_pay"}
        self.assertNotIn(200000, [x for x in walk(rest) if type(x) is int])  # 차감 후 금액을 확정 칸에 만들지 않음

    def check_refund(self, key):
        p = self.plan(REFUND_DOCS[key][0])
        self.assertEqual((p["mode"], p["relation_status"], p["primary"]), ("reimburse", "verified", "amount"))
        self.assertEqual(self.money(p["now_pay"]), ("confirmed", 300000, "300,000원"))
        self.assertEqual(p["now_pay"]["source"], "single_item")  # 환급은 지금 낼 금액을 줄이지 않음
        self.assertEqual(self.money(p["future_support"]), ("confirmed", 100000, "100,000원"))
        self.assertEqual(p["future_support"]["items"][0]["label"], "예상 환급금")
        self.assertEqual(self.money(p["expected_burden"]), ("confirmed", 200000, "200,000원"))
        self.assertEqual(p["deducted_support"]["status"], "none")
        self.assertEqual(self.ids(p), ["now", "support:s1:p1", "after"])
        # 납부 항목이 하나뿐이면 '전체 비용' 단계 없이 그 항목 이름으로 설명 (5단위 gross_term 설계)
        self.assertEqual(p["steps"][2]["text"],
                         "수강료 300,000원 - 수강료 지원금 100,000원 = 지원금 수령 후 예상 부담금 200,000원")
        self.assertTrue(p["chart_allowed"])
        self.assertIsNone(p["task_notice"])
        self.assertTrue(p["support_details"][0]["payout"]["reimburse"])

    def test_refund_support_first_line(self):
        self.check_refund("first")

    def test_refund_support_middle_line(self):
        self.check_refund("middle")

    def test_refund_support_last_line(self):
        self.check_refund("last")

    def check_rate(self, key):
        p = self.plan(RATE_DOCS[key][0])
        self.assertEqual((p["mode"], p["relation_status"], p["primary"]), ("reimburse", "verified", "amount"))
        g = p["gross_cost"]
        self.assertEqual((g["status"], g["value"], g["source"]), ("confirmed", 100000, "items_sum"))
        self.assertEqual(self.money(p["now_pay"]), ("confirmed", 100000, "100,000원"))
        self.assertEqual(p["now_pay"]["source"], "items_sum")
        d = p["support_details"][0]
        self.assertEqual([i["support"]["min"]["value"] for i in d["items"]], [20000, 30000])
        self.assertEqual([i["support"]["rate"] for i in d["items"]], ["50%", "50%"])
        self.assertEqual((d["rate"]["status"], d["rate"]["numerator"], d["rate"]["denominator"], d["rate"]["basis"]),
                         ("verified", 50, 100, "per_item"))
        self.assertEqual(self.ids(p), ["gross", "now", "support:s1:p1", "support:s1:p2", "after"])
        self.assertEqual(p["steps"][2]["text"], "교재비 40,000원 × 50/100 = 지원금 20,000원")  # 이름 없는 비율 지원금
        self.assertEqual(p["steps"][3]["result"], 30000)
        self.assertEqual(self.money(p["future_support"]), ("confirmed", 50000, "50,000원"))
        self.assertEqual(self.money(p["expected_burden"]), ("confirmed", 50000, "50,000원"))
        self.assertTrue(p["chart_allowed"])
        self.assertIsNone(p["task_notice"])

    def test_rate_refund_support_first_line(self):
        self.check_rate("first")

    def test_rate_refund_support_middle_line(self):
        self.check_rate("middle")

    def test_rate_refund_support_last_line(self):
        self.check_rate("last")

    def test_payment_total_unchanged_by_money_plan(self):
        texts = ([v[0] for v in DEDUCT_DOCS.values()] + [v[0] for v in REFUND_DOCS.values()]
                 + [v[0] for v in RATE_DOCS.values()] + [DOC_DEDUCT_PLANNED, TEXT_D])
        for text in texts:
            with self.subTest(text=text.splitlines()[1]):
                before = copy.deepcopy(rules.payment_total(text, TODAY))
                mp.build_money_plan(text, TODAY)
                self.assertEqual(rules.payment_total(text, TODAY), before)


# ==========================================
# E. 기존 payment_total·safe_payment_total과 독립
# ==========================================
def _fact(label, value):
    return {"label": label, "value": value, "evidence": f"- {label} {value}", "money": "pay"}


SAVED_ANALYSIS = {
    "key_facts": [_fact("신청 수수료", "20,000원"), _fact("수강료", "500,000원")],
    "payment_total": {"amount": "520,000원", "items": [
        {"name": "신청 수수료", "amount": "20,000원", "due_date": "2026-12-18"},
        {"name": "수강료", "amount": "500,000원", "due_date": "2026-12-20"}]},
}


class PaymentTotalIndependenceTests(Base):
    def test_money_plan_does_not_change_safe_payment_total(self):
        base = rules.safe_payment_total(copy.deepcopy(SAVED_ANALYSIS))
        self.assertEqual(base["amount"], "520,000원")
        bad = mp._as_stored(mp.build_money_plan(TEXT_D, TODAY))
        bad["now_pay"]["value"] = 1.5
        for plan in ({"broken": True}, bad, None):
            with self.subTest(plan=type(plan).__name__):
                a = dict(copy.deepcopy(SAVED_ANALYSIS), money_plan=plan)
                self.assertEqual(rules.safe_payment_total(a), base)

    def test_payment_total_does_not_change_money_plan_verification(self):
        saved = mp._as_stored(mp.build_money_plan(TEXT_D, TODAY))
        a = {"payment_total": {"amount": "1원", "items": []}, "key_facts": "broken", "money_plan": saved}
        self.assertEqual(mp.verify_money_plan(a, TEXT_D, TODAY)["status"], "verified")


# ==========================================
# H. 7단위 추가 회귀 테스트 (원본 계획 T01~T44 + 승인 추가 5개 + B안 차단 1개 + 안전성 사례)
# ==========================================
# 입력 서류는 원본 T01~T44 계획 그대로이고, 기대값은 이후 확정된 D1~D8을 우선 적용합니다.
# 신규 저장 필드 (승인된 설계 방향 — 칸 이름·구조는 이 테스트를 기준으로 구현)
#   conditional_pay : 조건부 예상 납부액 — 확정 금액 칸과 따로 보관
#                     {status: none/conditional, kind: now/None, value, amount, basis: planned/condition/None,
#                      supports: [지원금 id], terms: [{ref, label, op, value, amount}], conditions: [{text, evidence}],
#                      evidence, label}
#   stated_pay      : 원문에 직접 적힌 납부액 기록 목록 (원문 줄마다 하나 — 같은 금액이어도 위치마다 따로)
#                     [{id, kind: now/relation/burden/total, name, value, amount, evidence: [원문 줄], line_ref,
#                       compare: match(대상 칸 값과 같음)/match_gross(차감 전 전체 비용과 같음)/mismatch/not_compared,
#                       target: now_pay/conditional_pay/expected_burden/gross_cost/None}]
#                     충돌 기록(mismatch)은 stated_ids로 이 기록과 id 연결
#   later_support   : 다음 기간·별도 지급 지원금 (이번 납부액을 줄이지 않음 — 이번 단계는 구조·검증만)
#                     {status: none/stated/check, total: {value, amount} 또는 None,
#                      total_basis: {type: same_period/stated_total, evidence, combinable, supports} 또는 None,
#                      period, items: [{support, name, value, amount, rate, period, evidence}], evidence, label}
#   notices         : 정해진 안내 코드 목록만 (자유 문장 없음 — 화면 문구는 2-5단계)
NEW_KEYS = ("conditional_pay", "stated_pay", "later_support", "notices")
NOTICE_CODES = {"check_applied", "check_relation", "unlinked_condition"}
# 확정 금액 칸 — 조건부 예상 금액이 여기에 섞이면 안 됨 (원문 기록 stated_pay·원문 항목은 검사 대상 아님)
CONFIRMED_FIELDS = ("now_pay", "deducted_support", "future_support", "expected_burden", "gross_cost",
                    "support_totals", "steps", "task_notice")
MONEY_FIELDS = ("now_pay", "gross_cost", "deducted_support", "future_support", "expected_burden")
D1 = "(2026년 12월 18일까지)"   # 원본 표기 (기한1)
D2 = "(2026년 12월 20일까지)"   # 원본 표기 (기한2)


def doc_titled(title, *lines):
    """제목을 직접 정한 가상 서류 (응시료·관리비·일반 제목·제목 앞 지원금 서류용)"""
    return "\n".join((title,) + lines)


def lines_doc(*lines):
    """제목 줄 없이 줄을 그대로 이은 서류 (제목보다 앞에 지원금이 있는 서류용)"""
    return "\n".join(lines)


# ----- 원본 계획 입력 줄 (모두 테스트용 가상 문서) -----
PL = "- 수강료 지원금: 100,000원, 납부 전 차감 예정"   # 원본 P2 공통 줄 (= PLANNED_LINE)
BOOK_SUPPORT_20K = "- 교재비 지원금: 20,000원"
T03_NOTICE = "- 교육 지원금은 별도 안내 예정입니다."
T04_METHOD = "- 교재비 지원금은 납부 전 교재비에서 차감됩니다."
T05_PAY = "- 수강료 300,000원"
T05_DEDUCT = "- 수강료 지원금 100,000원은 납부 전 수강료에서 차감됩니다."
T06_INSTALLMENT = "- 수강료는 분할 납부할 수 있습니다."
T11_ALREADY = "- 수강료 지원금 100,000원은 이미 차감되었습니다."
T13_LINES = ("- 수강료 지원금 100,000원은 수강료에서 차감됩니다.", "- 수강료 지원금 100,000원은 수강료에서 공제됩니다.")
T15_PART = "- 시험에 응시하면 납부 후 응시료 일부를 환급해 드립니다."
T16_CONFLICT = "- 응시료는 납부 시 차감하거나 납부 후 환급합니다."
EXAM_LINE = "- 응시료 40,000원 " + D2
T17_SUPPORT = "- 수강료 지원금: 100,000원, 납부 후 지급 (지급 예정일: 2027년 1월 15일)"
T17_PAY = "- 수강료: 300,000원 (납부 기한: 2026년 12월 20일)"
T18_DATE = "- 수강료 지원금 지급 예정일: 2027년 1월 15일"
T20_VARIANTS = ("- 수강료 지원금: 100,000원, 납부 전 차감될 예정", "- 수강료 지원금: 100,000원, 납부 시 공제 처리 예정",
                "- 수강료 지원금: 100,000원, 납부 전 차감 예정입니다", "- 수강료 지원금: 100,000원, 선차감 예정",
                "- 수강료 지원금: 100,000원, 납부 전 차감하실 예정")
T20_PASSIVE = "- 수강료 지원금은 수강료에서 차감될 예정입니다."   # P3-3 (금액은 별도 줄)
T21_LINE = "- 수강료 지원금: 100,000원 (납부 전 예정된 차감)"
T22_LINES = ("- 수강료 지원금: 100,000원, 다음 달 고지분에서 차감", "- 수강료 지원금: 100,000원, 차감은 다음 달에 예정")
T23_LINES = ("- 수강료 지원금: 100,000원, 공제 여부는 추후 안내", "- 수강료 지원금: 100,000원, 차감 가능 여부는 기관에 문의")
T24_TITLE = "[교육비 납부 안내]"
T24_SUPPORT = "- 수강료 지원금: 100,000원"
T24_METHOD = "- 수강료 지원금은 수강료에서 차감됩니다."
T25_SUPPORT = "- 지원금: 100,000원"
T25_COST = "- 교육비: 300,000원"
T25_METHOD = "- 지원금은 교육비에서 차감됩니다."
PLAIN_TITLES = ("[교육비 납부 안내문]", "■ 교육비 납부 안내문", "교육비 납부 안내문")
T26_SUPPORT = "- 청년 교통비 지원금: 50,000원"
T27_COND = "- 수강료 지원금은 출석률 80% 이상인 경우 지급합니다."
T28_COND = "- 출석률 80% 이상인 경우 지원금 지급"
T29_SUPPORT = "- 교육비 지원금: 100,000원"
STATED_NOW = "- 납부하실 금액: {:,}원"
T33_BURDEN = "- 지원금 환급 후 실부담액: {:,}원"
T37_SUPPORT = "- 수강료 지원금: 100,000원, 납부 후 환급 예정"
T38_PAY = "- 수강료: 300,000원 (납부 예정일: 2026년 12월 20일)"
T39_PLANNED = "- 지원금은 납부 전 차감 예정입니다."
T40_BOOK_PLANNED = "- 교재비 지원금은 납부 전 차감 예정입니다."
T41_LINES = ("- 교재비 150,000원 " + D1, "- 실습비 300,000원 " + D2, "- 교재비 지원금: 45,000원, 납부 전 차감",
             "- 실습비 지원금: 55,000원, 납부 전 차감", "- 지원금 합계: 100,000원", "- 지원금 차감 후 납부액: 350,000원")
APPLIED_80K = "- 지원금 차감 후 납부액: 80,000원"

# 원본 계획 서류 (번호 → 원문). subTest가 있는 사례는 첫 변형을 대표로 둠 (나머지는 각 테스트에서 검사)
PLAN_DOCS = {
    "T01": doc(BOOK_LINE, RATE_LINE, LAB_LINE),
    "T02": doc(BOOK_LINE, "- 교재비 지원금: 20,000원, 납부 전 차감", LAB_LINE, APPLIED_80K),
    "T03": doc(BOOK_LINE, T03_NOTICE, LAB_LINE),
    "T04": doc(BOOK_LINE, BOOK_SUPPORT_20K, LAB_LINE, T04_METHOD),
    "T05": doc(T05_PAY, T05_DEDUCT, APPLIED_LINE),
    "T06": doc(DEDUCT_LINE, PAY_LINE, T06_INSTALLMENT),
    "T07": doc(PL, PAY_LINE, STATED_NOW.format(200000)),
    "T08": doc(PL, PAY_LINE, STATED_NOW.format(300000)),
    "T09": doc(PL, PAY_LINE, APPLIED_LINE),
    "T10": doc(PL, PAY_LINE, STATED_NOW.format(250000)),
    "T11": doc(T11_ALREADY, APPLIED_LINE, PAY_LINE),
    "T12": doc(T11_ALREADY, PAY_LINE),
    "T13": doc(T05_PAY, T13_LINES[0]),
    "T14": CORPUS["refund"],
    "T15": doc(EXAM_LINE, T15_PART),
    "T16": doc(EXAM_LINE, T16_CONFLICT),
    "T17": doc(T17_SUPPORT, T17_PAY),
    "T18": doc(REFUND_LINE, T18_DATE, PAY_LINE),
    "T20": doc(T20_VARIANTS[0], PAY_LINE),
    "T21": doc(T21_LINE, PAY_LINE),
    "T22": doc(T22_LINES[0], PAY_LINE),
    "T23": doc(T23_LINES[0], PAY_LINE),
    "T24": lines_doc(T24_SUPPORT, T24_TITLE, PAY_LINE, T24_METHOD),
    "T25": lines_doc(T25_SUPPORT, "교육비 납부 안내문", T25_COST, T25_METHOD),
    "T26": lines_doc(T26_SUPPORT, T24_TITLE, T25_COST),
    "T27": doc(REFUND_LINE, T27_COND, PAY_LINE),
    "T28": doc(REFUND_LINE, T28_COND, PAY_LINE),
    "T29": doc(PAY_LINE, T29_SUPPORT, STATED_NOW.format(250000)),
    "T30": doc_titled("[건강보험료 납부 안내]", STATED_NOW.format(125000)),
    "T31": doc_titled("[건강보험료 납부 안내]", STATED_NOW.format(125000), "- 건강보험료: 125,000원"),
    "T32": doc(PAY_LINE, STATED_NOW.format(290000)),
    "T33": doc(REFUND_LINE, T33_BURDEN.format(200000), PAY_LINE),
    "T34": doc(REFUND_LINE, T33_BURDEN.format(250000), PAY_LINE),
    "T37": doc(T37_SUPPORT, PAY_LINE),
    "T38": doc(T38_PAY, REFUND_LINE),
    "T39": doc(T24_SUPPORT, PAY_LINE, T39_PLANNED),
    "T40": doc(DEDUCT_LINE, BOOK_SUPPORT_20K, "- 수강료: 300,000원 " + D2, "- 교재비: 50,000원 " + D1, T40_BOOK_PLANNED),
    "T41": doc(*T41_LINES),
}
# subTest 변형 서류 (T13·T20·T22·T23·T25 일반 제목)
VARIANT_DOCS = {
    "T13_offset": doc(T05_PAY, T13_LINES[1]),
    **{f"T20_{i}": doc(line, PAY_LINE) for i, line in enumerate(T20_VARIANTS[1:], 1)},
    "T20_passive": doc(T24_SUPPORT, PAY_LINE, T20_PASSIVE),
    "T22_planned": doc(T22_LINES[1], PAY_LINE),
    "T23_inquiry": doc(T23_LINES[1], PAY_LINE),
    **{f"T25_title_{i}": lines_doc(T25_SUPPORT, title, T25_COST, T25_METHOD) for i, title in enumerate(PLAIN_TITLES)},
}

# ----- 추가 안전성 사례 서류 (원본 계획 밖 — 원본 사례를 대체하지 않음) -----
PAY_DUE_LINE = "- 수강료: 300,000원 " + D2
SAFETY_DOCS = {
    "note_between": doc(BOOK_LINE, NOTE_LINE, LAB_LINE, RATE_LINE),
    "optional_between": doc(BOOK_LINE, "- 실습비는 희망자에 한해 납부합니다.", LAB_LINE, RATE_LINE),
    "negated_deduct": doc(PAY_LINE, "- 수강료 지원금 100,000원은 수강료에서 차감되지 않습니다."),
    "selected_deduct": doc("- 수강료 지원금: 100,000원, 지원 대상자로 선정된 경우 납부 전 차감", PAY_LINE),
    "two_pays_planned": doc(BOOK_LINE, LAB_LINE, "- 교재비 지원금: 20,000원, 납부 전 차감 예정"),
    "generic_planned": doc(PAY_LINE, "- 지원금: 100,000원, 차감 예정"),
    "exam_full": doc_titled("[자격시험 응시료 안내]", EXAM_LINE, "- 납부한 응시료는 시험 종료 후 전액 환급해 드립니다."),
    "linked_condition": doc(PAY_LINE, "- 수강료 지원금: 100,000원, 수료 시 납부 후 지급"),
    "same_line_date": doc(PAY_DUE_LINE, "- 수강료 지원금: 100,000원, 납부 후 2027년 1월 15일 지급"),
    "mixed_date_line": doc(PAY_LINE, "- 수강료 지원금 100,000원은 2027년 1월 15일 지급, 수강료는 2026년 12월 20일까지 납부"),
    "bill_next_month": doc_titled("[12월 관리비 납부 안내]", "- 12월 관리비: 150,000원 (2026년 12월 25일까지)",
                                  "- 에너지 지원금 30,000원은 다음 달 고지분에서 차감됩니다."),
    "bill_next_rate": doc_titled("[12월 관리비 납부 안내]", "- 12월 관리비: 150,000원 (2026년 12월 25일까지)",
                                 "- 다음 달 관리비의 10%를 지원합니다."),
    "generic_relation": doc(PAY_LINE, "- 지원금 100,000원은 납부 전 수강료에서 차감됩니다.", APPLIED_LINE),
    "generic_other_cost": doc(PAY_LINE, "- 지원금 100,000원은 교재비에서 납부 전 차감됩니다."),
    "generic_only": doc(PAY_LINE, "- 지원금: 100,000원"),
    "unrelated_explicit": doc(PAY_LINE, "- 별도 생활 지원금 200,000원은 수강료와 관계없이 본인 계좌로 지급됩니다."),
    "unsure_support": doc(PAY_LINE, "- 교육 지원금 200,000원"),
    "same_line_bound": doc(PAY_LINE, "- 수강료 지원금: 100,000원, 출석률 80% 이상 시 납부 후 지급"),
    "burden_line_mask": doc(PAY_LINE, REFUND_LINE, "- 본인 부담금: 200,000원"),
    "multi_refund_conditions": doc(BOOK_LINE, LAB_LINE, "- 교재비 지원금: 20,000원, 수료 시 납부 후 지급",
                                   "- 실습비 지원금: 30,000원, 납부 후 지급"),
    "total_line_refund": doc(BOOK_LINE, LAB_LINE, "- 교재비 지원금: 20,000원, 납부 후 지급",
                             "- 실습비 지원금: 30,000원, 납부 후 지급", "- 지원금 합계: 50,000원"),
    "separate_two": doc(PAY_LINE, "- 교통 지원금 20,000원은 수강료와 별도로 계좌로 지급됩니다.",
                        "- 식비 지원금 30,000원은 수강료와 별도로 계좌로 지급됩니다."),
}
SAFETY_PLANNED_VARIANTS = (
    "- 수강료 지원금 100,000원은 수강료에서 공제 예정입니다.",
    "- 수강료 지원금 100,000원은 납부 전 예정된 차감 금액입니다.",
    "- 수강료 지원금 100,000원은 추후 수강료에서 차감할 예정입니다.",
)
# T43·T44 공통 검사 대상: 원본 계획·변형·안전성 사례 서류 전체
ALL_H_DOCS = {**PLAN_DOCS, **VARIANT_DOCS, **SAFETY_DOCS}
TERMS_300_100 = [("p1", 300000, "add"), ("s1", 100000, "subtract")]


def ints(x):
    """중첩 값 중 정수만 (bool 제외)"""
    return [v for v in walk(x) if type(v) is int]


def strs(x):
    """중첩 값 중 문자열만"""
    return [v for v in walk(x) if isinstance(v, str)]


def headed(text):
    """제목·본문 구조 (빈 항목 제외)"""
    return [(s["heading"], s["lines"]) for s in rules.split_sections(text) if s["heading"] or s["lines"]]


class PolicyBase(Base):
    """H 영역 공통 검사 도우미"""

    def plan(self, text):
        """실제 원문 분석 → payment_total 독립성·형식 검사·원문 재검증·실수 없음·실제 상태 unknown"""
        before = copy.deepcopy(rules.payment_total(text, TODAY))
        p = mp.build_money_plan(text, TODAY)
        self.assertEqual(rules.payment_total(text, TODAY), before)  # 금액 계획이 기존 납부 합계를 바꾸지 않음
        self.assertClean(p)
        self.assertEqual(mp.verify_money_plan({"money_plan": mp._as_stored(p)}, text, TODAY),
                         {"status": "verified", "reasons": []})
        for x in walk(p):
            self.assertNotIsInstance(x, float)
            if isinstance(x, dict) and "actual_status" in x:
                self.assertEqual(x["actual_status"], "unknown")  # 실제 수령·지급 완료로 확정하지 않음
        return p

    def assertNoConditional(self, p):
        """조건부 예상 금액을 만들지 않음"""
        c = p["conditional_pay"]
        self.assertEqual((c["status"], c["value"], c["amount"]), ("none", None, None))

    def assertNowUnconfirmed(self, p):
        """지금 낼 금액·차감 지원금·계산 단계·그래프를 확정하지 않음"""
        self.assertEqual((p["now_pay"]["status"], p["now_pay"]["value"]), ("check", None))
        self.assertNotEqual(p["deducted_support"]["status"], "confirmed")
        self.assertIsNone(p["deducted_support"]["value"])
        self.assertEqual((p["steps"], p["chart_allowed"]), ([], False))

    def assertNotInConfirmed(self, p, value):
        """확정 금액 칸·계산 단계에 그 금액이 없음 (원문 기록 stated_pay·원문 항목은 검사하지 않음)"""
        for k in CONFIRMED_FIELDS:
            self.assertNotIn(value, ints(p[k]), k)

    def assertConditional(self, p, value, basis, terms):
        """조건부 예상 금액: conditional_pay에만, 계산 근거(terms)·적용 조건까지 정확히
        확정 금액 칸과의 혼용만 차단 (원문 명시 금액 stated_pay가 같은 금액이어도 정상 기록)"""
        c = p["conditional_pay"]
        self.assertEqual((c["status"], c["kind"], c["basis"]), ("conditional", "now", basis))
        self.assertEqual((c["value"], c["amount"]), (value, f"{value:,}원"))
        self.assertEqual([(t["ref"], t["value"], t["op"]) for t in c["terms"]], terms)
        self.assertTrue(c["conditions"])  # 적용 조건이 없으면 조건부 금액을 만들지 않음
        self.assertNotInConfirmed(p, value)
        return c

    def assertRefundConfirmed(self, p, now, refund, burden):
        self.assertEqual((p["mode"], p["relation_status"], p["primary"]), ("reimburse", "verified", "amount"))
        self.assertEqual(self.money(p["now_pay"]), ("confirmed", now, f"{now:,}원"))
        self.assertEqual(self.money(p["future_support"]), ("confirmed", refund, f"{refund:,}원"))
        self.assertEqual(self.money(p["expected_burden"]), ("confirmed", burden, f"{burden:,}원"))

    def assertDeductConfirmed(self, p, gross, now, deducted):
        self.assertEqual((p["mode"], p["relation_status"], p["primary"]), ("pre_deducted", "verified", "amount"))
        self.assertEqual((p["gross_cost"]["status"], p["gross_cost"]["value"]), ("confirmed", gross))
        self.assertEqual(self.money(p["now_pay"]), ("confirmed", now, f"{now:,}원"))
        self.assertEqual(p["now_pay"]["source"], "calculated")
        self.assertEqual(self.money(p["deducted_support"]), ("confirmed", deducted, f"{deducted:,}원"))
        self.assertEqual(p["mismatch"], [])

    def assertConditionalRefund(self, p, now, refund, burden_lo):
        """조건부 환급: 지금 낼 금액 확정 / 환급은 조건 충족 시 refund·가능 범위 0~refund / 부담금 범위"""
        self.assertEqual(self.money(p["now_pay"]), ("confirmed", now, f"{now:,}원"))
        fut = p["future_support"]
        self.assertEqual((fut["status"], fut["value"]), ("range", None))
        r = fut["items"][0]
        self.assertEqual((r["if_met"]["min"]["value"], r["if_met"]["max"]["value"]), (refund, refund))
        self.assertEqual((r["possible"]["min"]["value"], r["possible"]["max"]["value"]), (0, refund))
        b = p["expected_burden"]
        self.assertEqual((b["status"], b["value"], b["min"]["value"], b["max"]["value"]), ("range", None, burden_lo, now))
        self.assertEqual((b["if_met"]["min"]["value"], b["if_met"]["max"]["value"]), (burden_lo, burden_lo))
        self.assertFalse(p["chart_allowed"])

    def stated_entry(self, p, kind, value):
        """원문 명시 납부액 기록 중 종류·금액이 같은 것 (정확히 하나 — kind가 None이면 금액만)"""
        found = [x for x in p["stated_pay"] if x["value"] == value and (kind is None or x["kind"] == kind)]
        self.assertEqual(len(found), 1, (kind, value))
        return found[0]

    def assertStated(self, p, kind, value, compare):
        """원문 명시 납부액 기록 (kind가 None이면 종류는 검사하지 않음)"""
        sp = self.stated_entry(p, kind, value)
        self.assertEqual((sp["amount"], sp["compare"]), (f"{value:,}원", compare))
        self.assertTrue(sp["evidence"])  # 원문 줄 보존

    def detail(self, p, name):
        """이름으로 지원금 상세 찾기 (정확히 하나)"""
        found = [d for d in p["support_details"] if d["name"]["value"] == name]
        self.assertEqual(len(found), 1, name)
        return found[0]

    def cond_count(self, d):
        return sum(len(v) for v in d["conditions"].values())

    def not_verified(self, saved, text):
        """조작된 저장 결과는 verified가 아니고 safe_money_plan도 None"""
        res = mp.verify_money_plan({"money_plan": saved}, text, TODAY)
        self.assertNotEqual(res["status"], "verified")
        for r in res["reasons"]:
            self.assertRegex(r, CODE_RE)
        self.assertIsNone(mp.safe_money_plan({"money_plan": saved}, text, TODAY))


# ----- 원본 P1: 납부 항목 사이의 지원금 (T01~T04) -----
class PlanP1Tests(PolicyBase):
    def test_t01_rate_refund_between_pays(self):
        """T01: 교재비 / 항목별 50% 납부 후 지급 / 실습비 → 전체 100,000(항목 합계), 환급 20,000+30,000, 부담금 50,000"""
        text = PLAN_DOCS["T01"]
        rel, calc, b = analyze(text)
        self.assertEqual(b["masked_lines"], [RATE_LINE])  # 가린 줄 = 지원 줄
        p = self.plan(text)
        g = p["gross_cost"]
        self.assertEqual((g["status"], g["value"], g["source"]), ("confirmed", 100000, "items_sum"))
        self.assertRefundConfirmed(p, 100000, 50000, 50000)
        self.assertEqual([i["support"]["min"]["value"] for i in p["support_details"][0]["items"]], [20000, 30000])

    def test_t02_item_deduct_between_pays(self):
        """T02: 교재비만 20,000 차감 → 지금 낼 금액 80,000 계산 확정, 원문 80,000과 일치, 실습비는 언급 없음"""
        p = self.plan(PLAN_DOCS["T02"])
        self.assertDeductConfirmed(p, 100000, 80000, 20000)
        self.assertEqual([(i["cost"], i["role"]) for i in self.detail(p, "교재비 지원금")["items"]],
                         [("p1", "target"), ("p2", "not_mentioned")])
        self.assertStated(p, "relation", 80000, "match")
        self.assertNoConditional(p)

    def test_t03_support_notice_between_pays(self):
        """T03: '교육 지원금은 별도 안내 예정' → 지원 문장을 무시하지 않고 확인 필요, 항목 금액 유지 (D6)"""
        text = PLAN_DOCS["T03"]
        rel = mp.analyze_relations(text, TODAY)
        self.assertTrue(rel["doc_issues"] or rel["supports"])  # 지원 문장을 기록함
        p = self.plan(text)
        self.assertNowUnconfirmed(p)
        self.assertEqual([(i["id"], i["value"]) for i in p["pay_items"]], [("p1", 40000), ("p2", 60000)])
        self.assertIn("check_relation", p["notices"])
        self.assertNoConditional(p)

    def test_t04_same_support_amount_and_method_split(self):
        """T04: 같은 교재비 지원금의 금액 줄·방법 줄 → 지원금 1개, 20,000을 한 번만 차감, 지금 낼 금액 80,000"""
        p = self.plan(PLAN_DOCS["T04"])
        self.assertEqual(len(p["support_details"]), 1)
        self.assertDeductConfirmed(p, 100000, 80000, 20000)
        self.assertEqual(p["support_totals"]["confirmed"], 20000)
        self.assertNotIn(60000, ints(p["now_pay"]))  # 100,000 - 40,000(중복 차감)을 만들지 않음
        self.assertNotIn(40000, ints(p["deducted_support"]))


# ----- 원본 ①: 같은 구절의 비용 이름과 '차감' 오판 (T05·T06) -----
class PlanClauseTests(PolicyBase):
    def test_t05_cost_name_in_deduct_clause(self):
        """T05: '납부 전 수강료에서 차감됩니다' + 차감 후 납부액 200,000 → 200,000 계산 확정, 원문과 일치"""
        p = self.plan(PLAN_DOCS["T05"])
        self.assertDeductConfirmed(p, 300000, 200000, 100000)
        self.assertStated(p, "relation", 200000, "match")

    def test_t06_real_installment_condition(self):
        """T06: '분할 납부할 수 있습니다'는 실제 납부 조건 → 확정 안 함, 지원 관계 검증은 유지"""
        p = self.plan(PLAN_DOCS["T06"])
        self.assertNowUnconfirmed(p)
        d = p["support_details"][0]
        self.assertEqual((d["relation_status"], d["payout"]["method"]["value"]), ("verified", "deduct"))
        self.assertNotInConfirmed(p, 200000)
        self.assertNoConditional(p)  # 납부 조건 때문에 막힌 것은 지원금 조건부 예상이 아님


# ----- 원본 P2: 차감 예정 + 원문 명시 납부액 (T07~T10, D1-B 적용) -----
class PlanP2Tests(PolicyBase):
    def test_t07_stated_200000(self):
        """T07: 원문 '납부하실 금액 200,000원' → 확정 안 함, 원문 금액 기록 + 조건부 예상 200,000 (같은 금액이어도 기록 유지)"""
        p = self.plan(PLAN_DOCS["T07"])
        self.assertNowUnconfirmed(p)
        self.assertConditional(p, 200000, "planned", TERMS_300_100)
        self.assertStated(p, "now", 200000, "match")
        self.assertIn(STATED_NOW.format(200000), self.stated_entry(p, "now", 200000)["evidence"])
        self.assertEqual(p["deducted_support"]["status"], "check")

    def test_t08_stated_300000_equals_gross(self):
        """T08: 원문 '납부하실 금액 300,000원' = 차감 전 전체 비용 → 충돌로 보지 않음, 조건부 예상 200,000 유지, 확정 안 함"""
        p = self.plan(PLAN_DOCS["T08"])
        self.assertNowUnconfirmed(p)
        self.assertConditional(p, 200000, "planned", TERMS_300_100)
        self.assertStated(p, "now", 300000, "match_gross")
        self.assertEqual(p["mismatch"], [])

    def test_t09_after_deduct_200000_while_planned(self):
        """T09: 차감 예정인데 '차감 후 납부액 200,000원'이 적힘 → 확정 안 함, 기록 + 조건부 예상 + 반영 여부 확인 안내"""
        p = self.plan(PLAN_DOCS["T09"])
        self.assertNowUnconfirmed(p)
        self.assertConditional(p, 200000, "planned", TERMS_300_100)
        self.assertStated(p, "relation", 200000, "match")
        self.assertIn("check_applied", p["notices"])

    def test_t10_stated_250000_conflict(self):
        """T10: 원문 '납부하실 금액 250,000원'은 300,000·200,000 어느 쪽과도 다름 → 충돌 기록, 조건부 예상 표시 안 함"""
        p = self.plan(PLAN_DOCS["T10"])
        self.assertNowUnconfirmed(p)
        self.assertNoConditional(p)
        self.assertNotIn(200000, ints(p))
        self.assertStated(p, "now", 250000, "mismatch")
        self.assertTrue(any(m["stated"] == 250000 for m in p["mismatch"]))
        self.assertEqual(p["primary"], "check_agency")


# ----- 원본 P3: 차감 표현 3단계 구분 (T11~T13) -----
class PlanP3Tests(PolicyBase):
    def test_t11_already_deducted_with_after_amount(self):
        """T11: '이미 차감되었습니다' + 차감 후 납부액 200,000 → 200,000 확정, 원문과 일치"""
        p = self.plan(PLAN_DOCS["T11"])
        self.assertDeductConfirmed(p, 300000, 200000, 100000)
        self.assertStated(p, "relation", 200000, "match")
        self.assertEqual(p["notices"], [])

    def test_t12_already_deducted_without_after_amount(self):
        """T12 (D2): 300,000이 차감 전인지 후인지 모름 → 다시 빼지 않음, 원래 금액 표시 + 반영 여부 확인 안내"""
        p = self.plan(PLAN_DOCS["T12"])
        self.assertNowUnconfirmed(p)
        self.assertNoConditional(p)
        self.assertNotIn(200000, ints(p))
        self.assertEqual(p["support_details"][0]["stated_amount"]["value"], 100000)  # 지원금 기록 유지
        self.assertEqual([(i["id"], i["value"]) for i in p["pay_items"]], [("p1", 300000)])
        self.assertEqual(p["notices"], ["check_applied"])
        self.assertEqual(p["primary"], "check_agency")

    def test_t13_deduct_and_offset_passive(self):
        """T13: '수강료에서 차감됩니다'·'공제됩니다' → 지원금 적용 후 납부 200,000 (지원금 실제 상태는 unknown)"""
        for key in ("T13", "T13_offset"):
            with self.subTest(case=key):
                text = PLAN_DOCS.get(key) or VARIANT_DOCS[key]
                p = self.plan(text)
                self.assertDeductConfirmed(p, 300000, 200000, 100000)
                self.assertEqual(p["deducted_support"]["items"][0]["actual_status"], "unknown")
                self.assertNoConditional(p)


# ----- 원본 P4: 조건 충족 시 환급 (T14~T16) -----
class PlanP4Tests(PolicyBase):
    def test_t14_exam_conditional_full_refund(self):
        """T14: CORPUS 응시료 서류 → 40,000 확정(single_item), 응시 시 환급 40,000·가능 0~40,000, 부담금 0~40,000"""
        p = self.plan(PLAN_DOCS["T14"])
        self.assertEqual((p["mode"], p["now_pay"]["source"]), ("reimburse", "single_item"))
        self.assertConditionalRefund(p, 40000, 40000, 0)
        self.assertEqual(self.ids(p), ["now", "support:s1:p1", "after_min", "after_max"])
        self.assertTrue(any("응시하면" in c["text"] for c in p["support_details"][0]["conditions"]["payout"]))
        self.assertNoConditional(p)

    def test_t15_partial_refund_keeps_now_pay(self):
        """T15 (D5): 환급 방식은 확인, 금액만 불명('일부') → 지금 낼 금액 40,000 유지, 환급금·부담금만 보류"""
        p = self.plan(PLAN_DOCS["T15"])
        self.assertEqual(self.money(p["now_pay"]), ("confirmed", 40000, "40,000원"))
        self.assertIsNone(p["future_support"]["value"])
        self.assertIsNone(p["expected_burden"]["value"])
        self.assertNotEqual(p["future_support"]["status"], "confirmed")
        self.assertFalse(p["chart_allowed"])
        self.assertNoConditional(p)

    def test_t16_method_conflict(self):
        """T16: '납부 시 차감하거나 납부 후 환급' → 방식 충돌, 확정 안 함"""
        p = self.plan(PLAN_DOCS["T16"])
        self.assertNowUnconfirmed(p)
        self.assertNoConditional(p)
        self.assertEqual(p["primary"], "check_agency")


# ----- 원본 P5: 지원금 지급 예정일 (T17~T19) -----
class PlanP5Tests(PolicyBase):
    def assertPayoutDate(self, p):
        dates = p["support_details"][0]["payout"]["dates"]
        self.assertEqual([(d["date"], d["type"]) for d in dates], [("2027-01-15", "planned")])
        self.assertNotIn("2027-01-15", strs(p["pay_items"]))  # 지급일을 납부 기한으로 연결하지 않음

    def test_t17_payout_date_in_support_line(self):
        """T17: 지원금 줄의 지급 예정일 → 300,000 / 환급 100,000 / 부담금 200,000, 지급일 2027-01-15, 수강료 날짜 2026-12-20"""
        p = self.plan(PLAN_DOCS["T17"])
        self.assertRefundConfirmed(p, 300000, 100000, 200000)
        self.assertPayoutDate(p)
        self.assertIn("2026-12-20", strs(p["pay_items"]))

    def test_t18_separate_payout_date_line(self):
        """T18: 별도 '지급 예정일' 줄 → T17과 같은 금액·지급일 (날짜 없는 수강료에 다른 날짜를 만들지 않음)"""
        p = self.plan(PLAN_DOCS["T18"])
        self.assertRefundConfirmed(p, 300000, 100000, 200000)
        self.assertPayoutDate(p)
        self.assertEqual(p["pay_items"][0]["dates"], [])

    def test_t19_existing_due_date_protected(self):
        """T19: T17 원문 — payment_total 전후 동일, 납부 기한 연결 = 2026-12-20, 지급일은 납부와 연결 안 함"""
        text = PLAN_DOCS["T17"]
        before = copy.deepcopy(rules.payment_total(text, TODAY))
        mp.build_money_plan(text, TODAY)
        after = rules.payment_total(text, TODAY)
        self.assertEqual(after, before)
        self.assertEqual([i["due_date"] for i in after["items"]], ["2026-12-20"])


# ----- 원본 P6: 다양한 차감 표현 (T20~T23) -----
class PlanP6Tests(PolicyBase):
    def assertPlanned(self, p):
        """확정 안 함 / 지원금 100,000·대상 수강료·선차감 방법 유지 / 조건 1개 / 조건부 예상 200,000 (D1-B)"""
        self.assertNowUnconfirmed(p)
        d = p["support_details"][0]
        self.assertEqual(d["stated_amount"]["value"], 100000)
        self.assertEqual([i["cost"] for i in d["items"] if i["role"] == "target"], ["p1"])
        self.assertEqual(d["payout"]["method"]["value"], "deduct")
        self.assertEqual(self.cond_count(d), 1)
        self.assertConditional(p, 200000, "planned", TERMS_300_100)

    def test_t20_planned_variants(self):
        """T20: 차감 예정 표현 6가지 (마지막은 P3-3 수동형 '수강료에서 차감될 예정입니다')"""
        texts = [PLAN_DOCS["T20"]] + [VARIANT_DOCS[f"T20_{i}"] for i in range(1, len(T20_VARIANTS))]
        texts.append(VARIANT_DOCS["T20_passive"])
        self.assertEqual(len(texts), 6)
        for text in texts:
            with self.subTest(line=text.splitlines()[1]):
                self.assertPlanned(self.plan(text))

    def test_t21_planned_noun_not_confirmed(self):
        """T21: '납부 전 예정된 차감' → 200,000을 확정하지 않음 (가장 위험한 잘못된 확정 방지)"""
        p = self.plan(PLAN_DOCS["T21"])
        self.assertNowUnconfirmed(p)
        self.assertConditional(p, 200000, "planned", TERMS_300_100)

    def test_t22_next_month_deduct(self):
        """T22 (D3): 다음 달 고지분 차감·다음 달 예정 → 이번 달 300,000 확정, 다음 달 적용 표시, 다음 달 금액 계산 안 함"""
        for key in ("T22", "T22_planned"):
            with self.subTest(case=key):
                p = self.plan(PLAN_DOCS.get(key) or VARIANT_DOCS[key])
                self.assertEqual(self.money(p["now_pay"]), ("confirmed", 300000, "300,000원"))
                self.assertIsNone(p["deducted_support"]["value"])
                self.assertNotIn(200000, ints(p))  # 다음 달 금액을 계산하지 않음
                ls = p["later_support"]
                self.assertEqual((ls["status"], ls["total"]["value"]), ("stated", 100000))
                self.assertIn("다음 달", ls["period"])
                self.assertNoConditional(p)

    def test_t23_deduct_undecided(self):
        """T23: '공제 여부는 추후 안내'·'차감 가능 여부는 기관에 문의' → 확정 안 함, 200,000 만들지 않음"""
        for key in ("T23", "T23_inquiry"):
            with self.subTest(case=key):
                p = self.plan(PLAN_DOCS.get(key) or VARIANT_DOCS[key])
                self.assertNowUnconfirmed(p)
                self.assertNotIn(200000, ints(p))
                self.assertNoConditional(p)  # 관계가 확인되지 않으면 조건부 예상 금액도 없음


# ----- 원본 P7: 제목 위의 지원금 (T24~T26, D4·D6 적용) -----
class PlanP7Tests(PolicyBase):
    MONEY_VIEW = ("mode", "now_pay", "gross_cost", "deducted_support", "future_support", "expected_burden")

    def view(self, p):
        return {k: (p[k] if k == "mode" else (p[k]["status"], p[k]["value"])) for k in self.MONEY_VIEW}

    def test_t24_support_above_title(self):
        """T24: 지원금 줄이 [제목]보다 위 → 200,000, 제목 아래에 지원금이 있는 같은 서류와 금액 칸이 모두 같음"""
        p = self.plan(PLAN_DOCS["T24"])
        self.assertDeductConfirmed(p, 300000, 200000, 100000)
        same = self.plan(lines_doc(T24_TITLE, T24_SUPPORT, PAY_LINE, T24_METHOD))
        self.assertEqual(self.view(p), self.view(same))

    def test_t25_generic_name_plain_title(self):
        """T25 (D4): 몽글 예시 원문 — 일반 이름 '지원금' + '지원금은 교육비에서 차감됩니다' → T24와 같은 200,000
        제목 3가지([..]·■ ..·장식 없음) 모두 정상 제목으로 분석 (※ document_rules.py 수정 필요 가능 — 미승인)"""
        views = []
        for i, title in enumerate(PLAIN_TITLES):
            with self.subTest(title=title):
                text = VARIANT_DOCS[f"T25_title_{i}"]
                self.assertIn(("교육비 납부 안내문", [T25_COST, T25_METHOD]), headed(text))
                p = self.plan(text)
                self.assertDeductConfirmed(p, 300000, 200000, 100000)
                views.append(self.view(p))
        self.assertEqual(PLAN_DOCS["T25"], VARIANT_DOCS["T25_title_2"])  # 원본 예시 원문 = 장식 없는 제목 변형
        self.assertEqual(len({repr(v) for v in views}), 1)

    def test_t26_unrelated_transport_support(self):
        """T26 (D6): 청년 교통비 지원금은 교육비와 무관 → 합산·차감 안 함, 교육비 300,000 유지, 별도 지원금 표시"""
        p = self.plan(PLAN_DOCS["T26"])
        for v in (250000, 350000):
            self.assertNotIn(v, ints(p))
        self.assertEqual(self.money(p["now_pay"]), ("confirmed", 300000, "300,000원"))
        ls = p["later_support"]
        self.assertEqual([(i["name"], i["value"]) for i in ls["items"]], [("청년 교통비 지원금", 50000)])
        self.assertNotIn("check_relation", p["notices"])
        self.assertNoConditional(p)


# ----- 원본 P8: 지원금 조건과 납부 조건 구분 (T27·T28, D7 적용) -----
class PlanP8Tests(PolicyBase):
    def test_t27_support_condition_line_with_bound(self):
        """T27: '출석률 80% 이상인 경우 지급' 조건 줄 → 300,000 확정, 환급 충족 시 100,000(0~100,000), 부담금 200,000~300,000"""
        p = self.plan(PLAN_DOCS["T27"])
        self.assertEqual((p["mode"], p["primary"]), ("reimburse", "amount"))
        self.assertConditionalRefund(p, 300000, 100000, 200000)
        self.assertTrue(any("출석률 80% 이상" in c["text"] for c in p["support_details"][0]["conditions"]["payout"]))

    def test_t28_unlinked_payout_condition(self):
        """T28 (D7): 일반 이름 조건 줄 '출석률 80% 이상인 경우 지원금 지급' — 어느 지원금인지 불확실
        - 독립 검증된 현재 납부액 300,000 유지 / 지원금 금액·지원 총액·원문 조건 보존
        - 조건을 지원금에 임의 연결하지 않음 / 지원금 전액 수령 시 부담금 200,000은 조건부로만 표시
        - 환급·실제 수령 완료로 확정하지 않음"""
        p = self.plan(PLAN_DOCS["T28"])
        self.assertEqual(self.money(p["now_pay"]), ("confirmed", 300000, "300,000원"))
        d = p["support_details"][0]
        self.assertEqual(d["stated_amount"]["value"], 100000)
        self.assertEqual(p["support_totals"]["confirmed"], 100000)
        self.assertTrue(any("출석률 80% 이상" in s for s in strs(p)))  # 조건 원문을 버리지 않음
        self.assertIn("unlinked_condition", p["notices"])
        self.assertEqual(d["conditions"]["payout"], [])            # 임의 연결 금지
        self.assertNotEqual(d["payout_condition"], "conditional")
        b = p["expected_burden"]
        self.assertEqual((b["status"], b["value"], b["min"]["value"], b["max"]["value"]), ("range", None, 200000, 300000))
        self.assertEqual((b["if_met"]["min"]["value"], b["if_met"]["max"]["value"]), (200000, 200000))
        self.assertNotEqual(p["future_support"]["status"], "confirmed")  # 환급 확정 금지
        self.assertFalse(p["chart_allowed"])
        self.assertEqual(d["actual_status"], "unknown")
        self.assertNoConditional(p)


# ----- 원본 ③④⑤: 원문 명시 금액 서류 (T29~T34) -----
class PlanStatedTests(PolicyBase):
    def test_t29_stated_with_unverified_support(self):
        """T29: 수강료·교육비 지원금·'납부하실 금액 250,000원' → A안 250,000 확정(stated_only), 관계 불명확, 계산 없음"""
        p = self.plan(PLAN_DOCS["T29"])
        self.assertEqual(self.money(p["now_pay"]), ("confirmed", 250000, "250,000원"))
        self.assertEqual(p["now_pay"]["source"], "stated_only")
        self.assertNotEqual(p["relation_status"], "verified")
        self.assertEqual((p["expected_burden"]["value"], p["steps"], p["chart_allowed"]), (None, [], False))
        self.assertStated(p, "now", 250000, "not_compared")
        self.assertNoConditional(p)

    def test_t30_stated_only_document(self):
        """T30: 건강보험료 '납부하실 금액 125,000원'만 → 125,000 확정(stated)"""
        p = self.plan(PLAN_DOCS["T30"])
        self.assertEqual(self.money(p["now_pay"]), ("confirmed", 125000, "125,000원"))
        self.assertEqual(p["now_pay"]["source"], "stated")
        self.assertStated(p, "now", 125000, "not_compared")

    def test_t31_stated_and_item_match(self):
        """T31: T30 + '건강보험료: 125,000원' → 125,000 확정(single_item), 충돌 없음"""
        p = self.plan(PLAN_DOCS["T31"])
        self.assertEqual(self.money(p["now_pay"]), ("confirmed", 125000, "125,000원"))
        self.assertEqual((p["now_pay"]["source"], p["mismatch"]), ("single_item", []))
        self.assertStated(p, "now", 125000, "match")

    def test_t32_stated_290000_mismatch(self):
        """T32: 수강료 300,000 + '납부하실 금액 290,000원' → 확정 안 함, 충돌 (원문 290,000 / 계산 300,000 / -10,000)"""
        p = self.plan(PLAN_DOCS["T32"])
        self.assertEqual((p["now_pay"]["status"], p["now_pay"]["value"], p["now_pay"]["reason"]),
                         ("check", None, "mismatch"))
        m = p["mismatch"][0]
        self.assertEqual((m["kind"], m["stated"], m["computed"], m["diff"]), ("now", 290000, 300000, -10000))
        self.assertStated(p, "now", 290000, "mismatch")

    def test_t33_refund_burden_match(self):
        """T33: '지원금 환급 후 실부담액 200,000원' → 300,000·부담금 200,000 확정, 충돌 없음"""
        p = self.plan(PLAN_DOCS["T33"])
        self.assertRefundConfirmed(p, 300000, 100000, 200000)
        self.assertEqual(p["mismatch"], [])
        self.assertStated(p, None, 200000, "match")

    def test_t34_refund_burden_mismatch(self):
        """T34: 실부담액 250,000원 → 현재 납부액 300,000 유지, 부담금 확정 취소, 충돌 대상 = 예상 부담금"""
        p = self.plan(PLAN_DOCS["T34"])
        self.assertEqual(self.money(p["now_pay"]), ("confirmed", 300000, "300,000원"))
        self.assertEqual((p["expected_burden"]["status"], p["expected_burden"]["value"]), ("check", None))
        self.assertEqual([(m["target"], m["stated"]) for m in p["mismatch"]], [("expected_burden", 250000)])
        self.assertStated(p, None, 250000, "mismatch")
        self.assertFalse(p["chart_allowed"])


# ----- 원본 ⑧: B안 공백 대체 (T35·T36, _verify_masked 직접 호출) -----
class PlanMaskTests(Base):
    def masked(self, text):
        rel = mp.analyze_relations(text, TODAY)
        pos = {REFUND_LINE: mp._line_positions(rel["sections"], REFUND_LINE)[0]}
        return rel, pos, mp._mask_text(text, {REFUND_LINE})

    def test_t35_allowed_last_line_masks(self):
        """T35: 줄바꿈 없는 마지막 줄을 공백 한 칸으로 / CRLF 원문의 마지막 줄 가림 → 모두 통과(None)"""
        base = REFUND_DOCS["last"][0]
        for name, text in (("lf_last", base), ("crlf_last", base.replace("\n", "\r\n"))):
            with self.subTest(case=name):
                rel, pos, work = self.masked(text)
                self.assertIsNotNone(work)
                self.assertTrue(work.endswith(" "))
                self.assertIsNone(mp._verify_masked(text, work, TODAY, rel, pos))

    def test_t36_rejected_masks(self):
        """T36: 마지막이 아닌 줄 공백 대체 / 마지막 줄 공백 두 칸 / 마지막 줄 빈 글자 / 가리지 않은 줄 끝 공백 추가 → 차단"""
        text = REFUND_DOCS["last"][0]
        rel, pos, work = self.masked(text)
        rows = work.splitlines(keepends=True)   # 0 제목 / 1 수강료 / 2 지원금(마지막)
        cases = (("non_last_space", 1, " \n", "mask_position"),
                 ("last_two_spaces", 2, "  ", "mask_position"),
                 ("last_empty", 2, "", "mask_structure"),
                 ("unmasked_trailing_space", 1, PAY_LINE + " \n", "mask_position"))
        for name, i, value, code in cases:
            with self.subTest(case=name):
                bad = "".join(rows[:i] + [value] + rows[i + 1:])
                self.assertEqual(mp._verify_masked(text, bad, TODAY, rel, pos), code)


# ----- 원본 ⑩: 다른 '예정' 표현 (T37·T38) -----
class PlanOtherPlannedTests(PolicyBase):
    def test_t37_refund_planned(self):
        """T37: '납부 후 환급 예정' → 기존 환급 서류와 같음 (300,000 / 100,000 / 200,000)"""
        p = self.plan(PLAN_DOCS["T37"])
        self.assertRefundConfirmed(p, 300000, 100000, 200000)
        self.assertNoConditional(p)

    def test_t38_pay_planned_date(self):
        """T38: '납부 예정일: 2026년 12월 20일' + 환급 줄 → 같은 금액, 수강료 날짜 2026-12-20"""
        p = self.plan(PLAN_DOCS["T38"])
        self.assertRefundConfirmed(p, 300000, 100000, 200000)
        self.assertIn("2026-12-20", strs(p["pay_items"]))


# ----- 원본 ⑫: 연결되지 않은 차감 예정 (T39·T40) -----
class PlanUnlinkedPlannedTests(PolicyBase):
    def test_t39_unlinked_planned_relation(self):
        """T39: '지원금은 납부 전 차감 예정입니다'(일반 이름) → unlinked_relation, 관계 미검증, 조건 기록 안 함, 200,000 없음"""
        text = PLAN_DOCS["T39"]
        rel = mp.analyze_relations(text, TODAY)
        self.assertIn("unlinked_relation", [i["code"] for i in rel["doc_issues"]])
        p = self.plan(text)
        d = p["support_details"][0]
        self.assertEqual((d["relation_status"], self.cond_count(d)), ("unverified", 0))
        self.assertNowUnconfirmed(p)
        self.assertNotIn(200000, ints(p))
        self.assertNoConditional(p)

    def test_t40_planned_condition_on_one_of_two_supports(self):
        """T40: 수강료 지원금(납부 전 차감)·교재비 지원금 + '교재비 지원금은 납부 전 차감 예정' → 조건은 교재비에만, 확정 안 함
        (D1-B) 조건부 예상 = 350,000 - 100,000 - 20,000 = 230,000 (확정 칸에는 없음)"""
        p = self.plan(PLAN_DOCS["T40"])
        tuition, book = self.detail(p, "수강료 지원금"), self.detail(p, "교재비 지원금")
        self.assertEqual((self.cond_count(tuition), self.cond_count(book)), (0, 1))
        self.assertNowUnconfirmed(p)
        self.assertConditional(p, 230000, "planned",
                               [("p1", 300000, "add"), ("p2", 50000, "add"), ("s1", 100000, "subtract"),
                                ("s2", 20000, "subtract")])


# ----- 원본 추가 누락 사례 (T41~T44) -----
class PlanExtraTests(PolicyBase):
    def test_t41_support_total_not_double_counted(self):
        """T41: 전체 450,000 / 지원 45,000 + 55,000 / 합계 100,000 대조 일치 / 최종 350,000 (200,000으로 중복 합산 금지)"""
        p = self.plan(PLAN_DOCS["T41"])
        self.assertDeductConfirmed(p, 450000, 350000, 100000)
        self.assertEqual(p["gross_cost"]["source"], "items_sum")
        self.assertEqual(p["support_totals"]["confirmed"], 100000)
        self.assertEqual(sorted(d["stated_amount"]["value"] for d in p["support_details"]), [45000, 55000])
        self.assertStated(p, "relation", 350000, "match")
        for v in (200000, 250000):
            self.assertNotIn(v, ints(p))

    def test_t42_new_field_tamper_blocked(self):
        """T42: 신규 칸(서류 명시 납부액·조건부 예상·다음 달 적용) 조작 → 형식 검사 또는 원문 재검증이 차단"""
        cases = (("conditional_pay", PLAN_DOCS["T07"]), ("stated_pay", PLAN_DOCS["T07"]),
                 ("later_support", PLAN_DOCS["T22"]))
        def part(plan, key):
            """조작할 금액 칸 (원문 명시 납부액은 목록의 첫 기록, 별도 지원금은 총액)"""
            if key == "later_support":
                return plan[key]["total"]
            return plan[key][0] if key == "stated_pay" else plan[key]

        for key, text in cases:
            with self.subTest(field=key):
                base = mp._as_stored(mp.build_money_plan(text, TODAY))
                tgt = part(base, key)
                p = copy.deepcopy(base)
                part(p, key)["amount"] = "1원"  # 금액·표시 불일치
                self.assertTrue(self.errs(p))
                p = copy.deepcopy(base)
                set_money(part(p, key), tgt["value"] + 10000)
                self.not_verified(p, text)

    def test_t43_all_new_documents_common_conditions(self):
        """T43: 신규 서류 전체 — 형식 검사 통과·원문 재검증 verified·실수 없음·actual_status unknown·미확정 값 None"""
        for name, text in ALL_H_DOCS.items():
            with self.subTest(doc=name):
                p = self.plan(text)
                for key in MONEY_FIELDS:
                    if p[key]["status"] != "confirmed":
                        self.assertIsNone(p[key]["value"])

    def test_t44_all_new_documents_payment_total_unchanged(self):
        """T44: 신규 서류 전체 — payment_total 결과가 금액 계획 생성 전후로 같음"""
        for name, text in ALL_H_DOCS.items():
            with self.subTest(doc=name):
                before = copy.deepcopy(rules.payment_total(text, TODAY))
                mp.build_money_plan(text, TODAY)
                self.assertEqual(rules.payment_total(text, TODAY), before)


# ----- 승인된 추가 5개 (D4·D6 반대 사례, 신규 필드별 원문 재검증 조작) -----
class ApprovedExtraTests(PolicyBase):
    def test_x1_d4_single_generic_support_not_linked(self):
        """추가1 (D4 반대): 지원금이 하나뿐이라는 이유만으로 연결하지 않음 → 확인 필요"""
        p = self.plan(SAFETY_DOCS["generic_only"])
        self.assertNowUnconfirmed(p)
        self.assertNotIn(200000, ints(p))
        self.assertTrue(all(d["relation_status"] == "unverified" for d in p["support_details"]))
        self.assertIn("check_relation", p["notices"])
        self.assertNoConditional(p)

    def test_x2_d6_unclear_relation_needs_check(self):
        """추가2 (D6): 관련 여부가 불확실한 지원금 → 지금 낼 금액 확정하지 않고 확인 필요"""
        p = self.plan(SAFETY_DOCS["unsure_support"])
        self.assertNowUnconfirmed(p)
        self.assertNotIn(100000, ints(p))
        self.assertIn("check_relation", p["notices"])
        self.assertEqual(p["primary"], "check_agency")

    def test_x3_conditional_pay_tamper_not_verified(self):
        """추가3: 조건부 예상 금액·계산 근거·근거 종류 조작 → 원문 재검증 통과 안 함"""
        base = mp._as_stored(mp.build_money_plan(DOC_DEDUCT_PLANNED, TODAY))
        for change in ("value", "term", "basis"):
            with self.subTest(change=change):
                p = copy.deepcopy(base)
                if change == "value":
                    set_money(p["conditional_pay"], 210000)
                elif change == "term":
                    p["conditional_pay"]["terms"][1]["value"] = 90000
                else:
                    p["conditional_pay"]["basis"] = "condition"
                self.not_verified(p, DOC_DEDUCT_PLANNED)

    def test_x4_stated_pay_tamper_not_verified(self):
        """추가4: 원문 납부액 기록(값·비교 결과) 조작·기록 삭제·같은 기록 중복 → 재검증 통과 안 함"""
        text = DEDUCT_DOCS["first"][0]
        base = mp._as_stored(mp.build_money_plan(text, TODAY))
        for change in ("value", "compare", "delete", "duplicate"):
            with self.subTest(change=change):
                p = copy.deepcopy(base)
                if change == "value":
                    set_money(p["stated_pay"][0], 210000)
                elif change == "compare":
                    p["stated_pay"][0]["compare"] = "mismatch"
                elif change == "delete":
                    p["stated_pay"].pop(0)
                else:
                    p["stated_pay"].append(copy.deepcopy(p["stated_pay"][0]))
                    self.assertErr(p, "duplicate_id:stated_pay")
                self.not_verified(p, text)

    def test_x5_later_support_tamper_not_verified(self):
        """추가5: 다음 기간 지원금 총액·세부 항목 조작 → 재검증 통과 안 함"""
        text = SAFETY_DOCS["bill_next_month"]
        base = mp._as_stored(mp.build_money_plan(text, TODAY))
        for change in ("total", "item"):
            with self.subTest(change=change):
                p = copy.deepcopy(base)
                if change == "total":
                    set_money(p["later_support"]["total"], 40000)
                else:
                    p["later_support"]["items"][0]["value"] = 40000
                self.not_verified(p, text)


# ----- 승인된 B안 추가 차단 테스트 1개 -----
class ApprovedMaskBlockTests(Base):
    def test_b1_mask_only_at_approved_position(self):
        """B안 추가 차단: 승인된 줄만 정해진 글자(_mask_fill)로 바뀌어야 함 — 줄 위치·줄바꿈 보존, 가리지 않은 줄 변경 차단"""
        bad_codes = {"mask_position", "mask_structure"}
        for key in ("middle", "last"):
            text, _, _ = REFUND_DOCS[key]
            rel = mp.analyze_relations(text, TODAY)
            pos = {REFUND_LINE: mp._line_positions(rel["sections"], REFUND_LINE)[0]}
            ok = mp._mask_text(text, {REFUND_LINE})
            with self.subTest(position=key, case="approved"):
                self.assertIsNotNone(ok)
                self.assertIsNone(mp._verify_masked(text, ok, TODAY, rel, pos))
            rows = ok.splitlines(keepends=True)
            # 줄 번호: 0 제목 / 1 수강료 / 2 지원금 / (middle) 3 안내 줄(마지막 줄, 줄바꿈 없음)
            cases = {"pay_line_masked": (1, "\n"),                       # 승인되지 않은 납부 줄 가림
                     "pay_amount_changed": (1, "- 수강료: 310,000원\n"),  # 가리지 않은 줄 변경
                     "pay_crlf": (1, "- 수강료: 300,000원\r\n"),         # 줄바꿈 형식 변경
                     "title_blank": (0, " \n")}                           # 제목 줄 공백 대체
            if key == "middle":
                cases.update({"note_space": (3, " "),                     # 마지막 안내 줄 공백 대체
                              "support_space_eol": (2, " \n")})           # 승인 줄도 정해진 글자만
            else:
                cases.update({"support_empty": (2, ""),                   # 마지막 줄을 없앰
                              "support_two_spaces": (2, "  ")})           # 공백 한 칸이 아닌 대체
            for name, (i, value) in cases.items():
                with self.subTest(position=key, case=name):
                    work = "".join(rows[:i] + [value] + rows[i + 1:])
                    self.assertIn(mp._verify_masked(text, work, TODAY, rel, pos), bad_codes)


# ----- 일반 제목 안전성 S1·S2 -----
class HeadingSafetyTests(Base):
    def test_s1_body_sentence_is_not_heading(self):
        """S1: 일반 제목 서류의 본문 문장(금액·기호 없는 안내 문장)을 제목으로 오인하지 않음"""
        body = "아래 금액을 기한 내에 납부해 주세요."
        for title in PLAIN_TITLES:
            with self.subTest(title=title):
                text = doc_titled(title, body, PAY_LINE, REFUND_LINE)
                self.assertEqual(headed(text), [("교육비 납부 안내문", [body, PAY_LINE, REFUND_LINE])])

    def test_s2_existing_document_structure_unchanged(self):
        """S2: 기존 가상 서류(대괄호 제목)의 제목·본문 구조가 그대로 (제목 인식 변경의 영향 확인)"""
        texts = (list(CORPUS.values()) + [v[0] for v in DEDUCT_DOCS.values()] + [v[0] for v in REFUND_DOCS.values()]
                 + [v[0] for v in RATE_DOCS.values()] + [DOC_DEDUCT_PLANNED])
        for text in texts:
            with self.subTest(text=text.splitlines()[1]):
                first, *body = text.splitlines()
                self.assertEqual(headed(text), [(first.strip()[1:-1], [ln.strip() for ln in body])])


# ----- 추가 안전성 사례 (원본 계획 밖 — 원본 사례를 대체하지 않고 더함) -----
class SafetyCaseTests(PolicyBase):
    def test_a01_note_line_between_pays(self):
        """안전: 금액·조건 없는 안내 줄이 납부 항목 사이에 있어도 같은 묶음"""
        p = self.plan(SAFETY_DOCS["note_between"])
        self.assertEqual((p["gross_cost"]["value"], p["gross_cost"]["source"]), (100000, "items_sum"))
        self.assertRefundConfirmed(p, 100000, 50000, 50000)

    def test_a02_optional_pay_line_between_pays(self):
        """안전 반대: 사이 줄이 납부 조건(희망자만)이면 합계·현재 납부액 확정 안 함"""
        p = self.plan(SAFETY_DOCS["optional_between"])
        self.assertIsNone(p["now_pay"]["value"])
        self.assertIsNone(p["expected_burden"]["value"])
        self.assertFalse(p["chart_allowed"])
        self.assertNoConditional(p)

    def test_a03_negated_deduct(self):
        """안전 반대: '차감되지 않습니다'를 선차감으로 보지 않음"""
        p = self.plan(SAFETY_DOCS["negated_deduct"])
        self.assertNotIn(200000, ints(p))
        self.assertIsNone(p["deducted_support"]["value"])
        self.assertTrue(all(d["payout"]["pre_deduct"] is not True for d in p["support_details"]))
        self.assertNoConditional(p)

    def test_a04_selection_condition_deduct(self):
        """안전 (D1-B): '선정된 경우 납부 전 차감' → 조건부(condition) 예상 금액, 조건 원문 보존"""
        p = self.plan(SAFETY_DOCS["selected_deduct"])
        self.assertNowUnconfirmed(p)
        c = self.assertConditional(p, 200000, "condition", TERMS_300_100)
        self.assertTrue(any("선정" in x["text"] for x in c["conditions"]))

    def test_a05_planned_deduct_two_pays(self):
        """안전 (D1-B): 항목 2개 중 교재비에만 차감 예정 → 조건부 예상 80,000"""
        p = self.plan(SAFETY_DOCS["two_pays_planned"])
        self.assertNowUnconfirmed(p)
        self.assertConditional(p, 80000, "planned",
                               [("p1", 40000, "add"), ("p2", 60000, "add"), ("s1", 20000, "subtract")])

    def test_a06_generic_planned_without_cost(self):
        """안전 (D1-B): 대상 비용이 없는 '지원금 차감 예정' → 조건부 예상 금액도 만들지 않음"""
        p = self.plan(SAFETY_DOCS["generic_planned"])
        self.assertNowUnconfirmed(p)
        self.assertNoConditional(p)
        self.assertNotIn(200000, ints(p))

    def test_a07_planned_variants_more(self):
        """안전 (P6): 추가 차감 예정 표현 (공제 예정·예정된 차감 금액·추후 차감할 예정), 첫 줄·마지막 줄"""
        for line in SAFETY_PLANNED_VARIANTS:
            for text in (doc(line, PAY_LINE), doc(PAY_LINE, line)):
                with self.subTest(line=line, first=text.splitlines()[1] == line):
                    p = self.plan(text)
                    self.assertNowUnconfirmed(p)
                    self.assertConditional(p, 200000, "planned", TERMS_300_100)

    def test_a08_exam_unconditional_full_refund(self):
        """안전 (P4): '납부한 응시료는 시험 종료 후 전액 환급' → 납부 후 환급 확정 (부담금 0원)"""
        p = self.plan(SAFETY_DOCS["exam_full"])
        self.assertRefundConfirmed(p, 40000, 40000, 0)

    def test_a09_refund_with_same_line_condition(self):
        """안전 (D5): 환급 방식 명확 + 같은 줄 지급 조건 → 지금 낼 금액 확정, 부담금 범위"""
        p = self.plan(SAFETY_DOCS["linked_condition"])
        self.assertConditionalRefund(p, 300000, 100000, 200000)
        self.assertNoConditional(p)

    def test_a10_payout_date_same_line(self):
        """안전 (P5): 지원금 줄 안 지급 예정일 → 가림 허용, 지급일 보존, 납부 기한 2026-12-20 보호"""
        text = SAFETY_DOCS["same_line_date"]
        rel, calc, b = analyze(text)
        self.assertEqual(b["gross_status"], "confirmed")
        p = self.plan(text)
        self.assertRefundConfirmed(p, 300000, 100000, 200000)
        self.assertIn("2027-01-15", [d["date"] for d in p["support_details"][0]["payout"]["dates"]])
        self.assertNotIn("2027-01-15", strs(p["pay_items"]))
        self.assertEqual([i["due_date"] for i in rules.payment_total(text, TODAY)["items"]], ["2026-12-20"])

    def test_a11_mixed_date_line_not_masked(self):
        """안전 반대 (P5): 지급일과 납부 기한이 한 줄에 섞이면 가리지 않고, 지급일을 납부 기한으로 쓰지 않음"""
        text = SAFETY_DOCS["mixed_date_line"]
        rel, calc, b = analyze(text)
        self.assertEqual(b["masked_lines"], [])
        p = self.plan(text)
        self.assertNotIn(200000, ints(p))
        self.assertNotIn("2027-01-15", strs(p["pay_items"]))
        self.assertNotIn("2027-01-15", [i.get("due_date") for i in rules.payment_total(text, TODAY)["items"]])

    def test_a12_no_date_document_gets_no_date(self):
        """안전 (P5): 날짜가 없는 서류에는 다른 서류의 날짜를 만들지 않음"""
        p = self.plan(REFUND_DOCS["first"][0])
        self.assertEqual(p["pay_items"][0]["dates"], [])
        pay = p["support_details"][0]["payout"]
        self.assertEqual((pay["dates"], pay["periods"], pay["relative"]), ([], [], []))

    def test_a13_bill_next_month_support(self):
        """안전 (D3): 관리비 서류의 다음 달 차감 지원금 → 이번 달 150,000 확정, 다음 달 지원금 총액·항목·근거 보존"""
        p = self.plan(SAFETY_DOCS["bill_next_month"])
        self.assertEqual(self.money(p["now_pay"]), ("confirmed", 150000, "150,000원"))
        self.assertNotIn(120000, ints(p))
        ls = p["later_support"]
        self.assertEqual((ls["status"], ls["total"]["value"]), ("stated", 30000))
        self.assertEqual([(i["name"], i["value"]) for i in ls["items"]], [("에너지 지원금", 30000)])
        self.assertTrue(ls["evidence"])

    def test_a14_bill_next_month_rate_without_cost(self):
        """안전 (D3): 다음 달 비용이 없는 비율 지원 → 다음 달 금액 계산 안 함, 비율·근거만 보존"""
        p = self.plan(SAFETY_DOCS["bill_next_rate"])
        self.assertEqual(self.money(p["now_pay"]), ("confirmed", 150000, "150,000원"))
        for v in (15000, 135000):
            self.assertNotIn(v, ints(p))
        ls = p["later_support"]
        self.assertEqual((ls["status"], ls["total"], ls["items"][0]["rate"]), ("stated", None, "10%"))

    def test_a15_generic_name_with_relation_clause(self):
        """안전 (D4): 일반 이름이어도 '수강료에서 차감' 관계 문장 + 차감 후 납부액 → 정상 계산"""
        p = self.plan(SAFETY_DOCS["generic_relation"])
        self.assertDeductConfirmed(p, 300000, 200000, 100000)

    def test_a16_generic_name_other_cost(self):
        """안전 반대 (D4): 관계 문장의 비용(교재비)이 서류에 없으면 수강료에 연결하지 않음"""
        p = self.plan(SAFETY_DOCS["generic_other_cost"])
        self.assertNotIn(200000, ints(p))
        self.assertTrue(all(i["role"] != "target" for d in p["support_details"] for i in d["items"]))
        self.assertNoConditional(p)

    def test_a17_explicit_unrelated_support(self):
        """안전 (D6): '수강료와 관계없이' 명시 → 300,000 유지, 별도 지원금 200,000 표시"""
        p = self.plan(SAFETY_DOCS["unrelated_explicit"])
        self.assertEqual(self.money(p["now_pay"]), ("confirmed", 300000, "300,000원"))
        self.assertNotIn(100000, ints(p))
        self.assertEqual(p["later_support"]["total"]["value"], 200000)
        self.assertNoConditional(p)

    def test_a18_same_line_bound_condition(self):
        """안전 (P8): 지원금 줄 안의 '출석률 80% 이상 시' → 납부 조건으로 오인하지 않음"""
        p = self.plan(SAFETY_DOCS["same_line_bound"])
        self.assertConditionalRefund(p, 300000, 100000, 200000)

    def test_a19_stated_now_mismatch_synthetic(self):
        """안전: 합성 S11 '납부하실 금액 290,000원' → stated_pay mismatch, 확정 안 함"""
        p = plan_of(case_s11())
        sp = self.stated_entry(p, "now", 290000)
        self.assertEqual((sp["name"], sp["compare"]), ("납부하실 금액", "mismatch"))
        self.assertIsNone(p["now_pay"]["value"])
        self.assertClean(p)

    def test_a20_stated_after_deduct_match_g_docs(self):
        """안전: 기존 G 정상 선차감 서류 3개 위치 모두 stated_pay match, 납부액은 계산값"""
        for key, (text, *_) in DEDUCT_DOCS.items():
            with self.subTest(position=key):
                p = self.plan(text)
                self.assertStated(p, "relation", 200000, "match")
                self.assertEqual(p["now_pay"]["source"], "calculated")

    def test_a21_mask_support_and_burden_lines(self):
        """안전: 확인된 환급 지원금 줄·원문 본인 부담금 줄만 가리고, 납부 줄은 가리지 않음"""
        rel, calc, b = analyze(SAFETY_DOCS["burden_line_mask"])
        self.assertEqual((b["gross_status"], b["gross_cost"]["amount"]), ("confirmed", 300000))
        self.assertEqual(b["masked_lines"], sorted([REFUND_LINE, "- 본인 부담금: 200,000원"]))

    def test_a22_multi_refund_conditions_separate(self):
        """안전: 수료 조건은 교재비 지원금에만, 실습비 지원금으로 옮기지 않음"""
        p = self.plan(SAFETY_DOCS["multi_refund_conditions"])
        self.assertEqual(self.money(p["now_pay"]), ("confirmed", 100000, "100,000원"))
        book, lab = self.detail(p, "교재비 지원금"), self.detail(p, "실습비 지원금")
        self.assertTrue(any("수료" in c["text"] for c in book["conditions"]["payout"]))
        self.assertEqual(lab["conditions"]["payout"], [])
        self.assertNotEqual(p["expected_burden"]["status"], "confirmed")

    def test_a23_total_line_refund(self):
        """안전: 환급 서류의 '지원금 합계' 줄도 전체 비용을 items_only로 막지 않음"""
        p = self.plan(SAFETY_DOCS["total_line_refund"])
        self.assertEqual((p["gross_cost"]["status"], p["gross_cost"]["source"]), ("confirmed", "items_sum"))
        self.assertRefundConfirmed(p, 100000, 50000, 50000)

    def test_a24_separate_supports_total_and_items(self):
        """안전 (D6): 별도 지급 지원금 2개 → later_support 총액 50,000·세부 항목·근거, 납부액 그대로"""
        p = self.plan(SAFETY_DOCS["separate_two"])
        self.assertEqual(self.money(p["now_pay"]), ("confirmed", 300000, "300,000원"))
        ls = p["later_support"]
        self.assertEqual((ls["status"], ls["total"]["value"]), ("stated", 50000))
        self.assertEqual([(i["name"], i["value"]) for i in ls["items"]], [("교통 지원금", 20000), ("식비 지원금", 30000)])
        self.assertNotIn(250000, ints(p))


def case_cond_two_pays(amount=100000):
    """조건부 정액 선차감 + 납부 항목 2개: 수강료 300,000 대상(지원금 amount, 수료 시 지급) / 교재비 50,000 지원 언급 없음
    정상(100,000)이면 조건부 예상 = 350,000 - 100,000 = 250,000"""
    p1, p2 = pay("p1", "수강료", 300000, 1), pay("p2", "교재비", 50000, 2)
    s1 = support("s1", "수강료 지원금", 10, [p1], amount=amount, method="deduct", conditional=True)
    return rel_of([p1, p2], [s1]), basis_of([p1, p2])


def case_cond_mixed_stated():
    """S9(조건부 선차감 → 예상 200,000) + 원문 금액 3개:
    차감 후 납부액 200,000(예상과 같음) / 총 납부액 250,000(충돌) / 총 납부액 300,000(차감 전 전체 비용과 같음)"""
    rel, basis = case_s9()
    rows = (("t1", "relation", "지원금 차감 후 납부액", 200000, 3), ("t2", "total", "총 납부액", 250000, 4),
            ("t3", "total", "총 납부액", 300000, 5))
    rel["stated"] = [{"id": i, "kind": k, "name": n, "amount": v, "evidence": f"- {n}: {v:,}원"}
                     for i, k, n, v, _ in rows]
    basis["stated_candidates"] = [{"id": i, "kind": k, "name": n, "amount": v, "text": f"{v:,}원",
                                   "evidence": f"- {n}: {v:,}원", "line_ref": [0, ln], "reasons": ["needs_compare"]}
                                  for i, k, n, v, ln in rows]
    return rel, basis


# ----- 신규 필드 안전성 (기본값·혼용 금지·안내 코드·형식 검사) -----
class NewFieldSafetyTests(PolicyBase):
    def test_f01_new_fields_default_none(self):
        """해당 정보가 없는 서류의 신규 칸은 none·None·빈 목록"""
        for fn in (case_s1, case_s2, case_s4, case_s5, case_s10, case_two_deduct):
            with self.subTest(case=fn.__name__):
                p = plan_of(fn())
                for k in NEW_KEYS:
                    self.assertIn(k, p)
                self.assertEqual((p["conditional_pay"]["status"], p["conditional_pay"]["value"]), ("none", None))
                self.assertEqual(p["stated_pay"], [])
                ls = p["later_support"]
                self.assertEqual((ls["status"], ls["total"], ls["items"]), ("none", None, []))
                self.assertEqual(p["notices"], [])
                self.assertClean(p)

    def test_f02_conditional_deduct_synthetic(self):
        """조건부 선차감(합성 S9) → 확정 칸은 비우고 conditional_pay(condition) 200,000"""
        p = plan_of(case_s9())
        self.assertNowUnconfirmed(p)
        c = self.assertConditional(p, 200000, "condition", TERMS_300_100)
        self.assertEqual([x["text"] for x in c["conditions"]], ["수료 시 지급"])
        self.assertClean(p)

    def test_f03_confirmed_now_has_no_conditional(self):
        """지금 낼 금액이 확정된 서류에는 조건부 예상 납부액을 함께 만들지 않음 (혼용 금지)"""
        for fn in ALL_NORMAL_CASES:
            p = plan_of(fn())
            if p["now_pay"]["status"] == "confirmed":
                with self.subTest(case=fn.__name__):
                    self.assertNoConditional(p)

    def test_f04_conditional_refund_burden_kept_separately(self):
        """D5·D7: 조건부 환급 후 예상 부담금은 expected_burden(범위·조건 충족 시)에 따로 — conditional_pay와 섞지 않음"""
        p = plan_of(case_s3())
        self.assertEqual(self.money(p["now_pay"]), ("confirmed", 300000, "300,000원"))
        b = p["expected_burden"]
        self.assertEqual((b["status"], b["min"]["value"], b["max"]["value"]), ("range", 200000, 300000))
        self.assertNoConditional(p)
        self.assertClean(p)

    def test_f05_notices_are_fixed_codes(self):
        """notices에는 정해진 코드만 (원문·금액·자유 문장 없음), 중복 없음"""
        for name, text in {**ALL_H_DOCS, **{f"corpus_{k}": v for k, v in CORPUS.items()}}.items():
            with self.subTest(doc=name):
                notices = mp.build_money_plan(text, TODAY)["notices"]
                self.assertIsInstance(notices, list)
                for code in notices:
                    self.assertIn(code, NOTICE_CODES)
                    self.assertRegex(code, CODE_RE)
                self.assertEqual(len(notices), len(set(notices)))

    def test_f06_later_support_none_without_later_text(self):
        """다음 기간·별도 지급 문구가 없는 서류는 later_support가 none"""
        texts = ([v[0] for v in DEDUCT_DOCS.values()] + [v[0] for v in REFUND_DOCS.values()]
                 + [v[0] for v in RATE_DOCS.values()] + [TEXT_D, CORPUS["pay_single"]])
        for text in texts:
            with self.subTest(text=text.splitlines()[1]):
                ls = mp.build_money_plan(text, TODAY)["later_support"]
                self.assertEqual((ls["status"], ls["total"], ls["items"]), ("none", None, []))

    def test_f07_conditional_value_type(self):
        """형식: 조건부 예상 금액의 실수·bool·문자열·음수 → 형식 오류"""
        for value in (200000.0, True, "200000", -1):
            with self.subTest(value=value):
                p = stored(case_s9)
                p["conditional_pay"]["value"] = value
                self.assertErr(p, "type:plan.conditional_pay.value")

    def test_f08_conditional_value_text_mismatch(self):
        """형식: 금액과 표시 문자열 불일치 → 형식 오류"""
        p = stored(case_s9)
        p["conditional_pay"]["amount"] = "200,001원"
        self.assertErr(p, "money:plan.conditional_pay.value")

    def test_f09_conditional_status_and_mixing(self):
        """형식: status none인데 금액 있음 / 확정 납부액과 조건부 금액이 함께 있음 → 차단"""
        p = stored(case_s1)
        set_money(p["conditional_pay"], 250000)
        self.assertErr(p, "status:conditional_pay")
        p = stored(case_s1)
        p["conditional_pay"].update(status="conditional", kind="now", basis="condition")
        set_money(p["conditional_pay"], 150000)
        self.assertErr(p, "mixed:conditional_pay")

    def test_f10_notices_unknown_code(self):
        """형식: 정해진 코드가 아닌 안내·자유 문장 → 형식 오류"""
        for bad in (["unknown_code"], ["교육비에 지원금이 반영되었는지 확인"], "check_applied", [1]):
            with self.subTest(bad=bad):
                p = stored(case_s1)
                p["notices"] = bad
                self.assertErr(p, "notices")

    def test_f11_missing_new_keys(self):
        """형식: 신규 칸이 빠지면 형식 오류"""
        for k in NEW_KEYS:
            with self.subTest(key=k):
                p = stored(case_s1)
                del p[k]
                self.assertErr(p, f"missing:{k}")

    def test_f12_notices_tamper_not_verified(self):
        """재검증: 안내 코드를 지우거나 추가하면 통과 안 함"""
        for text, notices in ((PLAN_DOCS["T12"], []), (REFUND_DOCS["first"][0], ["check_applied"])):
            with self.subTest(notices=notices):
                p = mp._as_stored(mp.build_money_plan(text, TODAY))
                p["notices"] = notices
                self.not_verified(p, text)

    def test_f13_same_amount_separate_entries(self):
        """같은 금액·같은 문장이라도 원문 위치마다 따로 기록 (금액이 같다는 이유로 합치거나 연결하지 않음)
        합성 S1(350,000 - 100,000 = 250,000) + '납부하실 금액' 같은 줄 2곳 + '차감 후 납부액' 1곳 (모두 250,000)"""
        rel, basis = case_s1()
        now_ev, rel_ev = "- 납부하실 금액: 250,000원", "- 지원금 차감 후 납부액: 250,000원"
        rows = (("t1", "now", "납부하실 금액", now_ev, 3), ("t2", "relation", "지원금 차감 후 납부액", rel_ev, 4),
                ("t3", "now", "납부하실 금액", now_ev, 5))
        rel["stated"] = [{"id": i, "kind": k, "name": n, "amount": 250000, "evidence": ev}
                         for i, k, n, ev, _ in rows]
        basis["stated_candidates"] = [{"id": i, "kind": k, "name": n, "amount": 250000, "text": "250,000원",
                                       "evidence": ev, "line_ref": [0, ln], "reasons": ["needs_compare"]}
                                      for i, k, n, ev, ln in rows]
        basis.update(stated_now={"amount": 250000, "text": "250,000원", "name": "납부하실 금액", "kind": "now",
                                 "ids": ["t1", "t3"], "evidence": [now_ev, now_ev], "line_ref": [0, 3],
                                 "relation_free": True, "confirmed": False},
                     stated_status="stated", now_pay_status="compare")
        p = plan_of((rel, basis))
        self.assertEqual(self.money(p["now_pay"]), ("confirmed", 250000, "250,000원"))
        self.assertEqual(p["mismatch"], [])
        self.assertEqual([(x["id"], x["kind"], x["value"], x["compare"], x["target"]) for x in p["stated_pay"]],
                         [("t1", "now", 250000, "match", "now_pay"), ("t2", "relation", 250000, "match", "now_pay"),
                          ("t3", "now", 250000, "match", "now_pay")])
        self.assertEqual([x["line_ref"] for x in p["stated_pay"]], [[0, 3], [0, 4], [0, 5]])
        self.assertNoConditional(p)
        self.assertClean(p)

    def test_f14_pay_condition_blocks_conditional(self):
        """조건부 예상 납부액을 만들지 않는 경우: 지원금 자신의 조건이라도 분할 납부 같은 납부 방식 말 /
        연결되지 않은 지급 조건 / 실제 서류의 분할 납부 줄 / 원문 금액 줄의 납부 조건 / 같은 차감 예정 문장 반복
        (원문 금액 줄에 납부 조건이 없는 대조 사례는 정상적으로 예상 금액을 만듦)"""
        with self.subTest(case="own_condition_installment"):
            rel, basis = case_s9()
            rel["supports"][0]["conditions"][0].update(text="수료 시 분할 납부 가능", evidence="- 수료 시 분할 납부 가능")
            p = plan_of((rel, basis))
            self.assertNoConditional(p)
            self.assertClean(p)
        with self.subTest(case="unlinked_doc_condition"):
            rel, basis = case_s9()
            rel["doc_conditions"] = [{"text": "출석률 80% 이상 시 지급", "type": "payout", "range_checked": True,
                                      "evidence": "- 출석률 80% 이상 시 지급", "where": where(6)}]
            p = plan_of((rel, basis))
            self.assertNoConditional(p)
            self.assertIn("unlinked_condition", p["notices"])
            self.assertClean(p)
        with self.subTest(case="real_installment_document"):
            p = self.plan(doc(PL, PAY_LINE, T06_INSTALLMENT))
            self.assertNowUnconfirmed(p)
            self.assertNoConditional(p)

        def with_stated(line):
            """S9(조건부 정액 선차감 → 예상 200,000)에 원문 '지금 낼 금액' 줄 하나를 더한 합성 자료"""
            rel, basis = case_s9()
            rel["stated"] = [{"id": "t1", "kind": "now", "name": "납부하실 금액", "amount": 200000, "evidence": line}]
            basis.update(stated_candidates=[{"id": "t1", "kind": "now", "name": "납부하실 금액", "amount": 200000,
                                             "text": "200,000원", "evidence": line, "line_ref": [0, 5],
                                             "reasons": ["needs_compare"]}],
                         stated_status="stated", now_pay_status="compare",
                         stated_now={"amount": 200000, "text": "200,000원", "name": "납부하실 금액", "kind": "now",
                                     "ids": ["t1"], "evidence": [line], "line_ref": [0, 5],
                                     "relation_free": True, "confirmed": False})
            return rel, basis

        with self.subTest(case="stated_line_with_installment"):
            p = plan_of(with_stated("- 납부하실 금액: 200,000원 (분할 납부 가능)"))
            self.assertNoConditional(p)  # 원문 금액과 실제 납부 조건이 같은 줄 → 제외하지 않고 차단
            self.assertClean(p)
        with self.subTest(case="stated_line_plain_control"):
            p = plan_of(with_stated("- 납부하실 금액: 200,000원"))
            self.assertEqual((p["conditional_pay"]["status"], p["conditional_pay"]["value"]), ("conditional", 200000))
            self.assertStated(p, "now", 200000, "match")
            self.assertClean(p)
        with self.subTest(case="repeated_planned_sentence"):
            p = self.plan(doc(PL, PAY_LINE, PL))  # 같은 차감 예정 문장이 두 위치에 반복
            self.assertNowUnconfirmed(p)
            self.assertNoConditional(p)

    def test_f15_later_support_total_basis(self):
        """별도 지원금 총액: 중복 지원금·함께 받을 수 있다는 근거 없는 합산·범위 밖 합산·기간만 같은 합산 → 차단
        (값 생성 없이 구조·검증만 — 합성 저장값으로 검사)"""
        EV = ["- 교통 지원금 20,000원", "- 식비 지원금 30,000원", "- 두 지원금은 함께 받을 수 있습니다."]
        CODES = ("total_basis:later_support", "sum:later_support", "period:later_support",
                 "duplicate_id:later_support")

        def later(periods=("2027-01", "2027-01"), total=50000, kind="same_period", combinable=(EV[2],),
                  scope=("s1", "s2"), ids=("s1", "s2"), values=(20000, 30000)):
            p = stored(case_s10)
            one = None not in periods and len(set(periods)) == 1
            p["later_support"] = {
                "status": "stated", "evidence": list(EV), "label": "별도 지원금",
                "period": periods[0] if one else None,
                "items": [{"support": sid, "name": None, "value": v, "amount": f"{v:,}원", "rate": None,
                           "period": per, "evidence": [ev]} for sid, v, per, ev in zip(ids, values, periods, EV)],
                "total": None if total is None else {"value": total, "amount": f"{total:,}원"},
                "total_basis": None if total is None else {"type": kind, "evidence": [EV[2]],
                                                           "combinable": list(combinable), "supports": list(scope)}}
            return p

        for name, p in (("valid_control", later()), ("no_total_control", later(periods=(None, None), total=None))):
            with self.subTest(case=name):
                out = self.errs(p)
                for code in CODES:
                    self.assertNotIn(code, out)
        no_basis = later()
        no_basis["later_support"]["total_basis"] = None
        bad = {
            "basis_missing": (no_basis, "total_basis:later_support"),
            "same_period_without_combinable": (later(combinable=()), "total_basis:later_support"),
            "stated_total_without_combinable": (later(kind="stated_total", combinable=()), "total_basis:later_support"),
            "both_periods_none": (later(periods=(None, None)), "total_basis:later_support"),
            "different_periods": (later(periods=("2027-01", "2027-02")), "total_basis:later_support"),
            "scope_outside_items": (later(scope=("s1", "s9")), "total_basis:later_support"),
            "scope_partial_sum": (later(scope=("s1",)), "sum:later_support"),
            "duplicate_support": (later(ids=("s1", "s1"), scope=("s1",)), "duplicate_id:later_support"),
        }
        for name, (p, code) in bad.items():
            with self.subTest(case=name):
                self.assertErr(p, code)

    def test_f16_deduct_over_target_cost(self):
        """지원 대상 비용보다 큰 차감 → 조건부 예상 금액 없음 (빼고 남은 30,000도 만들지 않음) / 조작 시 형식 오류
        지원금 참조가 실제 지원금 목록에 없거나 관계가 검증되지 않으면 후보를 만들지 않음"""
        with self.subTest(case="build_over_cost"):
            p = plan_of(case_cond_two_pays(320000))
            self.assertNoConditional(p)
            self.assertNotIn(30000, ints(p))
            self.assertClean(p)
        with self.subTest(case="tamper_over"):
            p = stored(case_cond_two_pays)
            c = p["conditional_pay"]
            self.assertEqual((c["status"], c["value"]), ("conditional", 250000))
            set_money(c["terms"][-1], 320000)
            set_money(c, 30000)
            self.assertErr(p, "over:conditional_pay")
        with self.subTest(case="support_references"):
            rel, basis = case_s9()
            usable = mp.usable_supports(mp.item_supports(rel))
            args = ("", rel, basis, "pre_deducted", basis["gross_cost"])
            self.assertEqual(mp._conditional_candidate(*args, copy.deepcopy(usable), False)["value"], 200000)
            dangling = copy.deepcopy(usable)
            dangling[0]["merged_from"] = ["s9"]            # 지원금 목록에 없는 참조
            self.assertIsNone(mp._conditional_candidate(*args, dangling, False))
            unknown = copy.deepcopy(usable)
            unknown[0]["id"] = "s9"                        # 존재하지 않는 지원금 id
            self.assertIsNone(mp._conditional_candidate(*args, unknown, False))
            rel["supports"][0]["relation_verified"] = False  # 지원 관계 미검증
            self.assertIsNone(mp._conditional_candidate(*args, copy.deepcopy(usable), False))

    def test_f17_mismatch_link_tamper(self):
        """충돌 기록 ↔ 원문 명시 납부액 기록 연결 조작 (id·근거·대상 칸·비교 결과·reference·stated_ids·위치 자료형)"""
        base = stored(case_s11)
        self.assertEqual(base["mismatch"][0]["stated_ids"], ["t1"])
        self.assertClean(base)

        def t_ids(q):
            q["mismatch"][0]["stated_ids"] = ["t9"]

        def t_ev(q):
            q["stated_pay"][0]["evidence"] = ["- 다른 줄: 290,000원"]

        def t_target(q):
            q["stated_pay"][0]["target"] = "conditional_pay"

        def t_match(q):
            q["stated_pay"][0]["compare"] = "match"

        def t_ref(q):
            q["mismatch"][0]["reference"] = "conditional"

        def t_pop(q):
            q["mismatch"][0].pop("stated_ids")

        def t_lref(q):
            q["stated_pay"][0]["line_ref"] = "0:3"

        cases = {"stated_ids": (t_ids, "link:mismatch[0]"), "evidence": (t_ev, "link:mismatch[0]"),
                 "target": (t_target, "link:mismatch[0]"), "compare_match": (t_match, "link:stated_pay"),
                 "reference": (t_ref, "reference:mismatch"),
                 "pop_stated_ids": (t_pop, "missing:plan.mismatch[0].stated_ids"),
                 "line_ref_type": (t_lref, "type:plan.stated_pay[0].line_ref")}
        for name, (change, code) in cases.items():
            with self.subTest(tamper=name):
                q = copy.deepcopy(base)
                change(q)
                self.assertErr(q, code)

    def test_f18_conditional_conflict_keeps_records_and_notice(self):
        """④-2: 충돌이 하나라도 있으면 예상 금액을 버리고 '예상 금액과 일치' 결과도 되돌림
        충돌 기록·stated_ids·원문 금액·근거와 전체 비용 비교(match_gross), 반영 여부 확인 안내는 유지"""
        p = plan_of(case_cond_mixed_stated())
        self.assertNowUnconfirmed(p)
        self.assertNoConditional(p)
        self.assertEqual([(x["id"], x["value"], x["compare"], x["target"]) for x in p["stated_pay"]],
                         [("t1", 200000, "not_compared", None), ("t2", 250000, "mismatch", "conditional_pay"),
                          ("t3", 300000, "match_gross", "gross_cost")])
        self.assertEqual(len(p["mismatch"]), 1)
        m = p["mismatch"][0]
        self.assertEqual((m["stated_ids"], m["reference"], m["stated"], m["computed"], m["diff"], m["evidence"]),
                         (["t2"], "conditional", 250000, None, None, ["- 총 납부액: 250,000원"]))
        self.assertIn("check_applied", p["notices"])
        self.assertNotInConfirmed(p, 200000)
        self.assertClean(p)
        tampers = {
            "match_gross_without_verified_gross": (lambda q: q["gross_cost"].update(status="check"),
                                                   "match_gross:stated_pay[2]"),
            "check_applied_removed": (lambda q: q.update(notices=[]), "notices:check_applied_missing"),
            "dropped_match_revived": (lambda q: q["stated_pay"][0].update(compare="match", target="conditional_pay"),
                                      "target:stated_pay[0]"),
        }
        for name, (change, code) in tampers.items():
            with self.subTest(tamper=name):
                q = mp._as_stored(p)
                change(q)
                self.assertErr(q, code)


# ----- 수정 2단계 A·B 안전장치 (차감 예정 표현·지원금 주어형·다른 시기) -----
# 정답 기준: 승인된 정책과 아래 가상 서류 원문 (실제 프로그램 출력에서 옮겨 적지 않음)
#  - 차감 예정 금액은 지금 낼 금액으로 확정하지 않음 (D1-B)
#  - 부정·불확실·취소된 차감 예정, 다른 달·회차·혼합 시기, 지원 대상 불일치·연결 불명 → 확정·조건부 예상 모두 만들지 않음
#  - 시기 확인 사유에는 실제 시기 표현이 든 원문 구절·줄·위치(where)를 남김 (기존 확인 사유 형식과 호환)
#  - 이번 달 적용이 분명한 차감 예정, 납부 후 다음 달 지급 환급, 정상 선차감·환급은 그대로 유지
V5_NEXT_SAME = "- 수강료 지원금 100,000원은 다음 달 수강료에서 차감될 예정입니다."
V6_NEXT_LINKED = "- 수강료 지원금은 다음 달 고지분부터 적용됩니다."
V7A_EXISTING_NOTE = "※ 위 금액은 다음 달부터 반영됩니다"     # 기존 승인 사례 (연결 불명 적용 시기 안내)
V7B_NEW_UNLINKED = "- 적용 시기: 다음 달 고지분부터 반영됩니다."  # 새 적용 시기 표현 (별도 사례)
V10A_MIXED_MONTH = "- 수강료 지원금: 100,000원, 이번 달 고지분과 1월분에서 나누어 차감 예정"
V10B_MIXED_NEXT = "- 수강료 지원금: 100,000원, 이번 달 고지분에서 차감 예정이며 다음 달 고지분에도 적용"
THIS_MONTH_PLANNED = "- 수강료 지원금: 100,000원, 이번 달 고지분에서 납부 전 차감 예정"
NEXT_MONTH_REFUND = "- 수강료 지원금: 100,000원, 납부 후 다음 달 지급"


class PlannedPeriodSafetyTests(PolicyBase):
    """V1~V10(계산 보류, V7은 기존 사례 V7a·새 표현 V7b) · 이번 달 명확·다음 달 정상 환급 대조 · N2(정상 선차감·환급 유지)"""

    WHERE_KEYS = {"clause", "section", "line_index", "start"}  # 기존 원문 위치(_where)와 같은 칸

    def assertIssueFormat(self, rel):
        """확인 사유 기록 형식: 기존 {code, text, evidence} 또는 원문 위치가 붙은 {code, text, evidence, where}
        where = 구절 번호(같은 줄 다른 구절이면 None)·항목·줄·줄 안 시작 위치 (정수) / 3단위에는 코드 문자열만 전달"""
        recs = list(rel["doc_issues"]) + [i for s in rel["supports"] for i in s["issues"]]
        for rec in recs:
            self.assertIn(set(rec), ({"code", "text", "evidence"}, {"code", "text", "evidence", "where"}))
            self.assertIsInstance(rec["code"], str)
            if "where" in rec:
                w = rec["where"]
                self.assertEqual(set(w), self.WHERE_KEYS)
                self.assertTrue(w["clause"] is None or type(w["clause"]) is int)
                for k in ("section", "line_index", "start"):
                    self.assertIs(type(w[k]), int)
        for r in mp.item_supports(rel)["supports"]:
            self.assertTrue(all(isinstance(x, str) for x in r["issues"]))

    def assertPeriodEvidence(self, rel, recs, line, expr):
        """시기 확인 사유 하나가 실제 시기 표현(expr)이 든 원문 구절·줄과 그 위치를 정확히 가리킴"""
        hit = [r for r in recs if r.get("where") is not None and r["evidence"].strip() == line.strip()]
        self.assertEqual(len(hit), 1, (line, expr))
        rec = hit[0]
        self.assertIn(expr, rec["text"])  # 시기 표현이 든 원문 구절
        w = rec["where"]
        src = rel["sections"][w["section"]]["lines"][w["line_index"]]
        self.assertEqual(src.strip(), line.strip())  # 항목·줄 위치가 그 원문 줄
        self.assertTrue(src[w["start"]:].startswith(expr), (src, w["start"], expr))  # 줄 안 위치가 시기 표현의 시작
        if w["clause"] is not None:
            c = rel["clauses"][w["clause"]]
            self.assertEqual((c["index"], c["line"]), (w["clause"], src))
            self.assertTrue(c["start"] <= w["start"] < c["start"] + len(c["text"]))
            self.assertIn(expr, c["text"])

    def assertHeld(self, p, forbidden):
        """계산 보류: 지금 낼 금액·차감·계산 단계·그래프·조건부 예상 없음, 관계 확인 안내, 잘못된 금액 없음"""
        self.assertNowUnconfirmed(p)
        self.assertNoConditional(p)
        self.assertIn("check_relation", p["notices"])
        for v in forbidden:
            self.assertNotIn(v, ints(p))

    def test_v01_planned_period_safety(self):
        """수정 2단계 A·B: 부정·취소·불확실 차감 예정 / 다음 달·혼합 시기 / 대상 불일치·연결 불명은 계산 보류,
        시기 근거 원문·위치 보존·형식 호환, 이번 달 명확·다음 달 환급·정상 선차감·환급은 유지"""
        # ① V1·V2 부정된 차감 예정 → 선차감으로 보지 않음 (기존 a03과 같은 정책: 200,000·차감액·선차감 표시·조건부 예상 없음)
        negated = (
            ("V1_negated_planned", doc(PAY_LINE, "- 수강료 지원금 100,000원은 수강료에서 차감되지 않을 예정입니다."), ()),
            ("V2_negated_noun", doc("- 수강료 지원금: 100,000원 (납부 전 예정된 차감 없음)", PAY_LINE),
             ("support_unsure",)),
        )
        for name, text, must in negated:
            with self.subTest(case=name):
                rel = mp.analyze_relations(text, TODAY)
                self.assertIssueFormat(rel)
                for s in rel["supports"]:
                    self.assertFalse(s["relation_verified"] and s["method"] == "deduct")
                    for code in must:
                        self.assertIn(code, [i["code"] for i in s["issues"]])
                p = self.plan(text)
                self.assertNotIn(200000, ints(p))
                self.assertIsNone(p["deducted_support"]["value"])
                self.assertTrue(all(d["payout"]["pre_deduct"] is not True for d in p["support_details"]))
                self.assertNoConditional(p)

        # ② V3~V10 계산 보류: (이름, 원문, 지원금에 있어야 할 확인 사유, 시기 근거 (원문 줄, 시기 표현) 또는 None,
        #                        문서 확인 사유로 남아야 하는 시기 근거 또는 None, 나오면 안 되는 금액)
        held = (
            ("V3_planned_undecided", doc("- 수강료 지원금: 100,000원, 납부 전 차감 예정 여부는 추후 안내", PAY_LINE),
             ("support_unsure",), None, None, (200000,)),
            ("V4_planned_cancel", doc("- 수강료 지원금: 100,000원 (납부 전 예정된 공제, 취소될 수 있음)", PAY_LINE),
             ("support_unsure",), None, None, (200000,)),
            ("V5_next_month_same_clause", doc(PAY_LINE, V5_NEXT_SAME),
             ("support_unsure", "period_unverified"), (V5_NEXT_SAME, "다음 달"), None, (200000,)),
            ("V6_next_month_linked_line", doc(PL, PAY_LINE, V6_NEXT_LINKED),
             ("period_unverified",), (V6_NEXT_LINKED, "다음 달"), None, (200000,)),
            ("V7a_existing_note_unlinked", doc(PL, PAY_LINE, V7A_EXISTING_NOTE),
             (), None, (V7A_EXISTING_NOTE, "다음 달"), (200000,)),
            ("V7b_new_period_line_unlinked", doc(PL, PAY_LINE, V7B_NEW_UNLINKED),
             (), None, (V7B_NEW_UNLINKED, "다음 달"), (200000,)),
            ("V8_other_target", doc(PAY_LINE, "- 교재비: 50,000원", "- 교재비 지원금: 20,000원",
                                    "- 교재비 지원금은 수강료에서 차감될 예정입니다."),
             (), None, None, (280000, 30000, 330000)),
            ("V9_generic_unlinked", doc(PAY_LINE, "- 지원금: 100,000원", "- 지원금은 수강료에서 차감될 예정입니다."),
             (), None, None, (200000,)),
            ("V10a_mixed_this_and_month", doc(V10A_MIXED_MONTH, PAY_LINE),
             ("support_unsure", "period_unverified"), (V10A_MIXED_MONTH, "1월분"), None, (200000,)),
            ("V10b_mixed_this_and_next", doc(V10B_MIXED_NEXT, PAY_LINE),
             ("support_unsure", "period_unverified"), (V10B_MIXED_NEXT, "다음 달"), None, (200000,)),
        )
        for name, text, must, period, doc_period, forbidden in held:
            with self.subTest(case=name):
                rel = mp.analyze_relations(text, TODAY)
                self.assertIssueFormat(rel)
                self.assertTrue(rel["supports"])  # 지원금 금액 줄은 기록하되
                for s in rel["supports"]:
                    self.assertFalse(s["relation_verified"])  # 지원 관계는 확인되지 않은 것으로
                    codes = [i["code"] for i in s["issues"]]
                    for code in must:
                        self.assertIn(code, codes)
                if period:
                    recs = [i for s in rel["supports"] for i in s["issues"] if i["code"] == "period_unverified"]
                    self.assertPeriodEvidence(rel, recs, *period)
                if doc_period:
                    recs = [i for i in rel["doc_issues"] if i["code"] == "unlinked_relation"]
                    self.assertPeriodEvidence(rel, recs, *doc_period)
                self.assertHeld(self.plan(text), forbidden)

        # ③ 유지 대조: (이름, 원문, 방식, 조건 수(None이면 1개 이상), 5단위 정확값 검사, 지원금 원문 줄)
        #   수강료 300,000 · 지원금 100,000 기준 승인 정책값 (기존 check_deduct·check_refund·a09·T20·T24와 같은 기준)
        kept = (
            ("this_month_planned", doc(THIS_MONTH_PLANNED, PAY_LINE), "deduct", 1,
             self.assertPlannedKept, THIS_MONTH_PLANNED),
            ("next_month_refund", doc(PAY_LINE, NEXT_MONTH_REFUND), "reimburse", 0,
             self.assertRefundKept, NEXT_MONTH_REFUND),
            ("N2_planned_deduct", PLAN_DOCS["T20"], "deduct", 1, self.assertPlannedKept, T20_VARIANTS[0]),
            ("N2_deduct_now", doc(T05_DEDUCT, PAY_LINE), "deduct", 0, self.assertDeductKept, T05_DEDUCT),
            ("N2_refund", doc(PAY_LINE, REFUND_LINE), "reimburse", 0, self.assertRefundKept, REFUND_LINE),
            ("N2_refund_condition", SAFETY_DOCS["linked_condition"], "reimburse", None,
             self.assertConditionalRefundKept, "- 수강료 지원금: 100,000원, 수료 시 납부 후 지급"),
        )
        for name, text, method, n_cond, check, line in kept:
            with self.subTest(case=name):
                rel = mp.analyze_relations(text, TODAY)
                self.assertIssueFormat(rel)
                self.assertEqual(len(rel["supports"]), 1)
                s = rel["supports"][0]
                # 2단위: 관계 확인·방식·대상 유지, 확인 사유(시기·불확실 포함) 없음
                self.assertEqual((s["relation_verified"], s["method"], s["targets"], s["issues"]),
                                 (True, method, ["p1"], []))
                if n_cond is None:
                    self.assertTrue(s["conditions"])
                else:
                    self.assertEqual(len(s["conditions"]), n_cond)
                self.assertFalse(any("where" in i for i in rel["doc_issues"]))
                p = self.plan(text)
                # 5단위 공통: 원문 항목 금액 300,000 · 지원금 원문 금액 100,000 · 지원 대상 수강료 · 관계 확인 · 원문 줄 보존
                self.assertEqual([(i["id"], i["value"]) for i in p["pay_items"]], [("p1", 300000)])
                d = p["support_details"][0]
                self.assertEqual((len(p["support_details"]), d["stated_amount"]["value"], d["relation_status"]),
                                 (1, 100000, "verified"))
                self.assertEqual([i["cost"] for i in d["items"] if i["role"] == "target"], ["p1"])
                self.assertEqual(d["payout"]["method"]["value"], method)
                self.assertEqual(d["evidence"][0]["text"], line)
                check(p, line)
                if name == "next_month_refund":
                    self.assertNextMonthRefundSchedule(rel, p)

    # ----- 유지 대조 5단위 정확값 (승인 정책) -----
    def assertPlannedKept(self, p, line):
        """차감 예정 (D1-B): 지금 낼 금액·차감액·계산 단계·그래프 확정 안 함
        조건부 예상 200,000 = 300,000 - 100,000 (근거 planned, 지원금 s1, 원문 '예정' 조건·원문 줄)
        환급 예정·예상 부담금 칸에는 금액 없음 (차감 예정 금액을 다른 확정 칸으로 옮기지 않음)"""
        self.assertNowUnconfirmed(p)
        self.assertEqual(self.cond_count(p["support_details"][0]), 1)
        c = self.assertConditional(p, 200000, "planned", TERMS_300_100)
        self.assertEqual(c["supports"], ["s1"])
        self.assertTrue(any("예정" in x["text"] for x in c["conditions"]))
        self.assertIn(line, c["evidence"])
        self.assertEqual((p["future_support"]["value"], p["expected_burden"]["value"]), (None, None))

    def assertDeductKept(self, p, line):
        """확정 선차감 (T24·a15 기준): 전체 300,000 · 차감 지원금 100,000 · 지금 낼 금액 200,000 (계산)
        환급·예상 부담금 없음, 계산 단계·그래프 허용, 조건부 예상 없음"""
        self.assertDeductConfirmed(p, 300000, 200000, 100000)
        self.assertEqual([it["support"] for it in p["deducted_support"]["items"]], ["s1"])
        self.assertEqual((p["future_support"]["status"], p["expected_burden"]["status"]), ("none", "none"))
        self.assertEqual(self.ids(p), ["support:s1:p1", "now"])
        self.assertTrue(p["chart_allowed"])
        self.assertTrue(p["support_details"][0]["payout"]["pre_deduct"])
        self.assertNoConditional(p)

    def assertRefundKept(self, p, line):
        """확정 환급 (check_refund 기준): 지금 낼 금액 300,000 (항목 그대로) · 예상 환급금 100,000 · 예상 부담금 200,000
        차감 지원금 없음, 계산 단계 now → 지원 → after, 그래프 허용, 조건부 예상 없음"""
        self.assertRefundConfirmed(p, 300000, 100000, 200000)
        self.assertEqual(p["now_pay"]["source"], "single_item")  # 환급은 지금 낼 금액을 줄이지 않음
        self.assertEqual(p["future_support"]["items"][0]["label"], "예상 환급금")
        self.assertEqual((p["deducted_support"]["status"], p["deducted_support"]["value"]), ("none", None))
        self.assertEqual(self.ids(p), ["now", "support:s1:p1", "after"])
        self.assertTrue(p["chart_allowed"])
        self.assertIsNone(p["task_notice"])
        self.assertTrue(p["support_details"][0]["payout"]["reimburse"])
        self.assertNoConditional(p)

    def assertConditionalRefundKept(self, p, line):
        """조건부 환급 (a09·D5 기준): 지금 낼 금액 300,000 확정 · 조건 충족 시 환급 100,000 (가능 범위 0~100,000)
        예상 부담금 범위 200,000~300,000, 그래프 안 함, 차감 지원금 없음, 지급 조건 '수료' 원문 보존"""
        self.assertConditionalRefund(p, 300000, 100000, 200000)
        self.assertIsNone(p["deducted_support"]["value"])
        d = p["support_details"][0]
        self.assertTrue(d["payout"]["reimburse"])
        self.assertTrue(any("수료" in c["text"] for c in d["conditions"]["payout"]))
        self.assertEqual(d["payout_condition"], "conditional")
        self.assertNoConditional(p)

    def assertNextMonthRefundSchedule(self, rel, p):
        """납부 후 다음 달 지급: '다음 달'은 지급 시기 (현재 납부액에서 빼는 금액·다음 달 적용 지원금이 아님)
        - 지급 시기 원문 '납부 후 다음 달 지급'이 환급 방식 근거로 남고, 근거 위치가 그 원문 줄을 가리킴
        - 원문에 날짜가 없으므로 지급일·기간·상대 기한을 추측해 만들지 않음 (일정 제외 기록도 없음)
        - 다음 달 적용 지원금(later_support)으로 옮기지 않음"""
        me = [e for e in rel["supports"][0]["method_evidence"] if e["method"] == "reimburse"]
        self.assertTrue(me)
        for e in me:
            self.assertIn("납부 후 다음 달 지급", e["text"])
            w = e["where"]
            self.assertEqual(rel["sections"][w["section"]]["lines"][w["line_index"]].strip(), NEXT_MONTH_REFUND)
        pay = p["support_details"][0]["payout"]
        self.assertTrue(any("다음 달 지급" in e["text"] for e in pay["method"]["evidence"]))
        self.assertEqual((pay["dates"], pay["periods"], pay["relative"], pay["schedule_notes"]), ([], [], [], []))
        self.assertEqual(p["later_support"]["status"], "none")


# ----- D안 C-D1: 검증된 차감 관계 서술어만 가린 사본으로 다른 줄 납부 조건 검사 -----
# 정답 기준: 승인된 정책과 아래 가상 서류 원문 (실제 프로그램 출력에서 옮겨 적지 않음)
CD1_B = "- 교재비: 50,000원"
CD1_R = "- 수강료 지원금: 100,000원 (납부 전 수강료에서 지원금을 차감)"
CD1_BOOK_R = "- 교재비 지원금: 20,000원 (납부 전 교재비에서 지원금을 차감)"


class RelationMaskTests(PolicyBase):
    """C-D1: 검증된 차감·공제 서술어만 가림 / 실제 납부 조건·부정·다른 시기·대상 불일치·여러 지원금은 그대로"""

    def body_of(self, text):
        return mp._body_lines(text, rules.split_sections(text))

    def pay_of(self, rel, line):
        found = [p for p in rel["pays"] if p["evidence"].strip() == line.strip()]
        self.assertEqual(len(found), 1, line)
        return found[0]

    def cond_lines(self, text):
        """C-D1 적용 후 실제 _common_blocks의 pay_condition 근거 줄 (진단의 원문 기준 '다른근거' 값과 구분)"""
        rel = mp.analyze_relations(text, TODAY)
        return [b["evidence"] for b in mp._common_blocks(text, rel, set()) if b["code"] == "pay_condition"]

    def masked(self, text, pay_line):
        rel = mp.analyze_relations(text, TODAY)
        body = self.body_of(text)
        return body, mp._relation_masked_body(body, rel, self.pay_of(rel, pay_line))

    def assertOnlyVerbMasked(self, body, out, line, verb="차감", nth=0):
        """그 줄의 nth번째 verb 글자만 같은 길이 공백, 나머지 줄·글자는 그대로"""
        i = [k for k, x in enumerate(body) if x.strip() == line.strip()]
        self.assertEqual(len(i), 1)
        raw = body[i[0]]
        pos = [m.start() for m in re.finditer(verb, raw)][nth]
        self.assertEqual(out[i[0]], raw[:pos] + " " * len(verb) + raw[pos + len(verb):])
        self.assertEqual([x for k, x in enumerate(out) if k != i[0]], [x for k, x in enumerate(body) if k != i[0]])

    def assertBlocked(self, p, forbidden=(200000,)):
        self.assertNotEqual(p["now_pay"]["status"], "confirmed")
        for v in forbidden:
            self.assertNotIn(v, ints(p))

    def test_c_d1_relation_masked_body(self):
        P = PAY_LINE
        # S1 정상 선차감: 서술어만 가림, 납부 항목 근거 없음, 확정 선차감 유지
        with self.subTest(case="S1"):
            text = doc(CD1_R, P)
            body, out = self.masked(text, P)
            self.assertOnlyVerbMasked(body, out, CD1_R)
            self.assertNotIn(P, self.cond_lines(text))
            p = self.plan(text)
            self.assertDeductConfirmed(p, 300000, 200000, 100000)
            self.assertNoConditional(p)
            self.assertEqual(p["support_details"][0]["evidence"][0]["text"], CD1_R)
        # S2 차감 예정: 확정하지 않고 조건부 예상만
        with self.subTest(case="S2"):
            text = doc("- 수강료 지원금 100,000원은 수강료에서 공제 예정입니다.", P)
            self.assertNotIn(P, self.cond_lines(text))
            p = self.plan(text)
            self.assertNowUnconfirmed(p)
            self.assertConditional(p, 200000, "planned", TERMS_300_100)
        # S3·S4·S4b 같은 줄·같은 구절의 실제 납부 조건은 그대로 차단
        #  근거 경로 (코드 구조 기준):
        #   S3 분할 납부·S4 희망자만 납부 → _common_blocks 줄 단위 검사로 그 조건 문장 자체가 pay_condition 근거
        #     (가린 사본에서는 '차감' 두 글자만 공백, 조건 문구는 원문 그대로)
        #   S4b 1회 추가 납부 → 납부 항목 경로: 수강료 납부 항목 줄(P)이 근거, 가린 사본에서도 다른 줄 조건 검출
        #  결과(세 사례 모두): 지금 낼 금액 미확정·값 없음 · 200,000 없음 · 조건부 예상 없음
        #  근거 검사와 금액 검사는 별도 subTest — 근거 검사가 실패해도 금액 검사는 반드시 실행
        for name, line, ev in (
                ("S3", "- 수강료 지원금: 100,000원 (납부 전 수강료에서 지원금을 차감, 수강료는 2회 분할 납부)", "line"),
                ("S4", "- 수강료 지원금 100,000원은 납부 전 수강료에서 지원금을 차감하며 수강료는 희망자만 납부합니다.", "line"),
                ("S4b", "- 수강료 지원금: 100,000원 (납부 전 수강료에서 지원금을 차감하며 수강료는 1회 추가 납부)", "pay")):
            text = doc(line, P)
            with self.subTest(case=name, part="evidence"):
                lines = self.cond_lines(text)
                body, out = self.masked(text, P)
                if ev == "line":
                    self.assertIn(line, lines)                  # 실제 조건 문장 자체가 차단 근거
                    self.assertOnlyVerbMasked(body, out, line)  # 가린 것은 '차감'뿐 — 조건 문구·나머지 줄은 원문 그대로
                else:
                    self.assertIn(P, lines)
                    self.assertTrue(rules._cond_elsewhere("수강료", P, out))
            with self.subTest(case=name, part="amount"):
                p = self.plan(text)
                self.assertBlocked(p)
                self.assertNowUnconfirmed(p)
                self.assertIsNone(p["now_pay"]["value"])
                self.assertNoConditional(p)
        # S5a~c 비용이 여럿: 결과가 섞이지 않음 (차단 근거 줄 직접 검사·조건부 예상 없음·최종 금액 미확정)
        S5B_SPLIT = "- 수강료는 분할 납부할 수 있습니다."
        cases5 = (("S5a", doc(P, CD1_B, CD1_BOOK_R, "- ※ 수강료는 최대 2회 나누어 납부합니다."), False),
                  ("S5b", doc(P, CD1_B, CD1_BOOK_R, S5B_SPLIT), False),
                  ("S5c", doc(P, CD1_B, "- 교재비 지원금: 20,000원 (납부 전 교재비에서 지원금을 차감하며 수강료는 최대 2회 납부)"),
                   True))
        for name, text, b_blocked in cases5:
            with self.subTest(case=name):
                lines = self.cond_lines(text)
                self.assertEqual(CD1_B in lines, b_blocked)
                if name == "S5b":
                    # 실제 차단 근거: 분할 납부 문장 줄 자체 (_common_blocks 줄 단위 검사)
                    #  수강료를 대상으로 하는 지원금이 없어 C-D1은 수강료 경로에 관여하지 않음
                    self.assertIn(S5B_SPLIT, lines)
                    body, out = self.masked(text, P)
                    self.assertEqual(out, body)  # 수강료 경로: 가린 사본 = 원문 (분할 문장 포함 그대로)
                    self.assertEqual([x for x in out if x.strip() == S5B_SPLIT],
                                     [x for x in body if x.strip() == S5B_SPLIT])
                else:
                    self.assertIn(P, lines)  # 수강료 실제 납부 조건(최대 2회)의 납부 항목 차단 근거 유지
                p = self.plan(text)
                self.assertBlocked(p, (330000, 280000, 30000))
                self.assertNoConditional(p)
        # S6 반복 줄 → 가리지 않음, 기존 차단 근거 유지
        with self.subTest(case="S6"):
            text = doc(CD1_R, CD1_R, P)
            body, out = self.masked(text, P)
            self.assertEqual(out, body)
            self.assertIn(P, self.cond_lines(text))
            p = self.plan(text)
            self.assertBlocked(p)
            self.assertNoConditional(p)
        # S6b from·order 각각: 정상 가림이 먼저 성립하는지 확인한 뒤 근거 조작 → 가리지 않음
        #  start 조작은 method_evidence 위치로 연결된 실제 방식 구절을 찾아 조작
        for basis, line in (("from", CD1_R), ("order", SAFETY_PLANNED_VARIANTS[1])):
            text = doc(line, P)
            rel0 = mp.analyze_relations(text, TODAY)
            body = self.body_of(text)
            pay = self.pay_of(rel0, P)
            recs0 = [r for r in rel0["supports"][0]["method_evidence"] if r.get("method") == "deduct"]
            with self.subTest(case="S6b_base", basis=basis):
                self.assertEqual(len(recs0), 1)
                self.assertEqual(recs0[0]["basis"], basis)
                self.assertOnlyVerbMasked(body, mp._relation_masked_body(body, rel0, pay), line)
            for tamper in ("start", "method_text", "target_where"):
                with self.subTest(case="S6b", basis=basis, tamper=tamper):
                    rel = copy.deepcopy(rel0)
                    s = rel["supports"][0]
                    if tamper == "start":
                        w = [r for r in s["method_evidence"] if r.get("method") == "deduct"][0]["where"]
                        cs = [c for c in rel["clauses"] if c["index"] == w["clause"]
                              and c["section"] == w["section"] and c["line_index"] == w["line_index"]]
                        self.assertEqual(len(cs), 1)
                        cs[0]["start"] += 1
                    elif tamper == "method_text":
                        for r in s["method_evidence"]:
                            r["text"] = r["text"] + " "
                    else:
                        moved = 0
                        for e in s["target_evidence"]:
                            if isinstance(e["where"], dict) and e["where"].get("start") is not None:
                                e["where"]["start"] += 1
                                moved += 1
                        self.assertGreater(moved, 0)
                    self.assertEqual(mp._relation_masked_body(body, rel, pay), body)
        # S7 검증되지 않은 관계: 가리지 않음 / V1·V2는 기존 a03 기준
        s7 = (("V1", doc(P, "- 수강료 지원금 100,000원은 수강료에서 차감되지 않을 예정입니다."), True),
              ("V2", doc("- 수강료 지원금: 100,000원 (납부 전 예정된 차감 없음)", P), True),
              ("V3", doc("- 수강료 지원금: 100,000원, 납부 전 차감 예정 여부는 추후 안내", P), False),
              ("V4", doc("- 수강료 지원금: 100,000원 (납부 전 예정된 공제, 취소될 수 있음)", P), False),
              ("V5", doc(P, V5_NEXT_SAME), False))
        for name, text, a03 in s7:
            with self.subTest(case="S7_" + name):
                body, out = self.masked(text, P)
                self.assertEqual(out, body)
                p = self.plan(text)
                self.assertNotIn(200000, ints(p))
                self.assertNoConditional(p)
                if a03:
                    self.assertIsNone(p["deducted_support"]["value"])
                    self.assertTrue(all(d["payout"]["pre_deduct"] is not True for d in p["support_details"]))
                else:
                    self.assertNowUnconfirmed(p)
        with self.subTest(case="S7_V8"):
            text = doc(P, CD1_B, "- 교재비 지원금: 20,000원", "- 교재비 지원금은 수강료에서 차감될 예정입니다.")
            rel = mp.analyze_relations(text, TODAY)
            body = self.body_of(text)
            for line in (P, CD1_B):
                self.assertEqual(mp._relation_masked_body(body, rel, self.pay_of(rel, line)), body)
            p = self.plan(text)
            self.assertBlocked(p, (280000, 30000, 330000))
            self.assertNoConditional(p)
        # S8 구절 분리 기준 차이: 두 번째 '차감'은 비용 이름 없는 조각 / S8b 비용 이름이 있으면 그대로 차단
        with self.subTest(case="S8"):
            line = "- 수강료 지원금: 100,000원 (납부 전 수강료에서 지원금을 차감, 차감 내역은 영수증에 표시)"
            text = doc(line, P)
            body, out = self.masked(text, P)
            self.assertOnlyVerbMasked(body, out, line, nth=0)
            self.assertNotIn(P, self.cond_lines(text))
            self.assertDeductConfirmed(self.plan(text), 300000, 200000, 100000)
        with self.subTest(case="S8b"):
            text = doc("- 수강료 지원금: 100,000원 (납부 전 수강료에서 지원금을 차감, 수강료 차감 내역은 별도 안내)", P)
            self.assertIn(P, self.cond_lines(text))
            self.assertBlocked(self.plan(text))
        # S9 같은 납부 항목에 지원금 둘: C-D1 관여 없음 (기존 합산 정책 그대로)
        with self.subTest(case="S9"):
            text = doc(CD1_R, "- 수강료 지원금: 50,000원 (납부 전 수강료에서 지원금을 차감)", P)
            body, out = self.masked(text, P)
            self.assertEqual(out, body)
        # S10 줄바꿈: LF·CRLF 각각
        for nl in ("\n", "\r\n"):
            with self.subTest(case="S10", newline=repr(nl)):
                text = doc("  " + CD1_R + "  ", P).replace("\n", nl)
                body, out = self.masked(text, P)
                self.assertOnlyVerbMasked(body, out, CD1_R)
                self.assertDeductConfirmed(self.plan(text), 300000, 200000, 100000)
        # S11 원문·rel·body 불변
        with self.subTest(case="S11"):
            text = doc(CD1_R, P)
            rel = mp.analyze_relations(text, TODAY)
            body = self.body_of(text)
            rel0, body0, text0 = copy.deepcopy(rel), list(body), str(text)
            mp._relation_masked_body(body, rel, self.pay_of(rel, P))
            mp._common_blocks(text, rel, set())
            self.assertEqual((text, rel, body), (text0, rel0, body0))
        # S12·S13 명사형 '예정된 차감' (order 근거)
        for name, text, line in (("S12_T21", doc(T21_LINE, P), T21_LINE),
                                 ("S13_a07_2_first", doc(SAFETY_PLANNED_VARIANTS[1], P), SAFETY_PLANNED_VARIANTS[1]),
                                 ("S13_a07_2_last", doc(P, SAFETY_PLANNED_VARIANTS[1]), SAFETY_PLANNED_VARIANTS[1])):
            with self.subTest(case=name):
                body, out = self.masked(text, P)
                self.assertOnlyVerbMasked(body, out, line)
                self.assertNotIn(P, self.cond_lines(text))
                p = self.plan(text)
                self.assertNowUnconfirmed(p)
                self.assertConditional(p, 200000, "planned", TERMS_300_100)
        # S14 서로 다른 납부 항목의 지원금 둘 (T40): 교재비 지원금 연결 정확 · 교재비 쪽만 가림 · 차단 해소 · 조건부 예상 230,000
        with self.subTest(case="S14_T40"):
            text = PLAN_DOCS["T40"]
            rel = mp.analyze_relations(text, TODAY)
            body = self.body_of(text)
            book = [p for p in rel["pays"] if p["evidence"].strip().startswith("- 교재비: 50,000원")]
            self.assertEqual(len(book), 1)
            owners = [s for s in rel["supports"] if book[0]["id"] in (s.get("targets") or [])]
            self.assertEqual(len(owners), 1)
            self.assertEqual(owners[0]["targets"], [book[0]["id"]])
            self.assertOnlyVerbMasked(body, mp._relation_masked_body(body, rel, book[0]), T40_BOOK_PLANNED)
            self.assertNotIn(book[0]["evidence"], self.cond_lines(text))
            c = self.plan(text)["conditional_pay"]
            self.assertEqual((c["status"], c["value"]), ("conditional", 230000))
        # S15 이름 역할만 (방식 구절에 대상 없음): 가리지 않음, 새 차단 정책 없이 기존 계산 정책 그대로
        with self.subTest(case="S15"):
            text = doc("- 수강료 지원금: 100,000원", "- 납부 전 차감 예정입니다.", P)
            body, out = self.masked(text, P)
            self.assertEqual(out, body)
            p = self.plan(text)
            self.assertNotEqual(p["now_pay"]["value"], 200000)
            self.assertNoConditional(p)
        # S16 명사형 + 실제 납부 조건: 조건 조각이 남아 그대로 차단
        with self.subTest(case="S16"):
            text = doc("- 수강료 지원금: 100,000원 (납부 전 예정된 차감, 수강료는 최대 2회 납부)", P)
            self.assertIn(P, self.cond_lines(text))
            p = self.plan(text)
            self.assertBlocked(p)
            self.assertNoConditional(p)


# ----- C-D2 A군: A-1 가림 검사 F9 예외 · A-2 납부 항목 사이 지원금 원문 금액 줄 · T06 보호 -----
# 정답 기준: 승인된 정책과 아래 가상 서류 원문 (실제 프로그램 출력에서 옮겨 적지 않음)
#  - A-1: 조건 없는 검증된 순서형 선차감에서 '같은 비용에서 차감·공제' 언급만 가림 허용
#         (조건·예정·부정·불확실·다른 비용·반대 방향·추가 언급·반복 줄·복합 납부 조건은 기존 차단 유지)
#  - A-2: 납부 항목 사이에는 가림 검사를 통과한 확인된 지원금의 원문 금액 줄(출처 item)만 허용
#         허용 줄 자체는 amount_basis가 _pay_roles에 넘긴 값으로 확인 (실제 코드 실행 · 호출 인자만 관찰)
#  - 조건부·예정 문장의 조건부 예상 금액(D1-B)은 이번 범위에서 정하지 않고 확정 칸 혼용 금지만 검사
#  - 안내 줄이 사이에 있는 경우의 항목 구조(a01 정책)는 별도 안건 — 이 클래스에서 고정하지 않음
CD2_OFFSET = "- 수강료 지원금 100,000원은 납부 전 수강료에서 공제됩니다."
CD2_BOOK_DEDUCT = "- 교재비 지원금: 20,000원, 납부 전 차감"  # T02의 지원금 원문 금액 줄
CD2_HEAD = "- 수강료 지원금 100,000원은 납부 전 수강료에서 차감되며 "  # 복합 문장 앞부분 (A-1 대상 문장과 같은 관계)


class CD2AGroupRegressionTests(PolicyBase):
    """C-D2 A군 회귀 (A1-1~A1-7 · A2-1~A2-7 · T06 보호)"""

    def deduct_clause(self, text, line=T05_DEDUCT):
        """A-1 대상 구절 위치: (rel, 구절 번호, mention 역할 번호, 지원금 번호) — 정확히 하나씩"""
        rel = mp.analyze_relations(text, TODAY)
        cs = [i for i, c in enumerate(rel["clauses"])
              if c["line"].strip() == line.strip() and any(r["role"] == "mention" for r in c["roles"])]
        self.assertEqual(len(cs), 1)
        c = rel["clauses"][cs[0]]
        ms = [j for j, r in enumerate(c["roles"]) if r["role"] == "mention"]
        self.assertEqual(len(ms), 1)
        self.assertEqual(c["roles"][ms[0]]["name"], "수강료")
        self.assertEqual(len(c["supports"]), 1)
        si = [k for k, s in enumerate(rel["supports"]) if s["id"] == c["supports"][0]]
        self.assertEqual(len(si), 1)
        return rel, cs[0], ms[0], si[0]

    def gaps_of(self, text):
        """amount_basis가 _pay_roles에 넘긴 '납부 항목 사이 허용 줄' (A-2 gap_lines) — 실제 코드 실행, 호출 인자만 관찰"""
        rel = mp.analyze_relations(text, TODAY)
        calc = mp.item_supports(rel)
        with mock.patch.object(mp, "_pay_roles", wraps=mp._pay_roles) as spy:
            b = mp.amount_basis(text, TODAY, rel, calc)
        self.assertEqual(spy.call_count, 1)
        args = spy.call_args.args
        self.assertEqual(len(args), 3)
        self.assertIsInstance(args[2], frozenset)
        return rel, b, args[2]

    def assertTwoPays(self, rel, b):
        """납부 항목 2개(교재비 p1·실습비 p2)가 실제로 인식되고, 역할 근거 검사 대상이 비어 있지 않음"""
        self.assertEqual([(p["id"], p["name"]) for p in rel["pays"]], [("p1", "교재비"), ("p2", "실습비")])
        self.assertEqual(sorted(b["pay_role_basis"]), ["p1", "p2"])

    def assertNoItemStructure(self, rel, b):
        self.assertTwoPays(rel, b)  # 근거 칸이 비어 있어 통과하는 경우 차단
        for pid in ("p1", "p2"):
            self.assertNotIn("item_structure", b["pay_role_basis"][pid], pid)

    def assertBetween(self, rel, line):
        """그 원문 줄이 두 납부 항목과 같은 항목(섹션)에서 두 줄 사이에 있음 — 사이 위치 수 반환"""
        refs = [p["line_ref"] for p in rel["pays"]]
        self.assertEqual(len(refs), 2)
        self.assertEqual(len({r[0] for r in refs}), 1)
        lines = rel["sections"][refs[0][0]]["lines"]
        lo, hi = sorted(r[1] for r in refs)
        inside = [i for i in range(lo + 1, hi) if lines[i].strip() == line.strip()]
        self.assertTrue(inside, line)
        return len(inside)

    def support_on(self, rel, line):
        """그 원문 줄을 근거로 인식된 지원금 (정확히 하나)"""
        found = [s for s in rel["supports"]
                 if isinstance(s.get("evidence"), str) and s["evidence"].strip() == line.strip()]
        self.assertEqual(len(found), 1, line)
        return found[0]

    # ----- A-1 -----
    def test_a1_1_t05_deduct_source_mention_masked(self):
        """A1-1: T05 '납부 전 수강료에서 차감됩니다' + 차감 후 납부액 → 두 줄 가림, 300,000 - 100,000 = 200,000 확정"""
        text = PLAN_DOCS["T05"]
        rel, calc, b = analyze(text)
        self.assertEqual((b["gross_status"], b["gross_reason"]), ("confirmed", None))
        self.assertEqual(b["masked_lines"], sorted([T05_DEDUCT, APPLIED_LINE]))
        self.assertEqual((b["gross_cost"]["amount"], b["gross_cost"]["source"]), (300000, "single"))
        self.assertEqual((b["pay_roles"], b["pay_role_basis"]), ({"p1": "component"}, {"p1": ["single_item"]}))
        p = self.plan(text)
        self.assertDeductConfirmed(p, 300000, 200000, 100000)
        self.assertEqual([it["support"] for it in p["deducted_support"]["items"]], ["s1"])
        self.assertEqual(self.ids(p), ["support:s1:p1", "now"])
        self.assertStated(p, "relation", 200000, "match")
        self.assertNoConditional(p)

    def test_a1_2_deduct_now_positions_and_offset(self):
        """A1-2: 차감 후 납부액 줄 없이 (N2) 첫 줄·마지막 줄 · '공제됩니다' → 같은 정상 기대값"""
        for name, line, text in (("first", T05_DEDUCT, doc(T05_DEDUCT, PAY_LINE)),
                                 ("last", T05_DEDUCT, doc(PAY_LINE, T05_DEDUCT)),
                                 ("offset", CD2_OFFSET, doc(CD2_OFFSET, PAY_LINE))):
            with self.subTest(case=name):
                rel, calc, b = analyze(text)
                self.assertEqual((b["gross_status"], b["masked_lines"]), ("confirmed", [line]))
                p = self.plan(text)
                self.assertDeductConfirmed(p, 300000, 200000, 100000)
                self.assertEqual(self.ids(p), ["support:s1:p1", "now"])
                self.assertTrue(p["chart_allowed"])
                self.assertNoConditional(p)

    def test_a1_3_target_and_evidence(self):
        """A1-3: 지원 대상·방식 근거·원문 줄 — 관계 판정은 그대로, 언급 예외는 이 구절에서만 성립"""
        text = doc(T05_DEDUCT, PAY_LINE)
        rel, ci, ri, si = self.deduct_clause(text)
        c, r, sup = rel["clauses"][ci], rel["clauses"][ci]["roles"][ri], rel["supports"][si]
        self.assertEqual((sup["relation_verified"], sup["method"], sup["targets"], sup["target_names"]),
                         (True, "deduct", ["p1"], ["수강료"]))
        self.assertEqual({(m["method"], m["basis"]) for m in sup["method_evidence"]}, {("deduct", "order")})
        self.assertEqual((sup["conditions"], sup["issues"], sup["excluded"]), ([], [], []))
        self.assertTrue(mp._deduct_source_mention(c, sup, r, rel))
        _, confirmed = mp._mask_candidates(rel)
        self.assertTrue(mp._mask_line_ok(c["line"], rel, confirmed, TODAY))
        p = self.plan(text)
        d = p["support_details"][0]
        self.assertEqual(d["evidence"][0]["text"], T05_DEDUCT)
        self.assertEqual([(i["cost"], i["role"]) for i in d["items"]], [("p1", "target")])
        self.assertTrue(d["payout"]["pre_deduct"])

    def test_a1_4_conditional_planned_negated_blocked(self):
        """A1-4: 조건·예정 → 가리지 않고 확정 칸에 200,000 없음 / 부정·불확실 → 선차감으로 보지 않음"""
        for name, line in (("planned", "- 수강료 지원금 100,000원은 납부 전 수강료에서 차감될 예정입니다."),
                           ("selected", "- 수강료 지원금 100,000원은 지원 대상자로 선정된 경우 납부 전 수강료에서 차감됩니다.")):
            with self.subTest(case=name):
                text = doc(line, PAY_LINE)
                rel, calc, b = analyze(text)
                self.assertNotIn(line, b["masked_lines"])
                p = self.plan(text)
                self.assertNowUnconfirmed(p)
                self.assertNotInConfirmed(p, 200000)
        for name, line in (("negated", "- 수강료 지원금 100,000원은 납부 전 수강료에서 차감되지 않습니다."),
                           ("uncertain", "- 수강료 지원금 100,000원은 납부 전 수강료에서 차감될 수 있습니다.")):
            with self.subTest(case=name):
                p = self.plan(doc(line, PAY_LINE))
                self.assertNotIn(200000, ints(p))
                self.assertIsNone(p["deducted_support"]["value"])
                self.assertTrue(all(d["payout"]["pre_deduct"] is not True for d in p["support_details"]))
                self.assertNoConditional(p)

    def test_a1_5_other_cost_and_reverse_blocked(self):
        """A1-5: 지원금 이름과 다른 비용에서 차감 / 지원금에서 비용을 차감(반대 방향) → 차감·계산 없음"""
        cases = (("other_cost", doc(PAY_LINE, CD1_B, "- 교재비 지원금 20,000원은 납부 전 수강료에서 차감됩니다."),
                  (330000, 280000, 30000)),
                 ("reverse", doc("- 수강료 지원금 100,000원에서 납부 전 수강료를 차감합니다.", PAY_LINE), (200000,)))
        for name, text, forbidden in cases:
            with self.subTest(case=name):
                p = self.plan(text)
                for v in forbidden:
                    self.assertNotIn(v, ints(p))
                self.assertIsNone(p["deducted_support"]["value"])
                self.assertNoConditional(p)

    def test_a1_6_bad_position_and_extra_mention_blocked(self):
        """A1-6: 근거 위치·원문·조건 조작 → 예외 불성립·가림 거부 / 같은 줄 반복 · 같은 줄의 다른 언급 → 기존 차단"""
        text = doc(T05_DEDUCT, PAY_LINE)
        rel, ci, ri, si = self.deduct_clause(text)
        _, confirmed = mp._mask_candidates(rel)
        tampers = {
            "mention_start": lambda c, r, s: r.update(start=r["start"] + 1),
            "method_text": lambda c, r, s: [m.update(text=m["text"] + " ") for m in s["method_evidence"]],
            "target_after_mention": lambda c, r, s: [e["where"].update(start=c["start"] + r["start"] + 1)
                                                     for e in s["target_evidence"] if isinstance(e.get("where"), dict)],
            "with_condition": lambda c, r, s: s.update(conditions=[{"text": "수료 시", "type": "payout"}]),
        }
        for name, change in tampers.items():
            with self.subTest(tamper=name):
                rel2 = copy.deepcopy(rel)
                c2 = rel2["clauses"][ci]
                r2, s2 = c2["roles"][ri], rel2["supports"][si]
                change(c2, r2, s2)
                self.assertFalse(mp._deduct_source_mention(c2, s2, r2, rel2))
                self.assertFalse(mp._mask_line_ok(c2["line"], rel2, confirmed, TODAY))
        with self.subTest(case="repeated_line"):
            p = self.plan(doc(T05_DEDUCT, T05_DEDUCT, PAY_LINE))
            self.assertNotInConfirmed(p, 200000)
            self.assertNoConditional(p)
        with self.subTest(case="extra_mention"):
            line = CD2_HEAD + "수강료 영수증은 현장에서 드립니다."
            text = doc(line, PAY_LINE)
            rel3, calc3, b3 = analyze(text)
            self.assertNotIn(line, b3["masked_lines"])
            p = self.plan(text)
            self.assertNowUnconfirmed(p)
            self.assertNotInConfirmed(p, 200000)

    def test_a1_7_compound_pay_condition_blocked(self):
        """A1-7: 같은 문장에 분할·선택·별도 납부 조건 → 확정·조건부 예상 모두 없음"""
        cases = (("installment", doc(CD2_HEAD + "수강료는 2회 분할 납부합니다.", PAY_LINE), (200000,)),
                 ("optional", doc(CD2_HEAD + "수강료는 희망자만 납부합니다.", PAY_LINE), (200000,)),
                 ("separate", doc(PAY_LINE, CD1_B, CD2_HEAD + "교재비는 별도 납부합니다."), (250000, 200000)))
        for name, text, forbidden in cases:
            with self.subTest(case=name):
                p = self.plan(text)
                self.assertNowUnconfirmed(p)
                for v in forbidden:
                    self.assertNotInConfirmed(p, v)
                self.assertNoConditional(p)

    # ----- A-2 -----
    def test_a2_1_t02_support_amount_line_between_pays(self):
        """A2-1: T02 납부 항목 사이 확인된 지원금 원문 금액 줄 → item_structure, 100,000 - 20,000 = 80,000 확정"""
        text = PLAN_DOCS["T02"]
        rel, b, gaps = self.gaps_of(text)
        self.assertBetween(rel, CD2_BOOK_DEDUCT)
        self.assertEqual(gaps, frozenset({CD2_BOOK_DEDUCT}))
        self.assertEqual((b["gross_status"], b["gross_reason"]), ("confirmed", None))
        self.assertEqual(b["masked_lines"], sorted([CD2_BOOK_DEDUCT, APPLIED_80K]))
        self.assertEqual((b["gross_cost"]["amount"], b["gross_cost"]["source"]), (100000, "items_sum"))
        self.assertEqual(b["pay_role_basis"], {"p1": ["item_structure"], "p2": ["item_structure"]})
        self.assertEqual((b["pay_roles"], b["unclear_pays"]), ({"p1": "component", "p2": "component"}, []))
        p = self.plan(text)
        self.assertDeductConfirmed(p, 100000, 80000, 20000)
        self.assertEqual(self.ids(p), ["gross", "support:s1:p1", "now"])
        self.assertStated(p, "relation", 80000, "match")
        self.assertNoConditional(p)

    def test_a2_2_t04_amount_line_and_method_line(self):
        """A2-2: T04 사이 금액 줄은 허용, 방식 줄(금액 없음)은 허용 목록에 없음 → 지원금 1개, 80,000 확정"""
        text = PLAN_DOCS["T04"]
        rel, b, gaps = self.gaps_of(text)
        self.assertBetween(rel, BOOK_SUPPORT_20K)
        self.assertEqual(gaps, frozenset({BOOK_SUPPORT_20K}))
        self.assertEqual((b["gross_status"], b["gross_reason"]), ("confirmed", None))
        self.assertEqual(b["masked_lines"], sorted([BOOK_SUPPORT_20K, T04_METHOD]))
        self.assertEqual(b["pay_role_basis"], {"p1": ["item_structure"], "p2": ["item_structure"]})
        self.assertEqual(b["unclear_pays"], [])
        p = self.plan(text)
        self.assertEqual(len(p["support_details"]), 1)
        self.assertDeductConfirmed(p, 100000, 80000, 20000)
        self.assertEqual(self.ids(p), ["gross", "support:s1:p1", "now"])
        self.assertNoConditional(p)

    def test_a2_3_unconfirmed_support_line_excluded(self):
        """A2-3: 지원금 줄로는 인식되지만 관계가 확인되지 않음 → 허용 줄 없음, 항목 구조 근거 없음, 지금 낼 금액 미확정"""
        for name, line in (("unsure", "- 교육 지원금: 30,000원"), ("generic", "- 지원금: 20,000원")):
            with self.subTest(case=name):
                text = doc(BOOK_LINE, line, LAB_LINE)
                rel, b, gaps = self.gaps_of(text)
                self.assertBetween(rel, line)
                s = self.support_on(rel, line)
                _, confirmed = mp._mask_candidates(rel)
                self.assertNotIn(s["id"], confirmed)  # 제외 이유: 확인되지 않은 지원금
                self.assertEqual(gaps, frozenset())
                self.assertNoItemStructure(rel, b)
                p = self.plan(text)
                self.assertIsNone(p["now_pay"]["value"])
                self.assertNoConditional(p)

    def test_a2_4_separate_or_extra_support_line_excluded(self):
        """A2-4: '별도·추가' 표시가 있는 지원금 줄 → 사이 허용 줄 아님, 항목 구조 근거 없음, 80,000 확정 없음"""
        line = "- 교재비 지원금: 20,000원, 납부 전 차감 (추가 지원금은 별도 안내)"
        text = doc(BOOK_LINE, line, LAB_LINE)
        rel, b, gaps = self.gaps_of(text)
        self.assertBetween(rel, line)
        self.support_on(rel, line)  # 지원금 줄로는 인식됨 (인식 실패로 빈 집합이 되는 경우와 구분)
        self.assertEqual(gaps, frozenset())
        self.assertNoItemStructure(rel, b)
        self.assertNotInConfirmed(self.plan(text), 80000)

    def test_a2_5_rate_and_full_lines_not_allowed(self):
        """A2-5: 사이에 있는 비율·전액 지원 줄 — 인식·관계 확인·가림 조건은 충족해도 출처(rate·full) 때문에 허용 줄 아님
        (허용 범위 확대 금지 — 최종 금액은 T01 등 기존 정책 테스트가 담당)"""
        full = "- 교재비 전액 지원, 납부 후 지급"
        for name, line, source, text in (("rate_T01", RATE_LINE, "rate", PLAN_DOCS["T01"]),
                                         ("full", full, "full", doc(BOOK_LINE, full, LAB_LINE))):
            with self.subTest(case=name):
                rel, b, gaps = self.gaps_of(text)
                self.assertBetween(rel, line)
                s = self.support_on(rel, line)
                self.assertEqual((s["source"], s["relation_verified"]), (source, True))
                _, confirmed = mp._mask_candidates(rel)
                self.assertIn(s["id"], confirmed)
                self.assertTrue(mp._mask_line_ok(line, rel, confirmed, TODAY))  # 제외 이유는 출처뿐
                self.assertEqual(gaps, frozenset())
                self.assertNoItemStructure(rel, b)

    def test_a2_6_note_and_stated_lines_not_allowed(self):
        """A2-6: 안내 줄·원문 납부액 줄은 A-2 허용 줄이 아님 (안내 줄의 항목 구조 기대값은 a01 별도 안건 — 아래 주석)"""
        with self.subTest(case="note_line"):
            rel, b, gaps = self.gaps_of(SAFETY_DOCS["note_between"])
            self.assertBetween(rel, NOTE_LINE)
            self.assertTwoPays(rel, b)
            self.assertEqual(gaps, frozenset())
            # a01 정책은 안내 줄이 사이에 있어도 같은 묶음 — 현재 _one_block 규칙(빈 줄만)과 다름
            # A군은 이 정책 변경을 먼저 하지 않으므로 item_structure 있음·없음 어느 쪽도 고정하지 않음
        with self.subTest(case="stated_line"):
            text = doc(BOOK_LINE, APPLIED_80K, LAB_LINE, CD2_BOOK_DEDUCT)
            rel, b, gaps = self.gaps_of(text)
            self.assertBetween(rel, APPLIED_80K)
            self.assertNotIn(APPLIED_80K, gaps)
            self.assertLessEqual(gaps, frozenset({CD2_BOOK_DEDUCT}))
            self.assertNoItemStructure(rel, b)

    def test_a2_7_duplicate_and_conditional_support_lines(self):
        """A2-7: 같은 지원금 줄 반복 → 허용 줄 없음·확정 없음
        조건·예정 지원금 줄 → 허용 여부는 기존 조건(confirmed·item·safe·별도 차단)대로, 역할 근거는 그 결과를 그대로 따름
        지금 낼 금액 확정 없음 / 조건부 예상 금액은 만들어진 경우에만 기존 a05·D1-B 형식 검사 (생성 여부는 정하지 않음)"""
        with self.subTest(case="duplicate"):
            text = doc(BOOK_LINE, CD2_BOOK_DEDUCT, LAB_LINE, CD2_BOOK_DEDUCT)
            rel, b, gaps = self.gaps_of(text)
            self.assertBetween(rel, CD2_BOOK_DEDUCT)
            self.assertEqual(sum(1 for sec in rel["sections"] for x in sec["lines"] if x.strip() == CD2_BOOK_DEDUCT), 2)
            self.assertEqual(gaps, frozenset())
            self.assertNoItemStructure(rel, b)
            p = self.plan(text)
            self.assertNotInConfirmed(p, 80000)
            self.assertNotEqual(p["now_pay"]["status"], "confirmed")
            self.assertIsNone(p["now_pay"]["value"])
            # 60000(= 100,000 - 20,000×2 중복 차감)은 실습비 원문 금액과 같음 → 할 일 금액 칸은 원문 그대로인지 따로 정확히 검사
            for k in CONFIRMED_FIELDS:
                if k != "task_notice":
                    self.assertNotIn(60000, ints(p[k]), k)
            tn = p["task_notice"]
            self.assertEqual((tn["type"], tn["now_pay"]["value"], tn["changes_tasks"]), ("amount_unconfirmed", None, False))
            self.assertEqual([(x["pay"], x["value"]) for x in tn["task_amounts"]], [("p1", 40000), ("p2", 60000)])
            self.assertEqual(ints(tn), [40000, 60000])  # 할 일 안내 전체에 원문 금액 외 다른 금액 없음
            self.assertEqual([(i["id"], i["value"]) for i in p["pay_items"]], [("p1", 40000), ("p2", 60000)])
        terms = [("p1", 40000, "add"), ("p2", 60000, "add"), ("s1", 20000, "subtract")]
        for name, line, basis in (("condition", "- 교재비 지원금: 20,000원, 수료 시 납부 전 차감", "condition"),
                                  ("planned", "- 교재비 지원금: 20,000원, 납부 전 차감 예정", "planned")):
            with self.subTest(case=name):
                text = doc(BOOK_LINE, line, LAB_LINE)
                rel, b, gaps = self.gaps_of(text)
                self.assertBetween(rel, line)
                self.assertTrue(self.support_on(rel, line)["conditions"])  # 조건·예정이 지원금 조건으로 기록됨
                self.assertTwoPays(rel, b)
                self.assertLessEqual(gaps, frozenset({line}))
                allowed = line in gaps
                for pid in ("p1", "p2"):
                    self.assertEqual("item_structure" in b["pay_role_basis"][pid], allowed, pid)
                p = self.plan(text)
                self.assertNowUnconfirmed(p)
                self.assertNotInConfirmed(p, 80000)
                if p["conditional_pay"]["status"] != "none":
                    self.assertConditional(p, 80000, basis, terms)

    # ----- T06 보호 -----
    def test_t06_pay_condition_still_blocks(self):
        """T06 보호: 분할 납부(실제 납부 조건)는 A-1로 가림이 가능해진 문장과 함께 있어도 pay_condition으로 차단"""
        for name, text in (("T06", PLAN_DOCS["T06"]),
                           ("A1_sentence_with_installment", doc(T05_DEDUCT, PAY_LINE, T06_INSTALLMENT))):
            with self.subTest(case=name):
                rel = mp.analyze_relations(text, TODAY)
                self.assertIn("pay_condition", [b["code"] for b in mp._common_blocks(text, rel, set())])
                p = self.plan(text)
                self.assertNowUnconfirmed(p)
                self.assertNotInConfirmed(p, 200000)
                self.assertNoConditional(p)
                d = p["support_details"][0]
                self.assertEqual((d["relation_status"], d["payout"]["method"]["value"]), ("verified", "deduct"))


if __name__ == "__main__":
    unittest.main()
