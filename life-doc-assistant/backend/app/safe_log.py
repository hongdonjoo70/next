"""서버 로그 기록 도우미 (3-1차)

원칙
- 기술적인 오류는 사용자 화면이 아니라 서버 로그에만 남깁니다.
- 로그에는 '오류 종류'와 'HTTP 상태 코드', 미리 정한 '분류 이름'만 남깁니다.
  오류 메시지 전문, 응답 본문, 요청 헤더, 사용자 서류 원문은 기록하지 않습니다.
- 그래도 혹시 글이 섞일 때를 대비해 redact()로 API 키·인증 정보를 한 번 더 지웁니다.
"""
import logging
import os
import re

# 이 프로그램의 로그 이름 (테스트에서는 assertLogs("lifedoc")로 확인)
logger = logging.getLogger("lifedoc")

# ----- 민감한 정보 지우기 -----
_SECRET_PATTERNS = [
    # 인증 헤더: 'Authorization: Bearer abc', '"Authorization": "Bearer abc"'
    re.compile(r"(?i)bearer\s+[^\s\"',}]+"),
    # 키=값, "키": "값", '키': '값' 모양 (값에 공백이 있어도 따옴표 안이면 통째로 지움)
    re.compile(
        r"(?i)([\"']?)(api[_\-\s]?key|access[_\-]?token|refresh[_\-]?token|token|password|passwd|pwd|secret"
        r"|authorization|auth|cookie|session)\1\s*[:=]\s*(\"[^\"]*\"|'[^']*'|[^\s,}\]]+)"),
    # OpenAI 키 모양 (sk-로 시작)
    re.compile(r"sk-[A-Za-z0-9_\-*]{4,}"),
]


def redact(message: str) -> str:
    """글에서 API 키·토큰·비밀번호·인증 헤더를 [가림]으로 바꿉니다."""
    text = str(message or "")
    key = os.getenv("OPENAI_API_KEY", "").strip()
    if key:
        text = text.replace(key, "[가림]")  # 실제 키 값이 그대로 들어 있으면 지움
    for p in _SECRET_PATTERNS:
        text = p.sub("[가림]", text)
    return text


# ----- 오류에서 '필요한 기술 정보'만 뽑기 -----
_STATUS = re.compile(r"(?<!\d)([1-5]\d\d)(?!\d)")


def status_code(error) -> int | None:
    """오류의 HTTP 상태 코드 (없으면 None). 오류 객체의 code 값 → 'OpenAI 오류 401: …'의 숫자 순서로 찾음"""
    for e in (error, getattr(error, "__cause__", None)):
        code = getattr(e, "code", None)
        if isinstance(code, int) and 100 <= code <= 599:
            return code
    m = re.match(r"^\s*OpenAI\s*오류\s*([1-5]\d\d)\b", str(error))
    return int(m[1]) if m else None


def category_of(error) -> str:
    """오류를 미리 정한 분류 이름으로 바꿈 (오류 글을 그대로 기록하지 않기 위해)"""
    msg = str(error)
    if "OPENAI_API_KEY" in msg:
        return "no_api_key"  # 키가 설정되지 않음
    if status_code(error):
        return "http_error"  # 서버가 오류 상태 코드를 돌려줌
    name = type(error).__name__
    if name in ("URLError", "TimeoutError", "ConnectionError", "OSError", "socket.timeout") or "연결하지 못했" in msg:
        return "network"  # 연결 실패
    if name in ("JSONDecodeError", "KeyError", "IndexError", "TypeError", "ValueError") or "형식" in msg:
        return "bad_response"  # 응답 형식이 이상함
    return "other"


def warn(where: str, error) -> None:
    """기술적인 오류를 서버 로그에 경고로 남깁니다.

    기록하는 것: 어디서(where), 오류 종류(클래스 이름), 분류 이름, HTTP 상태 코드
    기록하지 않는 것: 오류 메시지 전문, 응답 본문, 요청 헤더, 서류 원문, API 키
    """
    parts = [f"where={where}", f"type={type(error).__name__}", f"category={category_of(error)}"]
    code = status_code(error)
    if code:
        parts.append(f"status={code}")
    logger.warning(redact(" ".join(parts)))
