"""팀 포털 라우터용 입구: run_team(payload, user_id).

팀 라우터는 핸들러를 handler(payload: dict, user_id: int)로 부르고, DB 세션·입력 검사를 넘겨주지 않습니다.
그래서 이 입구가 그 일을 맡은 뒤 기존 입구 run(req, ctx)를 그대로 부릅니다. 서비스 본체 코드는 바뀌지 않습니다.

  입력 검사(422) → DB 세션 열기 → ctx 만들기 → run(req, ctx) → 실패 시 롤백·가린 로그·내용 없는 502 → 세션 닫기
"""

import logging
import traceback
from typing import Any

from fastapi import HTTPException
from fastapi.encoders import jsonable_encoder
from pydantic import ValidationError

from app.core.openai_client import get_openai_client
from app.db.database import SessionLocal
from app.models.user import User

from ._compat import ServiceContext, load_settings, redact
from .handler import run
from .schema import StockCheckRequest

TEAM_SLUG = "app-03"  # 팀 포털은 서비스 주소를 자리 번호로 고정해 씁니다

logger = logging.getLogger(__name__)


async def run_team(payload: dict[str, Any], user_id: int) -> Any:
    # 1) 입력 검사: 형식이 틀리면 이 요청만 422로 돌려보냅니다 (팀 라우터는 HTTPException을 그대로 전달).
    try:
        req = StockCheckRequest.model_validate(payload or {})
    except ValidationError as exc:
        raise HTTPException(status_code=422, detail=exc.errors(include_url=False, include_context=False)) from None

    settings = load_settings()
    db = SessionLocal()  # 팀 라우터가 세션을 넘겨주지 않아 직접 열고, 끝나면 반드시 닫습니다
    try:
        user = db.get(User, user_id)
        if user is None:
            raise HTTPException(status_code=401, detail="로그인 정보를 확인할 수 없습니다.")
        # get_openai_client()는 팀 라우터가 걸어 둔 '사용자가 고른 AI 설정'을 따라 연결됩니다.
        ctx = ServiceContext(slug=TEAM_SLUG, db=db, user=user, settings=settings, openai=get_openai_client())
        result = await run(req, ctx)
        # 응답 모델(pydantic)을 일반 dict로 바꿔 둡니다. 세션이 닫힌 뒤 지연 로딩이 일어나지 않게 하려는 것.
        return jsonable_encoder(result)
    except HTTPException:
        db.rollback()  # 404·422 같은 정상 거절도 하던 DB 변경은 남기지 않음
        raise
    except Exception as exc:
        db.rollback()
        # 예외 내용은 서버 로그에만, 비밀 값을 가린 뒤 남깁니다.
        logger.error("stock-check 실행 오류\n%s", redact("".join(traceback.format_exception(exc)), settings))
        # 팀 라우터는 일반 예외를 받으면 그 내용(str(exc))을 응답에 담습니다. 외부 API 오류에는 키가 든 주소가
        # 섞일 수 있어, 여기서 내용 없는 502로 바꿔 던집니다 (HTTPException은 팀 라우터가 그대로 전달).
        raise HTTPException(
            status_code=502, detail="주식 정보 체크 중 오류가 발생했습니다. 잠시 뒤 다시 시도해 주세요."
        ) from None
    finally:
        db.close()
