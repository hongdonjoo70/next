"""실행 환경 차이를 한 곳에 모은 파일.

왜 있나: 이 서비스는 두 곳에서 같은 코드로 돌아갑니다.
- 개발 환경: 라우터가 ServiceContext를 만들어 run(req, ctx)를 부릅니다 (app.ai_modules.base, app.core.redact가 있음).
- 팀 포털: 라우터가 run_team(payload, user_id)를 부릅니다 (team_entry.py). 위 두 모듈이 없어서 아래 복사본을 씁니다.
서비스의 다른 파일은 이 파일에서만 ServiceContext·redact를 가져오므로, 환경이 바뀌어도 고칠 곳은 여기뿐입니다.
팀 AI 래퍼·설정(config)에 같은 기능을 넣기로 하면 이 파일만 그쪽을 쓰도록 바꾸면 됩니다.
"""

import dataclasses
import json
import re
from pathlib import Path
from typing import Any, Callable, Literal, Optional, TypeVar, Union
from urllib.parse import unquote

from pydantic import BaseModel, ValidationError
from pydantic_settings import BaseSettings, SettingsConfigDict

T = TypeVar("T", bound=BaseModel)

# ---------- ServiceContext: 핸들러가 받는 도구 묶음 ----------
try:
    from app.ai_modules.base import ServiceContext
except ImportError:  # 팀 포털: 같은 모양을 서비스 안에서 정의

    @dataclasses.dataclass(frozen=True)
    class ServiceContext:  # type: ignore[no-redef]
        slug: str
        db: Any
        user: Any
        settings: Any
        openai: Any


# ---------- redact: 로그에서 비밀 값 가리기 ----------
try:
    from app.core.redact import redact
except ImportError:  # 팀 포털: 같은 규칙의 복사본
    # 요청 주소나 헤더에 붙는 키는 값을 몰라도 이름으로 찾아 가립니다 (DART crtfc_key, 공공데이터 serviceKey 등).
    _KEY_PARAM_RE = re.compile(
        r"(?i)((?:servicekey|crtfc_key|api[_-]?key|access[_-]?token|secret|password|authorization)\s*[=:]\s*(?:bearer\s+)?)"
        r"([^&\s'\"]+)"
    )

    def redact(text: str, settings: Any = None) -> str:  # type: ignore[no-redef]
        """text 안의 설정 비밀 값과 '키=값' 형태의 값을 *** 로 바꿉니다."""
        if settings is not None:
            for name in (
                "OPENAI_API_KEY", "DART_API_KEY", "DATA_GO_KR_API_KEY", "PUBLIC_DATA_API_KEY",
                "JWT_SECRET_KEY", "ADMIN_PASSWORD",
            ):
                value = getattr(settings, name, "") or ""
                if len(value) >= 6:  # 너무 짧은 값은 일반 글자까지 지울 수 있어 제외
                    text = text.replace(value, "***")
        return _KEY_PARAM_RE.sub(lambda m: m.group(1) + "***", text)


# ---------- ServiceSettings: 팀 포털에서 이 서비스가 읽는 설정 ----------
# 팀 config는 모르는 키를 무시(extra="ignore")하므로, 이 서비스에 필요한 키만 같은 .env에서 따로 읽습니다.
# 값은 운영자가 .env(또는 서버 환경 변수)에 넣습니다. 환경 변수가 .env보다 우선합니다 (테스트가 값을 넣는 방법).
_ENV_FILE = Path(__file__).resolve().parents[3] / ".env"


class ServiceSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=str(_ENV_FILE), env_file_encoding="utf-8", extra="ignore")

    OPENAI_API_KEY: str = ""  # 로그 가림(redact)에만 씀. AI 호출은 팀 래퍼가 함
    OPENAI_MOCK_MODE: bool = False
    OPENAI_JSON_STRATEGY: Literal["schema", "json_object", "prompt"] = "prompt"
    DART_API_KEY: str = ""
    DATA_GO_KR_API_KEY: str = ""
    PUBLIC_DATA_API_KEY: str = ""  # 팀의 다른 서비스와 함께 쓰는 공공데이터포털 키. 위 값이 비었을 때 대신 씀
    EXTERNAL_DATA_MOCK_MODE: bool = False


def load_settings() -> Any:
    """포털 설정에 이 서비스의 키가 있으면 그것을, 없으면(팀 포털) ServiceSettings를 씁니다.

    개발 환경 테스트가 넣은 값(Mock 모드 등)을 그대로 따르게 하려는 것입니다.
    """
    from app.core.config import get_settings

    settings = get_settings()
    return settings if hasattr(settings, "EXTERNAL_DATA_MOCK_MODE") else ServiceSettings()


def data_go_kr_key(settings: Any) -> str:
    """공공데이터포털 키: 주식 전용 이름(DATA_GO_KR_API_KEY) → 팀 공용 이름(PUBLIC_DATA_API_KEY) 순서로 찾습니다.

    포털은 같은 키를 '인코딩'(%2B 등이 든 모양)과 '디코딩' 두 가지로 줍니다. 요청할 때 httpx가 한 번 인코딩하므로
    인코딩 키를 그대로 쓰면 두 번 인코딩돼 거절됩니다. 디코딩 키에는 %가 없으므로 %가 있을 때만 풀어 씁니다.
    """
    for name in ("DATA_GO_KR_API_KEY", "PUBLIC_DATA_API_KEY"):
        key = (getattr(settings, name, "") or "").strip()
        if key:
            return unquote(key) if "%" in key else key
    return ""


# ---------- is_ai_busy: AI 제공처가 붐벼서 거절했는지 ----------
def is_ai_busy(exc: BaseException) -> bool:
    """호출 한도 초과나 일시적인 과부하로 거절됐으면 True. 키가 틀린 것 같은 진짜 오류는 False.

    보통은 429(한도 초과)·503(과부하)이지만, 한도 초과를 403과 violation_code로 알리는 제공처도 있습니다
    (rate_limit_rpm, concurrent_limit). 403 전체를 '붐빔'으로 보면 잘못된 키까지 가려지므로 코드를 확인합니다.
    """
    status = getattr(exc, "status_code", None)
    if status in (429, 503):
        return True
    body = str(getattr(exc, "body", None) or "")
    return status == 403 and ("rate_limit" in body or "concurrent_limit" in body)


# ---------- JsonChat: AI에게 JSON 답을 받아 검사 ----------
# Mock 모드에서 돌려줄 값: 완성된 모델, dict, 또는 messages를 받아 둘 중 하나를 만드는 함수
MockValue = Union[BaseModel, dict, Callable[[list[dict[str, Any]]], Union[BaseModel, dict]]]
_FENCE_RE = re.compile(r"^\s*```(?:json)?\s*(.*?)\s*```\s*$", re.DOTALL)


def _extract_json(content: str) -> str:
    """모델이 ```json ... ``` 으로 감싸 답하는 경우가 많아 안쪽만 꺼냅니다."""
    match = _FENCE_RE.match(content or "")
    return match.group(1) if match else (content or "").strip()


class JsonChat:
    """두 환경의 AI 래퍼에 모두 있는 chat_completion 위에 chat_json을 만듭니다.

    왜 직접 만드나: 개발 환경 래퍼에는 chat_json이 있지만 팀 래퍼에는 없습니다.
    한 경로만 쓰면 개발 환경에서 검증한 동작이 팀 포털에서도 그대로 나옵니다.
    팀 래퍼는 사용자가 화면에서 고른 제공자·모델로 자동 연결되므로 그 선택을 그대로 따릅니다.
    """

    def __init__(self, base: Any, settings: Any) -> None:
        self._base = base
        self._mock_mode = bool(getattr(settings, "OPENAI_MOCK_MODE", False))
        # 'schema'(제공자의 구조화 출력)는 두 래퍼에 공통으로 없는 기능이라 지시문 방식(prompt)으로 처리합니다.
        self._strategy = getattr(settings, "OPENAI_JSON_STRATEGY", "prompt")

    async def chat_json(
        self,
        messages: list[dict[str, Any]],
        schema: type[T],
        *,
        mock: Optional[MockValue] = None,
        temperature: float = 0.0,  # 같은 입력에 최대한 같은 구조를 받기 위해 0
        **kwargs: Any,
    ) -> T:
        if self._mock_mode:
            # 두 래퍼 모두 Mock 모드에서는 JSON이 아닌 글을 돌려주므로, 래퍼를 부르기 전에 처리해야 합니다.
            if mock is None:
                raise ValueError(f"chat_json({schema.__name__}): Mock 모드에서는 mock 값을 넘겨야 합니다.")
            value = mock(messages) if callable(mock) else mock
            # 가짜 값도 실제 응답과 똑같이 스키마 검사를 거치게 해, 테스트가 형식 위반을 잡도록 합니다.
            return schema.model_validate(value.model_dump() if isinstance(value, BaseModel) else value)

        instruction = (
            "반드시 아래 JSON 스키마에 맞는 JSON 객체 하나만 출력하세요. 설명 문장이나 코드 블록 표시는 쓰지 마세요.\n"
            + json.dumps(schema.model_json_schema(), ensure_ascii=False)
        )
        conversation = [{"role": "system", "content": instruction}, *messages]
        if self._strategy == "json_object":
            kwargs = {"response_format": {"type": "json_object"}, **kwargs}

        last_error: Optional[Exception] = None
        for _attempt in range(2):  # 한 번 틀리면 무엇이 틀렸는지 알려 주고 딱 한 번만 다시 요청 (비용 상한)
            content = await self._base.chat_completion(conversation, temperature=temperature, **kwargs)
            try:
                return schema.model_validate_json(_extract_json(content))
            except ValidationError as exc:
                last_error = exc
                conversation = [
                    *conversation,
                    {"role": "assistant", "content": content},
                    {"role": "user", "content": "형식 오류가 있습니다. 스키마에 맞는 JSON만 다시 출력하세요.\n" + str(exc)[:1000]},
                ]
        raise RuntimeError(
            f"chat_json({schema.__name__}): {self._strategy} 방식으로 올바른 JSON을 받지 못했습니다 ({last_error})."
        )

    async def read_image_text(self, image_data_url: str, *, prompt: str, system_prompt: str, mock: str) -> str:
        """이미지 한 장을 AI(Vision)에 보내 글 답을 받습니다.

        두 환경의 래퍼 모두 같은 이름·인자의 vision_completion을 가지고 있어 분기 없이 부릅니다.
        Mock 모드에서는 래퍼의 가짜 답(지시문을 되돌려 줌) 대신 서비스가 정한 샘플 글을 돌려줍니다.
        그래야 테스트가 늘 같은 글로 다음 단계(30초 체크)까지 확인할 수 있습니다.
        """
        if self._mock_mode:
            return mock
        out = await self._base.vision_completion(
            prompt=prompt,
            image_data_url=image_data_url,
            system_prompt=system_prompt,
            temperature=0.0,  # 옮겨 적기는 창의성이 필요 없어 0 (같은 이미지에 같은 글)
            max_tokens=2000,
        )
        return str(out.get("text") or "")


def with_json_chat(ctx: ServiceContext) -> ServiceContext:
    """ctx.openai를 JsonChat으로 감싼 ctx를 돌려줍니다 (이미 감쌌으면 그대로)."""
    if isinstance(ctx.openai, JsonChat):
        return ctx
    return dataclasses.replace(ctx, openai=JsonChat(ctx.openai, ctx.settings))
