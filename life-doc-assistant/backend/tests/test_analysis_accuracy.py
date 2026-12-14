# ==========================================
# 3-1차 분석 정확도 회귀 테스트
# ==========================================
# - 모든 테스트는 임시 DB·임시 knowledge 폴더만 씁니다. (실제 data.db, .env 사용 안 함)
# - 외부 네트워크(OpenAI 포함)는 막고, AI 응답이 필요한 곳은 가짜(모의) 응답을 넣습니다.
# - 실행: backend 폴더에서  .venv\Scripts\python.exe run_safe_tests.py

import os
import sys
import tempfile
import unittest
import urllib.error
from datetime import date
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient  # noqa: E402

from app import chat_service as chat  # noqa: E402
from app import db  # noqa: E402
from app import document_analyzer as analyzer  # noqa: E402
from app import document_rules as rules  # noqa: E402
from app import document_search as rag  # noqa: E402
from app import main  # noqa: E402

TODAY = date(2026, 12, 7)

# 테스트 A: 청년 교육비 지원사업 안내문 (사용자가 브라우저에서 시험한 원문 그대로)
TEXT_A = """[청년 교육비 지원사업 안내문 - 테스트용]

■ 신청 기간
2026년 12월 7일 ~ 12월 18일 오후 6시까지

■ 지원 대상
- 만 19세~34세 청년
- 경기도에 6개월 이상 거주한 사람
- 기준 중위소득 150% 이하

■ 지원 금액
1인당 최대 50만 원

■ 제출 서류
- 지원 신청서
- 주민등록등본
- 소득증빙서류
- 교육비 납부 영수증
- 통장 사본

■ 신청 방법
1. 온라인 신청서 작성
2. 필요 서류 첨부 및 제출
3. 심사 결과 확인

■ 선정 결과 발표
2026년 12월 28일

■ 유의사항
- 신청 기한 이후에는 접수할 수 없습니다.
- 제출 서류가 누락되면 심사에서 제외될 수 있습니다."""

# 테스트 B: 건강보험료 납부 안내문
TEXT_B = """건강보험료 납부 안내문 (테스트용)

납부 금액: 125,000원
납부 기한: 2026년 12월 20일

■ 유의사항
납부 기한을 초과하면 연체료가 발생할 수 있습니다."""

A_DOCS = ["지원 신청서", "주민등록등본", "소득증빙서류", "교육비 납부 영수증", "통장 사본"]

GUIDE = """제목: 분할납부 안내
출처: https://example.org/guide
기준일: 2026-12-01
---
분할납부 신청서는 공단 홈페이지 또는 지사 방문으로 제출한다.
신청 기한은 납부 기한 5일 전까지이다.
"""


def isolate(test: unittest.TestCase) -> str:
    """환경변수 복원 + 외부 네트워크 차단 + 임시 DB·knowledge 폴더"""
    env_patch = mock.patch.dict(os.environ)
    env_patch.start()
    test.addCleanup(env_patch.stop)
    net_patch = mock.patch("urllib.request.urlopen", side_effect=urllib.error.URLError("테스트 중 외부 네트워크 차단"))
    net_patch.start()
    test.addCleanup(net_patch.stop)
    tmp = tempfile.TemporaryDirectory()
    test.addCleanup(tmp.cleanup)
    os.environ["DB_PATH"] = os.path.join(tmp.name, "t.db")
    kdir = os.path.join(tmp.name, "knowledge")
    os.makedirs(kdir)
    os.environ["KNOWLEDGE_DIR"] = kdir
    os.environ.pop("OPENAI_API_KEY", None)
    os.environ.pop("ALLOWED_ORIGINS", None)
    return kdir


def by_role(r: dict, role: str) -> list[dict]:
    return [d for d in r["deadlines"] if d["role"] == role]


def run_ai(text: str, fake: object) -> dict:
    """OpenAI 호출 자리에 가짜 응답을 넣고 분석 (실제 호출 없음)"""
    with mock.patch.object(analyzer, "_call_openai", return_value=fake):
        return analyzer.analyze(text, TODAY)


# ==========================================
# 1. 규칙 기반 분석 (OpenAI 꺼짐) - 테스트 A, B
# ==========================================

class GoldenTests(unittest.TestCase):
    def setUp(self):
        isolate(self)

    def test_A_golden(self):
        r = analyzer.analyze(TEXT_A, TODAY)
        self.assertEqual(r["engine"], "rule_based")
        self.assertEqual(r["doc_type"], "지원사업 신청 안내")
        # 시작·마감·발표 날짜를 구분
        self.assertEqual([d["date"] for d in by_role(r, "start")], ["2026-12-07"])
        deadline = by_role(r, "deadline")
        self.assertEqual([(d["date"], d["time"]) for d in deadline], [("2026-12-18", "18:00")])
        self.assertEqual([d["date"] for d in by_role(r, "announce")], ["2026-12-28"])
        # 발표일은 신청 마감이 아님
        self.assertEqual(r["main_deadline"], "2026-12-18")
        self.assertFalse(any(d["needs_check"] for d in r["deadlines"]))
        # 핵심 정보: 지원 대상 3개 + 지원 금액
        targets = [f["value"] for f in r["key_facts"] if f["label"] == "지원 대상"]
        self.assertEqual(targets, ["만 19세~34세 청년", "경기도에 6개월 이상 거주한 사람", "기준 중위소득 150% 이하"])
        self.assertIn("1인당 최대 50만 원", [f["value"] for f in r["key_facts"] if f["label"] == "지원 금액"])
        # 필요 서류 정확히 5개
        self.assertEqual([d["name"] for d in r["required_documents"]], A_DOCS)
        # 원문 절차 3단계 그대로
        self.assertEqual(r["procedure"], ["온라인 신청서 작성", "필요 서류 첨부 및 제출", "심사 결과 확인"])
        self.assertEqual(r["procedure_source"], "original")
        # 원문 유의사항 2개
        for c in ("신청 기한 이후에는 접수할 수 없습니다.", "제출 서류가 누락되면 심사에서 제외될 수 있습니다."):
            self.assertIn(c, r["cautions"])

    def test_A_tasks(self):
        r = analyzer.analyze(TEXT_A, TODAY)
        titles = {t["title"]: t["due_date"] for t in r["tasks"]}
        for name in A_DOCS:
            self.assertEqual(titles[f"필요 서류 준비: {name}"], "2026-12-18")  # 서류 준비 기한 = 신청 마감
        self.assertEqual(titles["신청서 제출"], "2026-12-18")
        self.assertEqual(titles["선정 결과 확인"], "2026-12-28")
        # 모든 할 일에 원문 근거가 있음
        self.assertTrue(all(t["evidence"] and t["verified"] for t in r["tasks"]))

    def test_B_golden(self):
        r = analyzer.analyze(TEXT_B, TODAY)
        self.assertEqual(r["doc_type"], "고지서·납부 안내")
        self.assertEqual(r["main_deadline"], "2026-12-20")
        self.assertIn("125,000원", [f["value"] for f in r["key_facts"]])
        self.assertEqual([(t["title"], t["due_date"]) for t in r["tasks"]], [("보험료 125,000원 납부하기", "2026-12-20")])
        self.assertIn("납부 기한을 초과하면 연체료가 발생할 수 있습니다.", r["cautions"])
        self.assertEqual(r["required_documents"], [])
        self.assertEqual(r["required_documents_note"], "원문에 명시되지 않음")


# ==========================================
# 2. ChatGPT 검토에서 나온 추가 사례
# ==========================================

class ReviewCaseTests(unittest.TestCase):
    def setUp(self):
        isolate(self)

    def test_a_start_and_deadline_in_one_line(self):
        # (a) 한 줄에 시작일과 마감일 → 날짜마다 앞뒤 문맥으로 역할 구분
        r = analyzer.analyze("[모집 안내]\n신청 시작 2026년 12월 7일, 마감 2026년 12월 18일", TODAY)
        roles = {d["date"]: (d["role"], d["label"]) for d in r["deadlines"]}
        self.assertEqual(roles["2026-12-07"], ("start", "신청 시작"))
        self.assertEqual(roles["2026-12-18"], ("deadline", "신청 마감"))
        self.assertEqual(r["main_deadline"], "2026-12-18")

    def test_b_not_required_document_in_sentence(self):
        # (b) '제출할 필요 없습니다' 서류는 필요 서류·할 일에서 빠짐
        text = "[신청 안내]\n신청서와 통장 사본을 제출하세요.\n주민등록등본은 제출할 필요 없습니다."
        r = analyzer.analyze(text, TODAY)
        names = [d["name"] for d in r["required_documents"]]
        self.assertIn("통장 사본", names)
        self.assertNotIn("주민등록등본", names)
        self.assertIn("주민등록등본", [d["name"] for d in r["excluded_documents"]])
        self.assertFalse(any("주민등록등본" in t["title"] for t in r["tasks"]))

    def test_b_optional_document(self):
        text = "■ 제출 서류\n- 신분증 사본\n- 장애인 증명서 (해당자만 제출)"
        docs = {d["name"]: d["requirement"] for d in analyzer.analyze(text, TODAY)["required_documents"]}
        self.assertEqual(docs, {"신분증 사본": "required", "장애인 증명서": "optional"})

    def test_c_inferred_year_is_not_a_confirmed_due(self):
        # (c) 연도가 없는 날짜는 '확인 필요'이고 할 일 기한으로 쓰지 않음
        r = analyzer.analyze("[모집 안내]\n신청 마감: 12월 18일까지", TODAY)
        d = r["deadlines"][0]
        self.assertTrue(d["needs_check"])
        self.assertIsNone(r["main_deadline"])
        self.assertTrue(r["tasks"])
        self.assertTrue(all(t["due_date"] is None for t in r["tasks"]))
        self.assertTrue(any("기한 확인 필요" in t["title"] for t in r["tasks"]))

    def test_d_same_date_different_work_is_kept(self):
        # (d) 같은 날짜·같은 역할이라도 다른 업무면 둘 다 남김
        text = "서류 제출: 2026년 12월 18일까지\n수수료 납부: 2026년 12월 18일까지"
        r = analyzer.analyze(text, TODAY)
        self.assertEqual(sorted(d["label"] for d in r["deadlines"]), ["서류 제출", "수수료 납부"])
        titles = [t["title"] for t in r["tasks"] if t["due_date"] == "2026-12-18"]
        self.assertEqual(len(titles), 2)

    def test_e_amount_must_match_evidence(self):
        # (e) 금액 숫자가 근거 문장에 없으면 확인 필요, 근거가 원문에 없으면 제외
        raw = {"key_facts": [
            {"label": "지원 금액", "value": "최대 100만 원", "evidence": "1인당 최대 50만 원"},
            {"label": "지원 금액", "value": "최대 50만 원", "evidence": "1인당 최대 50만 원"},
            {"label": "지원 금액", "value": "300만 원", "evidence": "원문에 없는 문장"},
        ]}
        facts = analyzer.normalize(raw, TEXT_A, TODAY)["key_facts"]
        self.assertEqual([(f["value"], f["needs_check"]) for f in facts], [("최대 100만 원", True), ("최대 50만 원", False)])

    def test_1_caution_says_listed_document_not_needed(self):
        # (1) 서류 목록엔 있는데 유의사항에서 '제출할 필요 없음' → 확인 필요, 필수 할 일 만들지 않음
        text = TEXT_A + "\n- 주민등록등본은 제출할 필요 없습니다."
        r = analyzer.analyze(text, TODAY)
        doc = next(d for d in r["required_documents"] if d["name"] == "주민등록등본")
        self.assertEqual(doc["requirement"], "check")
        self.assertIn("제출할 필요 없습니다", doc["note"])
        titles = [t["title"] for t in r["tasks"]]
        self.assertNotIn("필요 서류 준비: 주민등록등본", titles)
        chk = next(t for t in r["tasks"] if "주민등록등본" in t["title"])
        self.assertIn("확인", chk["title"])
        self.assertIsNone(chk["due_date"])
        self.assertTrue(any("주민등록등본" in c for c in r["checks"]))
        # 다른 서류는 그대로 필수
        self.assertEqual(next(d for d in r["required_documents"] if d["name"] == "통장 사본")["requirement"], "required")

    def test_2_apply_and_pay_dates_in_one_sentence(self):
        # (2) '신청은 …18일까지, 납부는 …20일까지' → 날짜마다 행동과 근거 문맥을 따로
        text = "[교육 프로그램 안내]\n신청은 2026년 12월 18일까지, 납부는 2026년 12월 20일까지 해 주세요.\n납부 금액: 30,000원"
        r = analyzer.analyze(text, TODAY)
        ctx = {d["date"]: d["context"] for d in r["deadlines"]}
        self.assertIn("신청", ctx["2026-12-18"])
        self.assertNotIn("납부", ctx["2026-12-18"])
        self.assertIn("납부", ctx["2026-12-20"])
        self.assertNotIn("신청", ctx["2026-12-20"])
        t18 = [t["title"] for t in r["tasks"] if t["due_date"] == "2026-12-18"]
        t20 = [t["title"] for t in r["tasks"] if t["due_date"] == "2026-12-20"]
        self.assertTrue(t18 and all("신청" in t and "납부" not in t for t in t18), t18)
        self.assertTrue(t20 and all("납부" in t and "신청" not in t for t in t20), t20)
        self.assertIn("30,000원", t20[0])


    def test_support_amount_not_used_as_payment(self):
        # 지원 금액 50만 원 + 납부 금액 2만 원 → 납부 할 일은 2만 원
        text = ("[청년 교육 지원사업 안내]\n■ 지원 금액\n1인당 최대 50만 원\n■ 교육비 납부\n"
                "납부 금액: 2만 원\n납부 기한: 2026년 12월 20일까지")
        r = analyzer.analyze(text, TODAY)
        pay = [t for t in r["tasks"] if "납부하기" in t["title"]]
        self.assertEqual(len(pay), 1)
        self.assertIn("2만 원", pay[0]["title"])
        self.assertNotIn("50만", pay[0]["title"])
        self.assertEqual(pay[0]["due_date"], "2026-12-20")

    def test_earlier_date_in_same_line_keeps_year(self):
        # '…12월 18일, 서류 제출 마감은 12월 15일' → 12월 15일을 2027년으로 넘기지 않음
        r = analyzer.analyze("[모집 안내]\n신청 마감은 2026년 12월 18일, 서류 제출 마감은 12월 15일", TODAY)
        dates = {d["date"]: d for d in r["deadlines"]}
        self.assertEqual(set(dates), {"2026-12-18", "2026-12-15"})
        self.assertFalse(dates["2026-12-15"]["needs_check"])
        self.assertEqual(dates["2026-12-15"]["role"], "deadline")
        self.assertEqual(r["main_deadline"], "2026-12-15")
        # 기간(~) 표시가 있으면 해를 넘긴 것으로 봄
        spans = rules.date_spans("2026년 12월 28일 ~ 1월 5일", TODAY)
        self.assertEqual([s["date"].isoformat() for s in spans], ["2026-12-28", "2027-01-05"])


# ==========================================
# 3. 금액: 받는 돈 / 내는 돈, 여러 납부 항목
# ==========================================

class MoneyTests(unittest.TestCase):
    def setUp(self):
        isolate(self)

    def pays(self, r):
        return [(t["title"], t["due_date"]) for t in r["tasks"] if "납부하기" in t["title"]]

    def test_amounts_with_thousand_commas(self):
        # 500,000원 / 125,000원 / 20,000원의 쉼표를 구절 구분으로 자르지 않음
        text = "- 지원금 500,000원\n- 납부 금액: 125,000원\n- 신청 수수료 20,000원, 수강료 500,000원"
        items = rules.extract_money_items(rules.split_sections(text), TODAY)
        self.assertEqual([(i["name"], i["amount"]) for i in items],
                         [("지원금", "500,000원"), ("납부 금액", "125,000원"),
                          ("신청 수수료", "20,000원"), ("수강료", "500,000원")])
        self.assertEqual([i["kind"] for i in items], ["receive", "pay", "pay", "pay"])
        self.assertEqual(rules.amounts_in("1인당 최대 50만 원"), ["50만원"])

    def test_each_payment_gets_its_own_task_and_due(self):
        text = ("[교육 과정 안내]\n- 지원금 500,000원\n- 신청 수수료 20,000원 (2026년 12월 18일까지)\n"
                "- 수강료 500,000원 (2026년 12월 20일까지)")
        r = analyzer.analyze(text, TODAY)
        self.assertEqual(self.pays(r), [("신청 수수료 20,000원 납부하기", "2026-12-18"),
                                        ("수강료 500,000원 납부하기", "2026-12-20")])
        # 지원금은 할 일이 아니라 핵심 정보로만 표시
        self.assertFalse(any("지원금" in t["title"] for t in r["tasks"]))
        facts = {(f["label"], f["value"]) for f in r["key_facts"]}
        self.assertTrue({("지원금", "500,000원"), ("신청 수수료", "20,000원"), ("수강료", "500,000원")} <= facts)

    def test_example_without_year_needs_check(self):
        # ChatGPT 예시 그대로(연도 없음): 제목은 같고, 기한은 확인 필요라 비워 둠
        text = "- 지원금 500,000원\n- 신청 수수료 20,000원 (12월 18일까지)\n- 수강료 500,000원 (12월 20일까지)"
        r = analyzer.analyze(text, TODAY)
        pays = self.pays(r)
        self.assertEqual(len(pays), 2)
        self.assertTrue(pays[0][0].startswith("신청 수수료 20,000원 납부하기"))
        self.assertTrue(pays[1][0].startswith("수강료 500,000원 납부하기"))
        self.assertTrue(all(due is None for _, due in pays))

    def test_support_and_fee_in_same_line(self):
        # 같은 줄의 지원금과 수강료를 따로 구분 (금액이 같아도 둘 다 표시)
        text = "- 지원금 500,000원, 수강료 500,000원 (2026년 12월 20일까지)"
        r = analyzer.analyze(text, TODAY)
        self.assertEqual(self.pays(r), [("수강료 500,000원 납부하기", "2026-12-20")])
        labels = [f["label"] for f in r["key_facts"] if f["value"] == "500,000원"]
        self.assertEqual(sorted(labels), ["수강료", "지원금"])

    def test_exact_amount_comparison(self):
        # 500,000원과 1,500,000원은 다른 금액 (부분 문자열로 비교하지 않음)
        text = "- 지원금 500,000원, 장학금 1,500,000원"
        facts = analyzer.analyze(text, TODAY)["key_facts"]
        self.assertEqual(sorted((f["label"], f["value"]) for f in facts),
                         [("장학금", "1,500,000원"), ("지원금", "500,000원")])

    def test_payments_linked_by_name(self):
        text = ("- 신청 수수료: 20,000원\n- 수강료: 500,000원\n"
                "- 신청 수수료 납부 기한: 2026년 12월 18일까지\n- 수강료 납부 기한: 2026년 12월 20일까지")
        r = analyzer.analyze(text, TODAY)
        self.assertEqual(self.pays(r), [("신청 수수료 20,000원 납부하기", "2026-12-18"),
                                        ("수강료 500,000원 납부하기", "2026-12-20")])

    def test_unclear_amount_due_link_is_not_guessed(self):
        # 금액 2개 + 기한 1개, 이름으로도 짝이 안 맞음 → 임의로 연결하지 않음
        text = "- 신청 수수료: 20,000원\n- 수강료: 500,000원\n- 납부 기한: 2026년 12월 20일까지"
        r = analyzer.analyze(text, TODAY)
        pays = self.pays(r)
        self.assertEqual(len(pays), 2)
        self.assertTrue(all(due is None and "기한 확인 필요" in title for title, due in pays))
        self.assertTrue(any("기한" in c for c in r["checks"]))
        # 같은 납부를 '수수료 납부' 같은 일반 납부 할 일로 한 번 더 만들지 않음
        self.assertEqual([t for t in r["tasks"] if t["title"].endswith("납부")], [])

    def test_deadline_only_payment_is_kept(self):
        # 금액 없이 납부 기한만 적힌 정상 서류는 납부 할 일을 그대로 만듦
        r = analyzer.analyze("[건강보험료 안내]\n보험료 납부 기한: 2026년 12월 20일까지", TODAY)
        self.assertEqual([(t["title"], t["due_date"]) for t in r["tasks"]], [("보험료 납부", "2026-12-20")])

    def test_is_payment_title(self):
        pay = ["신청 수수료 20,000원 납부하기", "수강료 500,000원 납부하기 (기한 확인 필요)",
               "주민등록등본 발급 수수료 납부", "보험료 125,000원 납부하기", "보험료 납부"]
        not_pay = ["지원금 500,000원 신청", "환급금 30,000원 확인", "분할납부 신청", "교육비 납부 영수증 준비",
                   "필요 서류 준비: 교육비 납부 영수증", "선정 결과 확인", "신청서 제출",
                   "(확인 필요) 제출 여부 확인: 주민등록등본"]
        for t in pay:
            self.assertTrue(rules.is_payment_title(t), t)
        for t in not_pay:
            self.assertFalse(rules.is_payment_title(t), t)

    def test_same_amount_different_item_is_different_payment(self):
        same = analyzer._same_payment
        a = {"title": "수강료 500,000원 납부", "due_date": "2026-12-20"}
        self.assertTrue(same(a, {"title": "수강료 500,000원 납부하기", "due_date": "2026-12-20"}))
        # 금액이 같아도 항목명이 다르면 다른 납부
        self.assertFalse(same(a, {"title": "등록금 500,000원 납부하기", "due_date": "2026-12-20"}))
        # 금액·항목명이 같아도 기한이 다르면 다른 납부
        self.assertFalse(same(a, {"title": "수강료 500,000원 납부하기", "due_date": "2026-12-18"}))
        # 금액이 다르면 다른 납부
        self.assertFalse(same({"title": "수강료 400,000원 납부", "due_date": None},
                              {"title": "수강료 500,000원 납부하기", "due_date": "2026-12-20"}))


# ==========================================
# 4. OpenAI 결과 검증 (모의 응답)
# ==========================================

class AiVerificationTests(unittest.TestCase):
    def setUp(self):
        isolate(self)

    def test_hallucinations_are_removed(self):
        fake = {
            "doc_type": "지원사업 신청 안내",
            "issuer": "경기도청",  # 원문에 없음
            "summary": "청년 교육비를 지원합니다. 신청은 2026년 12월 31일까지입니다.",  # 12-31은 원문에 없음
            "deadlines": [{"label": "신청 마감", "date": "2026-12-18", "role": "deadline", "time": "18:00",
                           "evidence": "2026년 12월 7일 ~ 12월 18일 오후 6시까지"}],
            "required_documents": [{"name": "지원 신청서", "evidence": "- 지원 신청서"},
                                   {"name": "가족관계증명서", "evidence": "가족관계증명서"}],  # 원문에 없음
            "tasks": [{"title": "신청서 제출", "due_date": "2026-12-18", "evidence": "- 지원 신청서"},
                      {"title": "콜센터에 전화하기", "due_date": None, "evidence": ""}],  # 근거 없음
            "procedure": ["홈페이지 접속 후 로그인"],  # 원문에 없는 절차
            "cautions": ["반드시 등기우편으로 보내세요."],  # 원문에 없음
        }
        r = run_ai(TEXT_A, fake)
        self.assertEqual(r["engine"], "openai")
        self.assertEqual(r["issuer"], "")
        names = [d["name"] for d in r["required_documents"]]
        self.assertNotIn("가족관계증명서", names)
        self.assertEqual(sorted(names), sorted(A_DOCS))  # AI가 놓친 서류는 원문에서 추가
        self.assertNotIn("콜센터에 전화하기", [t["title"] for t in r["tasks"]])
        self.assertEqual(r["procedure"], ["온라인 신청서 작성", "필요 서류 첨부 및 제출", "심사 결과 확인"])
        self.assertNotIn("반드시 등기우편으로 보내세요.", r["cautions"])
        self.assertNotIn("12월 31일", r["summary"])
        self.assertIn("청년 교육비를 지원합니다.", r["summary"])

    def test_role_and_time_mismatch_needs_check(self):
        fake = {
            "summary": "교육비 지원 안내",
            "deadlines": [
                # 발표일을 마감으로 잘못 표시
                {"label": "마감", "date": "2026-12-28", "role": "deadline", "evidence": "2026년 12월 28일"},
                # 원문은 오후 6시(18:00)인데 17:00으로 표시
                {"label": "신청 마감", "date": "2026-12-18", "role": "deadline", "time": "17:00",
                 "evidence": "2026년 12월 7일 ~ 12월 18일 오후 6시까지"},
            ],
        }
        r = run_ai(TEXT_A, fake)
        d28 = next(d for d in r["deadlines"] if d["date"] == "2026-12-28")
        self.assertEqual(d28["role"], "announce")
        self.assertTrue(d28["needs_check"])
        d18 = next(d for d in r["deadlines"] if d["date"] == "2026-12-18")
        self.assertEqual(d18["time"], "18:00")
        self.assertTrue(d18["needs_check"])
        # 놓친 시작일은 원문에서 추가
        self.assertIn("2026-12-07", [d["date"] for d in r["deadlines"]])
        # 발표일은 대표 마감일이 되지 않음 (확인 필요 날짜도 제외)
        self.assertNotEqual(r["main_deadline"], "2026-12-28")
        self.assertTrue(r["checks"])

    def test_multiple_eligibility_items_are_kept(self):
        # 같은 항목 이름(지원 대상)에 조건이 여러 개 → AI가 하나만 줘도 나머지를 원문에서 채움
        fake = {"summary": "교육비 지원", "key_facts": [
            {"label": "지원 대상", "value": "만 19세~34세 청년", "evidence": "- 만 19세~34세 청년"}]}
        r = run_ai(TEXT_A, fake)
        targets = [f["value"] for f in r["key_facts"] if f["label"] == "지원 대상"]
        self.assertEqual(len(targets), 3)

    def test_caution_conflict_in_ai_result(self):
        text = TEXT_A + "\n- 주민등록등본은 제출할 필요 없습니다."
        fake = {"summary": "교육비 지원", "required_documents": [{"name": "주민등록등본", "evidence": "- 주민등록등본"}],
                "tasks": [{"title": "주민등록등본 발급", "due_date": "2026-12-18", "evidence": "- 주민등록등본"}]}
        r = run_ai(text, fake)
        doc = next(d for d in r["required_documents"] if d["name"] == "주민등록등본")
        self.assertEqual(doc["requirement"], "check")
        t = next(t for t in r["tasks"] if "주민등록등본" in t["title"])
        self.assertIn("확인", t["title"])
        self.assertIsNone(t["due_date"])

    def test_ai_payment_tasks_use_original_amounts(self):
        # AI가 수강료를 400,000원으로 잘못 분석 → 체크리스트에는 원문 기준 500,000원만
        text = ("[교육 과정 안내]\n- 지원금 500,000원\n- 신청 수수료 20,000원 (2026년 12월 18일까지)\n"
                "- 수강료 500,000원 (2026년 12월 20일까지)")
        line_fee, line_tuition = "- 신청 수수료 20,000원 (2026년 12월 18일까지)", "- 수강료 500,000원 (2026년 12월 20일까지)"
        fake = {"summary": "교육 과정 안내", "tasks": [
            {"title": "수강료 400,000원 납부", "due_date": "2026-12-20", "evidence": line_tuition},
            {"title": "신청 수수료 납부", "due_date": "2026-12-18", "evidence": line_fee},
            # AI가 준 kind/source 값은 믿지 않음: 신청·확인 할 일은 납부가 아니므로 유지
            {"title": "지원금 500,000원 신청하기", "due_date": None, "evidence": "- 지원금 500,000원",
             "kind": "payment", "source": "derived"},
            {"title": "교육비 납부 영수증 준비", "due_date": None, "evidence": line_tuition},
        ]}
        r = run_ai(text, fake)
        pays = [(t["title"], t["due_date"]) for t in r["tasks"] if t["kind"] == "payment"]
        self.assertEqual(pays, [("신청 수수료 20,000원 납부하기", "2026-12-18"),
                                ("수강료 500,000원 납부하기", "2026-12-20")])
        titles = [t["title"] for t in r["tasks"]]
        self.assertFalse(any("400,000" in t for t in titles))  # 잘못된 금액은 체크리스트에 없음
        self.assertTrue(any("400,000" in c for c in r["checks"]))  # 대신 확인 안내
        self.assertNotIn("신청 수수료 납부", titles)  # 원문 납부 할 일과 중복되지 않음
        self.assertIn("지원금 500,000원 신청하기", titles)
        self.assertIn("교육비 납부 영수증 준비", titles)
        self.assertTrue(all(t["source"] == "ai" for t in r["tasks"] if t["kind"] == "action"))

    def test_ai_missing_payments_are_added_and_unconfirmed_ones_dropped(self):
        fake = {"summary": "보험료 안내", "tasks": [
            {"title": "연체료 30,000원 납부", "due_date": None, "evidence": "납부 금액: 125,000원"},  # 원문에 없는 납부
            {"title": "결과 확인", "due_date": None, "evidence": "납부 금액: 125,000원"},
        ]}
        r = run_ai(TEXT_B, fake)
        self.assertEqual([(t["title"], t["due_date"]) for t in r["tasks"] if t["kind"] == "payment"],
                         [("보험료 125,000원 납부하기", "2026-12-20")])
        self.assertIn("결과 확인", [t["title"] for t in r["tasks"]])
        self.assertFalse(any("연체료" in t["title"] for t in r["tasks"]))
        self.assertTrue(any("연체료" in c for c in r["checks"]))

    def test_abnormal_ai_responses_fall_back(self):
        for fake in ([1, 2], "문자열", None, {}, {"deadlines": "oops"}, {"summary": 123},
                     {"required_documents": {"name": "x"}}):
            r = run_ai(TEXT_B, fake)
            self.assertEqual(r["engine"], "rule_based", fake)
            self.assertEqual(r["main_deadline"], "2026-12-20", fake)
            self.assertIn("규칙 기반", r["warning"])

    def test_ai_exception_falls_back(self):
        with mock.patch.object(analyzer, "_call_openai", side_effect=ValueError("JSON 파싱 실패")):
            r = analyzer.analyze(TEXT_B, TODAY)
        self.assertEqual(r["engine"], "rule_based")


# ==========================================
# 4. 서류함 기한 표시 + 예전 형식 분석 결과
# ==========================================

class DocumentBoxTests(unittest.TestCase):
    def setUp(self):
        isolate(self)
        self.client = TestClient(main.app, base_url="http://127.0.0.1:8000", client=("127.0.0.1", 50000))
        self.client.__enter__()  # 임시 DB 초기화
        self.addCleanup(self.client.__exit__, None, None, None)

    def row(self, doc_id):
        return next(d for d in self.client.get("/api/documents").json() if d["id"] == doc_id)

    def test_doc_due_kept_after_all_tasks_done(self):
        doc_id = db.create_document("b.txt", TEXT_B, analyzer.analyze(TEXT_B, TODAY))
        for t in db.list_document_tasks(doc_id):
            db.update_task(t["id"], {"done": True})
        row = self.row(doc_id)
        self.assertIsNone(row["next_due"])  # 남은 할 일 기한은 없음
        self.assertEqual(row["doc_due"], "2026-12-20")  # 서류 자체 납부 기한은 유지
        self.assertIn("doc_due_days_left", row)
        self.assertEqual(row["done_count"], row["task_count"])

    def test_announce_date_is_not_doc_due(self):
        doc_id = db.create_document("a.txt", TEXT_A, analyzer.analyze(TEXT_A, TODAY))
        self.assertEqual(self.row(doc_id)["doc_due"], "2026-12-18")

    def test_old_format_analysis_still_works(self):
        old = {"doc_type": "고지서·납부 안내", "issuer": "", "summary": "예전 분석",
               "deadlines": [{"label": "납부 기한", "date": "2026-12-20", "evidence": "x", "verified": True}],
               "required_documents": [], "tasks": [], "procedure": [], "cautions": []}
        doc_id = db.create_document("old.txt", "x", old)
        self.assertEqual(self.row(doc_id)["doc_due"], "2026-12-20")
        detail = self.client.get(f"/api/documents/{doc_id}")
        self.assertEqual(detail.status_code, 200)
        self.assertIn("days_left", detail.json()["analysis"]["deadlines"][0])
        # 칸이 거의 없는 아주 오래된 형식도 오류 없이 열림
        bare = db.create_document("bare.txt", "y", {"doc_type": "안내문", "issuer": "", "summary": "", "tasks": []})
        self.assertEqual(self.client.get(f"/api/documents/{bare}").status_code, 200)
        self.assertIsNone(self.row(bare)["doc_due"])


# ==========================================
# 5. 안내 자료(RAG) 관련성
# ==========================================

class KnowledgeRelevanceTests(unittest.TestCase):
    def setUp(self):
        kdir = isolate(self)
        db.init_db()
        Path(kdir, "a.txt").write_text(GUIDE, encoding="utf-8")
        rag.index_knowledge()

    def found(self, q):
        return [h["title"] for h in rag.search_knowledge(q)]

    def test_general_payment_question_does_not_pull_installment_guide(self):
        for q in ("납부 기한이 언제야?", "건강보험료 납부 방법", "제일 급한 게 뭐야?", "서류 제출은 어디서 해?"):
            self.assertEqual(self.found(q), [], q)

    def test_installment_questions_find_guide(self):
        for q in ("분할납부 할 수 있어?", "분할 납부 신청서", "분납 가능해?", "나눠서 낼 수 있어?",
                  "분할납부 신청서는 어디서 제출해?"):
            self.assertEqual(self.found(q), ["분할납부 안내"], q)

    def test_core_terms(self):
        self.assertEqual(rag.core_terms("납부 기한이 언제야?"), set())
        self.assertEqual(rag.core_terms("분납 가능해?"), {"분할"})

    def test_fallback_answer_says_no_guide_and_separates_sources(self):
        doc_id = db.create_document("b.txt", TEXT_B, analyzer.analyze(TEXT_B, TODAY))
        rag.index_document(doc_id, TEXT_B)
        content = chat.run_chat(doc_id, "납부 기한이 언제야?", today=TODAY)["assistant"]["content"]
        self.assertIn("내 서류 원문", content)
        self.assertIn("관련된 외부 안내 자료는 없어요", content)
        content = chat.run_chat(doc_id, "분납 가능해?", today=TODAY)["assistant"]["content"]
        self.assertIn("외부 안내 자료 (서류 원문이 아니에요)", content)


# ==========================================
# 6. 규칙 모듈 단위 확인
# ==========================================

class RulesUnitTests(unittest.TestCase):
    def test_time_and_year_inheritance(self):
        spans = rules.date_spans("2026년 12월 7일 ~ 12월 18일 오후 6시까지", TODAY)
        self.assertEqual([(s["date"].isoformat(), s["time"], s["inferred"]) for s in spans],
                         [("2026-12-07", None, False), ("2026-12-18", "18:00", False)])

    def test_doc_type_not_misled_by_document_names(self):
        # 서류 목록의 '납부 영수증' 때문에 고지서로 오인하지 않음
        sections = rules.split_sections(TEXT_A)
        self.assertEqual(rules.classify_doc_type(rules.doc_title(TEXT_A, sections), TEXT_A, sections), "지원사업 신청 안내")


if __name__ == "__main__":
    unittest.main()
