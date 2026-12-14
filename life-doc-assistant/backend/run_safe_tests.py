# 안전한 백엔드 테스트 실행기 (실제 .env·data.db를 건드리지 않음)
#
# 사용법 (backend 폴더에서):
#     .venv\Scripts\python.exe run_safe_tests.py        (자세히 보려면 끝에 2)
#
# 1. app을 import하기 '전에' DB_PATH와 KNOWLEDGE_DIR를 별도 임시 폴더로 강제 지정
# 2. 실제 .env 읽기 차단을 테스트가 끝날 때까지 유지 (존재 확인 → 없음, 열기 시도 → 오류)
#    ※ 원본 app/__init__.py는 import 순간 .env를 읽기 때문에, 그냥 unittest를 실행하면 .env를 읽습니다.
# 3. OpenAI 키를 지우고, 전체 실행 동안 외부 네트워크 호출을 차단
#    (각 테스트가 직접 넣는 모의 응답(mock)은 이 차단보다 우선하므로 그대로 동작)
# 4. 실제 data.db와 .env의 stat(크기·수정 시각)이 바뀌면 테스트 실패로 처리 (내용은 읽지 않음)
import builtins
import io
import os
import pathlib
import shutil
import socket
import sys
import tempfile
import unittest
import urllib.error
from unittest import mock

# 이 파일이 있는 backend 폴더를 기준으로 동작 (어느 폴더에서 실행해도 같음)
backend = pathlib.Path(__file__).resolve().parent
verbosity = int(sys.argv[1]) if len(sys.argv) > 1 else 1


def norm(p) -> str:
    """경로 비교용: 절대 경로 + 대소문자 통일 (Windows)"""
    return os.path.normcase(os.path.abspath(os.fspath(p)))


REAL_ENV = norm(backend / ".env")
REAL_DB = norm(backend / "data.db")


def stat_of(p):
    """내용은 읽지 않고 크기·수정 시각만 확인"""
    try:
        s = os.stat(p)
        return (s.st_size, s.st_mtime_ns)
    except FileNotFoundError:
        return None


before = {"data.db": stat_of(REAL_DB), ".env": stat_of(REAL_ENV)}

# ---------- 1. 임시 폴더 강제 지정 (app import 전) ----------
work = tempfile.mkdtemp(prefix="lifedoc-test-")
os.makedirs(os.path.join(work, "knowledge"))
os.environ["DB_PATH"] = os.path.join(work, "runner.db")
os.environ["KNOWLEDGE_DIR"] = os.path.join(work, "knowledge")
os.chdir(work)  # 상대 경로(data.db 등)가 쓰여도 임시 폴더에만 생기도록

# ---------- 3-1. OpenAI 키 비활성화 ----------
for k in ("OPENAI_API_KEY", "OPENAI_BASE_URL", "ALLOWED_ORIGINS"):
    os.environ.pop(k, None)

# ---------- 2. 실제 .env 읽기 차단 (전체 실행 동안 유지) ----------
blocked = []
orig_exists, orig_open = pathlib.Path.exists, io.open


def guarded_exists(self, *a, **k):
    if norm(self) == REAL_ENV:
        blocked.append("exists")
        return False  # .env가 없는 것처럼 처리
    return orig_exists(self, *a, **k)


def guarded_open(file, *a, **k):
    if isinstance(file, (str, bytes, os.PathLike)) and norm(os.fsdecode(file)) == REAL_ENV:
        blocked.append("open")
        raise PermissionError("테스트 중 실제 .env 열기 차단")
    return orig_open(file, *a, **k)


# ---------- 3-2. 외부 네트워크 차단 (전체 실행 동안 유지) ----------
orig_connect, orig_connect_ex = socket.socket.connect, socket.socket.connect_ex


def _is_loopback(address) -> bool:
    host = address[0] if isinstance(address, tuple) else address
    return isinstance(host, str) and (host in ("localhost", "::1") or host.startswith("127."))


def guarded_connect(self, address):
    if self.family in (socket.AF_INET, socket.AF_INET6) and not _is_loopback(address):
        raise OSError(f"테스트 중 외부 네트워크 차단: {address}")
    return orig_connect(self, address)


def guarded_connect_ex(self, address):
    if self.family in (socket.AF_INET, socket.AF_INET6) and not _is_loopback(address):
        raise OSError(f"테스트 중 외부 네트워크 차단: {address}")
    return orig_connect_ex(self, address)


patches = [
    mock.patch.object(pathlib.Path, "exists", guarded_exists),
    mock.patch.object(io, "open", guarded_open),
    mock.patch.object(builtins, "open", guarded_open),
    # 기본값: urlopen은 항상 실패 (각 테스트가 직접 넣는 모의 응답은 이보다 우선함)
    mock.patch("urllib.request.urlopen", side_effect=urllib.error.URLError("테스트 중 외부 네트워크 차단")),
    mock.patch.object(socket.socket, "connect", guarded_connect),
    mock.patch.object(socket.socket, "connect_ex", guarded_connect_ex),
]
for p in patches:
    p.start()

ok = False
try:
    sys.path.insert(0, str(backend))
    import app  # noqa: F401  (.env 로딩은 위 차단 때문에 건너뜀)
    print(f"[runner] 임시 폴더: {work}")
    print(f"[runner] OPENAI_API_KEY 설정됨: {'OPENAI_API_KEY' in os.environ}")

    tests = str(backend / "tests")
    suite = unittest.defaultTestLoader.discover(tests, top_level_dir=tests)
    result = unittest.TextTestRunner(verbosity=verbosity).run(suite)
    ok = result.wasSuccessful()
finally:
    for p in reversed(patches):
        p.stop()
    os.chdir(str(backend))
    shutil.rmtree(work, ignore_errors=True)

# ---------- 4. 실제 파일 stat 비교 (바뀌었으면 실패) ----------
after = {"data.db": stat_of(REAL_DB), ".env": stat_of(REAL_ENV)}
for name in before:
    same = before[name] == after[name]
    print(f"[runner] 실제 {name} stat 동일: {same} ({'있음' if before[name] else '없음'})")
    if not same:
        ok = False
print(f"[runner] .env 접근 차단 기록: {len(blocked)}회 ({', '.join(sorted(set(blocked))) or '없음'})")
print(f"[runner] 최종 결과: {'성공' if ok else '실패'}")
sys.exit(0 if ok else 1)
