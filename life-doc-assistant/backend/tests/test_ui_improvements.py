# ==========================================
# 3-1차 추가 개선 회귀 테스트 (브라우저 검수에서 발견된 문제 재현)
# ==========================================
# - 모든 테스트는 임시 DB·임시 knowledge 폴더만 씁니다. (실제 data.db, .env 사용 안 함)
# - 외부 네트워크(OpenAI 포함)는 막고, OpenAI 키는 지운 상태(또는 가짜 키)로 시험합니다.
# - 실행: backend 폴더에서  .venv\Scripts\python.exe run_safe_tests.py

import os
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from fastapi.testclient import TestClient  # noqa: E402

from app import ai_service as llm  # noqa: E402
from app import chat_service as chat  # noqa: E402
from app import db  # noqa: E402
from app import document_analyzer as analyzer  # noqa: E402
from app import document_rules as rules  # noqa: E402
from app import document_search as rag  # noqa: E402
from app import main  # noqa: E402
from app import safe_log  # noqa: E402
from test_analysis_accuracy import GUIDE, TEXT_A, TEXT_B, TODAY, isolate, run_ai  # noqa: E402

KST = timezone(timedelta(hours=9))

# 테스트 C: 교육 과정 지원사업 (지원금 + 납부 금액 2개)
TEXT_C = """[교육 과정 지원사업 안내]
■ 지원 내용
- 교육비 지원금 500,000원
■ 납부 안내
- 신청 수수료 20,000원 (2026년 12월 18일까지)
- 수강료 500,000원 (2026년 12월 20일까지)
■ 제출 서류
- 신청서
- 수강료 납부 영수증"""

# 테스트 D: 교육 과정 납부 안내 (지원금 없음, 따로 내는 납부 2개)
TEXT_D = """[교육 과정 납부 안내]
- 신청 수수료 20,000원 (2026년 12월 18일까지)
- 수강료 500,000원 (2026년 12월 20일까지)"""

# 연도가 없는 납부 안내 (기한 확인 필요)
TEXT_NO_YEAR = """[수수료 안내]
- 신청 수수료 20,000원 (12월 18일까지)"""

# 같은 날짜(12/18)에 확정된 신청 마감(연도 있음)과 불확실한 납부 기한(연도 없음)이 함께 있는 서류
SAME_APPLY = "- 신청 마감: 2026년 12월 18일까지"
SAME_PAY = "- 수강료 500,000원 (12월 18일까지)"
SAME_DOC = "- 주민등록등본 1부"
TEXT_SAME_DATE = f"""[교육 과정 신청 안내]
■ 신청 기간
{SAME_APPLY}
■ 제출 서류
{SAME_DOC}
■ 납부 안내
{SAME_PAY}"""


def facts_of(r):
    return [(f["label"], f["value"], f.get("money")) for f in r["key_facts"]]


def task_pairs(r):
    return [(t["title"], t["due_date"]) for t in r["tasks"]]


# ==========================================
# 1. 핵심 정보: 지원금·납부 금액 구분, 중복 제거, 조건 보존
# ==========================================
class KeyFactTests(unittest.TestCase):
    def setUp(self):
        isolate(self)

    def test_C_support_and_payments_are_separated_without_duplicates(self):
        r = analyzer.analyze(TEXT_C, TODAY)
        facts = facts_of(r)
        # 지원금은 받는 돈, 수수료·수강료는 내는 돈 (같은 500,000원이라도 서로 다른 항목이므로 둘 다 유지)
        support = [f for f in r["key_facts"] if "지원금" in f"{f['label']}{f['value']}"]
        self.assertEqual(len(support), 1)  # '지원 내용 · 교육비 지원금 500,000원'이 두 번 나오지 않음
        self.assertIn("500,000원", support[0]["value"])
        self.assertEqual(support[0]["money"], "receive")
        self.assertIn(("신청 수수료", "20,000원", "pay"), facts)
        self.assertIn(("수강료", "500,000원", "pay"), facts)

    def test_conditions_are_kept_when_deduplicating(self):
        r = analyzer.analyze(TEXT_A, TODAY)
        money = [f for f in r["key_facts"] if rules.amounts_in(f["value"])]
        self.assertEqual(len(money), 1)  # '1인당 최대 50만 원' 한 번만
        self.assertIn("1인당 최대", money[0]["value"])
        self.assertEqual(money[0]["money"], "receive")

    def test_ai_short_value_does_not_remove_conditions(self):
        # AI는 '50만 원'만, 원문 분석은 '1인당 최대 50만 원' → 조건이 있는 쪽을 남김
        fake = {"summary": "청년 교육비 지원", "key_facts": [
            {"label": "지원금", "value": "500,000원", "evidence": "1인당 최대 50만 원"}]}
        r = run_ai(TEXT_A, fake)
        money = [f for f in r["key_facts"] if rules.amounts_in(f["value"])]
        self.assertEqual(len(money), 1)  # 50만 원 = 500,000원 → 같은 금액
        self.assertIn("1인당 최대", money[0]["value"])

    def test_different_conditions_are_not_merged(self):
        a = {"label": "지원 금액", "value": "1인당 50만 원", "evidence": "1인당 50만 원"}
        b = {"label": "지원 금액", "value": "최대 50만 원", "evidence": "1인당 50만 원"}
        self.assertEqual(len(rules.dedupe_money_facts([a, b])), 2)  # 서로 다른 조건 → 둘 다 유지

    def test_split_line_keeps_each_condition(self):
        text = "[교육 안내]\n- 지원금 최대 500,000원, 수강료 500,000원 (해당자만)"
        facts = rules.money_facts([], rules.split_sections(text), TODAY)
        values = {f["label"]: f["value"] for f in facts}
        self.assertIn("최대", values["지원금"])
        self.assertIn("해당자만", values["수강료"])

    def test_same_amount_in_different_notation(self):
        self.assertEqual(rules.parse_won("50만 원"), rules.parse_won("500,000원"))
        self.assertEqual(rules.parse_won("1.5만원"), 15000)
        a = {"label": "지원금", "value": "50만 원", "evidence": "지원금 50만 원"}
        b = {"label": "지원금", "value": "500,000원", "evidence": "지원금 50만 원"}
        self.assertTrue(rules.same_money_fact(a, b))
        c = {"label": "지원금", "value": "1,500,000원", "evidence": "지원금 50만 원"}
        self.assertFalse(rules.same_money_fact(b, c))  # 500,000원 ≠ 1,500,000원


# ==========================================
# 2. 납부 합계: 확실할 때만, 지원금이 있으면 만들지 않음
# ==========================================
class PaymentTotalTests(unittest.TestCase):
    def setUp(self):
        isolate(self)

    def total(self, text):
        return rules.payment_total(text, TODAY)

    def test_D_independent_payments_total_520000(self):
        t = self.total(TEXT_D)
        self.assertEqual(t["amount"], "520,000원")
        self.assertEqual([i["due_date"] for i in t["items"]], ["2026-12-18", "2026-12-20"])
        self.assertEqual(analyzer.analyze(TEXT_D, TODAY)["payment_total"]["amount"], "520,000원")

    def test_C_with_support_money_has_no_total_and_no_deduction(self):
        r = analyzer.analyze(TEXT_C, TODAY)
        self.assertIsNone(r["payment_total"])
        # 항목별 금액·기한은 그대로 유지
        self.assertIn(("신청 수수료 20,000원 납부하기", "2026-12-18"), task_pairs(r))
        self.assertIn(("수강료 500,000원 납부하기", "2026-12-20"), task_pairs(r))
        # 지원금을 뺀 금액(20,000원만 낸다)이나 합계(520,000원)를 만들지 않음
        dump = str(r)
        self.assertNotIn("520,000", dump)

    def test_no_total_for_conditional_or_uncertain_amounts(self):
        base = "- 신청 수수료 20,000원 (2026년 12월 18일까지)\n"
        cases = {
            "월별 금액": base + "- 이용료 월 30,000원 (2026년 12월 20일까지)",
            "제목의 분할납부": "[수강료 분할납부 안내]\n" + base + "- 수강료 500,000원 (2026년 12월 20일까지)",
            "다른 문장의 해당자만": base + "- 수강료 500,000원 (2026년 12월 20일까지)\n※ 수강료는 해당자만 납부합니다.",
            "해당 시": base + "- 수강료 500,000원 (2026년 12월 20일까지)\n※ 해당 시 수강료를 납부하세요.",
            "선택 사항": base + "- 수강료 500,000원 (2026년 12월 20일까지)\n※ 수강료 납부는 선택 사항입니다.",
            "둘 중 하나만": base + "- 수강료 500,000원 (2026년 12월 20일까지)\n※ 둘 중 하나만 납부하면 됩니다.",
            "기존 합계": base + "- 수강료 500,000원 (2026년 12월 20일까지)\n- 총 520,000원",
            "최대": base + "- 수강료 최대 500,000원 (2026년 12월 20일까지)",
            "약": base + "- 수강료 약 500,000원 (2026년 12월 20일까지)",
            "연도 불확실": "- 신청 수수료 20,000원 (12월 18일까지)\n- 수강료 500,000원 (12월 20일까지)",
            "기한 연결 불분명": "- 신청 수수료 20,000원\n- 수강료 500,000원\n- 납부 기한: 2026년 12월 20일",
            "납부 1개": base,
            "일반 이름": "- 납부 금액: 125,000원\n- 보험료 125,000원\n- 납부 기한: 2026년 12월 20일",
        }
        for name, text in cases.items():
            self.assertIsNone(self.total(text), name)

    def test_short_words_are_judged_by_context(self):
        # '12월'의 월, '예약'의 약은 합계를 막지 않음
        text = ("- 예약 수수료 20,000원 (2026년 12월 18일까지)\n"
                "- 수강료 500,000원 (2026년 12월 20일까지)")
        self.assertEqual(self.total(text)["amount"], "520,000원")

    def test_new_conditions_below_over_included(self):
        # 이하·초과·포함이 금액 줄에 있으면 확정된 '따로 내는 돈'이 아님 → 합계 없음
        base = "- 신청 수수료 20,000원 (2026년 12월 18일까지)\n"
        for word in ("이하", "초과", "교재비 포함"):
            text = base + f"- 수강료 500,000원 {word} (2026년 12월 20일까지)"
            self.assertIsNone(self.total(text), word)

    def test_other_amount_notation_regex(self):
        # 일반 표기(원·만 원)는 정상 금액, 천·억 단위나 '원' 없는 쉼표 숫자는 불확실한 금액
        normal = ("500,000원", "1,000,000원", "1,000,000 원", "50만 원")
        unsure = ("5천원", "1억 원", "125,000", "1,000,000")
        for s in normal:
            self.assertIsNone(rules._OTHER_AMOUNT.search(s), s)  # '1,000,000원'의 앞부분만 잘라 잡지 않음
        for s in unsure:
            self.assertIsNotNone(rules._OTHER_AMOUNT.search(s), s)

    def test_bare_amount_regex(self):
        # 금액을 뜻하는 말 바로 뒤의 '원' 없는 숫자만 금액으로 의심 (날짜·시각·계좌·개수는 제외)
        amounts = ("지원금 125000", "지원금 50만", "교재비 30000", "참가비 1인 30000")
        not_amounts = ("납부 2026-12-18", "납부 2026.12.18", "납부 18:00", "계좌 110123456789",
                       "입금 계좌 110123456789", "수강료 500,000원", "신청 수수료 20,000원",
                       "지원금 50만 원", "등록금 2026년도")
        for s in amounts:
            self.assertIsNotNone(rules._BARE_AMOUNT.search(s), s)
        for s in not_amounts:
            self.assertIsNone(rules._BARE_AMOUNT.search(s), s)

    def test_unsure_amount_lines_block_total(self):
        # 금액 항목으로 읽지 못한 돈(지원금 등)이 있을 수 있으면 납부 합계를 만들지 않음
        for extra in ("- 지원금 125000", "- 지원금 50만", "- 지원금 5천원", "- 지원금 1억 원",
                      "- 지원금 125000원", "- 교재비 30000", "- 참가비 1인 30000", "- 참가비 1인당 30000"):
            self.assertIsNone(self.total(TEXT_D + "\n" + extra), extra)

    def test_phone_account_date_lines_keep_total(self):
        # 정상적인 전화번호·계좌번호·날짜·시각·기간 때문에 합계가 잘못 막히지 않음
        for extra in ("- 문의 02-123-4567", "- 문의 010-1234-5678", "- 계좌 110-123-456789",
                      "- 계좌 110123456789", "- 납부 2026-12-18", "- 납부 2026.12.18", "- 납부 12/18",
                      "- 납부 18:00까지", "- 등록금 2026년도 기준", "- 납부 계좌: 110-123-456789",
                      "- 입금 계좌 110123456789", "- 납부 기간 3개월"):
            t = self.total(TEXT_D + "\n" + extra)
            self.assertIsNotNone(t, extra)
            self.assertEqual(t["amount"], "520,000원", extra)


# ==========================================
# 3. 날짜·기한: 연도 출처, 한국 시간, 확인 필요 우선
# ==========================================
class DueTests(unittest.TestCase):
    def setUp(self):
        isolate(self)

    def test_year_source_inherited_vs_guessed(self):
        a = analyzer.analyze(TEXT_A, TODAY)
        end = next(d for d in a["deadlines"] if d["date"] == "2026-12-18")
        self.assertEqual(end["year_source"], "inherited")  # 같은 줄 '2026년 12월 7일 ~'에서 이어받음
        self.assertFalse(end["year_inferred"])
        r = analyzer.analyze("[안내]\n신청 마감: 12월 18일까지", TODAY)
        d = r["deadlines"][0]
        self.assertEqual(d["year_source"], "guessed")
        self.assertTrue(d["year_inferred"])
        self.assertTrue(d["needs_check"])
        self.assertTrue(all(t["due_date"] is None for t in r["tasks"]))  # 추정 연도는 할 일 기한으로 안 씀

    def test_due_status_kst_and_time(self):
        st = analyzer.due_status
        at = datetime(2026, 12, 8, 18, 1, tzinfo=KST)
        self.assertEqual(st("2026-12-08", "18:00", now=at), "overdue")  # 당일이라도 시각이 지나면 초과
        self.assertEqual(st("2026-12-08", "18:00", now=at.replace(minute=0)), "today")
        self.assertEqual(st("2026-12-08", None, now=at), "today")
        self.assertEqual(st("2026-12-07", None, now=at), "overdue")
        self.assertEqual(st("2026-12-09", None, now=at), "soon")
        self.assertEqual(st("2026-12-11", None, now=at), "soon")  # D-3
        self.assertEqual(st("2026-12-12", None, now=at), "normal")  # D-4
        self.assertEqual(st(None, now=at), "none")
        # 확인 필요가 D-Day·기한 초과보다 우선
        self.assertEqual(st("2026-12-01", None, needs_check=True, now=at), "check")
        # 한국 시간 기준: UTC 09:01 = 한국 18:01 → 초과
        utc = datetime(2026, 12, 8, 9, 1, tzinfo=timezone.utc)
        self.assertEqual(st("2026-12-08", "18:00", now=utc), "overdue")

    def test_doc_prep_does_not_use_payment_deadline(self):
        r = analyzer.analyze(TEXT_C, TODAY)
        prep = [t for t in r["tasks"] if t["title"].startswith("필요 서류 준비")]
        self.assertTrue(prep)
        for t in prep:
            self.assertIsNone(t["due_date"])  # 납부 기한(12-18)을 서류 준비 기한으로 쓰지 않음
            self.assertIn("기한 확인 필요", t["title"])

    def test_task_time_only_from_confirmed_deadline(self):
        task = {"due_date": "2026-12-18", "evidence": "신청 마감: 2026년 12월 18일 18:00"}
        ok = {"role": "deadline", "needs_check": False, "date": "2026-12-18", "time": "18:00",
              "evidence": "신청 마감: 2026년 12월 18일 18:00"}
        self.assertEqual(main._task_time(task, [ok]), "18:00")
        self.assertIsNone(main._task_time(task, [{**ok, "needs_check": True}]))  # 확인 필요 날짜는 연결 안 함
        self.assertIsNone(main._task_time(task, [{**ok, "role": "start"}]))  # 마감이 아니면 연결 안 함
        self.assertIsNone(main._task_time(task, [ok, {**ok, "time": "12:00"}]))  # 시각이 여러 개면 연결 안 함
        self.assertIsNone(main._task_time({**task, "evidence": "다른 문장"}, [ok]))  # 근거가 다르면 연결 안 함

    def test_unsure_task_has_no_dday(self):
        t = main._add_dday({"title": "수강료 500,000원 납부하기 (기한 확인 필요)", "due_date": None})
        self.assertEqual(t["due_state"], "check")
        self.assertIsNone(t["days_left"])
        t = main._add_dday({"title": "보험료 납부", "due_date": None})
        self.assertEqual(t["due_state"], "none")  # '기한 없음'과 '확인 필요'를 구분


# ==========================================
# 4. 서류함·할 일 API (임시 DB)
# ==========================================
class AnalyzerSameDateTests(unittest.TestCase):
    """분석 단계: 같은 날짜에 확정·불확실 기한이 함께 있을 때 할 일 기한 연결"""

    def setUp(self):
        isolate(self)

    def assert_links(self, r):
        dl = [d for d in r["deadlines"] if d["date"] == "2026-12-18"]
        # 전제: 같은 날짜에 확정된 기한과 불확실한 기한이 함께 있음
        self.assertTrue(any(rules.deadline_confirmed(d) for d in dl), dl)
        self.assertTrue(any(not rules.deadline_confirmed(d) for d in dl), dl)
        by_ev = {rules._ev_key(t["evidence"]): t for t in r["tasks"]}
        # 확정된 신청 마감에 정확히 연결된 할 일은 기한 유지
        apply = by_ev[rules._ev_key(SAME_APPLY)]
        self.assertEqual(apply["due_date"], "2026-12-18")
        self.assertNotIn("기한 확인 필요", apply["title"])
        # 불확실한 납부 기한의 할 일은 '기한 확인 필요' (D-Day 없음)
        pay = by_ev[rules._ev_key(SAME_PAY)]
        self.assertIsNone(pay["due_date"])
        self.assertIn("기한 확인 필요", pay["title"])
        # 근거가 달라 정확히 연결할 수 없는 서류 준비 할 일 → 임의로 확정하지 않음
        prep = by_ev[rules._ev_key(SAME_DOC)]
        self.assertIsNone(prep["due_date"])
        self.assertIn("기한 확인 필요", prep["title"])
        # 기한이 남은 할 일은 모두 확정된 기한에 정확히 연결된 것뿐
        for t in r["tasks"]:
            if t["due_date"]:
                self.assertFalse(rules.task_due_unsure(t, r["deadlines"]), t)

    def test_rule_based(self):
        r = analyzer.analyze(TEXT_SAME_DATE, TODAY)
        self.assertEqual(r["engine"], "rule_based")
        self.assert_links(r)

    def test_mock_openai(self):
        fake = {
            "doc_type": "신청 안내문",
            "summary": "교육 과정 신청 안내입니다.",
            "deadlines": [
                {"label": "신청 마감", "date": "2026-12-18", "role": "deadline", "evidence": SAME_APPLY},
                {"label": "수강료 납부", "date": "2026-12-18", "role": "deadline", "evidence": SAME_PAY},
            ],
            "required_documents": [{"name": "주민등록등본", "evidence": SAME_DOC}],
            "tasks": [
                {"title": "신청서 제출하기", "due_date": "2026-12-18", "evidence": SAME_APPLY},
                {"title": "수강료 500,000원 납부하기", "due_date": "2026-12-18", "evidence": SAME_PAY},
                {"title": "필요 서류 준비: 주민등록등본", "due_date": "2026-12-18", "evidence": SAME_DOC},
            ],
        }
        r = run_ai(TEXT_SAME_DATE, fake)
        self.assertEqual(r["engine"], "openai")
        self.assert_links(r)

    def test_confirmed_only_document_keeps_due(self):
        # 불확실한 기한이 없으면 서류 준비 할 일도 신청 마감 기한을 그대로 유지 (기존 동작)
        text = TEXT_SAME_DATE.replace(SAME_PAY, "- 수강료 500,000원 (2026년 12월 20일까지)")
        r = analyzer.analyze(text, TODAY)
        prep = next(t for t in r["tasks"] if rules._ev_key(t["evidence"]) == rules._ev_key(SAME_DOC))
        self.assertEqual(prep["due_date"], "2026-12-18")
        self.assertNotIn("기한 확인 필요", prep["title"])


class ApiTests(unittest.TestCase):
    def setUp(self):
        isolate(self)
        self.client = TestClient(main.app, base_url="http://127.0.0.1:8000", client=("127.0.0.1", 50000))
        self.client.__enter__()
        self.addCleanup(self.client.__exit__, None, None, None)

    def row(self, doc_id):
        return next(d for d in self.client.get("/api/documents").json() if d["id"] == doc_id)

    def test_title_from_original_and_old_data(self):
        a = db.create_document("a.txt", TEXT_A, analyzer.analyze(TEXT_A, TODAY))
        b = db.create_document("b.txt", TEXT_B, analyzer.analyze(TEXT_B, TODAY))
        self.assertEqual(self.row(a)["title"], "청년 교육비 지원사업 안내문 - 테스트용")
        self.assertEqual(self.row(b)["title"], "건강보험료 납부 안내문 (테스트용)")
        old = db.create_document("old.txt", "x", {"doc_type": "안내문", "issuer": "", "summary": "", "tasks": []})
        r = self.row(old)
        self.assertEqual(r["title"], "")  # 예전 데이터: 제목 없음 → 화면은 문서 종류 사용
        self.assertEqual(r["doc_due_state"], "none")
        self.assertEqual(self.client.get(f"/api/documents/{old}").status_code, 200)

    def test_partial_completion_keeps_other_deadline(self):
        doc_id = db.create_document("d.txt", TEXT_D, analyzer.analyze(TEXT_D, TODAY))
        tasks = db.list_document_tasks(doc_id)
        fee = next(t for t in tasks if "신청 수수료" in t["title"])
        db.update_task(fee["id"], {"done": True})
        row = self.row(doc_id)
        self.assertEqual(row["done_count"], 1)
        self.assertEqual(row["next_due"], "2026-12-20")  # 남은 수강료 기한은 유지
        self.assertIn(row["next_due_state"], ("normal", "soon", "today", "overdue"))
        detail = self.client.get(f"/api/documents/{doc_id}").json()
        states = {t["title"]: (t["done"], t["category"]) for t in detail["tasks"]}
        self.assertEqual(states["신청 수수료 20,000원 납부하기"], (True, "payment"))
        self.assertEqual(states["수강료 500,000원 납부하기"], (False, "payment"))
        # 체크 해제하면 원래 상태로
        db.update_task(fee["id"], {"done": False})
        self.assertEqual(self.row(doc_id)["next_due"], "2026-12-18")

    # ---- 확정된 기한 / 불확실한 기한 구분 (저장된 검증 데이터 기준) ----
    APPLY_EV = "- 신청 마감: 2026년 12월 18일"
    PAY_EV = "- 수강료 납부: 12월 18일"

    def same_date_doc(self):
        """같은 날짜(12/18)에 확정된 신청 마감과 연도를 추정한 납부 기한이 함께 있는 서류"""
        analysis = {
            "doc_type": "안내문", "issuer": "", "summary": "",
            "deadlines": [
                {"label": "신청 마감", "date": "2026-12-18", "role": "deadline", "evidence": self.APPLY_EV,
                 "verified": True, "needs_check": False, "year_inferred": False},
                {"label": "수강료 납부", "date": "2026-12-18", "role": "deadline", "evidence": self.PAY_EV,
                 "verified": True, "needs_check": True, "year_inferred": True},
            ],
            "tasks": [
                {"title": "신청서 제출하기", "due_date": "2026-12-18", "evidence": self.APPLY_EV, "verified": True},
                {"title": "수강료 납부하기", "due_date": "2026-12-18", "evidence": self.PAY_EV, "verified": True},
            ],
        }
        return db.create_document("same.txt", "x", analysis)

    def test_same_date_confirmed_and_unsure_deadlines_do_not_affect_each_other(self):
        doc_id = self.same_date_doc()
        row = self.row(doc_id)
        self.assertEqual(row["next_due"], "2026-12-18")  # 확정된 신청 기한은 그대로
        self.assertEqual(row["unsure_count"], 1)  # 불확실한 납부 기한은 따로 '확인 필요'
        self.assertEqual(row["doc_due"], "2026-12-18")  # 공식 마감일 = 확정된 신청 마감
        detail = self.client.get(f"/api/documents/{doc_id}").json()
        by_title = {t["title"]: t for t in detail["tasks"]}
        self.assertNotEqual(by_title["신청서 제출하기"]["due_state"], "check")
        self.assertIsNotNone(by_title["신청서 제출하기"]["days_left"])
        self.assertEqual(by_title["수강료 납부하기"]["due_state"], "check")
        self.assertIsNone(by_title["수강료 납부하기"]["days_left"])
        # 확정된 할 일을 체크 → 남은 것은 불확실한 기한뿐 → '기한 없음'이 아니라 '기한 확인 필요'
        apply_id = by_title["신청서 제출하기"]["id"]
        db.update_task(apply_id, {"done": True})
        row = self.row(doc_id)
        self.assertIsNone(row["next_due"])
        self.assertEqual(row["next_due_state"], "check")
        self.assertEqual(row["doc_due"], "2026-12-18")  # 공식 마감일은 체크와 관계없이 유지
        # 체크 해제 → 확정된 기한 복원
        db.update_task(apply_id, {"done": False})
        self.assertEqual(self.row(doc_id)["next_due"], "2026-12-18")

    def test_task_due_unsure_needs_exact_link(self):
        sure = {"date": "2026-12-18", "evidence": self.APPLY_EV, "role": "deadline", "verified": True}
        unsure = {"date": "2026-12-18", "evidence": self.PAY_EV, "role": "deadline", "verified": True,
                  "needs_check": True}
        task = {"title": "신청서 제출하기", "due_date": "2026-12-18", "evidence": self.APPLY_EV}
        self.assertFalse(rules.task_due_unsure(task, [sure, unsure]))  # 정확히 연결된 확정 기한만 봄
        pay = {"title": "수강료 납부하기", "due_date": "2026-12-18", "evidence": self.PAY_EV}
        self.assertTrue(rules.task_due_unsure(pay, [sure, unsure]))
        # 근거가 달라 정확히 연결할 수 없고, 같은 날짜에 불확실한 기한이 있음 → 날짜만으로 확정하지 않음
        other = {"title": "서류 준비", "due_date": "2026-12-18", "evidence": "- 주민등록등본 1부"}
        self.assertTrue(rules.task_due_unsure(other, [sure, unsure]))
        self.assertFalse(rules.task_due_unsure(other, [sure]))  # 같은 날짜에 확정된 기한만 있으면 확정
        # 같은 날짜 + 같은 근거의 기한이 여러 개인데 하나라도 불확실 → 확정하지 않음
        self.assertTrue(rules.task_due_unsure(task, [sure, {**sure, "label": "다른 마감", "verified": False}]))
        # 원문 불일치 · 연도 추정 날짜는 needs_check가 없어도(예전 데이터) 불확실
        self.assertTrue(rules.task_due_unsure(task, [{**sure, "verified": False}]))
        self.assertTrue(rules.task_due_unsure(task, [{**sure, "year_inferred": True}]))
        # 예전 데이터: 제목의 '기한 확인 필요' 문구도 보조 조건으로 인정, 기한 없는 할 일은 '기한 없음'
        self.assertTrue(rules.task_due_unsure({"title": "납부하기 (기한 확인 필요)", "due_date": None}, []))
        self.assertFalse(rules.task_due_unsure({"title": "보험료 납부", "due_date": None}, []))

    def test_doc_due_uses_same_rule_for_saved_and_old_data(self):
        dl = [
            {"label": "추정", "date": "2026-12-10", "role": "deadline", "year_inferred": True},
            {"label": "불일치", "date": "2026-12-12", "role": "deadline", "verified": False},
            {"label": "발표", "date": "2026-12-14", "role": "announce", "verified": True},
            {"label": "마감", "date": "2026-12-20", "role": "deadline", "verified": True, "time": "18:00"},
        ]
        base = {"doc_type": "안내문", "issuer": "", "summary": "", "tasks": []}
        # 저장된 main_deadline이 불확실한 날짜를 가리켜도 같은 기준으로 다시 계산
        saved = db.create_document("s.txt", "x", {**base, "deadlines": dl, "main_deadline": "2026-12-10"})
        old = db.create_document("o.txt", "x", {**base, "deadlines": dl})  # main_deadline 없는 예전 데이터
        for doc_id in (saved, old):
            row = self.row(doc_id)
            self.assertEqual(row["doc_due"], "2026-12-20")
            self.assertEqual(row["doc_due_time"], "18:00")
        # 역할 없는 예전 날짜는 마감으로 인정, 확정된 날짜가 하나도 없으면 공식 마감일 없음
        self.assertEqual(rules.doc_due_of({"deadlines": [{"date": "2026-12-05"}]}), ("2026-12-05", None))
        self.assertEqual(rules.doc_due_of({"deadlines": dl[:3]}), (None, None))
        self.assertEqual(rules.doc_due_of("깨진 값"), (None, None))

    # ---- 서류함 · 서류 상세 · 전체 할 일 · 할 일 수정 응답의 기한 판단 통일 ----
    def states_everywhere(self, doc_id):
        """같은 할 일의 (due_state, days_left)를 세 API에서 모아 비교용으로 돌려줌"""
        detail = {t["id"]: (t["due_state"], t["days_left"])
                  for t in self.client.get(f"/api/documents/{doc_id}").json()["tasks"]}
        listed = {t["id"]: (t["due_state"], t["days_left"])
                  for t in self.client.get("/api/tasks").json() if t["document_id"] == doc_id}
        patched = {}
        for tid in detail:
            done = next(t["done"] for t in db.list_document_tasks(doc_id) if t["id"] == tid)
            r = self.client.patch(f"/api/tasks/{tid}", json={"done": done},
                                  headers={"Origin": "http://127.0.0.1:5173"})
            self.assertEqual(r.status_code, 200, r.text)
            patched[tid] = (r.json()["due_state"], r.json()["days_left"])
        return detail, listed, patched

    def test_due_judgment_is_same_in_all_apis(self):
        doc_id = self.same_date_doc()
        detail, listed, patched = self.states_everywhere(doc_id)
        self.assertEqual(detail, listed)
        self.assertEqual(detail, patched)
        by_title = {t["title"]: t["id"] for t in db.list_document_tasks(doc_id)}
        # 불확실한 납부 기한의 할 일은 제목에 표시가 없어도(저장 데이터) 모든 API에서 '기한 확인 필요'
        self.assertEqual(detail[by_title["수강료 납부하기"]], ("check", None))
        self.assertNotEqual(detail[by_title["신청서 제출하기"]][0], "check")
        row = self.row(doc_id)
        self.assertEqual((row["next_due"], row["unsure_count"]), ("2026-12-18", 1))
        # 체크 → 해제 후에도 같은 판단
        tid = by_title["신청서 제출하기"]
        self.client.patch(f"/api/tasks/{tid}", json={"done": True}, headers={"Origin": "http://127.0.0.1:5173"})
        r = self.client.patch(f"/api/tasks/{tid}", json={"done": False}, headers={"Origin": "http://127.0.0.1:5173"})
        self.assertEqual((r.json()["due_state"], r.json()["days_left"]), detail[tid])

    def time_doc(self, pay_extra=None, tasks_extra=()):
        """같은 날짜(12/18)에 신청 마감 12:00, 납부 마감 18:00이 있는 서류"""
        dls = [
            {"label": "신청 마감", "date": "2026-12-18", "time": "12:00", "role": "deadline",
             "evidence": self.APPLY_EV, "verified": True},
            {"label": "수강료 납부", "date": "2026-12-18", "time": "18:00", "role": "deadline",
             "evidence": self.PAY_EV, "verified": True, **(pay_extra or {})},
        ]
        tasks = [
            {"title": "신청서 제출하기", "due_date": "2026-12-18", "evidence": self.APPLY_EV, "verified": True},
            {"title": "수강료 납부하기", "due_date": "2026-12-18", "evidence": self.PAY_EV, "verified": True},
            *tasks_extra,
        ]
        analysis = {"doc_type": "안내문", "issuer": "", "summary": "", "deadlines": dls, "tasks": tasks}
        return db.create_document("time.txt", "x", analysis), dls

    def test_each_task_gets_its_own_deadline_time(self):
        prep = {"title": "서류 준비", "due_date": "2026-12-18", "evidence": "- 주민등록등본", "verified": True}
        doc_id, dls = self.time_doc(tasks_extra=[prep])
        tasks = {t["title"]: t for t in db.list_document_tasks(doc_id)}
        self.assertEqual(main._task_time(tasks["신청서 제출하기"], dls), "12:00")
        self.assertEqual(main._task_time(tasks["수강료 납부하기"], dls), "18:00")
        self.assertIsNone(main._task_time(tasks["서류 준비"], dls))  # 근거가 다르면 다른 할 일의 시각을 쓰지 않음
        # 서류함: 미완료 할 일에 정확히 연결된 시각 중 가장 이른 시각
        self.assertEqual(self.row(doc_id)["next_due_time"], "12:00")
        db.update_task(tasks["신청서 제출하기"]["id"], {"done": True})  # 완료한 할 일의 시각은 제외
        self.assertEqual(self.row(doc_id)["next_due_time"], "18:00")
        db.update_task(tasks["수강료 납부하기"]["id"], {"done": True})
        # 남은 '서류 준비'는 정확히 연결된 시각이 없음 → 날짜만으로 판단 (다른 할 일 시각을 빌리지 않음)
        row = self.row(doc_id)
        self.assertEqual((row["next_due"], row["next_due_time"]), ("2026-12-18", None))
        db.update_task(tasks["신청서 제출하기"]["id"], {"done": False})  # 체크 해제 → 다시 12:00
        self.assertEqual(self.row(doc_id)["next_due_time"], "12:00")

    def test_unsure_deadline_time_is_not_used(self):
        doc_id, dls = self.time_doc(pay_extra={"time": "09:00", "needs_check": True})
        tasks = {t["title"]: t for t in db.list_document_tasks(doc_id)}
        self.assertIsNone(main._task_time(tasks["수강료 납부하기"], dls))
        self.assertEqual(self.row(doc_id)["next_due_time"], "12:00")  # 불확실한 기한의 09:00은 쓰지 않음
        # 같은 근거에 시각이 둘이면 고르지 않음
        twin = [*dls, {**dls[0], "label": "신청 마감(오후)", "time": "18:00"}]
        self.assertIsNone(main._task_time(tasks["신청서 제출하기"], twin))

    def test_chat_urgent_uses_same_rule(self):
        doc_id = self.same_date_doc()
        a = db.get_document(doc_id)["analysis"]
        tasks = db.list_document_tasks(doc_id)
        lines = "\n".join(chat._topic_lines("urgent", a, tasks, [], "x"))
        self.assertIn("가장 먼저 할 일: 신청서 제출하기 (기한 2026-12-18)", lines)
        # 불확실한 납부 기한의 할 일은 날짜를 확정해서 말하지 않고 따로 알림
        self.assertIn("기한을 원문에서 확정하지 못한 할 일도 있어요: 수강료 납부하기", lines)
        self.assertNotIn("수강료 납부하기 (기한", lines)

    def test_task_categories(self):
        doc_id = db.create_document("a.txt", TEXT_A, analyzer.analyze(TEXT_A, TODAY))
        cats = {t["title"]: t["category"] for t in self.client.get(f"/api/documents/{doc_id}").json()["tasks"]}
        self.assertEqual(cats["필요 서류 준비: 교육비 납부 영수증"], "prepare")
        self.assertEqual(cats["신청서 제출"], "apply")
        self.assertEqual(cats["선정 결과 확인"], "result")
        all_tasks = self.client.get("/api/tasks").json()  # 전체 할 일 API도 그대로 동작
        self.assertTrue(all(("category" in t and "due_state" in t) for t in all_tasks))

    def test_cautions_and_warning_are_clean(self):
        r = analyzer.analyze(TEXT_B, TODAY)
        self.assertNotIn(analyzer.DISCLAIMER, r["cautions"])
        self.assertNotIn(analyzer.RULE_NOTE, r["cautions"])
        self.assertTrue(all(not c.startswith(("-", "•", "※")) for c in r["cautions"]))
        self.assertEqual(r["warning"], analyzer.RULE_WARNING)
        fake = {"summary": "건강보험료 납부 안내", "cautions": ["• 납부 기한을 초과하면 연체료가 발생할 수 있습니다."]}
        r = run_ai(TEXT_B, fake)
        self.assertEqual(r["cautions"].count("납부 기한을 초과하면 연체료가 발생할 수 있습니다."), 1)


# ==========================================
# 5. 챗봇 (OpenAI 꺼짐): 관련성 → 질문 의도 → 그 항목만 답변
# ==========================================
class ChatTests(unittest.TestCase):
    def setUp(self):
        kdir = isolate(self)
        db.init_db()
        self.kdir = kdir

    def doc(self, text):
        doc_id = db.create_document("t.txt", text, analyzer.analyze(text, TODAY))
        rag.index_document(doc_id, text)
        return doc_id

    def ask(self, doc_id, q):
        return chat.run_chat(doc_id, q, today=TODAY)["assistant"]

    def test_unrelated_amount_question_is_blocked(self):
        b = self.doc(TEXT_B)
        m = self.ask(b, "교육비 지원금 얼마야?")
        self.assertIn("찾지 못했어요", m["content"])
        self.assertNotIn("125,000원", m["content"])  # 건강보험료 금액으로 대신 답하지 않음
        self.assertEqual([s for s in m["sources"] if s["kind"] == "doc"], [])

    def test_other_document_information_is_not_used(self):
        self.doc(TEXT_C)  # 다른 서류 (교육비 지원금 있음)
        b = self.doc(TEXT_B)
        m = self.ask(b, "교육비 지원금 얼마야?")
        self.assertNotIn("500,000원", m["content"])

    def test_method_question_answers_only_method(self):
        c = self.doc(TEXT_C)
        content = self.ask(c, "수강료를 어떻게 내야 해?")["content"]
        self.assertIn("처리 방법이 적혀 있지 않아요", content)  # 원문에 없는 방법은 만들지 않음
        self.assertNotIn("500,000원", content)
        self.assertNotIn("2026-12-20", content)

    def test_amount_question_answers_only_amount(self):
        c = self.doc(TEXT_C)
        content = self.ask(c, "수강료는 얼마야?")["content"]
        self.assertIn("500,000원", content)
        self.assertNotIn("20,000원", content.replace("500,000원", ""))  # 다른 항목(신청 수수료) 없음
        self.assertNotIn("2026-12-20", content)  # 기한은 묻지 않았음

    def test_amount_and_deadline_question(self):
        c = self.doc(TEXT_C)
        content = self.ask(c, "얼마를 언제까지 내야 해?")["content"]
        for s in ("20,000원", "500,000원", "2026-12-18", "2026-12-20"):
            self.assertIn(s, content)
        # 지원금이 있으므로 합계·차감 금액을 안내하지 않음
        self.assertNotIn("520,000", content)
        self.assertNotIn("합계: ", content)
        self.assertIn("합계는 안내하지 않아요", content)

    def test_total_only_when_certain(self):
        d = self.doc(TEXT_D)
        self.assertIn("합계: 520,000원", self.ask(d, "얼마 내야 해?")["content"])
        c = self.doc(TEXT_C)
        self.assertNotIn("520,000", self.ask(c, "얼마 내야 해?")["content"])

    def test_old_saved_total_is_hidden_when_support_exists(self):
        # 예전 저장 데이터에 합계가 들어 있어도, 지원금이 있으면 챗봇은 합계를 보여 주지 않음
        a = analyzer.analyze(TEXT_C, TODAY)
        a["payment_total"] = {"amount": "520,000원", "items": []}
        self.assertIsNone(chat.shown_payment_total(a))

    def test_prepay_question(self):
        c = self.doc(TEXT_C)
        content = self.ask(c, "수강료를 먼저 내야 해?")["content"]
        self.assertIn("먼저 내야 하는지는 확인되지 않았어요", content)
        self.assertNotIn("가장 먼저 할 일", content)
        text = TEXT_D + "\n※ 수강료는 신청 수수료 납부 후 납부합니다."
        d = self.doc(text)
        self.assertIn("납부 후 납부합니다", self.ask(d, "수강료를 먼저 내야 해?")["content"])

    def test_intent_classification(self):
        self.assertEqual(chat.question_topics("수강료를 어떻게 내야 해?"), ["method"])
        self.assertEqual(chat.question_topics("수강료는 얼마야?"), ["amount"])
        self.assertEqual(chat.question_topics("얼마를 언제까지 내야 해?"), ["amount", "deadline"])
        self.assertEqual(chat.question_topics("수강료를 먼저 내야 해?"), ["prepay"])
        self.assertEqual(chat.question_topics("얼마 내야 해?"), ["amount"])
        self.assertEqual(chat.question_terms("수강료는 얼마야?"), ["수강료"])

    def test_urgent_does_not_state_unsure_date(self):
        n = self.doc(TEXT_NO_YEAR)
        content = self.ask(n, "제일 급한 게 뭐야?")["content"]
        self.assertIn("확정하지 못한 할 일", content)
        self.assertNotIn("2026-12-18", content)

    def test_answer_does_not_repeat_full_source_text(self):
        c = self.doc(TEXT_C)
        m = self.ask(c, "수강료는 얼마야?")
        self.assertNotIn("■ 제출 서류", m["content"])
        self.assertNotIn("수강료 납부 영수증", m["content"])

    def test_guide_source_is_marked_general_with_caution(self):
        Path(self.kdir, "a.txt").write_text(GUIDE, encoding="utf-8")
        rag.index_knowledge()
        b = self.doc(TEXT_B)
        m = self.ask(b, "분납 가능해?")
        guide = [s for s in m["sources"] if s["kind"] == "guide"]
        self.assertTrue(guide)
        self.assertTrue(guide[0]["general"])
        self.assertEqual(guide[0]["caution"], "예시 자료예요")  # example.org 출처
        self.assertEqual(guide[0]["as_of"], "2026-12-01")
        self.assertNotIn("신청 기한은 납부 기한 5일 전까지", m["content"])  # 안내 자료 전문은 답변에 넣지 않음
        g = {"title": "안내", "url": "https://www.gov.kr", "as_of": "2024-01-01"}
        self.assertEqual(chat._guide_caution(g, TODAY), "기준일이 1년 넘게 지난 자료예요")
        self.assertEqual(chat._guide_caution({"title": "안내", "url": "", "as_of": ""}, TODAY), "기준일을 알 수 없어요")


# ==========================================
# 6. 민감 정보 노출 방지 (가짜 키·토큰·비밀번호만 사용)
# ==========================================
# ==========================================
# 6-1. 저장된 납부 합계 표시 검증 (챗봇 = 화면 shownTotal과 같은 기준)
# ==========================================
def pay_fact(label, value, money="pay"):
    return {"label": label, "value": value, "evidence": f"- {label} {value}", "money": money}


SAVED_TOTAL = {"amount": "520,000원", "items": [
    {"name": "신청 수수료", "amount": "20,000원", "due_date": "2026-12-18"},
    {"name": "수강료", "amount": "500,000원", "due_date": "2026-12-20"},
]}


def saved(facts, total=None):
    """저장된 분석 결과 모양 (합계 기본값: 520,000원)"""
    return {"key_facts": facts, "payment_total": SAVED_TOTAL if total is None else total}


NORMAL_FACTS = [pay_fact("신청 수수료", "20,000원"), pay_fact("수강료", "500,000원")]


class TotalSafetyTests(unittest.TestCase):
    def setUp(self):
        isolate(self)
        db.init_db()

    def ask(self, text, q, analysis=None):
        a = analysis or analyzer.analyze(text, TODAY)
        doc_id = db.create_document("t.txt", text, a)
        rag.index_document(doc_id, text)
        return chat.run_chat(doc_id, q, today=TODAY)["assistant"]["content"]

    def test_normal_total_is_shown_in_chat_and_check(self):
        a = analyzer.analyze(TEXT_D, TODAY)
        self.assertEqual(chat.shown_payment_total(a)["amount"], "520,000원")
        self.assertEqual(rules.safe_payment_total(saved(NORMAL_FACTS))["amount"], "520,000원")

    def test_non_money_facts_do_not_hide_normal_total(self):
        # '납부 기한'·'납부 방법'·'신청 기간'처럼 금액이 아닌 정보 때문에 정상 합계가 숨겨지면 안 됨
        extra = [
            {"label": "납부 기한", "value": "2026년 12월 20일", "evidence": "- 납부 기한: 2026년 12월 20일"},
            {"label": "납부 방법", "value": "계좌이체", "evidence": "- 납부 방법: 계좌이체"},
            {"label": "신청 기간", "value": "2026년 12월 7일 ~ 12월 18일", "evidence": "- 신청 기간"},
        ]
        self.assertEqual(rules.safe_payment_total(saved(NORMAL_FACTS + extra))["amount"], "520,000원")
        text = TEXT_D + "\n- 납부 방법: 계좌이체"
        self.assertEqual(chat.shown_payment_total(analyzer.analyze(text, TODAY))["amount"], "520,000원")

    def test_support_money_hides_total_without_deduction(self):
        for value in ("500,000원", "5천원", "1억 원", "50만 원", "125,000", "지원 예정"):
            a = saved(NORMAL_FACTS + [pay_fact("지원금", value, money="receive")])
            self.assertIsNone(rules.safe_payment_total(a), value)
        # 예전 저장 합계가 남아 있어도 챗봇 답변에 합계·차감 금액이 나오지 않음
        a = analyzer.analyze(TEXT_C, TODAY)
        a["payment_total"] = SAVED_TOTAL
        content = self.ask(TEXT_C, "얼마 내야 해?", a)
        self.assertNotIn("520,000", content)
        self.assertNotIn("20,000원만", content)

    def test_stored_total_must_equal_item_sum(self):
        wrong = {"amount": "530,000원", "items": SAVED_TOTAL["items"]}
        self.assertIsNone(rules.safe_payment_total(saved(NORMAL_FACTS, wrong)))
        # 숨기기만 하고 새 합계(520,000원)를 만들어 보여 주지 않음
        a = analyzer.analyze(TEXT_D, TODAY)
        a["payment_total"] = wrong
        content = self.ask(TEXT_D, "얼마 내야 해?", a)
        self.assertNotIn("530,000", content)
        self.assertNotIn("합계: 520,000", content)
        # 같은 금액의 다른 표기는 일치로 봄 ('52만 원' = 520,000원)
        same = {"amount": "52만 원", "items": SAVED_TOTAL["items"]}
        self.assertEqual(rules.safe_payment_total(saved(NORMAL_FACTS, same))["amount"], "52만 원")
        # 읽을 수 없는 금액 표기(천·억)는 확인할 수 없으므로 숨김
        unreadable = {"amount": "52만원", "items": [{"name": "신청 수수료", "amount": "2만원"},
                                                   {"name": "수강료", "amount": "5억 원"}]}
        facts = [pay_fact("신청 수수료", "2만원"), pay_fact("수강료", "5억 원")]
        self.assertIsNone(rules.safe_payment_total(saved(facts, unreadable)))

    def test_old_unclassified_data_hides_total(self):
        old = [{"label": "신청 수수료", "value": "20,000원"}, {"label": "수강료", "value": "500,000원"}]
        self.assertIsNone(rules.safe_payment_total(saved(old)))
        unitless = NORMAL_FACTS + [{"label": "교재비", "value": "125,000"}]
        self.assertIsNone(rules.safe_payment_total(saved(unitless)))
        self.assertIsNone(rules.safe_payment_total(saved([])))
        self.assertIsNone(rules.safe_payment_total({"payment_total": SAVED_TOTAL}))

    def test_conditional_amounts_hide_total(self):
        for value in ("1인당 20,000원", "최대 20,000원", "20,000원 (교재비 포함)", "20,000원 초과", "20,000원 이하"):
            a = saved([pay_fact("신청 수수료", value), pay_fact("수강료", "500,000원")])
            self.assertIsNone(rules.safe_payment_total(a), value)

    def test_items_must_match_facts_one_to_one(self):
        dup = {"amount": "1,000,000원", "items": [SAVED_TOTAL["items"][1], SAVED_TOTAL["items"][1]]}
        self.assertIsNone(rules.safe_payment_total(saved(NORMAL_FACTS, dup)))
        self.assertIsNone(rules.safe_payment_total(saved(NORMAL_FACTS + [pay_fact("교재비", "30,000원")])))
        self.assertIsNone(rules.safe_payment_total(saved([pay_fact("신청 수수료", "20,000원 / 30,000원"),
                                                          pay_fact("수강료", "500,000원")])))
        self.assertIsNone(rules.safe_payment_total(saved([pay_fact("신청 수수료", "30,000원"),
                                                          pay_fact("수강료", "500,000원")])))
        # 금액이 같아도 이름이 다른 항목은 각각 유지
        same_amount = {"amount": "40,000원", "items": [{"name": "신청 수수료", "amount": "20,000원"},
                                                      {"name": "참가비", "amount": "20,000원"}]}
        facts = [pay_fact("신청 수수료", "20,000원"), pay_fact("참가비", "20,000원")]
        self.assertEqual(rules.safe_payment_total(saved(facts, same_amount))["amount"], "40,000원")

    def test_malformed_data_is_hidden_without_error(self):
        for items in ([None, SAVED_TOTAL["items"][1]], [{"amount": "20,000원"}, SAVED_TOTAL["items"][1]],
                      [{"name": "신청 수수료", "amount": 20000}, SAVED_TOTAL["items"][1]], "x",
                      [SAVED_TOTAL["items"][0]]):
            self.assertIsNone(rules.safe_payment_total(saved(NORMAL_FACTS, {"amount": "520,000원", "items": items})))
        for broken in (None, "x", [], {"payment_total": "520,000원"}, {"payment_total": {"amount": 520000}}):
            self.assertIsNone(rules.safe_payment_total(broken))
        self.assertEqual(rules.safe_payment_total(saved([None] + NORMAL_FACTS))["amount"], "520,000원")


class SafeLogTests(unittest.TestCase):
    FAKE_KEY = "sk-test-FAKEKEY0000000000"

    def setUp(self):
        isolate(self)

    def test_redact_patterns(self):
        cases = [
            f"key {self.FAKE_KEY}",
            "Authorization: Bearer fake-token-123",
            '{"Authorization": "Bearer fake-token-123"}',
            '{"api_key": "fake key with spaces"}',
            "password='p a s s w o r d'",
            "token=faketoken999",
            "{'secret': 'fake secret value'}",
        ]
        for c in cases:
            out = safe_log.redact(c)
            for secret in (self.FAKE_KEY, "fake-token-123", "fake key with spaces", "p a s s w o r d",
                           "faketoken999", "fake secret value"):
                self.assertNotIn(secret, out, c)

    def test_log_has_only_type_and_status(self):
        err = llm.LLMError('OpenAI 오류 401: {"error": {"message": "Incorrect API key provided: '
                           + self.FAKE_KEY + '"}}')
        with self.assertLogs("lifedoc", level="WARNING") as logs:
            safe_log.warn("test", err)
        out = "\n".join(logs.output)
        self.assertIn("status=401", out)
        self.assertIn("type=LLMError", out)
        self.assertNotIn("sk-test", out)
        self.assertNotIn("Incorrect", out)  # 오류 응답 전문은 남기지 않음

    def test_analyze_with_fake_key_logs_no_secret_or_document(self):
        os.environ["OPENAI_API_KEY"] = self.FAKE_KEY  # 가짜 키 (네트워크는 막혀 있어 실제 호출 안 됨)
        text = TEXT_B + "\n비밀문구XYZ 주민번호 000000-0000000"
        with self.assertLogs("lifedoc", level="WARNING") as logs:
            r = analyzer.analyze(text, TODAY)
        out = "\n".join(logs.output)
        self.assertEqual(r["engine"], "rule_based")
        self.assertIn("category=network", out)
        for secret in (self.FAKE_KEY, "비밀문구XYZ", "000000-0000000"):
            self.assertNotIn(secret, out)
            self.assertNotIn(secret, r["warning"])

    def test_chat_error_shows_friendly_message_only(self):
        db.init_db()
        os.environ["OPENAI_API_KEY"] = self.FAKE_KEY
        doc_id = db.create_document("b.txt", TEXT_B, analyzer.analyze(TEXT_B, TODAY))
        rag.index_document(doc_id, TEXT_B)

        def boom(messages, tools):
            raise llm.LLMError(f"OpenAI 오류 401: Authorization: Bearer {self.FAKE_KEY}")

        with self.assertLogs("lifedoc", level="WARNING") as logs:
            m = chat.run_chat(doc_id, "납부 기한이 언제야?", llm_fn=boom, today=TODAY)["assistant"]
        self.assertIn("AI 연결 없이", m["content"])
        self.assertNotIn(self.FAKE_KEY, m["content"] + "\n".join(logs.output))
        self.assertNotIn("Authorization", m["content"])


if __name__ == "__main__":
    unittest.main()
