"""[임시 진단 — 정식 회귀 테스트 아님] 조건부 예상 납부액 미생성 원인 추적

- 정식 회귀 테스트 개수(백엔드 434, 전체 513)에 포함하지 않습니다. 진단이 끝나면 승인 후 삭제합니다.
- run_safe_tests.py의 안전 환경(임시 DB·실제 .env 차단·OpenAI 환경변수 제거·외부 네트워크 차단) 안에서만 실행됩니다.
- 기존 테스트 파일의 가상 서류·상수·합성 자료 함수만 불러와 쓰고, 기존 파일·핵심 코드는 바꾸지 않습니다.
- 원문 줄은 출력하지 않고 줄 번호·코드·상태·금액만 화면에 출력합니다. (파일 저장 없음)
- 서류마다 subTest 하나. 진단 오류·추적 결과와 실제 함수 결과의 불일치·정상 대조 금액 불일치·
  납부 조건 차단 누락·대상 목록 개수 불일치는 그 subTest의 실패·오류로 그대로 기록합니다. (숨기거나 정상 처리하지 않음)
"""
import copy
import unittest

from app import document_rules as rules
from app import money_plan as mp
import test_money_plan as T  # 가상 서류·상수·합성 자료 함수만 사용 (테스트 클래스를 가져오지 않음)

P = "[진단]"
CONTROL, BLOCK, DIAG = "정상대조", "납부조건차단", "원인진단"

# 진단 대상 이름 목록 (원인 확인 12건 + 정상 대조 7건 + 차단 대조 5건 = 24건) — 실제 대상과 정확히 같아야 함
EXPECTED = {
    DIAG: ("T21", "T40", "a07_1_첫줄", "a07_1_마지막줄", "a07_2_첫줄", "a07_2_마지막줄", "a07_3_첫줄",
           "a07_3_마지막줄", "T07", "T08", "T10", "T20_수동형"),
    CONTROL: ("대조_T09", "대조_T20_1", "대조_T20_2", "대조_T20_3", "대조_T20_4", "대조_T20_5", "f14_원문금액줄_대조"),
    BLOCK: ("f14_실제서류_분할납부", "f14_같은문장반복", "f14_자기조건_분할납부", "f14_연결안된_지급조건",
            "f14_원문금액줄_분할납부"),
}
EXPECTED_COUNTS = {DIAG: 12, CONTROL: 7, BLOCK: 5}
EXPECTED_TOTAL = 24

# 기존 test_f14_pay_condition_blocks_conditional의 subTest별 검사 조건 (같은 조건을 그대로 적용)
#   policy         : PolicyBase.plan — 납부 합계 불변·형식 검사(저장 전후)·원문 재검증·실수 없음·실제 상태 unknown
#   clean          : assertClean — 형식 검사 오류 없음 (저장 전후)
#   now_unconfirmed: assertNowUnconfirmed — 지금 낼 금액·차감 지원금·계산 단계·그래프 미확정
#   unlinked       : notices에 unlinked_condition
#   stated_match   : assertStated(p, "now", 200000, "match")
F14_CHECKS = {
    "f14_자기조건_분할납부": ("clean",),                                  # own_condition_installment
    "f14_연결안된_지급조건": ("unlinked", "clean"),                       # unlinked_doc_condition
    "f14_실제서류_분할납부": ("policy", "now_unconfirmed"),              # real_installment_document
    "f14_원문금액줄_분할납부": ("clean",),                                # stated_line_with_installment
    "f14_원문금액줄_대조": ("stated_match", "clean"),                     # stated_line_plain_control
    "f14_같은문장반복": ("policy", "now_unconfirmed"),                    # repeated_planned_sentence
}


def line_no(text, line):
    """원문 줄 → 줄 번호 (원문 내용은 출력하지 않음, 반복되면 모든 위치)"""
    if not text or not isinstance(line, str):
        return "L?"
    nums = [str(i + 1) for i, x in enumerate(text.splitlines()) if x.strip() == line.strip()]
    return "L" + "/L".join(nums) if nums else "L?"


def trace(text, rel, calc, basis):
    """_conditional_candidate와 같은 순서로 검사해 처음 실패한 이유와 추적 결과를 만들고 실제 함수 결과와 비교
    (입력값 mode·gross·blocked_pays는 build_money_plan과 같은 방법으로 구함 /
     원문 근거 줄 검사는 실제 _conditional_blocks를 호출 — 줄별 판단 근거는 pay_lines에서 따로 출력)"""
    usable = mp.usable_supports(calc)
    mode, relation, why = mp._plan_mode(rel, calc, usable)
    gross = basis["gross_cost"] if basis["gross_status"] == "confirmed" else None
    blocked_pays = bool(rel["supports"]) and bool(basis["unclear_pays"])
    real = mp._conditional_candidate(text, rel, basis, mode, gross, usable, blocked_pays)
    used, conds = set(), []

    def check():
        if mode != "pre_deducted":
            return f"2·3단위 _plan_mode: 처리 유형 {mode} (관계 {relation}, 이유 {why})", None
        if gross is None:
            return f"4단위 amount_basis: 전체 비용 {basis['gross_status']} (이유 {basis['gross_reason']})", None
        if blocked_pays:
            return "4단위 amount_basis: 포함 관계가 불명확한 납부 항목", None
        if not usable:
            return "3단위 usable_supports: 계산에 쓸 수 있는 지원금 없음", None
        items = gross["items"]
        if gross["source"] not in ("items_sum", "single") or not items:
            return f"4단위 amount_basis: 전체 비용 출처 {gross['source']}", None
        if all(r["amount_type"] == "confirmed_basis" for r in usable):
            return "3단위 item_supports: 조건부 지원금 없음 (모두 confirmed_basis)", None
        for r in usable:
            if (r["amount_type"] not in ("confirmed_basis", "conditional_expected")
                    or not mp._is_won(r["min"]) or r["min"] != r["max"]):
                return f"3단위 item_supports: {r['id']} 금액 종류 {r['amount_type']} ({r['min']}~{r['max']})", None
        by_sup = {s["id"]: s for s in rel["supports"]}
        pay_amt = {it["pay"]: it["amount"] for it in items}
        seen = set()
        for r in usable:
            refs = [r["id"], *r["merged_from"]]
            if len(set(refs)) != len(refs) or any(x not in by_sup for x in refs) or used & set(refs):
                return f"_conditional_candidate 참조: {r['id']} merged_from={r['merged_from']}", None
            if r["method"] != "deduct":
                return f"2단위 analyze_relations: {r['id']} 지급 방식 {r['method']}", None
            group = [by_sup[x] for x in refs]
            if not all(g["relation_verified"] is True for g in group):
                return f"2단위 analyze_relations: {r['id']} 관계 미검증 기록 포함", None
            targets = set(group[0]["targets"])
            if not targets or not targets <= set(pay_amt) or targets & seen:
                return (f"_conditional_candidate 대상: {r['id']} 대상 {sorted(targets)} / 항목 {sorted(pay_amt)}"
                        f" / 이미 사용 {sorted(seen)}"), None
            if any(g["targets"] and set(g["targets"]) != targets for g in group[1:]):
                return f"_conditional_candidate 대상: {r['id']} 반복 안내끼리 대상이 다름", None
            if any(set(g["excluded"]) & targets for g in group):
                return f"_conditional_candidate 대상: {r['id']} 제외 대상과 겹침", None
            if r["min"] > sum(pay_amt[t] for t in targets):
                return f"_conditional_candidate 대상: {r['id']} 대상 비용보다 큰 차감", None
            seen |= targets
            used.update(refs)
            if r["amount_type"] != "confirmed_basis":
                mine = mp._dedupe(c for g in group for c in g["conditions"])
                if not mine:
                    return f"_conditional_candidate 조건: {r['id']} 조건부인데 연결된 조건 없음", None
                conds.extend(mine)
        value = sum(pay_amt.values()) - sum(r["min"] for r in usable)
        if not 0 <= value <= gross["amount"]:
            return f"_conditional_candidate 값 범위: {value}", None
        blocks = mp._conditional_blocks(text, rel, basis, used)
        if blocks:
            return "5단위 _conditional_blocks: " + ", ".join(blocks), None
        cd = mp._dedupe(conds)
        return None, {"value": value,
                      # 근거 종류: 핵심 코드(_conditional_candidate)와 같은 예정 표현 판정 함수 사용 (수정 2단계 A)
                      "basis": "planned" if all(mp._planned_any(c["text"]) for c in cd) else "condition",
                      "supports": [r["id"] for r in usable],
                      "terms": ([(it["pay"], it["amount"], "add") for it in items]
                                + [(r["id"], r["min"], "subtract") for r in usable])}

    reason, mirror = check()
    real_view = None if real is None else {
        "value": real["value"], "basis": real["basis"], "supports": list(real["supports"]),
        "terms": [(t["ref"], t["value"], t["op"]) for t in real["terms"]]}
    return {"mode": mode, "relation": relation, "used": used, "reason": reason, "mirror": mirror,
            "real": real_view, "agree": mirror == real_view}


def pay_lines(text, rel, basis, used):
    """_conditional_blocks ②·③ 원문 줄별 판단 근거 (원문 금액 줄 검사 + 납부 조건 줄이 제외되지 않은 이유)"""
    body = [x.strip() for x in mp._body_lines(text, rules.split_sections(text))]
    own = {}
    for src in (basis["now_pay"], basis["stated_now"]):
        if isinstance(src, dict):
            for e in src["evidence"]:
                if isinstance(e, str):
                    own.setdefault(e, src.get("name"))
    out = []
    for ln, name in own.items():
        rest = ln.replace(name, " ", 1) if isinstance(name, str) and name else ln
        rest = rules.MONEY_RE.sub(" ", rest)
        out.append(f"원문금액줄 {line_no(text, ln)} 납부방식말={mp._pay_way_line(rest)} "
                   f"납부조건={mp._line_pay_condition(rest)} 본문횟수={body.count(ln)}")
    skip = {ln for ln in own if body.count(ln) == 1}
    conds = list(rel["doc_conditions"]) + [r for s in rel["supports"] for r in s["conditions"]]
    lines = [b["evidence"] for b in mp._common_blocks(text, rel, skip) if b["code"] == "pay_condition"]
    lines += [r["evidence"] for r in conds if isinstance(r.get("evidence"), str) and r["evidence"] not in skip
              and mp._PAY_WORD.search(r["evidence"]) and not mp._late_notice_only(r, conds)]

    def ev(recs):
        return {r["evidence"] for r in recs if isinstance(r.get("evidence"), str)}

    mine = ev(r for s in rel["supports"] if s["id"] in used for r in s["conditions"])
    others = (ev(rel["doc_conditions"]) | ev(r for s in rel["supports"] if s["id"] not in used for r in s["conditions"])
              | {p["evidence"] for p in rel["pays"]})
    for k, ln in enumerate(mp._uniq(lines), 1):
        out.append(f"납부조건줄{k} {line_no(text, ln)} 자기조건={ln in mine} 다른근거={ln in others} "
                   f"납부방식말={mp._pay_way_line(ln)} 본문횟수={body.count(ln)}")
    return out


def verdict(want, reason, mirror):
    """기대 후보 금액과 추적 결과로 판정 (원인 진단 대상은 출력만)"""
    if want is None:
        return "정상 차단" if mirror is None else f"차단 누락 의심(위험: {mirror['value']})"
    if mirror is None:
        return ("과도 차단 의심(_conditional_blocks)" if reason.startswith("5단위")
                else "상위 단계·후보 조건 원인")
    return "정상 생성" if mirror["value"] == want else f"금액 기대와 다름({mirror['value']})"


def real_cases():
    """실제 원문 대상: (이름, 구분, 원문, 기대 후보 금액, 기대 근거 종류)"""
    out = [("T21", DIAG, T.PLAN_DOCS["T21"], 200000, "planned"),
           ("T40", DIAG, T.PLAN_DOCS["T40"], 230000, "planned")]
    for i, line in enumerate(T.SAFETY_PLANNED_VARIANTS, 1):
        out += [(f"a07_{i}_첫줄", DIAG, T.doc(line, T.PAY_LINE), 200000, "planned"),
                (f"a07_{i}_마지막줄", DIAG, T.doc(T.PAY_LINE, line), 200000, "planned")]
    out += [("T07", DIAG, T.PLAN_DOCS["T07"], 200000, "planned"),
            ("T08", DIAG, T.PLAN_DOCS["T08"], 200000, "planned"),
            ("T10", DIAG, T.PLAN_DOCS["T10"], 200000, "planned"),
            ("대조_T09", CONTROL, T.PLAN_DOCS["T09"], 200000, "planned"),
            ("대조_T20_1", CONTROL, T.PLAN_DOCS["T20"], 200000, "planned")]
    out += [(f"대조_T20_{i + 1}", CONTROL, T.VARIANT_DOCS[f"T20_{i}"], 200000, "planned")
            for i in range(1, len(T.T20_VARIANTS))]
    out += [("T20_수동형", DIAG, T.VARIANT_DOCS["T20_passive"], 200000, "planned"),
            # 기존 f14 real_installment_document: doc(PL, PAY_LINE, T06_INSTALLMENT)
            ("f14_실제서류_분할납부", BLOCK, T.doc(T.PL, T.PAY_LINE, T.T06_INSTALLMENT), None, None),
            # 기존 f14 repeated_planned_sentence: doc(PL, PAY_LINE, PL)
            ("f14_같은문장반복", BLOCK, T.doc(T.PL, T.PAY_LINE, T.PL), None, None)]
    return out


def synthetic_cases():
    """f14 합성 대상: (이름, 구분, rel, basis, 기대 후보 금액, 기대 근거 종류)
    기존 test_f14_pay_condition_blocks_conditional와 같은 값으로 재구성
    (f14 안의 지역 함수 with_stated는 불러올 수 없어 같은 코드를 그대로 옮김 — 2026-12-11 원본 대조 확인)"""
    out = []
    # own_condition_installment
    rel, basis = T.case_s9()
    rel["supports"][0]["conditions"][0].update(text="수료 시 분할 납부 가능", evidence="- 수료 시 분할 납부 가능")
    out.append(("f14_자기조건_분할납부", BLOCK, rel, basis, None, None))
    # unlinked_doc_condition
    rel, basis = T.case_s9()
    rel["doc_conditions"] = [{"text": "출석률 80% 이상 시 지급", "type": "payout", "range_checked": True,
                              "evidence": "- 출석률 80% 이상 시 지급", "where": T.where(6)}]
    out.append(("f14_연결안된_지급조건", BLOCK, rel, basis, None, None))
    # stated_line_with_installment / stated_line_plain_control (f14의 with_stated와 같은 값)
    for name, kind, line, want, wbasis in (
            ("f14_원문금액줄_분할납부", BLOCK, "- 납부하실 금액: 200,000원 (분할 납부 가능)", None, None),
            ("f14_원문금액줄_대조", CONTROL, "- 납부하실 금액: 200,000원", 200000, "condition")):
        rel, basis = T.case_s9()
        rel["stated"] = [{"id": "t1", "kind": "now", "name": "납부하실 금액", "amount": 200000, "evidence": line}]
        basis.update(stated_candidates=[{"id": "t1", "kind": "now", "name": "납부하실 금액", "amount": 200000,
                                         "text": "200,000원", "evidence": line, "line_ref": [0, 5],
                                         "reasons": ["needs_compare"]}],
                     stated_status="stated", now_pay_status="compare",
                     stated_now={"amount": 200000, "text": "200,000원", "name": "납부하실 금액", "kind": "now",
                                 "ids": ["t1"], "evidence": [line], "line_ref": [0, 5],
                                 "relation_free": True, "confirmed": False})
        out.append((name, kind, rel, basis, want, wbasis))
    return out


def report(name, kind, text, rel, calc, basis, info, plan, want):
    """단계별 중간값·최초 차단 사유·최종 금액 계획 출력 (원문 줄 없이)"""
    def out(*a):
        print(P, *a)

    out(f"=== {name} [{kind}] ===" + ("" if text else " (합성 자료: 원문 없음)"))
    out("[2단위] 지원금(id, 관계검증, 방식, 대상, 조건 종류·줄):",
        [(s["id"], s["relation_verified"], s["method"], s["targets"],
          [(c.get("type"), line_no(text, c.get("evidence"))) for c in s["conditions"]]) for s in rel["supports"]])
    out("        서류 확인 사항:", [i.get("code") for i in rel["doc_issues"]],
        "/ 연결 안 된 조건:", [c.get("type") for c in rel["doc_conditions"]])
    out("[3단위] plan_ready:", calc["plan_ready"], "/ 지원금(id, 상태, 이유, 금액 종류, 최소, 최대):",
        [(r["id"], r["status"], r["reason"], r["amount_type"], r["min"], r["max"]) for r in calc["supports"]])
    cands = mp._mask_candidates(rel)[0] if text else []
    out("[4단위] 전체 비용:", basis["gross_status"], basis["gross_reason"], (basis["gross_cost"] or {}).get("amount"),
        "/ 가림 후보:", [line_no(text, x) for x in cands],
        "/ 가린 줄:", [line_no(text, x) for x in basis["masked_lines"]],
        "/ 불명확 납부 항목:", len(basis["unclear_pays"]))
    out("        원문 금액(id, 종류, 금액, 줄, 이유):",
        [(c.get("id"), c.get("kind"), c.get("amount"), line_no(text, c.get("evidence")), list(c.get("reasons") or []))
         for c in basis["stated_candidates"]],
        "/ 상태:", basis["stated_status"], basis["now_pay_status"], "/ 막는 이유:", list(basis["now_pay_blocks"]))
    out("[5단위] 처리 유형:", info["mode"], info["relation"],
        "/ 공통 차단(_final_blocks):", mp._final_blocks(text, rel, basis, "calculated"))
    for row in pay_lines(text, rel, basis, info["used"]):
        out("        ", row)
    out("[후보] 최초 차단 사유:", info["reason"] or "없음(생성됨)",
        "/ 추적:", info["mirror"], "/ 실제:", info["real"], "/ 일치:", info["agree"])
    c = plan["conditional_pay"]
    out("[최종] 조건부 예상:", c["status"], c["value"], c["basis"],
        "/ 지금 낼 금액:", plan["now_pay"]["status"], plan["now_pay"]["value"],
        "/ 원문 금액 비교:", [(x["id"], x["kind"], x["value"], x["compare"], x["target"]) for x in plan["stated_pay"]],
        "/ 충돌(stated_ids, reference):", [(m["stated_ids"], m.get("reference")) for m in plan["mismatch"]],
        "/ 안내:", plan["notices"])
    out("[판정] 기대 후보 금액:", want, "→", verdict(want, info["reason"], info["mirror"]))


class DiagConditionalTests(unittest.TestCase):
    """[임시 진단] 정식 회귀 테스트 개수에 포함하지 않음 — 서류마다 subTest"""

    def assertCleanPlan(self, p):
        """기존 assertClean과 같은 조건: 형식 검사 오류 없음 (저장 전·저장 형식 JSON 왕복 후 모두)"""
        self.assertEqual(mp.money_plan_shape_errors(p), [])
        self.assertEqual(mp.money_plan_shape_errors(mp._as_stored(p)), [])

    def f14_checks(self, name, text, p, total_before):
        """기존 f14 subTest와 같은 조건을 그대로 적용 (F14_CHECKS 표 참고)"""
        checks = F14_CHECKS.get(name, ())
        if "policy" in checks:  # PolicyBase.plan과 같은 검사
            self.assertEqual(rules.payment_total(text, T.TODAY), total_before)
            self.assertCleanPlan(p)
            self.assertEqual(mp.verify_money_plan({"money_plan": mp._as_stored(p)}, text, T.TODAY),
                             {"status": "verified", "reasons": []})
            for x in T.walk(p):
                self.assertNotIsInstance(x, float)
                if isinstance(x, dict) and "actual_status" in x:
                    self.assertEqual(x["actual_status"], "unknown")
        if "now_unconfirmed" in checks:  # assertNowUnconfirmed와 같은 검사
            self.assertEqual((p["now_pay"]["status"], p["now_pay"]["value"]), ("check", None))
            self.assertNotEqual(p["deducted_support"]["status"], "confirmed")
            self.assertIsNone(p["deducted_support"]["value"])
            self.assertEqual((p["steps"], p["chart_allowed"]), ([], False))
        if "unlinked" in checks:
            self.assertIn("unlinked_condition", p["notices"])
        if "stated_match" in checks:  # assertStated(p, "now", 200000, "match")와 같은 검사
            found = [x for x in p["stated_pay"] if x["value"] == 200000 and x["kind"] == "now"]
            self.assertEqual(len(found), 1, ("now", 200000))
            self.assertEqual((found[0]["amount"], found[0]["compare"]), ("200,000원", "match"))
            self.assertTrue(found[0]["evidence"])
        if "clean" in checks:
            self.assertCleanPlan(p)

    def test_diag_conditional_trace(self):
        rows = ([(n, k, t, None, None, w, wb) for n, k, t, w, wb in real_cases()]
                + [(n, k, "", r, b, w, wb) for n, k, r, b, w, wb in synthetic_cases()])
        names = [r[0] for r in rows]
        # 대상 목록 검사: 총 24건·구분별 개수·이름 중복·누락·예상 밖 이름 (불일치해도 나머지 진단은 계속)
        with self.subTest(doc="대상목록_24건"):
            by_kind = {k: [r[0] for r in rows if r[1] == k] for k in (DIAG, CONTROL, BLOCK)}
            dup = sorted({n for n in names if names.count(n) > 1})
            want_all = [n for k in (DIAG, CONTROL, BLOCK) for n in EXPECTED[k]]
            print(P, "대상 수:", len(rows), "/ 구분별:", {k: len(v) for k, v in by_kind.items()},
                  "/ 중복:", dup, "/ 누락:", sorted(set(want_all) - set(names)),
                  "/ 예상 밖:", sorted(set(names) - set(want_all)))
            self.assertEqual(len(want_all), EXPECTED_TOTAL)  # 기대 목록 자체도 24건
            self.assertEqual(len(rows), EXPECTED_TOTAL)
            self.assertEqual(dup, [], "이름 중복")
            self.assertEqual({k: len(v) for k, v in by_kind.items()}, EXPECTED_COUNTS)
            for k in (DIAG, CONTROL, BLOCK):
                self.assertEqual(sorted(by_kind[k]), sorted(EXPECTED[k]), f"{k} 대상 이름 불일치")
            self.assertEqual(set(F14_CHECKS) - set(names), set(), "f14 대상 누락")
        done = 0
        for name, kind, text, rel0, basis0, want, wbasis in rows:
            with self.subTest(doc=name):
                if rel0 is None:  # 실제 원문: 1~5단위 실제 함수
                    total_before = copy.deepcopy(rules.payment_total(text, T.TODAY))
                    rel = mp.analyze_relations(text, T.TODAY)
                    calc = mp.item_supports(rel)
                    basis = mp.amount_basis(text, T.TODAY, rel, calc)
                    plan = mp.build_money_plan(text, T.TODAY)
                else:  # 합성 자료: 기존 f14와 같이 2·4단위만 합성(plan_of), 나머지는 실제 함수
                    total_before = None
                    rel, basis = copy.deepcopy(rel0), copy.deepcopy(basis0)
                    calc = mp.item_supports(rel)
                    plan = T.plan_of((rel0, basis0))
                info = trace(text, rel, calc, basis)
                report(name, kind, text, rel, calc, basis, info, plan, want)
                done += 1
                # 공통: 추적과 실제 함수의 생성 여부·금액·근거 종류·지원금·계산 근거가 모두 같아야 함
                self.assertTrue(info["agree"], "추적 결과와 실제 함수 결과 불일치")
                c = plan["conditional_pay"]
                if kind == CONTROL:  # 정상 대조: 정확한 금액·근거 종류·계산 근거, 최종 결과까지
                    self.assertIsNotNone(info["real"], "정상 대조 사례에서 후보가 만들어지지 않음")
                    self.assertEqual((info["real"]["value"], info["real"]["basis"], info["real"]["terms"]),
                                     (want, wbasis, T.TERMS_300_100))
                    self.assertEqual((c["status"], c["value"]), ("conditional", want))
                elif kind == BLOCK:  # 실제 납부 조건: 후보·최종 결과 모두 없어야 함 (기존 assertNoConditional과 같은 조건)
                    self.assertIsNone(info["real"], "납부 조건이 있는데 후보가 만들어짐")
                    self.assertEqual((c["status"], c["value"], c["amount"]), ("none", None, None))
                self.f14_checks(name, text, plan, total_before)  # f14 대상만 기존 f14 조건 추가 적용
        print(P, "진단 완료:", f"{done}/{len(rows)}건 출력 (실패·오류 subTest는 실행 결과의 FAIL/ERROR로 확인)")
