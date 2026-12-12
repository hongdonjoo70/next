import json
from datetime import datetime, timezone
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import get_current_user
from app.core.service_model_specs import (
    SERVICE_MODEL_SPECS,
    parse_service_models_json,
    resolve_default_slot_model,
    resolve_default_slot_provider,
    sanitize_service_models,
)
from app.db.database import get_db
from app.models.ai_setting import UserAISetting
from app.models.user import User
from app.schemas.ai_setting import (
    AISettingResponse,
    AISettingUpdateRequest,
    ServiceModelSpecItem,
    ServiceSlotOverride,
    ServiceSlotSpecItem,
)

router = APIRouter(prefix="/api/ai-settings", tags=["AI Settings"])


def _resolve_effective_base_url(
    provider: str,
    custom_base_url: str | None,
    catalog_by_id: dict[str, dict],
) -> str:
    if provider == "custom" and custom_base_url:
        return custom_base_url
    return catalog_by_id[provider]["default_base_url"]


def _build_service_specs(
    global_provider: str,
    global_model: str,
    service_models: dict[str, dict[str, dict[str, str | None]]],
) -> list[ServiceModelSpecItem]:
    specs: list[ServiceModelSpecItem] = []
    for svc in SERVICE_MODEL_SPECS:
        svc_key = svc["service_key"]
        svc_overrides = service_models.get(svc_key, {})
        slot_items: list[ServiceSlotSpecItem] = []
        for slot in svc["slots"]:
            slot_key = slot["slot_key"]
            ov_dict = svc_overrides.get(slot_key)
            eff_provider = (ov_dict or {}).get("provider") or resolve_default_slot_provider(
                svc_key, slot_key, global_provider
            )
            explicit_model = (ov_dict or {}).get("model")
            if explicit_model:
                eff_model = explicit_model
            else:
                same_prov = eff_provider == global_provider
                eff_model = resolve_default_slot_model(
                    service_key=svc_key,
                    slot_key=slot_key,
                    provider=eff_provider,
                    global_model=global_model if same_prov else None,
                )
            slot_items.append(
                ServiceSlotSpecItem(
                    slot_key=slot_key,
                    label=slot["label"],
                    kind=slot["kind"],
                    description=slot["description"],
                    effective_provider=eff_provider,
                    effective_model=eff_model,
                    override=ServiceSlotOverride(**ov_dict) if ov_dict else None,
                )
            )
        specs.append(
            ServiceModelSpecItem(
                service_key=svc_key,
                service_name=svc["service_name"],
                description=svc["description"],
                slots=slot_items,
            )
        )
    return specs


def _build_setting_response(record: UserAISetting | None) -> AISettingResponse:
    settings = get_settings()
    catalog = settings.get_provider_catalog()
    catalog_by_id = {item["id"]: item for item in catalog}

    if record is None:
        provider = "openai"
        model = settings.OPENAI_DEFAULT_MODEL
        custom_base_url = settings.CUSTOM_AI_BASE_URL.strip() or "http://localhost:11434/v1"
        temperature = 0.7
        service_models_raw: dict[str, dict[str, dict[str, str | None]]] = {}
    else:
        provider = record.provider if record.provider in catalog_by_id else "openai"
        model = record.model
        custom_base_url = record.custom_base_url
        temperature = record.temperature
        service_models_raw = parse_service_models_json(
            getattr(record, "service_models_json", "{}")
        )

    service_models_typed = {
        svc_key: {
            slot_key: ServiceSlotOverride(**ov)
            for slot_key, ov in slots_map.items()
        }
        for svc_key, slots_map in service_models_raw.items()
    }

    return AISettingResponse(
        provider=provider,
        model=model,
        custom_base_url=custom_base_url,
        effective_base_url=_resolve_effective_base_url(provider, custom_base_url, catalog_by_id),
        temperature=temperature,
        mock_mode=settings.OPENAI_MOCK_MODE,
        providers=catalog,
        service_models=service_models_typed,
        service_specs=_build_service_specs(provider, model, service_models_raw),
    )


@router.get("/me", response_model=AISettingResponse)
def get_my_ai_settings(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    record = (
        db.query(UserAISetting)
        .filter(UserAISetting.user_id == current_user.id)
        .first()
    )
    return _build_setting_response(record)


@router.put("/me", response_model=AISettingResponse)
def update_my_ai_settings(
    payload: AISettingUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    settings = get_settings()
    record = (
        db.query(UserAISetting)
        .filter(UserAISetting.user_id == current_user.id)
        .first()
    )

    resolved_custom_url = payload.custom_base_url
    if payload.provider == "custom" and not resolved_custom_url:
        resolved_custom_url = settings.CUSTOM_AI_BASE_URL.strip() or "http://localhost:11434/v1"

    if payload.service_models is not None:
        cleaned_service_models = sanitize_service_models(payload.service_models)
        serialized_service_models = json.dumps(cleaned_service_models, ensure_ascii=False)
    else:
        serialized_service_models = (
            getattr(record, "service_models_json", "{}") if record is not None else "{}"
        )

    if record is None:
        record = UserAISetting(
            user_id=current_user.id,
            provider=payload.provider,
            model=payload.model,
            custom_base_url=resolved_custom_url,
            temperature=payload.temperature,
            service_models_json=serialized_service_models,
        )
        db.add(record)
    else:
        record.provider = payload.provider
        record.model = payload.model
        if payload.provider == "custom" or payload.custom_base_url is not None:
            record.custom_base_url = resolved_custom_url
        record.temperature = payload.temperature
        if payload.service_models is not None:
            record.service_models_json = serialized_service_models
        record.updated_at = datetime.now(timezone.utc)

    db.commit()
    db.refresh(record)
    return _build_setting_response(record)
