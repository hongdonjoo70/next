from typing import Any
from fastapi import APIRouter, Body, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.ai_modules.registry import SERVICE_HANDLERS
from app.core.openai_client import use_active_ai_config
from app.core.security import get_current_user
from app.core.service_model_specs import build_active_ai_config
from app.db.database import get_db
from app.models.service import AIService
from app.models.user import User

router = APIRouter(prefix="/api/ai-apps", tags=["AI Apps"])


@router.post("/{slug}/run")
async def run_ai_app(
    slug: str,
    payload: dict[str, Any] = Body(default_factory=dict),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    service = (
        db.query(AIService)
        .filter(AIService.slug == slug, AIService.is_active.is_(True))
        .first()
    )
    if service is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="해당 AI 서비스를 찾을 수 없습니다.",
        )

    handler = SERVICE_HANDLERS.get(slug)
    if handler is None:
        return {
            "slug": slug,
            "status": "placeholder",
            "message": "이 AI 서비스는 연결 슬롯만 준비된 상태입니다. 추후 독립 모듈이 연결됩니다.",
        }

    active_cfg = build_active_ai_config(db, current_user.id, service_key=slug)
    effective_payload = payload
    if slug == "app-10":
        effective_payload = dict(payload or {})
        if not str(effective_payload.get("reader_name") or "").strip():
            effective_payload["reader_name"] = current_user.name or current_user.username
    elif slug in ("app-11", "app-13", "app-14", "app-15"):
        effective_payload = dict(payload or {})
        if not str(effective_payload.get("learner_name") or "").strip():
            effective_payload["learner_name"] = current_user.name or current_user.username

    try:
        with use_active_ai_config(active_cfg):
            result = await handler(effective_payload, current_user.id)
        return {"slug": slug, "status": "ok", "result": result}
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"AI 서비스({slug}) 실행 중 격리된 오류가 발생했습니다: {str(exc)}",
        )
