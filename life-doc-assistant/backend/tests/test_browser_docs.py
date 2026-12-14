# ==========================================
# 3-1차 브라우저 검수 1단계(1-A, 1-B) 회귀 테스트
# ==========================================
# 1-A: 금액 분류(지원금·납부금·확인 필요), 연체금 합산, 항목 이름 유지, '안내된 항목 합계'(basis: items_sum)
# 1-B: 공통 납부 기한 연결 + 원문 구조로 확인한 연결만 applies_to에 기록
#
# - 모든 테스트는 임시 DB·임시 knowledge 폴더만 씁니다. (실제 data.db, .env 사용 안 함)
# - 외부 네트워크(OpenAI 포함)는 막고, OpenAI 키는 지운 상태로 시험합니다. (규칙 기반 분석)
# - 실행: backend 폴더에서  .venv\Scripts\python.exe -B run_safe_tests.py 2
#
# 테스트 A·B·C 원문은 사용자가 브라우저에서 시험한 글을 '그대로' 씁니다. (고치지 않음)

import copy
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from fastapi.testclient import TestClient  # noqa: E402

from app import chat_service as chat  # noqa: E402
from app import db  # noqa: E402
from app import document_analyzer as analyzer  # noqa: E402
from app import document_rules as rules  # noqa: E402
from app import main  # noqa: E402
from test_analysis_accuracy import TODAY, isolate  # noqa: E402  (TODAY = 2026-12-07)

# ---------- 테스트 A: 지원금 + 납부 금액 + 신청 기간 (지원금이 있으므로 합계 없음) ----------
TEXT_A = """[청년 교육비 지원사업 안내]

■ 신청 대상
만 19세 이상 34세 이하 청년

■ 신청 기간
2026년 12월 7일 ~ 2026년 12월 18일 18:00까지

■ 지원금
- 교육비 지원금: 300,000원

■ 납부 금액
- 신청 수수료: 20,000원
- 수강료: 500,000원
- 납부 기한: 2026년 12월 20일 17:00까지
- 납부 방법: 계좌이체

■ 제출 서류
- 신청서 1부
- 주민등록등본 1부
- 신분증 사본 1부

■ 신청 방법
온라인 신청 후 제출 서류 등록

■ 결과 발표
2026년 12월 23일

■ 유의 사항
교육비 지원금은 심사 후 지급됩니다."""

# ---------- 테스트 B: 납부 금액 3개 + 별도 '■ 납부 기한' + 서류 제출 기한 ----------
TEXT_B = """[직무능력 향상 교육과정 수강료 납부 안내]

■ 교육 대상
교육과정 최종 합격자

■ 납부 금액
- 수강료: 350,000원
- 교재비: 45,000원
- 실습비: 55,000원

■ 납부 기한
2026년 12월 15일 17:00까지

■ 납부 방법
계좌이체

■ 제출 서류
- 수강 신청서 1부
- 신분증 사본 1부
- 납부 확인증 1부

■ 서류 제출 기한
2026년 12월 17일 18:00까지

■ 교육 기간
2026년 12월 21일 ~ 2027년 1월 15일

■ 처리 절차
1. 수강료 및 교재비, 실습비 납부
2. 납부 확인증 발급
3. 제출 서류 준비
4. 교육 담당자에게 서류 제출

■ 유의 사항
기한 내 미납 시 교육 참여가 취소될 수 있습니다."""

# ---------- 테스트 C: 미납 보험료 3개(확정된 연체금 포함) + 별도 '■ 납부 기한' ----------
TEXT_C = """[국민건강보험료 미납 안내]

■ 미납 보험료

- 건강보험료: 128,500원
- 장기요양보험료: 16,640원
- 연체금: 2,300원

■ 납부 기한
2026년 12월 14일 18:00까지

■ 납부 방법
인터넷지로, 가상계좌, 은행 방문 납부

■ 유의 사항
이미 납부한 경우 본 안내문은 무시하셔도 됩니다.
납부 기한이 지나면 추가 연체금이 발생할 수 있습니다.

■ 문의
국민건강보험공단 고객센터 1577-1000"""

C_LATE_NOTE = "납부 기한이 지나면 추가 연체금이 발생할 수 있습니다."
B_PAY_LINES = ["- 수강료: 350,000원", "- 교재비: 45,000원", "- 실습비: 55,000원"]
C_PAY_LINES = ["- 건강보험료: 128,500원", "- 장기요양보험료: 16,640원", "- 연체금: 2,300원"]

# 공통 납부 기한을 시험하는 짧은 서류 (B와 같은 구조: 납부 금액 2개 + 별도 '■ 납부 기한')
TWO_PAY = """[교육비 납부 안내]
■ 납부 금액
- 수강료: 300,000원
- 교재비: 30,000원
■ 납부 기한
2026년 12월 20일까지"""


def kinds(text):
    """원문 금액 항목의 {이름: 성격} (pay / receive / other)"""
    return {i["name"]: i["kind"] for i in rules.extract_money_items(rules.split_sections(text), TODAY)}


def pay_tasks(r):
    return [t for t in r["tasks"] if t.get("kind") == "payment"]


def linked_lines(r):
    """분석 결과의 기한들에 기록된 applies_to 줄 전체"""
    return [ln for d in r["deadlines"] for ln in (d.get("applies_to") or [])]


# ==========================================
# 1. 테스트 A·B·C (원문 그대로) — 금액 분류 · 합계 · 기한 연결 · 할 일
# ==========================================
class BrowserDocTests(unittest.TestCase):
    def setUp(self):
        isolate(self)

    # ---------- 테스트 A ----------
    def test_A_support_is_receive_and_no_total(self):
        self.assertEqual(kinds(TEXT_A), {"교육비 지원금": "receive", "신청 수수료": "pay", "수강료": "pay"})
        r = analyzer.analyze(TEXT_A, TODAY)
        # 지원금이 있으므로 합계를 만들지 않고, 지원금을 빼서 계산하지도 않음
        self.assertIsNone(rules.payment_total(TEXT_A, TODAY))
        self.assertIsNone(r["payment_total"])
        self.assertNotIn("520,000", str(r))
        self.assertNotIn("220,000", str(r))  # 520,000 - 300,000 같은 차감 금액도 만들지 않음
        receive = [f for f in r["key_facts"] if f.get("money") == "receive"]
        self.assertEqual(len(receive), 1)
        self.assertIn("300,000원", receive[0]["value"])

    def test_A_payment_section_info_is_not_money(self):
        r = analyzer.analyze(TEXT_A, TODAY)
        # '■ 납부 금액' 제목을 이름으로 쓴 정보가 없어야 함 (납부 방법·기한이 금액처럼 보이던 문제)
        self.assertFalse([f for f in r["key_facts"] if f["label"] == "납부 금액"])
        method = [f for f in r["key_facts"] if f["label"] == "납부 방법"]
        self.assertEqual(len(method), 1)
        self.assertEqual(method[0]["value"], "계좌이체")
        self.assertFalse(method[0]["needs_check"])  # '확인 필요'가 붙지 않음
        self.assertIsNone(method[0].get("money"))

    def test_A_payment_tasks_use_common_due_and_apply_deadline_is_separate(self):
        r = analyzer.analyze(TEXT_A, TODAY)
        pays = {t["title"]: t for t in pay_tasks(r)}
        self.assertEqual(set(pays), {"신청 수수료 20,000원 납부하기", "수강료 500,000원 납부하기"})
        for t in pays.values():
            self.assertEqual(t["due_date"], "2026-12-20")
            self.assertFalse(rules.task_due_unsure(t, r["deadlines"]))
            self.assertEqual(rules.task_time(t, r["deadlines"]), "17:00")
        # 신청 마감(12-18 18:00)은 신청·서류 할 일에만 쓰임 (납부 할 일과 섞이지 않음)
        apply = next(t for t in r["tasks"] if t["title"] == "신청서 제출")
        self.assertEqual(apply["due_date"], "2026-12-18")
        self.assertEqual(rules.task_time(apply, r["deadlines"]), "18:00")
        prep = [t for t in r["tasks"] if t["title"].startswith("필요 서류 준비")]
        self.assertTrue(prep)
        self.assertTrue(all(t["due_date"] == "2026-12-18" for t in prep))
        # 결과 발표(12-23)는 마감이 아니라 결과 확인 할 일
        result = [t for t in r["tasks"] if "결과 확인" in t["title"]]
        self.assertEqual([t["due_date"] for t in result], ["2026-12-23"])
        # 공통 납부 기한에는 금액 줄 두 개만 기록 (지원금 줄·신청 마감에는 기록 안 함)
        due = next(d for d in r["deadlines"] if d["date"] == "2026-12-20")
        self.assertEqual(due["applies_to"], ["- 신청 수수료: 20,000원", "- 수강료: 500,000원"])
        apply_due = next(d for d in r["deadlines"] if d["date"] == "2026-12-18")
        self.assertNotIn("applies_to", apply_due)

    def test_A_chat_does_not_make_total(self):
        r = analyzer.analyze(TEXT_A, TODAY)
        lines = "\n".join(chat._topic_lines("amount", r, [], [], TEXT_A))
        self.assertIn("300,000원", lines)
        self.assertNotIn("안내된 항목 합계", lines)
        self.assertIn("지원금이 납부 금액에 어떻게 적용되는지 원문에서 확인되지 않아요", lines)

    # ---------- 테스트 B ----------
    def test_B_all_items_are_pay_and_total_450000(self):
        self.assertEqual(kinds(TEXT_B), {"수강료": "pay", "교재비": "pay", "실습비": "pay"})
        t = rules.payment_total(TEXT_B, TODAY)
        self.assertEqual(t["amount"], "450,000원")
        self.assertEqual(t["basis"], "items_sum")
        self.assertEqual([(i["name"], i["amount"], i["due_date"]) for i in t["items"]], [
            ("수강료", "350,000원", "2026-12-15"), ("교재비", "45,000원", "2026-12-15"),
            ("실습비", "55,000원", "2026-12-15")])
        r = analyzer.analyze(TEXT_B, TODAY)
        self.assertEqual(r["payment_total"]["amount"], "450,000원")
        self.assertEqual(rules.safe_payment_total(r)["amount"], "450,000원")  # 챗봇 표시 기준도 통과
        self.assertEqual(chat.shown_payment_total(r)["amount"], "450,000원")
        lines = "\n".join(chat._topic_lines("amount", r, [], [], TEXT_B))
        self.assertIn("- 안내된 항목 합계: 450,000원 (원문에 적힌 항목 금액을 더한 값이에요)", lines)

    def test_B_common_due_and_separate_submit_deadline(self):
        r = analyzer.analyze(TEXT_B, TODAY)
        pays = {t["title"]: t for t in pay_tasks(r)}
        self.assertEqual(set(pays), {"수강료 350,000원 납부하기", "교재비 45,000원 납부하기", "실습비 55,000원 납부하기"})
        for t in pays.values():
            self.assertEqual(t["due_date"], "2026-12-15")
            self.assertEqual(rules.task_time(t, r["deadlines"]), "17:00")
        # 서류 제출 기한(12-17 18:00)은 납부 할 일에 쓰이지 않고 따로 남음
        submit = [t for t in r["tasks"] if t["due_date"] == "2026-12-17"]
        self.assertTrue(submit)
        self.assertTrue(all(t.get("kind") != "payment" for t in submit))
        due = next(d for d in r["deadlines"] if d["date"] == "2026-12-15")
        self.assertEqual(due["applies_to"], B_PAY_LINES)
        submit_due = next(d for d in r["deadlines"] if d["date"] == "2026-12-17")
        self.assertNotIn("applies_to", submit_due)  # 제출 기한에는 금액 줄을 기록하지 않음
        # 교육 기간 날짜는 그대로 유지
        dates = {d["date"] for d in r["deadlines"]}
        self.assertTrue({"2026-12-21", "2027-01-15"} <= dates)

    def test_B_caution_is_kept(self):
        r = analyzer.analyze(TEXT_B, TODAY)
        self.assertIn("기한 내 미납 시 교육 참여가 취소될 수 있습니다.", r["cautions"])

    # ---------- 테스트 C ----------
    def test_C_late_fee_is_pay_with_name_and_total_147440(self):
        self.assertEqual(kinds(TEXT_C), {"건강보험료": "pay", "장기요양보험료": "pay", "연체금": "pay"})
        t = rules.payment_total(TEXT_C, TODAY)
        self.assertEqual(t["amount"], "147,440원")  # 128,500 + 16,640 + 2,300
        self.assertEqual(t["basis"], "items_sum")
        self.assertEqual([i["name"] for i in t["items"]], ["건강보험료", "장기요양보험료", "연체금"])
        self.assertTrue(all(i["due_date"] == "2026-12-14" for i in t["items"]))
        r = analyzer.analyze(TEXT_C, TODAY)
        self.assertEqual(rules.safe_payment_total(r)["amount"], "147,440원")
        late = [f for f in r["key_facts"] if f["label"] == "연체금"]
        self.assertEqual(len(late), 1)
        self.assertEqual((late[0]["value"], late[0]["money"]), ("2,300원", "pay"))

    def test_C_tasks_are_only_payments_with_original_names(self):
        r = analyzer.analyze(TEXT_C, TODAY)
        titles = sorted(t["title"] for t in r["tasks"])
        # '연체금'이 '보험료 2,300원'으로 바뀌지 않음, 서류·신청 할 일은 만들지 않음
        self.assertEqual(titles, sorted(["건강보험료 128,500원 납부하기", "장기요양보험료 16,640원 납부하기",
                                         "연체금 2,300원 납부하기"]))
        for t in r["tasks"]:
            self.assertEqual(t["due_date"], "2026-12-14")
            self.assertEqual(rules.task_time(t, r["deadlines"]), "18:00")
            self.assertNotIn("서류", t["title"])
            self.assertNotIn("신청", t["title"])
        due = next(d for d in r["deadlines"] if d["date"] == "2026-12-14")
        self.assertEqual(due["applies_to"], C_PAY_LINES)

    def test_C_chat_amount_answer(self):
        r = analyzer.analyze(TEXT_C, TODAY)
        lines = "\n".join(chat._topic_lines("amount", r, [], [], TEXT_C))
        self.assertIn("연체금 2,300원", lines)
        self.assertIn("- 안내된 항목 합계: 147,440원 (원문에 적힌 항목 금액을 더한 값이에요)", lines)


# ==========================================
# 2. 서류함 · 할 일 API (임시 DB): 기한 상태 일관성 · 완료/완료 취소 복원
# ==========================================
class BrowserDocApiTests(unittest.TestCase):
    ORIGIN = {"Origin": "http://127.0.0.1:5173"}

    def setUp(self):
        isolate(self)
        self.client = TestClient(main.app, base_url="http://127.0.0.1:8000", client=("127.0.0.1", 50000))
        self.client.__enter__()
        self.addCleanup(self.client.__exit__, None, None, None)

    def row(self, doc_id):
        return next(d for d in self.client.get("/api/documents").json() if d["id"] == doc_id)

    def test_C_document_list_has_confirmed_due(self):
        doc_id = db.create_document("c.txt", TEXT_C, analyzer.analyze(TEXT_C, TODAY))
        row = self.row(doc_id)
        self.assertEqual((row["next_due"], row["next_due_time"]), ("2026-12-14", "18:00"))
        self.assertEqual(row["unsure_count"], 0)
        self.assertNotEqual(row["next_due_state"], "check")  # '기한 확인 필요'로 잘못 표시하지 않음
        self.assertIn(row["next_due_state"], ("normal", "soon", "today", "overdue"))
        detail = self.client.get(f"/api/documents/{doc_id}").json()
        for t in detail["tasks"]:
            self.assertEqual(t["category"], "payment")
            self.assertNotEqual(t["due_state"], "check")
        # 서류 상세 · 전체 할 일 API의 판단이 같음
        listed = {t["id"]: (t["due_state"], t["days_left"]) for t in self.client.get("/api/tasks").json()
                  if t["document_id"] == doc_id}
        self.assertEqual(listed, {t["id"]: (t["due_state"], t["days_left"]) for t in detail["tasks"]})

    def test_done_and_undo_restore_due(self):
        doc_id = db.create_document("b.txt", TEXT_B, analyzer.analyze(TEXT_B, TODAY))
        tasks = {t["title"]: t["id"] for t in db.list_document_tasks(doc_id)}
        pay_ids = [tasks[k] for k in ("수강료 350,000원 납부하기", "교재비 45,000원 납부하기", "실습비 55,000원 납부하기")]
        before = self.row(doc_id)
        self.assertEqual((before["next_due"], before["next_due_time"]), ("2026-12-15", "17:00"))
        # 납부 할 일을 모두 완료 → 다음 기한은 서류 제출 기한(12-17 18:00)
        for tid in pay_ids:
            r = self.client.patch(f"/api/tasks/{tid}", json={"done": True}, headers=self.ORIGIN)
            self.assertEqual(r.status_code, 200, r.text)
        after = self.row(doc_id)
        self.assertEqual((after["next_due"], after["next_due_time"]), ("2026-12-17", "18:00"))
        # 하나만 완료 취소 → 납부 기한(12-15 17:00) 복원
        r = self.client.patch(f"/api/tasks/{pay_ids[1]}", json={"done": False}, headers=self.ORIGIN)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertNotEqual(r.json()["due_state"], "check")
        restored = self.row(doc_id)
        self.assertEqual((restored["next_due"], restored["next_due_time"]), ("2026-12-15", "17:00"))
        self.assertEqual(restored["unsure_count"], 0)

    def test_old_data_without_applies_to_keeps_previous_behavior(self):
        # applies_to가 없던 예전 저장 데이터: 근거 문장이 다른 납부 할 일은 시각을 빌리지 않고 날짜로만 판단
        a = analyzer.analyze(TEXT_C, TODAY)
        for d in a["deadlines"]:
            d.pop("applies_to", None)
        doc_id = db.create_document("old.txt", TEXT_C, a)
        row = self.row(doc_id)
        self.assertEqual((row["next_due"], row["next_due_time"]), ("2026-12-14", None))
        self.assertEqual(row["unsure_count"], 0)
        detail = self.client.get(f"/api/documents/{doc_id}").json()
        self.assertTrue(all(t["due_state"] != "check" for t in detail["tasks"]))


# ==========================================
# 3. 금액 분류 (1-A)
# ==========================================
class MoneyKindTests(unittest.TestCase):
    def setUp(self):
        isolate(self)

    def test_mixed_heading_is_other_and_kept_with_check(self):
        text = """[교육 안내]
■ 지원금 및 납부 금액
- 교재비: 30,000원
- 실습비: 20,000원
■ 납부 기한
2026년 12월 20일까지"""
        # 상위 제목에 지원금·납부금 근거가 함께 있으면 어느 쪽으로도 단정하지 않음
        self.assertEqual(kinds(text), {"교재비": "other", "실습비": "other"})
        self.assertIsNone(rules.payment_total(text, TODAY))
        r = analyzer.analyze(text, TODAY)
        facts = {f["label"]: f for f in r["key_facts"]}
        for name, value in (("교재비", "30,000원"), ("실습비", "20,000원")):
            self.assertEqual(facts[name]["value"], value)  # 금액 자체는 빠뜨리지 않음
            self.assertIsNone(facts[name]["money"])
            self.assertTrue(facts[name]["needs_check"])
        # 성격이 불분명한 교재비·실습비로는 납부 할 일을 하나도 만들지 않음
        self.assertFalse([t for t in r["tasks"] if "교재비" in t["title"] or "실습비" in t["title"]])
        # 금액이 붙은 납부 할 일도 하나도 없어야 함 (30,000원·20,000원을 다른 이름으로 바꿔 만든 할 일 포함)
        self.assertFalse([t for t in pay_tasks(r) if rules.amounts_in(t["title"])])
        # 남는 납부 할 일은 기존 규칙의 '금액 없는 일반 납부 기한' 할 일 하나뿐
        # (이 기존 동작은 3단계 기한·할 일 개선 때 별도 검토 — 이번 단계에서는 바꾸지 않음)
        self.assertEqual([(t["title"], t["due_date"]) for t in pay_tasks(r)], [("납부", "2026-12-20")])

    def test_same_names_follow_heading(self):
        support = "[교육 안내]\n■ 지원 내용\n- 교재비: 30,000원\n- 실습비: 20,000원"
        self.assertEqual(kinds(support), {"교재비": "receive", "실습비": "receive"})
        payment = "[교육 안내]\n■ 납부 금액\n- 교재비: 30,000원\n- 실습비: 20,000원"
        self.assertEqual(kinds(payment), {"교재비": "pay", "실습비": "pay"})

    def test_name_and_segment_conflict_is_other(self):
        # 이름·같은 구절에 지원·납부 근거가 함께 있으면 상위 제목으로 확정하지 않음
        text = "[안내]\n■ 납부 금액\n- 교재비: 30,000원 (지원금에서 납부)\n- 실습비: 20,000원"
        self.assertEqual(kinds(text)["교재비"], "other")
        self.assertEqual(kinds(text)["실습비"], "pay")
        r = analyzer.analyze(text, TODAY)
        # 정상 납부 항목인 실습비 할 일은 유지 — 원문에 기한이 없으므로 '기한 확인 필요' (D-Day 없음)
        self.assertEqual([(t["title"], t["due_date"]) for t in pay_tasks(r)],
                         [("실습비 20,000원 납부하기 (기한 확인 필요)", None)])
        # 성격이 불분명한 교재비는 납부 할 일을 만들지 않음
        self.assertFalse([t for t in r["tasks"] if "교재비" in t["title"]])
        # 교재비 금액은 핵심 정보에 '확인 필요'로 남음 (원문 금액을 빠뜨리지 않음)
        fact = next(f for f in r["key_facts"] if f["label"] == "교재비")
        self.assertEqual(fact["value"], "30,000원")
        self.assertIsNone(fact["money"])
        self.assertTrue(fact["needs_check"])
        # 불분명한 금액이 있으므로 합계를 만들지 않음
        self.assertIsNone(rules.payment_total(text, TODAY))
        self.assertIsNone(r["payment_total"])

    def test_relation_words_are_other_but_amount_kept(self):
        text = """[보험료 안내]
■ 납부 금액
- 정산보험료: 12,000원
- 건강보험료: 100,000원
■ 납부 기한
2026년 12월 20일까지"""
        self.assertEqual(kinds(text), {"정산보험료": "other", "건강보험료": "pay"})
        self.assertIsNone(rules.payment_total(text, TODAY))  # 관계가 검증되지 않은 금액 → 합계 없음
        r = analyzer.analyze(text, TODAY)
        fact = next(f for f in r["key_facts"] if f["label"] == "정산보험료")
        self.assertEqual(fact["value"], "12,000원")
        self.assertTrue(fact["needs_check"])

    def test_utility_bills_names_and_total(self):
        text = """[공과금 납부 안내]
■ 납부 금액
- 전기요금: 45,000원
- 수도요금: 23,000원
- 가스요금: 31,000원
- 통신요금: 55,000원
■ 납부 기한
2026년 12월 20일까지"""
        names = ("전기요금", "수도요금", "가스요금", "통신요금")
        for n in names:
            self.assertTrue(rules.concrete_pay_name(n), n)
            self.assertTrue(rules.summable_pay_name(n), n)
        self.assertEqual(kinds(text), {n: "pay" for n in names})
        t = rules.payment_total(text, TODAY)
        self.assertEqual(t["amount"], "154,000원")
        self.assertEqual(t["basis"], "items_sum")
        r = analyzer.analyze(text, TODAY)
        titles = {t["title"] for t in pay_tasks(r)}
        # 원문 이름을 그대로 씀 ('요금 45,000원'처럼 바꾸지 않음)
        self.assertEqual(titles, {"전기요금 45,000원 납부하기", "수도요금 23,000원 납부하기",
                                  "가스요금 31,000원 납부하기", "통신요금 55,000원 납부하기"})
        self.assertTrue(all(t["due_date"] == "2026-12-20" for t in pay_tasks(r)))

    def test_name_rules(self):
        for n in ("요금", "금액", "비용", "납부금", "세", "합계", "총액", "납부 금액"):
            self.assertFalse(rules.concrete_pay_name(n), n)
        for n in ("교재비", "실습비", "연체금", "신청 수수료", "건강보험료"):
            self.assertTrue(rules.concrete_pay_name(n), n)
            self.assertTrue(rules.summable_pay_name(n), n)
        # 이름은 구체적이지만 합계에는 넣지 않는 이름 (받는 돈·금액 관계)
        for n in ("정산보험료", "본인부담금", "교육비 지원금"):
            self.assertFalse(rules.summable_pay_name(n), n)


# ==========================================
# 4. 합계 (1-A): 연체금 확정/조건 구분 · 합계 항목
# ==========================================
class TotalTests(unittest.TestCase):
    def setUp(self):
        isolate(self)

    def total(self, text):
        return rules.payment_total(text, TODAY)

    def test_confirmed_late_fee_is_summed(self):
        self.assertEqual(self.total(TEXT_C)["amount"], "147,440원")
        # '추가 연체금'만 가리키는 안내는 확정된 연체금의 조건이 아님
        alt = TEXT_C.replace(C_LATE_NOTE, "기한 경과 시 추가 연체금이 부과됩니다.")
        self.assertEqual(self.total(alt)["amount"], "147,440원")

    def test_conditional_late_fee_blocks_total(self):
        cases = {
            "같은 줄 조건": TEXT_C.replace("- 연체금: 2,300원", "- 연체금: 2,300원 (연체 시 부과)"),
            "유의사항의 조건": TEXT_C.replace(C_LATE_NOTE, C_LATE_NOTE + "\n연체금은 기한 경과 시 부과됩니다."),
            "한 문장에 두 조건": TEXT_C.replace(C_LATE_NOTE, "연체금은 기한 경과 시 부과되며 추가 연체금이 발생할 수 있습니다."),
            "추가 없이 연체금 부과": TEXT_C.replace(C_LATE_NOTE, "납부 기한이 지나면 연체금이 부과됩니다."),
        }
        for name, text in cases.items():
            self.assertNotEqual(text, TEXT_C, name)  # 바꾼 글이 실제로 달라졌는지 (시험 전제)
            self.assertIsNone(self.total(text), name)

    def test_total_or_generic_item_blocks_total(self):
        for extra in ("- 합계: 147,440원", "- 총액: 147,440원", "- 납부금: 10,000원"):
            text = TEXT_C.replace("- 연체금: 2,300원", f"- 연체금: 2,300원\n{extra}")
            self.assertIsNone(self.total(text), extra)


# ==========================================
# 5. 공통 납부 기한 연결 (1-B)
# ==========================================
class CommonDueTests(unittest.TestCase):
    def setUp(self):
        isolate(self)

    def assert_not_linked(self, text, name=""):
        """납부 할 일이 모두 '기한 확인 필요'이고, 기한에 금액 줄이 기록되지 않았는지"""
        r = analyzer.analyze(text, TODAY)
        pays = pay_tasks(r)
        self.assertTrue(pays, name)
        for t in pays:
            self.assertIsNone(t["due_date"], f"{name}: {t['title']}")
            self.assertIn("기한 확인 필요", t["title"], name)
        self.assertEqual(linked_lines(r), [], name)
        self.assertIsNone(rules.payment_total(text, TODAY), name)
        return r

    def test_two_pay_common_due_is_linked(self):
        r = analyzer.analyze(TWO_PAY, TODAY)
        self.assertTrue(all(t["due_date"] == "2026-12-20" for t in pay_tasks(r)))
        self.assertEqual(linked_lines(r), ["- 수강료: 300,000원", "- 교재비: 30,000원"])
        self.assertEqual(rules.payment_total(TWO_PAY, TODAY)["amount"], "330,000원")

    def test_multiple_pay_sections_are_not_linked(self):
        text = """[교육비 납부 안내]
■ 납부 금액
- 수강료: 300,000원
■ 추가 납부 금액
- 교재비: 30,000원
■ 납부 기한
2026년 12월 20일까지"""
        self.assert_not_linked(text, "납부 구역 여러 개")

    def test_specific_cost_deadline_is_only_for_that_item(self):
        for owner, other in (("수강료", "교재비"), ("교재비", "수강료")):
            text = TWO_PAY.replace("■ 납부 기한", f"■ {owner} 납부 기한")
            r = analyzer.analyze(text, TODAY)
            tasks = {t["title"].split(" ")[0]: t for t in pay_tasks(r)}
            self.assertEqual(tasks[owner]["due_date"], "2026-12-20", owner)
            self.assertIsNone(tasks[other]["due_date"], owner)  # 다른 비용의 기한을 빌리지 않음
            self.assertIn("기한 확인 필요", tasks[other]["title"])
            self.assertEqual(len(linked_lines(r)), 1)
            self.assertNotIn(f"- {other}", linked_lines(r)[0])
            self.assertIsNone(rules.payment_total(text, TODAY))

    def test_receive_deadline_is_not_linked(self):
        # 지원금 지급 기한(납부 말이 함께 있어도)은 납부 할 일에 연결하지 않음
        for heading in ("지원금 지급 기한", "납부 및 지원금 지급 기한"):
            self.assert_not_linked(TWO_PAY.replace("■ 납부 기한", f"■ {heading}"), heading)
        single = "[교육비 납부 안내]\n■ 납부 금액\n- 수강료: 300,000원\n■ 납부 및 지원금 지급 기한\n2026년 12월 20일까지"
        r = analyzer.analyze(single, TODAY)
        self.assertIsNone(pay_tasks(r)[0]["due_date"])
        self.assertEqual(linked_lines(r), [])

    def test_unsure_or_ambiguous_deadlines_are_not_linked(self):
        cases = {
            "연도 없는 기한": TWO_PAY.replace("2026년 12월 20일까지", "12월 20일까지"),
            "신청 기한만 있음": TWO_PAY.replace("■ 납부 기한", "■ 신청 기한"),
            "기한 항목에 날짜 둘": TWO_PAY.replace("2026년 12월 20일까지", "1차 2026년 12월 15일까지\n2차 2026년 12월 20일까지"),
        }
        for name, text in cases.items():
            self.assertNotEqual(text, TWO_PAY, name)
            self.assert_not_linked(text, name)

    def test_repeated_lines_are_not_linked(self):
        same_section = TWO_PAY.replace("- 교재비: 30,000원", "- 교재비: 30,000원\n- 수강료: 300,000원")
        self.assert_not_linked(same_section, "같은 항목 안 금액 줄 반복")
        due_twice = """[교육비 납부 안내]
■ 납부 금액
- 수강료: 300,000원
- 교재비: 30,000원
- 납부 기한: 2026년 12월 20일까지
■ 납부 기한
- 납부 기한: 2026년 12월 20일까지"""
        self.assert_not_linked(due_twice, "기한 줄이 다른 항목에서 반복")

    def test_link_payments_without_sections_does_not_bypass(self):
        def run(text, with_sections):
            sections = rules.split_sections(text)
            items = rules.extract_money_items(sections, TODAY)
            pays = [i for i in items if i["kind"] == "pay"]
            dl = [d for d in rules.extract_dates(sections, TODAY) if d["role"] == "deadline"]
            if with_sections:
                rules.link_payments(pays, dl, rules._due_ctx, rules._is_pay_due, sections, items)
            else:
                rules.link_payments(pays, dl, rules._due_ctx, rules._is_pay_due)
            return pays

        single = "[교육비 납부 안내]\n■ 납부 금액\n- 수강료: 300,000원\n■ 납부 기한\n2026년 12월 20일까지"
        for text in (TWO_PAY, single):
            # 원문 항목 정보가 없으면 적용 범위를 확인할 수 없으므로 연결하지 않음
            self.assertTrue(all(p["unclear"] and p["due"] is None for p in run(text, False)))
            # 항목 정보가 있으면 원문 구조로 확인해 연결
            self.assertTrue(all(p["due"] is not None and not p["unclear"] for p in run(text, True)))

    def test_ai_given_applies_to_is_replaced(self):
        # AI가 준 연결 정보는 쓰지 않고, 원문 구조로 다시 만든 연결만 기록
        sections = rules.split_sections(TEXT_B)
        dl = copy.deepcopy(rules.extract_dates(sections, TODAY))
        submit = next(d for d in dl if d["date"] == "2026-12-17")
        submit["applies_to"] = ["- 수강료: 350,000원"]
        rules.attach_payment_links(TEXT_B, dl, TODAY)
        self.assertNotIn("applies_to", submit)
        self.assertEqual(next(d for d in dl if d["date"] == "2026-12-15")["applies_to"], B_PAY_LINES)

    def test_paste_variants_give_same_result(self):
        variants = {
            "CRLF 줄바꿈": TEXT_B.replace("\n", "\r\n"),
            "줄 끝 공백": TEXT_B.replace("\n", "   \n"),
            "빈 줄 추가": TEXT_B.replace("\n\n", "\n\n\n"),
            "줄 앞 탭": TEXT_B.replace("\n- ", "\n\t- "),
            "줄 끝 NBSP": TEXT_B.replace("\n", " \n"),
        }
        for name, text in variants.items():
            self.assertNotEqual(text, TEXT_B, name)
            t = rules.payment_total(text, TODAY)
            self.assertIsNotNone(t, name)
            self.assertEqual(t["amount"], "450,000원", name)
            r = analyzer.analyze(text, TODAY)
            self.assertTrue(all(x["due_date"] == "2026-12-15" for x in pay_tasks(r)), name)
            self.assertEqual(len(pay_tasks(r)), 3, name)


# ==========================================
# 6. 확정 · 불확실 기한 연결 충돌 (task_due_unsure · task_time · _deadline_key)
# ==========================================
class DeadlineConflictTests(unittest.TestCase):
    D = {"label": "납부 기한", "date": "2026-12-15", "time": "17:00", "role": "deadline",
         "evidence": "2026년 12월 15일 17:00까지", "verified": True, "needs_check": False,
         "applies_to": ["- 수강료: 350,000원"]}
    TASK = {"title": "수강료 350,000원 납부하기", "due_date": "2026-12-15", "evidence": "- 수강료: 350,000원"}

    def check(self, deadlines):
        return rules.task_due_unsure(self.TASK, deadlines), rules.task_time(self.TASK, deadlines)

    def test_single_and_exact_duplicate_are_confirmed(self):
        self.assertEqual(self.check([self.D]), (False, "17:00"))
        self.assertEqual(self.check([self.D, dict(self.D)]), (False, "17:00"))  # 완전히 같은 기한의 단순 중복
        # 공백만 다른 이름은 같은 기한 (원문 비교와 같은 기준)
        self.assertEqual(self.check([self.D, {**self.D, "label": "납부  기한"}]), (False, "17:00"))

    def test_different_deadlines_on_same_task_are_unsure(self):
        cases = {
            "이름이 다름": {**self.D, "label": "교재비 납부 기한"},
            "시각이 다름": {**self.D, "time": "18:00"},
            "역할이 다름": {**self.D, "role": "start"},
            "근거 문장이 다름": {**self.D, "evidence": "2026년 12월 15일까지 납부"},
        }
        for name, other in cases.items():
            self.assertEqual(self.check([self.D, other]), (True, None), name)

    def test_confirmed_and_unsure_together_are_unsure(self):
        for name, other in (("같은 열쇠 + 확인 필요", {**self.D, "needs_check": True}),
                            ("연도 추정", {**self.D, "label": "납부 기한(추정)", "year_inferred": True}),
                            ("원문 불일치", {**self.D, "verified": False})):
            self.assertEqual(self.check([self.D, other]), (True, None), name)

    def test_deadline_key_includes_label(self):
        self.assertNotEqual(rules._deadline_key(self.D), rules._deadline_key({**self.D, "label": "서류 제출 마감"}))
        self.assertEqual(rules._deadline_key(self.D), rules._deadline_key(dict(self.D)))
        # 확인 상태(verified·needs_check)는 열쇠에 넣지 않음 → 위의 '확정되지 않은 기한' 검사에서 따로 확인
        self.assertEqual(rules._deadline_key(self.D), rules._deadline_key({**self.D, "needs_check": True}))

    def test_old_data_without_applies_to(self):
        old = {k: v for k, v in self.D.items() if k != "applies_to"}
        # 근거 문장이 다른 할 일: 같은 날짜에 확정 기한만 있으면 날짜는 유지, 시각은 빌리지 않음 (기존 동작)
        self.assertEqual(self.check([old]), (False, None))
        self.assertEqual(self.check([old, {**old, "needs_check": True, "label": "다른 기한"}]), (True, None))


if __name__ == "__main__":
    unittest.main()
