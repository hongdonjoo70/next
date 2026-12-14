# ==========================================
# 1. 라이브러리 불러오기
# ==========================================

import os        # 환경변수 관리
import sys       # Python 모듈 경로 설정
import tempfile  # 테스트용 임시 폴더 생성
import unittest  # 자동 테스트 실행
import urllib.error  # 네트워크 오류 처리

from datetime import date
from pathlib import Path
from unittest import mock  # 외부 API 모의 처리


# ==========================================
# 2. 프로젝트 경로 및 모듈 설정
# ==========================================

# 현재 파일을 기준으로 backend 폴더 경로 확인
ROOT = Path(__file__).resolve().parents[1]

# Python이 app 폴더를 찾을 수 있도록 경로 추가
sys.path.insert(0, str(ROOT))

# 실제 파일명에 맞게 Import 오류 수정
from app import document_analyzer as analyzer  # noqa: E402
from app import db  # noqa: E402
from app.text_extractor import ExtractError, extract_text  # noqa: E402


# ==========================================
# 3. 테스트용 문서 및 기준 날짜 설정
# ==========================================

# 건강보험 안내문 샘플 파일 불러오기
SAMPLE = (
    ROOT / "samples" / "health_insurance_notice.txt"
).read_text(encoding="utf-8")

# 테스트 실행 날짜와 관계없이
# 항상 같은 결과를 확인할 수 있도록 기준일 고정
TODAY = date(2026, 12, 2)


# ==========================================
# 4. 테스트 환경 보호
# ==========================================

def isolate_env_and_network(test):

    """테스트 동안 환경변수 변경을 허용하되 끝나면 원래대로 복원하고, 외부 네트워크(OpenAI 포함) 호출을 막는다."""

    # 기존 환경변수 상태 보존
    env_patch = mock.patch.dict(os.environ)

    env_patch.start()

    # 테스트가 끝나면 기존 환경변수 복원
    test.addCleanup(env_patch.stop)

    # 실제 OpenAI API 등 외부 네트워크 호출 차단
    # 테스트 과정에서 불필요한 비용 발생 방지
    net_patch = mock.patch(
        "urllib.request.urlopen",
        side_effect=urllib.error.URLError(
            "테스트 중 외부 네트워크 차단"
        )
    )

    net_patch.start()

    # 테스트 종료 후 네트워크 차단 해제
    test.addCleanup(net_patch.stop)


# ==========================================
# 5. AI 문서 분석 기능 테스트
# ==========================================

class AnalyzerTests(unittest.TestCase):

    # 각 테스트 실행 전 환경 설정
    def setUp(self):

        # 환경변수 보호 및 실제 API 호출 차단
        isolate_env_and_network(self)

        # OpenAI API 키 없이 실행하도록 설정
        # 규칙 기반 분석 기능을 검사하기 위함
        os.environ.pop("OPENAI_API_KEY", None)

    # D-Day 계산 기능 검사
    def test_days_left(self):

        # 마감일까지 18일 남은 경우
        self.assertEqual(
            analyzer.days_left(
                "2026-12-20",
                TODAY
            ),
            18
        )

        # 마감일이 오늘인 경우
        self.assertEqual(
            analyzer.days_left(
                "2026-12-02",
                TODAY
            ),
            0
        )

        # 마감일이 하루 지난 경우
        self.assertEqual(
            analyzer.days_left(
                "2026-12-01",
                TODAY
            ),
            -1
        )

        # 날짜 정보가 없는 경우
        self.assertIsNone(
            analyzer.days_left(None, TODAY)
        )

        # 잘못된 날짜 형식인 경우
        self.assertIsNone(
            analyzer.days_left(
                "not-a-date",
                TODAY
            )
        )

    # 다양한 날짜 형식을 인식하는지 검사
    def test_find_dates_formats(self):

        # 점으로 구분된 날짜
        self.assertEqual(
            analyzer.find_dates(
                "2026.12.20까지",
                TODAY
            ),
            [date(2026, 12, 20)]
        )

        # 하이픈으로 구분된 날짜
        self.assertEqual(
            analyzer.find_dates(
                "2026-12-20",
                TODAY
            ),
            [date(2026, 12, 20)]
        )

        # 한글 날짜 형식
        self.assertEqual(
            analyzer.find_dates(
                "12월 20일까지",
                TODAY
            ),
            [date(2026, 12, 20)]
        )

        # 연도가 없는 날짜의 연도 추정 검사
        # 12월 기준 다음 1월은 다음 해로 처리
        self.assertEqual(
            analyzer.find_dates(
                "1월 5일까지",
                TODAY
            ),
            [date(2027, 1, 5)]
        )

        # 존재하지 않는 날짜는 제외
        self.assertEqual(
            analyzer.find_dates(
                "2월 30일",
                TODAY
            ),
            []
        )

    # 규칙 기반 문서 분석 결과 검사
    def test_rule_based_sample(self):

        # AI 없이 규칙 기반으로 샘플 문서 분석
        r = analyzer.normalize(
            analyzer.rule_based(SAMPLE, TODAY),
            SAMPLE
        )

        # 추출된 마감일 목록 확인
        dates = {
            d["date"]
            for d in r["deadlines"]
        }

        self.assertEqual(
            dates,
            {
                "2026-12-20",
                "2026-12-15"
            }
        )

        # 필수 제출 서류 추출 결과 확인
        names = [
            d["name"]
            for d in r["required_documents"]
        ]

        self.assertEqual(
            names,
            [
                "분할납부 신청서",
                "신분증 사본",
                "소득 증빙 서류",
                "통장 사본"
            ]
        )

        # 문서 발신 기관 추출 확인
        self.assertEqual(
            r["issuer"],
            "국민건강보험공단 ○○지사"
        )

        # 모든 마감일의 원문 근거 일치 여부 확인
        self.assertTrue(
            all(
                d["verified"]
                for d in r["deadlines"]
            )
        )

        # 할 일이 최소 6개 이상 생성되는지 확인
        self.assertGreaterEqual(
            len(r["tasks"]),
            6
        )

        # 처리 절차가 생성되었는지 확인
        self.assertTrue(r["procedure"])

    # AI가 원문에 없는 근거를 만든 경우 검사
    def test_evidence_verification(self):

        # 일부러 잘못된 원문 근거 생성
        raw = {
            "deadlines": [
                {
                    "label": "납부",
                    "date": "2026-12-20",
                    "evidence": "원문에 없는 문장"
                }
            ]
        }

        # 분석 결과 정규화 및 검증
        r = analyzer.normalize(raw, SAMPLE)

        # 원문 근거가 일치하지 않으므로
        # verified 값이 False인지 확인
        self.assertFalse(
            r["deadlines"][0]["verified"]
        )

    # AI 응답 형식이 잘못된 경우 검사
    def test_normalize_bad_llm_output(self):

        # 일부러 잘못된 형태의 AI 응답 생성
        raw = {
            "deadlines": "oops",
            "tasks": [
                {
                    "title": "x",
                    "due_date": "내일"
                }
            ],
            "required_documents": ["신분증"]
        }

        # 잘못된 응답도 처리할 수 있는지 확인
        r = analyzer.normalize(raw, SAMPLE)

        # 정확한 날짜로 해석할 수 없는 값은 None 처리
        self.assertIsNone(
            r["tasks"][0]["due_date"]
        )

        # 문자열 형태의 제출 서류도
        # 정상적인 서류 데이터로 변환되는지 확인
        self.assertEqual(
            r["required_documents"][0]["name"],
            "신분증"
        )

    # OpenAI API 키가 없을 때 대체 분석 기능 검사
    def test_analyze_falls_back_without_key(self):

        # 3-1차 변경: 기술적인 원인(OPENAI_API_KEY)은 화면 문구가 아니라 서버 로그에만 남김
        with self.assertLogs("lifedoc", level="WARNING") as logs:
            r = analyzer.analyze(SAMPLE, TODAY)

        # 규칙 기반 분석 엔진으로 전환되었는지 확인
        self.assertEqual(
            r["engine"],
            "rule_based"
        )

        # 화면 안내는 쉬운 문구이고 기술 용어가 없어야 함
        self.assertIn("규칙 기반", r["warning"])
        self.assertNotIn("OPENAI_API_KEY", r["warning"])

        # 서버 로그에는 '키 없음' 분류가 남아야 함
        self.assertIn("category=no_api_key", "\n".join(logs.output))


# ==========================================
# 6. AI 분석 정확도 테스트
# ==========================================

class AccuracyTests(unittest.TestCase):

    # 상대적인 기간을 임의의 날짜로 변환하지 않는지 검사
    def test_relative_period_is_not_a_date(self):

        # '90일 이내'라는 문장을 AI가
        # 임의의 날짜로 변환한 상황을 가정
        raw = {
            "deadlines": [
                {
                    "label": "이의신청",
                    "date": "2026-12-02",
                    "evidence":
                        "처분을 안 날부터 90일 이내에 이의신청을 하실 수 있습니다."
                }
            ]
        }

        text = (
            "처분을 안 날부터 90일 이내에 "
            "이의신청을 하실 수 있습니다."
        )

        r = analyzer.normalize(
            raw,
            text,
            TODAY
        )

        # 원문에 정확한 날짜가 없으므로
        # 임의로 생성한 날짜는 제거되어야 함
        self.assertIsNone(
            r["deadlines"][0]["date"]
        )

        # 근거 문장 자체는 원문에 있으므로
        # verified 값은 True
        self.assertTrue(
            r["deadlines"][0]["verified"]
        )

    # 원문에 실제로 있는 날짜가 유지되는지 검사
    def test_written_date_is_kept(self):

        text = "납부 기한: 2026년 12월 20일까지"

        raw = {
            "deadlines": [
                {
                    "label": "납부",
                    "date": "2026-12-20",
                    "evidence": text
                }
            ]
        }

        # 원문과 일치하는 날짜는 유지되어야 함
        self.assertEqual(
            analyzer.normalize(
                raw,
                text,
                TODAY
            )["deadlines"][0]["date"],
            "2026-12-20"
        )

    # 할 일의 날짜가 기존에 추출한 기한과
    # 일치하는지 검사
    def test_task_date_must_match_a_known_deadline(self):

        text = (
            "납부 기한: 2026년 12월 20일까지\n"
            "구비서류: 신분증"
        )

        raw = {
            "deadlines": [
                {
                    "label": "납부",
                    "date": "2026-12-20",
                    "evidence":
                        "납부 기한: 2026년 12월 20일까지"
                }
            ],
            "tasks": [
                {
                    "title": "신분증 준비",
                    "due_date": "2026-12-20",
                    "evidence": "구비서류: 신분증"
                },
                {
                    "title": "엉뚱",
                    "due_date": "2026-01-01",
                    "evidence": "구비서류: 신분증"
                }
            ]
        }

        r = analyzer.normalize(
            raw,
            text,
            TODAY
        )

        # 기존에 추출된 기한과 일치하는 날짜는 유지
        self.assertEqual(
            r["tasks"][0]["due_date"],
            "2026-12-20"
        )

        # 근거가 없는 날짜는 제거
        self.assertIsNone(
            r["tasks"][1]["due_date"]
        )

    # 잘못된 제출 서류 근거를
    # 실제 원문 내용으로 복구하는지 검사
    def test_required_doc_evidence_is_repaired(self):

        text = (
            "구비서류: 분할납부 신청서, 신분증 사본\n"
            "- 통장 사본"
        )

        raw = {
            "required_documents": [
                {
                    "name": "통장 사본",
                    "evidence": "구비서류: 통장 사본"
                }
            ]
        }

        # AI가 생성한 근거 문장을 정규화
        d = analyzer.normalize(
            raw,
            text,
            TODAY
        )["required_documents"][0]

        # 실제 원문에서 해당 서류를 확인했는지 검사
        self.assertTrue(d["verified"])

        # 근거가 원문의 문장으로 교체되는지 확인
        self.assertEqual(
            d["evidence"],
            "- 통장 사본"
        )

    # 슬래시(/) 형식 날짜 인식 검사
    def test_slash_dates(self):

        self.assertEqual(
            analyzer.find_dates(
                "12/20까지 제출",
                TODAY
            ),
            [date(2026, 12, 20)]
        )

        self.assertEqual(
            analyzer.find_dates(
                "2026/12/20",
                TODAY
            ),
            [date(2026, 12, 20)]
        )


# ==========================================
# 7. 데이터베이스 기능 테스트
# ==========================================

class DbTests(unittest.TestCase):

    # 테스트용 DB 환경 설정
    def setUp(self):

        # 환경변수 복원 및 API 호출 차단
        isolate_env_and_network(self)

        # 실제 DB에 영향을 주지 않도록
        # 테스트 전용 임시 폴더 생성
        self.tmp = tempfile.TemporaryDirectory()

        os.environ["DB_PATH"] = os.path.join(
            self.tmp.name,
            "t.db"
        )

        # 실제 OpenAI API 키 제거
        os.environ.pop(
            "OPENAI_API_KEY",
            None
        )

        # 테스트용 데이터베이스 생성
        db.init_db()

    # 테스트가 끝나면 임시 DB 삭제
    def tearDown(self):

        self.tmp.cleanup()

    # 문서 생성, 조회, 수정, 삭제 검사
    # CRUD(Create, Read, Update, Delete)
    def test_roundtrip(self):

        # 샘플 문서 분석
        analysis = analyzer.analyze(
            SAMPLE,
            TODAY
        )

        # 분석 결과를 데이터베이스에 저장
        doc_id = db.create_document(
            "sample.txt",
            SAMPLE,
            analysis
        )

        # 저장된 문서 조회
        doc = db.get_document(doc_id)

        # 저장된 문서 유형이 분석 결과와 일치하는지 확인
        self.assertEqual(
            doc["doc_type"],
            analysis["doc_type"]
        )

        # 저장된 할 일 개수 확인
        self.assertEqual(
            len(doc["tasks"]),
            len(analysis["tasks"])
        )

        # 문서 목록에 문서가 1개 존재하는지 확인
        self.assertEqual(
            len(db.list_documents()),
            1
        )

        # 첫 번째 할 일의 ID 가져오기
        tid = doc["tasks"][0]["id"]

        # 할 일 완료 상태 수정
        t = db.update_task(
            tid,
            {"done": True}
        )

        self.assertTrue(t["done"])

        # 할 일 기한을 빈 값으로 변경
        t = db.update_task(
            tid,
            {"due_date": ""}
        )

        # 빈 값은 None으로 저장되는지 확인
        self.assertIsNone(t["due_date"])

        # 존재하지 않는 할 일 수정 시 None 반환 확인
        self.assertIsNone(
            db.update_task(
                9999,
                {"done": True}
            )
        )

        # 완료된 할 일이 목록 뒤로 이동하는지 확인
        tasks = db.list_tasks()

        self.assertTrue(
            tasks[-1]["done"]
        )

        # 문서 삭제 성공 여부 확인
        self.assertTrue(
            db.delete_document(doc_id)
        )

        # 문서 삭제 시 연결된 할 일도 함께 삭제
        # DB의 Cascade 기능 검사
        self.assertEqual(
            db.list_tasks(),
            []
        )

        # 이미 삭제된 문서를 다시 삭제하면
        # False가 반환되는지 확인
        self.assertFalse(
            db.delete_document(doc_id)
        )


# ==========================================
# 8. 파일 텍스트 추출 기능 테스트
# ==========================================

class ExtractTests(unittest.TestCase):

    # 서로 다른 문자 인코딩의 텍스트 추출 검사
    def test_text_encodings(self):

        # UTF-8 형식 파일 읽기
        self.assertEqual(
            extract_text(
                "a.txt",
                "안녕".encode("utf-8")
            ),
            "안녕"
        )

        # CP949 형식 파일 읽기
        # 일부 Windows 한글 텍스트 파일 지원
        self.assertEqual(
            extract_text(
                "a.txt",
                "안녕".encode("cp949")
            ),
            "안녕"
        )

    # 지원하지 않는 파일 형식 처리 검사
    def test_unsupported(self):

        # 현재 지원하지 않는 docx 파일을 입력하면
        # ExtractError가 발생하는지 확인
        with self.assertRaises(ExtractError):

            extract_text(
                "a.docx",
                b"x"
            )


# ==========================================
# 9. 테스트 직접 실행
# ==========================================

# 이 파일을 직접 실행하면 자동 테스트 시작
if __name__ == "__main__":
    unittest.main()