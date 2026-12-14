# ==========================================
# 로컬 전용 보안 테스트 (security.py, main.py, run_server.py)
# ==========================================
# - 모든 테스트는 임시 폴더의 DB와 임시 knowledge 폴더만 사용합니다. (실제 data.db 사용 안 함)
# - 외부 네트워크(OpenAI 포함) 호출은 막아 둡니다. OPENAI_API_KEY도 지웁니다.
# - FastAPI TestClient는 실제 서버를 띄우지 않고 앱을 직접 호출합니다.
#   (httpx 필요: requirements-dev.txt)

import hashlib
import importlib.util
import os
import runpy
import sqlite3
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient  # noqa: E402

from app import db, security  # noqa: E402
from app import main  # noqa: E402
from app import document_search as rag  # noqa: E402

# 샘플 서류 (분석·챗봇 기능이 보안 장치를 거쳐도 그대로 동작하는지 확인용)
SAMPLE = (ROOT / "samples" / "health_insurance_notice.txt").read_text(encoding="utf-8")

# 우리 화면 주소 (요청 헤더에 넣어 '정상 화면에서 보낸 요청'을 흉내 냄)
GOOD_ORIGIN = "http://localhost:5173"


def isolate(test: unittest.TestCase) -> str:
    """환경변수를 테스트 뒤에 원래대로 되돌리고, 외부 네트워크를 막고, 임시 DB·knowledge 폴더를 만듭니다."""
    env_patch = mock.patch.dict(os.environ)
    env_patch.start()
    test.addCleanup(env_patch.stop)

    net_patch = mock.patch(
        "urllib.request.urlopen",
        side_effect=urllib.error.URLError("테스트 중 외부 네트워크 차단"),
    )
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
    return tmp.name


def sha256(path: str) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def local_client(**kwargs) -> TestClient:
    """이 컴퓨터(127.0.0.1)에서 접속한 것처럼 동작하는 테스트 클라이언트"""
    return TestClient(main.app, base_url="http://127.0.0.1:8000", client=("127.0.0.1", 50000), **kwargs)


# ==========================================
# 1. 접속 주소 판단 (is_local_request)
# ==========================================

class LocalRequestTest(unittest.TestCase):

    def ok(self, client, **headers):
        headers.setdefault("host", "127.0.0.1:8000")
        return security.is_local_request(client, headers)

    def test_loopback_clients_allowed(self):
        for c in ("127.0.0.1", "127.8.9.10", "::1", "::ffff:127.0.0.1"):
            self.assertTrue(self.ok(c), c)

    def test_non_loopback_clients_rejected(self):
        for c in ("192.168.0.10", "10.0.0.1", "8.8.8.8", "::ffff:192.168.0.10", "0.0.0.0", "testclient", "", None):
            self.assertFalse(self.ok(c), c)

    def test_forged_forwarded_header_cannot_make_remote_local(self):
        # 다른 컴퓨터가 'X-Forwarded-For: 127.0.0.1'로 꾸며도 실제 연결 주소가 외부면 거절
        self.assertFalse(self.ok("192.168.0.10", **{"x-forwarded-for": "127.0.0.1", "x-forwarded-host": "localhost"}))

    def test_forwarded_headers_pointing_outside_rejected(self):
        self.assertFalse(self.ok("127.0.0.1", **{"x-forwarded-for": "8.8.8.8"}))
        self.assertFalse(self.ok("127.0.0.1", **{"x-forwarded-for": "127.0.0.1, 8.8.8.8"}))
        self.assertFalse(self.ok("127.0.0.1", **{"x-forwarded-for": "not-an-ip"}))
        self.assertFalse(self.ok("127.0.0.1", **{"x-forwarded-host": "evil.com"}))
        self.assertTrue(self.ok("127.0.0.1", **{"x-forwarded-for": "::1", "x-forwarded-host": "localhost:5173"}))

    def test_host_header_must_be_local(self):
        for h in ("localhost:8000", "127.0.0.1:8000", "[::1]:8000", "LOCALHOST"):
            self.assertTrue(self.ok("127.0.0.1", host=h), h)
        for h in ("evil.com", "localhost.evil.com", "192.168.0.10:8000", "localhost:abc", ""):
            self.assertFalse(self.ok("127.0.0.1", host=h), h)
        self.assertFalse(security.is_local_request("127.0.0.1", {}))

    def test_cross_site_fetch_rejected(self):
        self.assertFalse(self.ok("127.0.0.1", **{"sec-fetch-site": "cross-site"}))
        self.assertTrue(self.ok("127.0.0.1", **{"sec-fetch-site": "same-origin"}))


# ==========================================
# 2. Origin 검사 (프로토콜·호스트·포트 정확히 비교)
# ==========================================

class OriginTest(unittest.TestCase):

    def setUp(self):
        isolate(self)

    def test_allowed_origins_are_exactly_two(self):
        self.assertEqual(security.ALLOWED_ORIGINS, {"http://localhost:5173", "http://127.0.0.1:5173"})

    def test_exact_match_only(self):
        for o in ("http://localhost:5173", "http://127.0.0.1:5173", "HTTP://LOCALHOST:5173", "http://localhost:5173/a?b"):
            self.assertTrue(security.is_allowed_origin(o), o)
        for o in ("https://localhost:5173", "http://localhost:5174", "http://localhost", "http://localhost:8000",
                  "http://[::1]:5173", "http://evil.com:5173", "http://localhost:5173@evil.com",
                  "http://user@localhost:5173", "null", "NULL", "file:///c:/a.html", "ws://localhost:5173",
                  "http://localhost:abc", ""):
            self.assertFalse(security.is_allowed_origin(o), o)

    def test_env_cannot_widen_allowed_origins(self):
        # .env에 ALLOWED_ORIGINS를 적어도 무시됨 (설정으로 다른 사이트를 허용할 수 없음)
        os.environ["ALLOWED_ORIGINS"] = "http://evil.com,http://localhost:3000"
        self.assertFalse(security.is_allowed_origin("http://evil.com"))
        self.assertFalse(security.is_allowed_origin("http://localhost:3000"))

    def test_get_checks_origin_and_referer_when_present(self):
        f = security.is_request_origin_allowed
        self.assertTrue(f("GET", "/api/documents", None, None))
        self.assertTrue(f("GET", "/api/documents", GOOD_ORIGIN, None))
        self.assertTrue(f("GET", "/api/documents", None, "http://127.0.0.1:5173/"))
        self.assertFalse(f("GET", "/api/documents", "http://localhost:5174", None))
        self.assertFalse(f("GET", "/api/documents", None, "http://evil.com/page"))
        self.assertFalse(f("GET", "/api/documents", "null", None))
        # Origin은 맞지만 Referer가 다른 곳이면 거절
        self.assertFalse(f("GET", "/api/documents", GOOD_ORIGIN, "https://localhost:5173/"))

    def test_unsafe_methods_need_allowed_origin_or_referer(self):
        f = security.is_request_origin_allowed
        for m in ("POST", "PUT", "PATCH", "DELETE"):
            self.assertFalse(f(m, "/api/documents", None, None), m)
            self.assertFalse(f(m, "/api/documents", "null", None), m)
            self.assertFalse(f(m, "/api/documents", "http://localhost:8000", None), m)
            self.assertTrue(f(m, "/api/documents", GOOD_ORIGIN, None), m)
            self.assertTrue(f(m, "/api/documents", None, "http://localhost:5173/x"), m)


# ==========================================
# 3. 미들웨어가 실제 API에 적용되는지 (임시 DB)
# ==========================================

class MiddlewareTest(unittest.TestCase):

    def setUp(self):
        isolate(self)
        self.client = local_client()
        self.client.__enter__()  # 서버 시작 처리(lifespan) 실행 → 임시 DB 초기화
        self.addCleanup(self.client.__exit__, None, None, None)

    def test_local_request_ok(self):
        r = self.client.get("/api/health")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["status"], "ok")

    def test_remote_client_rejected_even_with_forged_headers(self):
        remote = TestClient(main.app, base_url="http://127.0.0.1:8000", client=("192.168.0.10", 50000))
        r = remote.get("/api/health", headers={"x-forwarded-for": "127.0.0.1", "origin": GOOD_ORIGIN})
        self.assertEqual(r.status_code, 403)
        # TestClient 기본 주소('testclient')도 IP가 아니므로 거절
        self.assertEqual(TestClient(main.app).get("/api/health").status_code, 403)

    def test_bad_headers_rejected(self):
        cases = [
            {"host": "evil.com"},
            {"host": "192.168.0.10:8000"},
            {"x-forwarded-for": "8.8.8.8"},
            {"x-forwarded-host": "evil.com"},
            {"origin": "http://localhost:5174"},
            {"origin": "https://localhost:5173"},
            {"origin": "null"},
            {"referer": "http://evil.com/"},
            {"sec-fetch-site": "cross-site"},
        ]
        for h in cases:
            self.assertEqual(self.client.get("/api/documents", headers=h).status_code, 403, h)
        # API 문서 화면 등 /api 밖의 경로에도 같은 제한이 걸림
        self.assertEqual(self.client.get("/docs", headers={"host": "evil.com"}).status_code, 403)

    def test_unsafe_request_without_origin_rejected_and_nothing_saved(self):
        r = self.client.post("/api/documents", data={"text": SAMPLE})
        self.assertEqual(r.status_code, 403)
        self.assertEqual(db.list_documents(), [])

    def test_bad_origin_cannot_modify(self):
        doc = self.client.post("/api/documents", data={"text": SAMPLE}, headers={"origin": GOOD_ORIGIN}).json()
        task = doc["tasks"][0]
        bad = {"origin": "http://evil.com"}
        self.assertEqual(self.client.patch(f"/api/tasks/{task['id']}", json={"done": True}, headers=bad).status_code, 403)
        self.assertEqual(self.client.delete(f"/api/documents/{doc['id']}", headers=bad).status_code, 403)
        self.assertEqual(self.client.post(f"/api/documents/{doc['id']}/chat", json={"message": "기한?"},
                                          headers=bad).status_code, 403)
        self.assertEqual(self.client.delete(f"/api/documents/{doc['id']}/messages", headers=bad).status_code, 403)
        # 아무것도 바뀌지 않았는지 확인
        self.assertFalse(db.get_task(task["id"])["done"])
        self.assertIsNotNone(db.get_document(doc["id"]))
        self.assertEqual(db.list_messages(doc["id"]), [])

    def test_all_features_work_through_guard(self):
        """서류 분석 → 목록 → 상세(D-day) → 챗봇(RAG) → 대화 기록 → 체크리스트 → 삭제가 그대로 동작"""
        h = {"origin": GOOD_ORIGIN}
        # Vite 프록시를 거친 요청처럼 전달 헤더를 붙여도 정상 동작
        h_proxy = {**h, "x-forwarded-for": "127.0.0.1", "x-forwarded-host": "localhost:5173"}
        r = self.client.post("/api/documents", data={"text": SAMPLE}, headers=h_proxy)
        self.assertEqual(r.status_code, 201, r.text)
        doc = r.json()
        self.assertTrue(doc["tasks"])
        self.assertIn("days_left", doc["tasks"][0])

        docs = self.client.get("/api/documents").json()
        self.assertEqual([d["id"] for d in docs], [doc["id"]])
        self.assertIn("next_due_days_left", docs[0])
        self.assertEqual(self.client.get(f"/api/documents/{doc['id']}").status_code, 200)

        # 키가 없으므로 원문 검색 결과만 보여 주는 폴백 답변 (외부 호출 없음)
        chat = self.client.post(f"/api/documents/{doc['id']}/chat", json={"message": "납부 기한이 언제야?"}, headers=h)
        self.assertEqual(chat.status_code, 200, chat.text)
        self.assertEqual(len(self.client.get(f"/api/documents/{doc['id']}/messages").json()), 2)
        self.assertEqual(self.client.delete(f"/api/documents/{doc['id']}/messages", headers=h).status_code, 204)

        task = self.client.get("/api/tasks").json()[0]
        p = self.client.patch(f"/api/tasks/{task['id']}", json={"done": True, "due_date": "2027-01-31"}, headers=h)
        self.assertEqual(p.status_code, 200)
        self.assertTrue(p.json()["done"])
        self.assertEqual(self.client.patch(f"/api/tasks/{task['id']}", json={"due_date": "31-01-2027"},
                                           headers=h).status_code, 400)

        self.assertEqual(self.client.delete(f"/api/documents/{doc['id']}", headers=h).status_code, 204)
        self.assertEqual(self.client.get("/api/documents").json(), [])

    def test_no_login_routes_or_toggle(self):
        # 로그인 기능과 ON/OFF 설정이 없는지 확인
        paths = {getattr(r, "path", "") for r in main.app.routes}
        self.assertFalse([p for p in paths if p.startswith("/api/auth")])
        self.assertEqual(self.client.get("/api/auth/me").status_code, 404)
        for name in ("auth", "user_data", "settings", "local_data", "data_scope"):
            self.assertIsNone(importlib.util.find_spec(f"app.{name}"), name)


# ==========================================
# 4. 회원 데이터 DB 차단
# ==========================================

class MemberDbTest(unittest.TestCase):

    def setUp(self):
        self.tmp = isolate(self)
        self.path = os.environ["DB_PATH"]

    def make_db(self, *sql: str) -> str:
        """임시 DB를 만들고 SQL을 실행한 뒤 해시를 돌려줌"""
        c = sqlite3.connect(self.path)
        for s in sql:
            c.execute(s)
        c.commit()
        c.close()
        return sha256(self.path)

    def assert_member(self, *sql: str):
        before = self.make_db(*sql)
        with self.assertRaises(security.MemberDataError):
            security.ensure_no_member_data(self.path)
        # 검사만 하고 DB는 1바이트도 바꾸지 않음
        self.assertEqual(sha256(self.path), before)

    def test_legacy_db_allowed_and_unchanged(self):
        db.init_db()  # 원본(로그인 이전) 구조
        before, mtime = sha256(self.path), os.stat(self.path).st_mtime_ns
        self.assertEqual(security.find_member_data_markers(self.path), [])
        security.ensure_no_member_data(self.path)
        self.assertEqual(sha256(self.path), before)
        self.assertEqual(os.stat(self.path).st_mtime_ns, mtime)

    def test_missing_file_allowed_and_not_created(self):
        self.assertEqual(security.find_member_data_markers(self.path), [])
        self.assertFalse(os.path.exists(self.path))

    def test_full_member_db_rejected(self):
        self.assert_member(
            "CREATE TABLE users (id INTEGER PRIMARY KEY, email TEXT)",
            "CREATE TABLE sessions (token_hash TEXT PRIMARY KEY, user_id INTEGER REFERENCES users(id))",
            "CREATE TABLE documents (id INTEGER PRIMARY KEY, user_id INTEGER REFERENCES users(id))",
            "CREATE INDEX idx_documents_user ON documents(user_id)",
        )

    def test_case_insensitive_names(self):
        self.assert_member("CREATE TABLE USERS (id INTEGER PRIMARY KEY)")

    def test_case_insensitive_sessions(self):
        self.assert_member("CREATE TABLE Sessions (token TEXT)")

    def test_case_insensitive_column(self):
        self.assert_member("CREATE TABLE documents (id INTEGER PRIMARY KEY, User_ID INTEGER)")

    def test_incomplete_only_user_id_on_other_table(self):
        # 마이그레이션이 중간에 멈춘 듯한 불완전한 구조도 차단
        self.assert_member("CREATE TABLE tasks (id INTEGER PRIMARY KEY, user_id INTEGER)")

    def test_incomplete_only_foreign_key_to_users(self):
        self.assert_member("CREATE TABLE documents (id INTEGER PRIMARY KEY, owner INTEGER REFERENCES Users(id))")

    def test_incomplete_only_member_index(self):
        self.assert_member("CREATE TABLE documents (id INTEGER PRIMARY KEY, owner INTEGER)",
                           "CREATE INDEX IDX_DOCUMENTS_USER ON documents(owner)")

    def test_view_named_users(self):
        self.assert_member("CREATE TABLE t (id INTEGER)", "CREATE VIEW users AS SELECT id FROM t")

    def test_corrupt_file_rejected(self):
        Path(self.path).write_bytes(b"this is not a sqlite database" * 100)
        before = sha256(self.path)
        with self.assertRaises(security.MemberDataError):
            security.ensure_no_member_data(self.path)
        self.assertEqual(sha256(self.path), before)

    def test_directory_path_rejected(self):
        with self.assertRaises(security.MemberDataError):
            security.ensure_no_member_data(self.tmp)

    def test_server_start_stops_before_init_and_indexing(self):
        """회원 DB면 서버가 시작되지 않고, DB 초기화·안내 문서 색인도 실행되지 않음"""
        Path(os.environ["KNOWLEDGE_DIR"], "a.txt").write_text("제목: 안내\n---\n본문 내용입니다.", encoding="utf-8")
        before = self.make_db("CREATE TABLE users (id INTEGER PRIMARY KEY)")
        with mock.patch.object(db, "init_db", wraps=db.init_db) as init_db, \
                mock.patch.object(rag, "index_knowledge", wraps=rag.index_knowledge) as index_knowledge:
            with self.assertRaises(security.MemberDataError):
                with local_client():
                    pass
            init_db.assert_not_called()
            index_knowledge.assert_not_called()
        self.assertEqual(sha256(self.path), before)

    def test_check_runs_first_on_normal_start(self):
        """정상 DB에서는 검사 → DB 초기화 → 안내 문서 색인 순서로 실행"""
        order = []
        with mock.patch.object(security, "ensure_no_member_data",
                               side_effect=lambda p: order.append("check")), \
                mock.patch.object(db, "init_db", side_effect=lambda: order.append("init_db")), \
                mock.patch.object(rag, "index_knowledge", side_effect=lambda: order.append("index")):
            with local_client():
                pass
        self.assertEqual(order, ["check", "init_db", "index"])


# ==========================================
# 5. 서버 실행 설정 (run_server.py)
# ==========================================

class RunServerTest(unittest.TestCase):

    def test_binds_localhost_without_proxy_headers(self):
        # 실제로 서버를 띄우지 않도록 uvicorn.run을 가짜로 바꿔서 전달된 설정만 확인
        with mock.patch("uvicorn.run") as run:
            runpy.run_path(str(ROOT / "run_server.py"), run_name="__main__")
        kwargs = run.call_args.kwargs
        self.assertEqual(run.call_args.args[0], "app.main:app")
        self.assertEqual(kwargs["host"], "127.0.0.1")
        self.assertEqual(kwargs["port"], 8000)
        self.assertIs(kwargs["proxy_headers"], False)


if __name__ == "__main__":
    unittest.main()
