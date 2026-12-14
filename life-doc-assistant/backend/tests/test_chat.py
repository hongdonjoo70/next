# ==========================================
# 1. 라이브러리 불러오기
# ==========================================

import json      # JSON 데이터 변환
import os        # 환경변수 관리
import sys       # Python 모듈 경로 관리
import tempfile  # 테스트용 임시 폴더 생성
import unittest  # Python 자동 테스트 프레임워크
import urllib.error  # 네트워크 오류 처리

from datetime import date
from pathlib import Path
from unittest import mock  # 외부 API 모의 처리


# ==========================================
# 2. 프로젝트 경로 및 모듈 설정
# ==========================================

# 현재 파일을 기준으로 backend 폴더 위치 확인
ROOT = Path(__file__).resolve().parents[1]

# backend 폴더를 Python 모듈 검색 경로에 추가
sys.path.insert(0, str(ROOT))

# 실제 프로젝트 파일명에 맞게 Import 오류 수정
# as를 사용하여 기존 테스트 코드의 이름 유지
from app import document_analyzer as analyzer  # noqa: E402
from app import chat_service as chat  # noqa: E402
from app import db  # noqa: E402
from app import ai_service as llm  # noqa: E402
from app import document_search as rag  # noqa: E402


# ==========================================
# 3. 테스트용 문서 및 날짜 설정
# ==========================================

# 건강보험 안내문 샘플 파일 읽기
SAMPLE = (
    ROOT / "samples" / "health_insurance_notice.txt"
).read_text(encoding="utf-8")

# 날짜에 따라 테스트 결과가 달라지지 않도록
# 기준 날짜를 고정하여 사용
TODAY = date(2026, 12, 2)


# ==========================================
# 4. 테스트 환경 보호
# ==========================================

def isolate_env_and_network(test):

    """테스트 동안 환경변수 변경을 허용하되 끝나면 원래대로 복원하고, 외부 네트워크(OpenAI 포함) 호출을 막는다."""

    # 현재 환경변수 상태를 보존
    env_patch = mock.patch.dict(os.environ)

    env_patch.start()

    # 테스트 종료 후 기존 환경변수 자동 복원
    test.addCleanup(env_patch.stop)

    # 테스트 중 실제 외부 API 호출을 차단
    # 실제 OpenAI API 비용 발생 방지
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
# 5. 공통 테스트 환경 구성
# ==========================================

class Base(unittest.TestCase):

    # 각 테스트를 실행하기 전에 호출
    def setUp(self):

        # 환경변수 보호 및 외부 API 호출 차단
        isolate_env_and_network(self)

        # 테스트 전용 임시 폴더 생성
        self.tmp = tempfile.TemporaryDirectory()

        # 실제 서비스 DB 대신 임시 DB 사용
        os.environ["DB_PATH"] = os.path.join(
            self.tmp.name,
            "t.db"
        )

        # 실제 OpenAI API 키 제거
        os.environ.pop("OPENAI_API_KEY", None)

        # 테스트 전용 안내 자료 폴더 생성
        self.kdir = os.path.join(
            self.tmp.name,
            "knowledge"
        )

        os.makedirs(self.kdir)

        os.environ["KNOWLEDGE_DIR"] = self.kdir

        # 테스트용 데이터베이스 초기화
        db.init_db()

        # 샘플 문서 분석
        analysis = analyzer.analyze(SAMPLE, TODAY)

        # 분석된 샘플 문서를 임시 DB에 저장
        self.doc_id = db.create_document(
            "s.txt",
            SAMPLE,
            analysis
        )

        # RAG 검색을 위한 문서 색인 생성
        rag.index_document(self.doc_id, SAMPLE)

    # 각 테스트가 끝난 후 호출
    def tearDown(self):

        # 임시 폴더 및 테스트용 DB 삭제
        self.tmp.cleanup()


# ==========================================
# 6. RAG 문서 검색 테스트
# ==========================================

class RagTests(Base):

    # 긴 문서가 작은 청크로 나누어지는지 검사
    def test_chunking(self):

        long = "\n".join(
            f"{i}번째 줄입니다. " * 5
            for i in range(60)
        )

        chunks = rag.chunk_text(long, 300)

        # 청크가 여러 개 생성되었는지 확인
        self.assertGreater(len(chunks), 3)

        # 이 샘플에서 청크 크기가
        # 허용 범위를 넘지 않는지 확인
        self.assertTrue(
            all(len(c) <= 300 + 60 for c in chunks)
        )

        # 빈 문자열을 넣으면 빈 목록 반환
        self.assertEqual(
            rag.chunk_text("  \n "),
            []
        )

    # 한글 조사가 포함된 질문도 검색 가능한지 검사
    def test_keyword_search_korean_particles(self):

        hits = rag.search(
            self.doc_id,
            "이의신청은 어떻게 하나요?"
        )

        # 관련 검색 결과가 존재하는지 확인
        self.assertTrue(hits)

        # 가장 관련성이 높은 결과에
        # 이의신청이라는 단어가 포함되는지 확인
        self.assertIn(
            "이의신청",
            hits[0]["text"]
        )

    # 관련 없는 질문 및 다른 문서의 검색 결과 분리 검사
    def test_search_no_match_and_other_doc(self):

        self.assertEqual(
            rag.search(self.doc_id, "zzzz qqqq"),
            []
        )

        # 다른 테스트 문서 생성
        other = db.create_document(
            "o.txt",
            "다른 문서 내용입니다 가나다",
            analyzer.analyze(
                "다른 문서 내용입니다 가나다 라마바",
                TODAY
            )
        )

        rag.index_document(
            other,
            "다른 문서 내용입니다 가나다"
        )

        # 다른 문서의 청크가 섞이지 않는지 확인
        self.assertEqual(
            rag.search(other, "이의신청"),
            []
        )


# ==========================================
# 7. 테스트용 안내 자료
# ==========================================

# 아래 내용은 RAG 기능을 검사하기 위한 가상 자료
# 실제 공식 기관의 신청 절차나 기한이 아님
GUIDE = """제목: 분할납부 안내
출처: https://example.org/guide
기준일: 2026-12-01
---
분할납부 신청서는 공단 홈페이지 또는 지사 방문으로 제출한다.
신청 기한은 납부 기한 5일 전까지이다.
"""


# ==========================================
# 8. 안내 지식 자료 검색 테스트
# ==========================================

class KnowledgeTests(Base):

    # 테스트용 안내 자료 파일 생성
    def write(self, name, text):

        Path(self.kdir, name).write_text(
            text,
            encoding="utf-8"
        )

    # 안내 자료의 메타데이터 추출 및 색인 검사
    def test_parse_and_index(self):

        meta, body = rag.parse_knowledge(GUIDE)

        # 제목 및 기준일이 정상적으로 추출되는지 확인
        self.assertEqual(
            meta["title"],
            "분할납부 안내"
        )

        self.assertEqual(
            meta["as_of"],
            "2026-12-01"
        )

        self.assertTrue(
            body.startswith("분할납부 신청서")
        )

        # 정상 안내 자료와 템플릿 파일 생성
        self.write("a.txt", GUIDE)
        self.write("_TEMPLATE.txt", GUIDE)

        # 밑줄로 시작하는 템플릿 파일이
        # 색인 대상에서 제외되는지 확인
        self.assertEqual(
            rag.index_knowledge(),
            1
        )

        # 안내 자료 검색
        hits = rag.search_knowledge(
            "분할납부 신청서는 어디서 제출해?"
        )

        # 검색 결과의 제목과 출처 확인
        self.assertEqual(
            hits[0]["title"],
            "분할납부 안내"
        )

        self.assertEqual(
            hits[0]["url"],
            "https://example.org/guide"
        )

    # 파일 내용 수정 및 삭제 시 색인 갱신 검사
    def test_reindex_on_change_and_remove(self):

        self.write("a.txt", GUIDE)
        rag.index_knowledge()

        # 기존 안내 자료의 내용을 변경
        self.write(
            "a.txt",
            GUIDE.replace("지사 방문", "팩스")
        )

        # 변경된 파일 다시 색인
        rag.index_knowledge()

        # 변경된 내용이 검색 결과에 반영되는지 확인
        self.assertIn(
            "팩스",
            rag.search_knowledge(
                "분할납부 신청서 제출"
            )[0]["text"]
        )

        # 안내 자료 파일 삭제
        Path(self.kdir, "a.txt").unlink()

        rag.index_knowledge()

        # 삭제된 자료가 검색되지 않는지 확인
        self.assertEqual(
            rag.search_knowledge(
                "분할납부 신청서 제출"
            ),
            []
        )

    # 관련 없는 안내 자료가 검색되지 않는지 검사
    def test_unrelated_question_finds_nothing(self):

        self.write("a.txt", GUIDE)
        rag.index_knowledge()

        self.assertEqual(
            rag.search_knowledge("zzzz qqqq"),
            []
        )

    # 챗봇이 안내 자료와 출처를 함께 사용하는지 검사
    def test_chat_uses_guide_with_source(self):

        # 가짜 API 키 설정
        # 실제 네트워크 호출은 공통 설정에서 차단됨
        os.environ["OPENAI_API_KEY"] = "test"

        self.write("a.txt", GUIDE)
        rag.index_knowledge()

        seen = {}

        # 실제 GPT 대신 가상의 AI 응답 함수 사용
        def fn(messages, tools):

            seen["ctx"] = messages[-1]["content"]

            return {
                "content":
                    "공단 홈페이지 또는 지사 방문으로 제출해요. [안내 1]"
            }

        # 챗봇 질문 실행
        r = chat.run_chat(
            self.doc_id,
            "분할납부 신청서 어디서 해야 해?",
            llm_fn=fn,
            today=TODAY
        )

        # AI에게 전달된 자료에 안내 출처가 있는지 확인
        self.assertIn("[안내 1]", seen["ctx"])

        self.assertIn(
            "기준일: 2026-12-01",
            seen["ctx"]
        )

        # 챗봇 응답의 출처 유형 확인
        kinds = [
            s["kind"]
            for s in r["assistant"]["sources"]
        ]

        self.assertIn("guide", kinds)

        # 안내 자료의 기준일 확인
        guide = next(
            s for s in r["assistant"]["sources"]
            if s["kind"] == "guide"
        )

        self.assertEqual(
            guide["as_of"],
            "2026-12-01"
        )

    # API 키가 없어도 안내 자료가 표시되는지 검사
    def test_no_key_fallback_includes_guide(self):

        self.write("a.txt", GUIDE)
        rag.index_knowledge()

        r = chat.run_chat(
            self.doc_id,
            "분할납부 신청서 어디서 제출해?",
            today=TODAY
        )

        self.assertIn(
            "[안내 1]",
            r["assistant"]["content"]
        )


# ==========================================
# 9. 챗봇 도구 호출 테스트 (Tool Calling)
# ==========================================

class ToolTests(Base):

    # 할 일 생성, 기한 수정, 완료 처리가
    # 정상적으로 DB에 반영되는지 검사
    def test_create_set_done(self):

        # 새로운 할 일 생성
        r = chat.execute_tool(
            "create_task",
            {
                "title": "통장 사본 복사",
                "due_date": "2026-12-10"
            },
            self.doc_id
        )

        self.assertTrue(r["ok"])

        # 생성된 할 일 ID 확인
        tid = r["task"]["id"]

        # 기존 할 일의 기한 변경
        self.assertTrue(
            chat.execute_tool(
                "set_deadline",
                {
                    "task_id": tid,
                    "due_date": "2026-12-12"
                },
                self.doc_id
            )["ok"]
        )

        # 변경한 날짜가 DB에 저장되었는지 확인
        self.assertEqual(
            db.get_task(tid)["due_date"],
            "2026-12-12"
        )

        # 할 일 완료 처리
        self.assertTrue(
            chat.execute_tool(
                "mark_done",
                {"task_id": tid},
                self.doc_id
            )["ok"]
        )

        self.assertTrue(
            db.get_task(tid)["done"]
        )

        # 완료한 할 일을 다시 미완료 처리
        self.assertTrue(
            chat.execute_tool(
                "mark_done",
                {
                    "task_id": tid,
                    "done": False
                },
                self.doc_id
            )["ok"]
        )

        self.assertFalse(
            db.get_task(tid)["done"]
        )

        # 할 일 목록 조회
        listed = chat.execute_tool(
            "list_tasks",
            {},
            self.doc_id
        )["tasks"]

        # 생성한 할 일이 목록에 포함되는지 확인
        self.assertTrue(
            any(t["id"] == tid for t in listed)
        )

    # 잘못된 입력값에 대한 오류 처리 검사
    def test_validation(self):

        # 제목이 비어 있는 경우
        self.assertIn(
            "error",
            chat.execute_tool(
                "create_task",
                {"title": " "},
                self.doc_id
            )
        )

        # 날짜 형식이 잘못된 경우
        self.assertIn(
            "error",
            chat.execute_tool(
                "create_task",
                {
                    "title": "x",
                    "due_date": "내일"
                },
                self.doc_id
            )
        )

        # 존재하지 않는 할 일 ID
        self.assertIn(
            "error",
            chat.execute_tool(
                "set_deadline",
                {
                    "task_id": 99999,
                    "due_date": "2026-12-12"
                },
                self.doc_id
            )
        )

        # 잘못된 할 일 ID 형식
        self.assertIn(
            "error",
            chat.execute_tool(
                "mark_done",
                {"task_id": "abc"},
                self.doc_id
            )
        )

        # 존재하지 않는 도구 호출
        self.assertIn(
            "error",
            chat.execute_tool(
                "nope",
                {},
                self.doc_id
            )
        )

    # 다른 문서의 할 일을 변경할 수 없는지 검사
    def test_cannot_touch_other_documents_task(self):

        other = db.create_document(
            "o.txt",
            "x" * 30,
            analyzer.analyze("x" * 30, TODAY)
        )

        # 다른 문서에 할 일 생성
        t = db.create_task(
            other,
            "남의 할 일",
            None
        )

        # 현재 문서에서 다른 문서의 할 일 완료 시도
        r = chat.execute_tool(
            "mark_done",
            {"task_id": t["id"]},
            self.doc_id
        )

        # 오류가 반환되었는지 확인
        self.assertIn("error", r)

        # 실제 할 일은 변경되지 않았는지 확인
        self.assertFalse(
            db.get_task(t["id"])["done"]
        )


# ==========================================
# 10. 챗봇 전체 실행 흐름 테스트
# ==========================================

class ChatFlowTests(Base):

    # 실제 OpenAI 대신 미리 정해진 응답을 반환하는 함수
    def fake_llm(self, script):

        calls = {
            "n": 0,
            "seen": []
        }

        def fn(messages, tools):

            # AI에게 전달된 메시지 기록
            calls["seen"].append(messages)

            # 준비해 둔 가상 응답 반환
            out = script[calls["n"]]

            # 호출 횟수 증가
            calls["n"] += 1

            return out

        fn.calls = calls

        return fn

    # 챗봇 답변 및 출처 저장 검사
    def test_answer_with_sources(self):

        os.environ["OPENAI_API_KEY"] = "test"

        fn = self.fake_llm([
            {
                "content":
                    "90일 이내에 이의신청할 수 있어요. [1]"
            }
        ])

        r = chat.run_chat(
            self.doc_id,
            "이의신청 기한이 뭐야?",
            llm_fn=fn,
            today=TODAY
        )

        self.assertIn(
            "90일",
            r["assistant"]["content"]
        )

        self.assertTrue(
            r["assistant"]["sources"]
        )

        sent = fn.calls["seen"][0]

        # 첫 메시지가 시스템 프롬프트인지 확인
        self.assertEqual(
            sent[0]["role"],
            "system"
        )

        # 기준 날짜가 프롬프트에 포함되었는지 확인
        self.assertIn(
            "2026-12-02",
            sent[0]["content"]
        )

        # 원문 발췌 및 안내 자료 구역 확인
        self.assertIn(
            "[서류 발췌]",
            sent[-1]["content"]
        )

        self.assertIn(
            "[안내 자료]",
            sent[-1]["content"]
        )

        # 출처 유형 확인
        self.assertEqual(
            r["assistant"]["sources"][0]["kind"],
            "doc"
        )

        # 사용자 질문과 AI 답변이 모두 저장되는지 확인
        self.assertEqual(
            len(db.list_messages(self.doc_id)),
            2
        )

    # 챗봇을 통한 할 일 기한 변경 검사
    def test_tool_call_loop(self):

        os.environ["OPENAI_API_KEY"] = "test"

        task_id = db.list_document_tasks(
            self.doc_id
        )[0]["id"]

        # GPT의 Tool Calling 응답을 가상으로 생성
        call = {
            "id": "c1",
            "type": "function",
            "function": {
                "name": "set_deadline",
                "arguments": json.dumps({
                    "task_id": task_id,
                    "due_date": "2026-12-18"
                })
            }
        }

        # 첫 번째 응답: 도구 호출
        # 두 번째 응답: 사용자에게 처리 결과 안내
        fn = self.fake_llm([
            {
                "content": None,
                "tool_calls": [call]
            },
            {
                "content":
                    "기한을 12월 18일로 바꿨어요."
            }
        ])

        r = chat.run_chat(
            self.doc_id,
            "첫 번째 할 일 기한을 18일로 바꿔줘",
            llm_fn=fn,
            today=TODAY
        )

        # 실제 DB에 날짜 변경이 반영되었는지 확인
        self.assertEqual(
            db.get_task(task_id)["due_date"],
            "2026-12-18"
        )

        self.assertTrue(r["changed"])

        self.assertEqual(
            r["assistant"]["actions"][0]["label"],
            "기한 변경"
        )

        # 도구 실행 결과가 AI에게 전달되는지 확인
        tool_msg = fn.calls["seen"][1][-1]

        self.assertEqual(
            tool_msg["role"],
            "tool"
        )

        self.assertEqual(
            tool_msg["tool_call_id"],
            "c1"
        )

    # 잘못된 도구 호출 인자 처리 검사
    def test_bad_tool_args_reported_not_applied(self):

        os.environ["OPENAI_API_KEY"] = "test"

        # 일부러 잘못된 JSON 형식을 전달
        call = {
            "id": "c1",
            "type": "function",
            "function": {
                "name": "mark_done",
                "arguments": "{broken"
            }
        }

        fn = self.fake_llm([
            {
                "content": None,
                "tool_calls": [call]
            },
            {
                "content": "처리하지 못했어요."
            }
        ])

        r = chat.run_chat(
            self.doc_id,
            "완료 처리해줘",
            llm_fn=fn,
            today=TODAY
        )

        # DB가 변경되지 않았는지 확인
        self.assertFalse(r["changed"])

        self.assertFalse(
            r["assistant"]["actions"][0]["ok"]
        )

    # AI가 무한 반복하여 도구를 호출하는 상황 검사
    def test_infinite_tool_loop_is_capped(self):

        os.environ["OPENAI_API_KEY"] = "test"

        call = {
            "id": "c",
            "type": "function",
            "function": {
                "name": "list_tasks",
                "arguments": "{}"
            }
        }

        # 동일한 도구 호출 응답을 반복 생성
        fn = self.fake_llm([
            {
                "content": None,
                "tool_calls": [call]
            }
        ] * 10)

        r = chat.run_chat(
            self.doc_id,
            "목록",
            llm_fn=fn,
            today=TODAY
        )

        # 최대 허용 호출 횟수에서 종료되는지 확인
        self.assertEqual(
            fn.calls["n"],
            chat.MAX_TOOL_ROUNDS
        )

        self.assertIn(
            "처리하지 못했어요",
            r["assistant"]["content"]
        )

    # OpenAI API 오류 발생 시 대체 기능 검사
    def test_llm_error_falls_back_to_retrieval(self):

        os.environ["OPENAI_API_KEY"] = "test"

        # 가상의 API 인증 오류 발생
        def boom(messages, tools):

            raise llm.LLMError(
                "OpenAI 오류 401: bad key"
            )

        # 3-1차 변경: 오류 상세(상태 코드)는 화면이 아니라 서버 로그에만 남김
        with self.assertLogs("lifedoc", level="WARNING") as logs:
            r = chat.run_chat(
                self.doc_id,
                "이의신청은?",
                llm_fn=boom,
                today=TODAY
            )

        # 서버 로그에는 상태 코드가, 화면 답변에는 남지 않아야 함
        self.assertIn("status=401", "\n".join(logs.output))
        self.assertNotIn("401", r["assistant"]["content"])
        self.assertNotIn("bad key", r["assistant"]["content"])

        # API 오류가 발생해도 검색 결과는 제공하는지 확인
        self.assertIn(
            "이의신청",
            r["assistant"]["content"]
        )

    # OpenAI API 키가 없을 때 검색 모드 검사
    def test_no_key_retrieval_only(self):

        # 3-1차 변경: 'OPENAI_API_KEY' 같은 기술 문구는 화면에 보이지 않고 서버 로그에만 남김
        with self.assertLogs("lifedoc", level="WARNING") as logs:
            r = chat.run_chat(
                self.doc_id,
                "납부 기한이 언제야?",
                today=TODAY
            )

        self.assertNotIn("OPENAI_API_KEY", r["assistant"]["content"])
        self.assertIn("AI 연결 없이", r["assistant"]["content"])
        self.assertIn("category=no_api_key", "\n".join(logs.output))

        self.assertIn(
            "납부",
            r["assistant"]["content"]
        )

        # 질문만 했으므로 할 일은 변경되지 않아야 함
        self.assertFalse(r["changed"])

    # 이전 대화 전달 및 문서 삭제 시 연관 데이터 삭제 검사
    def test_history_is_sent_and_cascade_delete(self):

        os.environ["OPENAI_API_KEY"] = "test"

        fn = self.fake_llm([
            {"content": "첫 답"},
            {"content": "둘째 답"}
        ])

        # 첫 번째 대화 실행
        chat.run_chat(
            self.doc_id,
            "첫 질문 납부",
            llm_fn=fn,
            today=TODAY
        )

        # 두 번째 대화 실행
        chat.run_chat(
            self.doc_id,
            "둘째 질문 납부",
            llm_fn=fn,
            today=TODAY
        )

        # 이전 사용자 질문과 AI 응답이
        # 다음 대화에 함께 전달되는지 확인
        roles = [
            m["role"]
            for m in fn.calls["seen"][1]
        ]

        self.assertEqual(
            roles,
            ["system", "user", "assistant", "user"]
        )

        # 문서 삭제
        db.delete_document(self.doc_id)

        # 관련 대화 기록도 함께 삭제되는지 확인
        self.assertEqual(
            db.list_messages(self.doc_id),
            []
        )

        # 관련 RAG 청크도 함께 삭제되는지 확인
        self.assertEqual(
            db.get_chunks(self.doc_id),
            []
        )


# ==========================================
# 11. 테스트 직접 실행
# ==========================================

# 이 파일을 직접 실행했을 때 자동 테스트 시작
if __name__ == "__main__":
    unittest.main()