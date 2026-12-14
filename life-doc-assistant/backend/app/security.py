"""이 컴퓨터(127.0.0.1)에서만 쓰기 위한 기본 보안 장치.

로그인 기능이 없으므로 서버에 접속할 수 있는 사람은 누구나 모든 서류를 볼 수 있습니다.
그래서 아래 세 가지로 '이 컴퓨터에서, 우리 화면(Vite 5173 포트)을 통해서만' 쓰도록 제한합니다.

1. 로컬 접속 제한: 다른 컴퓨터에서 온 요청은 403으로 거절
2. Origin 검사: 우리 화면이 아닌 곳(다른 웹사이트, 다른 포트)에서 보낸 요청을 403으로 거절
3. 회원 데이터 DB 차단: 예전 로그인 버전에서 쓰던(회원별 서류가 들어 있는) DB를
   로그인 없는 이 서버가 실수로 열어서 모든 회원의 서류를 보여 주는 일을 막음

※ X-Forwarded-For 같은 '프록시 전달 헤더'는 누구나 꾸며 보낼 수 있으므로
   허용 근거로 절대 쓰지 않습니다. 실제 연결 주소(소켓 주소)를 기준으로 판단하고,
   전달 헤더는 '다른 컴퓨터를 가리키면 추가로 거절'하는 데에만 씁니다.
   (서버도 proxy_headers를 꺼서 실행해야 합니다 → backend/run_server.py)
"""
import ipaddress
import sqlite3
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import Request
from fastapi.responses import JSONResponse

# ==========================================
# 공통: 주소가 '이 컴퓨터'인지 판단하는 함수
# ==========================================

# 이 컴퓨터를 가리키는 호스트 이름 (Host 헤더 검사용)
LOCAL_HOSTNAMES = {"localhost", "127.0.0.1", "::1"}

# 요청을 보내도 되는 화면 주소 (프로토콜 + 호스트 + 포트까지 정확히 일치해야 함)
# - 설정으로 바꿀 수 없게 고정합니다. (설정 실수로 다른 사이트·포트를 허용하는 일 방지)
ALLOWED_ORIGINS = frozenset({
    "http://localhost:5173",
    "http://127.0.0.1:5173",
})


def _is_loopback_ip(value: str | None) -> bool:
    """'127.0.0.1', '::1', '::ffff:127.0.0.1'처럼 이 컴퓨터 자신을 뜻하는 IP인지 확인합니다."""
    try:
        ip = ipaddress.ip_address((value or "").strip())
    except ValueError:
        # IP 형식이 아니면(예: 'testclient', 빈 값) 이 컴퓨터로 인정하지 않음
        return False
    # IPv6 안에 IPv4를 담은 형식(::ffff:127.0.0.1)은 안쪽 IPv4로 다시 판단
    mapped = getattr(ip, "ipv4_mapped", None)
    if mapped is not None:
        ip = mapped
    return ip.is_loopback


def _host_header_name(value: str | None) -> str | None:
    """Host 헤더 'localhost:8000', '[::1]:8000' → 호스트 이름만 (소문자)"""
    if not value:
        return None
    try:
        parts = urlsplit(f"//{value.strip()}")
        parts.port  # 포트가 숫자가 아니면 여기서 ValueError
        return (parts.hostname or "").lower() or None
    except ValueError:
        # 형식이 깨져 있으면 판단 불가 → 이 컴퓨터로 인정하지 않음
        return None


def origin_of(url: str | None) -> str | None:
    """주소에서 '프로토콜://호스트:포트'만 뽑아냅니다. 형식이 이상하면 None.

    예) 'http://localhost:5173/어떤/경로?x=1' → 'http://localhost:5173'
        'HTTP://LOCALHOST:5173'              → 'http://localhost:5173'
        'http://localhost:5173@evil.com/'     → None (사용자 정보가 섞인 속임수 주소)
    """
    if not url:
        return None
    try:
        parts = urlsplit(url.strip())
        port = parts.port  # 포트가 숫자가 아니면 ValueError
    except ValueError:
        return None
    # 'http'·'https'가 아니거나, 호스트가 없거나, 'user@host' 같은 속임수가 있으면 거절
    if parts.scheme.lower() not in ("http", "https") or not parts.hostname:
        return None
    if parts.username is not None or parts.password is not None:
        return None
    host = parts.hostname.lower()
    if ":" in host:
        host = f"[{host}]"  # IPv6 주소는 대괄호로 감싸서 표기
    return f"{parts.scheme.lower()}://{host}" + (f":{port}" if port is not None else "")


def is_allowed_origin(value: str | None) -> bool:
    """Origin 또는 Referer 값이 허용된 화면 주소(프로토콜·호스트·포트 모두 일치)인지 확인합니다."""
    if value is None or value.strip().lower() == "null":
        # 'null'은 sandbox iframe, 로컬 파일 등 출처를 숨긴 요청 → 거절
        return False
    return origin_of(value) in ALLOWED_ORIGINS


# ==========================================
# 1. 로컬 접속 제한
# ==========================================
# 아래 정보 중 하나라도 '다른 컴퓨터'를 가리키면 거절합니다.
#  - 실제로 연결한 주소(소켓)    : 반드시 127.0.0.1 또는 ::1 이어야 함  ← 가장 중요한 기준
#  - Host 헤더                   : localhost / 127.0.0.1 / ::1 이어야 함 (DNS 리바인딩 공격 방지)
#  - X-Forwarded-For / -Host     : 있으면 '추가로' 확인만 함 (이 헤더만 보고 허용하는 일은 없음)
#  - Sec-Fetch-Site: cross-site  : 다른 웹사이트에서 보낸 요청이면 거절

def is_local_request(client_host: str | None, headers) -> bool:
    """이 요청이 이 컴퓨터에서 온 것인지 판단합니다. headers는 대소문자 무시 dict."""
    # 실제 연결 주소가 이 컴퓨터가 아니면 헤더 내용과 상관없이 무조건 거절
    if not _is_loopback_ip(client_host):
        return False
    # Host 헤더가 없거나 다른 이름이면 거절
    if _host_header_name(headers.get("host")) not in LOCAL_HOSTNAMES:
        return False
    # 프록시 전달 헤더가 있다면, 적힌 주소도 모두 이 컴퓨터여야 함 (추가 거절 조건일 뿐)
    xff = headers.get("x-forwarded-for")
    if xff is not None and not all(_is_loopback_ip(ip) for ip in xff.split(",")):
        return False
    xfh = headers.get("x-forwarded-host")
    if xfh is not None and not all(_host_header_name(h) in LOCAL_HOSTNAMES for h in xfh.split(",")):
        return False
    # 브라우저가 '다른 사이트에서 보낸 요청'이라고 표시했으면 거절
    if (headers.get("sec-fetch-site") or "").strip().lower() == "cross-site":
        return False
    return True


# ==========================================
# 2. Origin 검사 (CSRF 방어)
# ==========================================

# 데이터를 바꾸는 요청 방식
_UNSAFE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


def is_request_origin_allowed(method: str, path: str, origin: str | None, referer: str | None) -> bool:
    """요청을 보낸 화면이 우리 화면(허용 Origin)인지 판단합니다.

    - 모든 요청(GET 포함): Origin이나 Referer가 '있다면' 허용 주소여야 함
      (다른 포트·다른 프로토콜·'null'이면 거절)
    - 데이터를 바꾸는 /api 요청(POST/PUT/PATCH/DELETE): Origin 또는 Referer 중
      하나는 반드시 있어야 함. 둘 다 없으면 출처를 알 수 없으므로 거절
    """
    if origin is not None and not is_allowed_origin(origin):
        return False
    if referer is not None and not is_allowed_origin(referer):
        return False
    if method.upper() in _UNSAFE_METHODS and path.startswith("/api"):
        return origin is not None or referer is not None
    return True


# ==========================================
# 1 + 2를 한 번에 적용하는 미들웨어
# ==========================================

async def local_guard(request: Request, call_next):
    """[미들웨어] 모든 요청에 대해 로컬 접속 여부와 Origin을 먼저 확인합니다. 실패하면 403."""
    client_host = request.client.host if request.client else None
    if not is_local_request(client_host, request.headers):
        return JSONResponse(
            {"detail": "이 서비스는 이 컴퓨터(localhost)에서만 사용할 수 있습니다"},
            status_code=403,
        )
    if not is_request_origin_allowed(
        request.method, request.url.path,
        request.headers.get("origin"), request.headers.get("referer"),
    ):
        return JSONResponse({"detail": "허용되지 않은 출처의 요청입니다"}, status_code=403)
    return await call_next(request)


# ==========================================
# 3. 회원 데이터가 든 DB 열기 방지
# ==========================================

class MemberDataError(RuntimeError):
    """로그인 버전에서 쓰던 DB(회원별 데이터 포함)이거나, 구조를 확인할 수 없는 DB일 때 내는 오류"""


# 회원 기능에서만 쓰던 이름들 (SQLite는 이름의 대소문자를 구분하지 않으므로 소문자로 비교)
_MEMBER_TABLES = {"users", "sessions"}
_MEMBER_COLUMNS = {"user_id"}
_MEMBER_INDEXES = {"idx_sessions_user", "idx_documents_user"}


def _quote(name: str) -> str:
    """PRAGMA에 테이블 이름을 안전하게 넣기 위해 큰따옴표로 감쌉니다."""
    return '"' + name.replace('"', '""') + '"'


def find_member_data_markers(db_path: str) -> list[str]:
    """DB 파일에 회원 기능의 흔적이 '하나라도' 있는지 찾습니다.

    완성된 회원 DB뿐 아니라, 마이그레이션이 중간에 멈춘 불완전한 DB도 잡아내기 위해
    아래 흔적 중 하나만 있어도 회원 DB로 봅니다. (대소문자 구분 없음)
      - users / sessions 이름의 테이블·뷰·인덱스·트리거
      - 어느 테이블이든 user_id 칸
      - 어느 테이블이든 users / sessions를 가리키는 외래 키
      - 회원 기능용 인덱스 이름 (idx_sessions_user, idx_documents_user)

    - 읽기 전용(mode=ro)으로 열어서 '구조'만 확인합니다. 서류 내용은 읽지 않고, 아무것도 바꾸지 않습니다.
    - 파일이 아직 없으면(처음 실행) 흔적도 없으므로 빈 목록을 돌려줍니다.
    - 파일이 깨져서 구조를 읽을 수 없으면 안전을 위해 MemberDataError를 냅니다.
    """
    if db_path == ":memory:":
        return []
    path = Path(db_path)
    if not path.exists():
        return []
    if not path.is_file():
        raise MemberDataError(f"DB_PATH({db_path})가 파일이 아닙니다")

    # 파일 경로를 'file:///...?mode=ro' 형식으로 바꿔서 읽기 전용으로 엶 (파일을 새로 만들지도 않음)
    uri = path.resolve().as_uri() + "?mode=ro"
    markers: list[str] = []
    try:
        c = sqlite3.connect(uri, uri=True)
        try:
            objects = c.execute("SELECT type, name, tbl_name FROM sqlite_master").fetchall()
            tables = []
            for obj_type, name, tbl_name in objects:
                lname, ltbl = (name or "").lower(), (tbl_name or "").lower()
                if lname in _MEMBER_TABLES or lname in _MEMBER_INDEXES:
                    markers.append(f"{obj_type} '{name}'")
                elif ltbl in _MEMBER_TABLES:
                    markers.append(f"{obj_type} '{name}' ({tbl_name} 테이블용)")
                if obj_type in ("table", "view"):
                    tables.append(name)
            for table in tables:
                # 칸(컬럼) 이름에 user_id가 있는지 (대소문자 무시)
                for col in c.execute(f"PRAGMA table_info({_quote(table)})"):
                    if str(col[1]).lower() in _MEMBER_COLUMNS:
                        markers.append(f"'{table}.{col[1]}' 칸")
                # users/sessions 테이블을 가리키는 외래 키가 있는지
                for fk in c.execute(f"PRAGMA foreign_key_list({_quote(table)})"):
                    if str(fk[2]).lower() in _MEMBER_TABLES:
                        markers.append(f"'{table}' → '{fk[2]}' 외래 키")
        finally:
            c.close()
    except sqlite3.DatabaseError as e:
        # 깨진 파일, SQLite가 아닌 파일 등: 회원 DB가 아니라고 확신할 수 없으므로 멈춤
        raise MemberDataError(f"DB_PATH({db_path})의 구조를 확인할 수 없어 시작을 멈춥니다: {e}") from e
    # 같은 흔적이 두 번 잡혀도 한 번만 보여 줌 (순서 유지)
    return list(dict.fromkeys(markers))


def ensure_no_member_data(db_path: str) -> None:
    """회원 데이터가 든 DB라면 서버 시작을 멈춥니다. (DB는 전혀 바꾸지 않음)

    반드시 DB 초기화(db.init_db)와 안내 문서 색인(rag.index_knowledge)보다 '먼저' 호출해야 합니다.
    두 작업 모두 DB에 쓰기를 하기 때문입니다.
    """
    markers = find_member_data_markers(db_path)
    if markers:
        raise MemberDataError(
            f"DB_PATH({db_path})는 로그인 기능이 있던 버전의 DB입니다 (발견: {', '.join(markers)}). "
            "로그인 없는 이 서버에서 열면 여러 회원의 서류가 한 화면에 모두 보이게 되므로 시작을 멈춥니다. "
            "DB는 바꾸지 않았습니다. 다른 DB_PATH를 지정해 주세요."
        )
