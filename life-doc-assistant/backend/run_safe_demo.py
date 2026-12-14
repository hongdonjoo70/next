# 브라우저 확인용 안전 실행 스크립트 (임시 DB + OpenAI 꺼짐 + 실제 .env 안 읽음)
#
# 사용법 (backend 폴더에서):
#     .venv\Scripts\python.exe run_safe_demo.py
# 종료: Ctrl + C  → 임시 DB 폴더는 자동으로 삭제됩니다.
#
# 평소 실행(run_server.py)과 다른 점
#  - 실제 data.db 대신 임시 폴더의 새 DB를 사용 (실제 서류 데이터를 보지도, 바꾸지도 않음)
#  - 실제 .env를 읽지 않음 → OpenAI 키가 없는 상태로 동작
#    (분석은 규칙 기반, 챗봇은 원문 검색 결과만 보여 줌)
#  - 외부 네트워크 차단 (OpenAI로 요청이 나가지 않음)
#    · urllib의 urlopen 호출은 항상 실패 처리
#    · 소켓 연결은 이 컴퓨터(127.x.x.x, ::1, localhost) 주소로만 허용
#  - 안내 지식 문서(backend/knowledge)는 읽기만 하고, 색인은 임시 DB에 저장
#  - 코드 자동 재시작(reload)은 끔 (재시작용 새 프로세스가 .env를 읽을 수 있기 때문)
# 보안 설정은 run_server.py와 같음: 127.0.0.1:8000, proxy_headers 끔
import io
import builtins
import os
import pathlib
import shutil
import socket
import sys
import tempfile
import urllib.error
from unittest import mock

backend = pathlib.Path(__file__).resolve().parent


def norm(p) -> str:
    """경로 비교용: 절대 경로 + 대소문자 통일 (Windows)"""
    return os.path.normcase(os.path.abspath(os.fspath(p)))


REAL_ENV = norm(backend / ".env")

# ---------- 임시 DB 지정 (app import 전) ----------
work = tempfile.mkdtemp(prefix="lifedoc-demo-")
os.environ["DB_PATH"] = os.path.join(work, "demo.db")
os.environ.pop("KNOWLEDGE_DIR", None)  # 기본 안내 문서 폴더(backend/knowledge)를 읽기만 함

# ---------- OpenAI 끄기 ----------
# 빈 값으로 '설정'해 두면 혹시 .env를 읽더라도 덮어쓰지 않으므로 키가 들어오지 않음
os.environ["OPENAI_API_KEY"] = ""
# 혹시 요청이 만들어져도 이 컴퓨터의 닫힌 포트로 가서 바로 실패하도록 (이중 안전장치)
os.environ["OPENAI_BASE_URL"] = "http://127.0.0.1:9/v1"
os.environ.pop("ALLOWED_ORIGINS", None)

# ---------- 실제 .env 읽기 차단 ----------
orig_exists, orig_open = pathlib.Path.exists, io.open
blocked = []  # .env 접근 시도 기록 (확인용)


def guarded_exists(self, *a, **k):
    if norm(self) == REAL_ENV:
        blocked.append("exists")
        return False  # .env가 없는 것처럼 처리
    return orig_exists(self, *a, **k)


def guarded_open(file, *a, **k):
    if isinstance(file, (str, bytes, os.PathLike)) and norm(os.fsdecode(file)) == REAL_ENV:
        blocked.append("open")
        raise PermissionError("안전 실행 중 실제 .env 열기 차단")
    return orig_open(file, *a, **k)


# ---------- 외부 네트워크 차단 (소켓 연결은 이 컴퓨터 주소로만) ----------
orig_connect, orig_connect_ex = socket.socket.connect, socket.socket.connect_ex


def _is_loopback(address) -> bool:
    host = address[0] if isinstance(address, tuple) else address
    return isinstance(host, str) and (host in ("localhost", "::1") or host.startswith("127."))


def guarded_connect(self, address):
    if self.family in (socket.AF_INET, socket.AF_INET6) and not _is_loopback(address):
        raise OSError(f"안전 실행 중 외부 네트워크 차단: {address}")
    return orig_connect(self, address)


def guarded_connect_ex(self, address):
    if self.family in (socket.AF_INET, socket.AF_INET6) and not _is_loopback(address):
        raise OSError(f"안전 실행 중 외부 네트워크 차단: {address}")
    return orig_connect_ex(self, address)


patches = [
    mock.patch.object(pathlib.Path, "exists", guarded_exists),
    mock.patch.object(io, "open", guarded_open),
    mock.patch.object(builtins, "open", guarded_open),
    # OpenAI 등 외부 호출은 항상 실패 → 프로그램이 규칙 기반 분석·원문 검색으로 대신 동작
    mock.patch("urllib.request.urlopen", side_effect=urllib.error.URLError("안전 실행 중 외부 네트워크 차단")),
    mock.patch.object(socket.socket, "connect", guarded_connect),
    mock.patch.object(socket.socket, "connect_ex", guarded_connect_ex),
]

if __name__ == "__main__":
    import uvicorn

    for p in patches:
        p.start()
    try:
        sys.path.insert(0, str(backend))
        from app.main import app

        print(f"[안전 실행] 임시 DB: {os.environ['DB_PATH']}")
        print("[안전 실행] OpenAI 꺼짐 / 실제 .env 안 읽음 / 외부 네트워크 차단")
        print("[안전 실행] 브라우저: 프론트엔드 실행 후 http://localhost:5173  (종료: Ctrl + C)")
        uvicorn.run(app, host="127.0.0.1", port=8000, proxy_headers=False)
    finally:
        for p in reversed(patches):
            p.stop()
        shutil.rmtree(work, ignore_errors=True)
        print("[안전 실행] 임시 DB 폴더를 삭제했습니다.")
