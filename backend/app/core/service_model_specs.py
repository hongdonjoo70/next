import json
from typing import Any, Optional

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.openai_client import ActiveAIConfig
from app.models.ai_setting import UserAISetting

VALID_PROVIDERS = ("openai", "nvidia", "custom")

# Declarative catalog of services and their 1 or 2+ configurable AI model slots
SERVICE_MODEL_SPECS: list[dict[str, Any]] = [
    {
        "service_key": "app-01",
        "service_name": "스토리북 스튜디오",
        "description": "스토리 확장(텍스트)과 삽화 생성(이미지) 2개의 모델을 각각 설정할 수 있습니다.",
        "slots": [
            {
                "slot_key": "text",
                "label": "스토리 확장 · 영문 번역 모델",
                "kind": "text",
                "description": "3단계 자동 확장, 문장 편집 및 삽화용 영문 프롬프트 번역에 사용됩니다.",
            },
            {
                "slot_key": "image",
                "label": "삽화 이미지 생성 모델",
                "kind": "image",
                "description": "스토리 장면에 맞는 삽화 이미지를 생성하는 데 사용됩니다.",
            },
        ],
    },
    {
        "service_key": "app-02",
        "service_name": "그림·명화 해설 도슨트",
        "description": "그림 비전 분석과 한국어 해설 보강 2개의 모델을 각각 설정할 수 있습니다.",
        "slots": [
            {
                "slot_key": "vision",
                "label": "그림 비전(Vision) 분석 모델",
                "kind": "vision",
                "description": "명화 10선 및 업로드 이미지를 직접 관찰하고 설명하는 멀티모달 모델입니다.",
            },
            {
                "slot_key": "text",
                "label": "한국어 해설 보강 모델",
                "kind": "text",
                "description": "비전 관찰 결과를 한국어 도슨트 해설로 보강할 때 사용됩니다.",
            },
        ],
    },
    {
        "service_key": "app-03",
        "service_name": "주식 정보 30초 체크",
        "description": "주장 분리 및 검증 결과 해설에 사용할 모델을 설정합니다.",
        "slots": [
            {
                "slot_key": "text",
                "label": "주장 분리 · 해설 모델",
                "kind": "text",
                "description": "주식 정보 글에서 주장을 분리하고 대조 결과를 설명합니다.",
            },
        ],
    },
    {
        "service_key": "app-04",
        "service_name": "기술 면접 모의 코치",
        "description": "기술 면접 답변 채점 및 꼬리질문 생성에 사용할 모델을 설정합니다.",
        "slots": [
            {
                "slot_key": "text",
                "label": "면접 채점 · 꼬리질문 모델",
                "kind": "text",
                "description": "직무별 기술 면접 답변을 분석하고 빠진 포인트와 꼬리질문을 생성합니다.",
            },
        ],
    },
    {
        "service_key": "app-05",
        "service_name": "스마트 일정 스케줄러",
        "description": "일정 메모 분석 및 스케줄러 자동 등록에 사용할 모델을 설정합니다.",
        "slots": [
            {
                "slot_key": "text",
                "label": "일정 메모 분석 모델",
                "kind": "text",
                "description": "메모에서 목표 시각·진행 상태·할일을 분석하는 데 사용됩니다.",
            },
        ],
    },
    {
        "service_key": "app-06",
        "service_name": "오늘의 쉼표",
        "description": "별자리·사주 운세 문장을 쓰는 데 사용할 모델을 설정합니다. (성향테스트는 AI를 쓰지 않습니다)",
        "slots": [
            {
                "slot_key": "text",
                "label": "운세 문장 모델",
                "kind": "text",
                "description": "코드가 정한 점수·행운 항목을 3~4문장의 운세 글로 풀어 씁니다.",
            },
        ],
    },
    {
        "service_key": "app-07",
        "service_name": "몬스터 디펜스",
        "description": "다음 스테이지에 등장할 괴물(방어력·수), 장애물, 무기·아군 아이템 구성을 설계하는 모델을 설정합니다.",
        "slots": [
            {
                "slot_key": "text",
                "label": "AI 전투 스테이지 구성 모델",
                "kind": "text",
                "description": "전투 결과와 아군 전력에 맞춰 다음 스테이지 괴물·아이템 웨이브를 생성합니다.",
            },
        ],
    },              
    {
        "service_key": "app-08",
        "service_name": "초원의 개구리",
        "description": "클리어 난이도·게임오버 기록에 따라 다음 스테이지를 자동 생성하는 모델을 설정합니다.",
        "slots": [
            {
                "slot_key": "text",
                "label": "AI 스테이지 생성 모델",
                "kind": "text",
                "description": "직전 스테이지 결과(쉬운 클리어/보통/어려운 클리어/게임오버)에 맞춰 다음 맵을 생성합니다.",
            },
        ],
    },
    {
        "service_key": "app-09",
        "service_name": "그림일기",
        "description": "문단별 임베딩(유사 일기 실시간 검색)과 일기 삽화 생성에 사용할 모델을 각각 설정할 수 있습니다.",
        "slots": [
            {
                "slot_key": "embedding",
                "label": "문단 임베딩 (Embedding) 모델",
                "kind": "embedding",
                "description": "일기 문단별 임베딩 벡터 계산 및 코사인 유사도 검색에 사용됩니다.",
            },
            {
                "slot_key": "image",
                "label": "일기 그림 생성 모델",
                "kind": "image",
                "description": "일기 저장 시 내용과 날씨에 맞는 그림일기 삽화를 그리는 모델입니다. 기본값은 스토리북 스튜디오와 동일하며 개별 변경할 수 있습니다.",
            },
            {
                "slot_key": "text",
                "label": "삽화 프롬프트 보강 모델",
                "kind": "text",
                "description": "일기 내용을 바탕으로 감성적인 영문 그림 프롬프트를 작성하는 데 사용됩니다.",
            },
        ],
    },
    {
        "service_key": "app-10",
        "service_name": "독서 토론",
        "description": "챕터별 독서 토론·이전 챕터 요약·한영 번역 모델과 동일 도서 토론 임베딩 모델을 각각 설정할 수 있습니다.",
        "slots": [
            {
                "slot_key": "text",
                "label": "독서 토론 · 요약 · 번역 모델",
                "kind": "text",
                "description": "챕터별 독서 토론 대화, 이전 챕터 토큰 절약 요약, 한↔영 번역에 사용됩니다.",
            },
            {
                "slot_key": "embedding",
                "label": "토론 기억 임베딩 (Embedding) 모델",
                "kind": "embedding",
                "description": "같은 책의 다른 챕터 토론 내용을 로컬 디스크 벡터로 저장·검색하는 데 사용됩니다.",
            },
            {
                "slot_key": "speech",
                "label": "챕터 · 토론 읽어주기 (Speech / TTS) 모델",
                "kind": "speech",
                "description": "챕터 본문을 한 문장씩 읽어주고 토론 메시지를 읽어줍니다. NVIDIA API Key가 있으면 영어 공부와 같은 NVIDIA Magpie TTS를 기본 사용합니다.",
            },
        ],
    },
    {
        "service_key": "app-11",
        "service_name": "영어 공부",
        "description": "장소·상황별 실전 영어 회화 모델(기본값: 독서 토론과 동일)과 사용자 지정 장소·상황 그림 생성 모델(기본값: 그림일기와 동일)을 각각 설정할 수 있습니다.",
        "slots": [
            {
                "slot_key": "text",
                "label": "영어 회화 · 상황 생성 · 문장 교정 모델",
                "kind": "text",
                "description": "실전 영어 롤플레이 대화, AI 상황 추천, 부자연스러운 영어 문장 교정, 추천 표현 제안 및 번역에 사용됩니다.",
            },
            {
                "slot_key": "image",
                "label": "장소·상황 장면 그림 생성 모델",
                "kind": "image",
                "description": "사용자 지정 장소 및 상황 맞춤 대화 배경 그림을 생성합니다. 기본값은 그림일기와 동일하며 개별 변경할 수 있습니다.",
            },
            {
                "slot_key": "speech",
                "label": "영어 발음 · 음성 읽기 (Speech / TTS) 모델",
                "kind": "speech",
                "description": "상대방 영어 문장·예시문·추천 표현을 음성으로 읽어줍니다. OpenAI 사용 시 OpenAI 기본 TTS 모델, 사용자 설정(Custom) 사용 시 cosyvoice3-0.5b가 기본 적용됩니다.",
            },
        ],
    },
    {
        "service_key": "app-13",
        "service_name": "프랑스어 공부",
        "description": "장소·상황별 실전 프랑스어 회화 모델과 사용자 지정 장소·상황 그림 생성 모델, 프랑스어 음성 읽기 모델을 각각 설정할 수 있습니다 (장소·상황·그림은 영어 공부와 동일).",
        "slots": [
            {
                "slot_key": "text",
                "label": "프랑스어 회화 · 상황 생성 · 문장 교정 모델",
                "kind": "text",
                "description": "실전 프랑스어 롤플레이 대화, AI 상황 추천, 부자연스러운 프랑스어 문장 교정, 추천 표현 제안 및 번역에 사용됩니다.",
            },
            {
                "slot_key": "image",
                "label": "장소·상황 장면 그림 생성 모델",
                "kind": "image",
                "description": "사용자 지정 장소 및 상황 맞춤 대화 배경 그림을 생성합니다. 기본값은 그림일기와 동일하며 개별 변경할 수 있습니다.",
            },
            {
                "slot_key": "speech",
                "label": "프랑스어 발음 · 음성 읽기 (Speech / TTS) 모델",
                "kind": "speech",
                "description": "상대방 프랑스어 문장·예시문·추천 표현을 음성으로 읽어줍니다. OpenAI 사용 시 OpenAI 기본 TTS 모델, 사용자 설정(Custom) 사용 시 cosyvoice3-0.5b가 기본 적용됩니다.",
            },
        ],
    },
    {
        "service_key": "app-14",
        "service_name": "일본어 공부",
        "description": "장소·상황별 실전 일본어 회화 모델과 사용자 지정 장소·상황 그림 생성 모델, 일본어 음성 읽기 모델을 각각 설정할 수 있습니다 (장소·상황·그림은 영어 공부와 동일).",
        "slots": [
            {
                "slot_key": "text",
                "label": "일본어 회화 · 상황 생성 · 문장 교정 모델",
                "kind": "text",
                "description": "실전 일본어 롤플레이 대화, AI 상황 추천, 부자연스러운 일본어 문장 교정, 추천 표현 제안 및 번역에 사용됩니다.",
            },
            {
                "slot_key": "image",
                "label": "장소·상황 장면 그림 생성 모델",
                "kind": "image",
                "description": "사용자 지정 장소 및 상황 맞춤 대화 배경 그림을 생성합니다. 기본값은 그림일기와 동일하며 개별 변경할 수 있습니다.",
            },
            {
                "slot_key": "speech",
                "label": "일본어 발음 · 음성 읽기 (Speech / TTS) 모델",
                "kind": "speech",
                "description": "상대방 일본어 문장·예시문·추천 표현을 음성으로 읽어줍니다. OpenAI 사용 시 OpenAI 기본 TTS 모델, 사용자 설정(Custom) 사용 시 cosyvoice3-0.5b가 기본 적용됩니다.",
            },
        ],
    },
    {
        "service_key": "app-15",
        "service_name": "스페인어 공부",
        "description": "장소·상황별 실전 스페인어 회화 모델과 사용자 지정 장소·상황 그림 생성 모델, 스페인어 음성 읽기 모델을 각각 설정할 수 있습니다 (장소·상황·그림은 영어 공부와 동일).",
        "slots": [
            {
                "slot_key": "text",
                "label": "스페인어 회화 · 상황 생성 · 문장 교정 모델",
                "kind": "text",
                "description": "실전 스페인어 롤플레이 대화, AI 상황 추천, 부자연스러운 스페인어 문장 교정, 추천 표현 제안 및 번역에 사용됩니다.",
            },
            {
                "slot_key": "image",
                "label": "장소·상황 장면 그림 생성 모델",
                "kind": "image",
                "description": "사용자 지정 장소 및 상황 맞춤 대화 배경 그림을 생성합니다. 기본값은 그림일기와 동일하며 개별 변경할 수 있습니다.",
            },
            {
                "slot_key": "speech",
                "label": "스페인어 발음 · 음성 읽기 (Speech / TTS) 모델",
                "kind": "speech",
                "description": "상대방 스페인어 문장·예시문·추천 표현을 음성으로 읽어줍니다. OpenAI 사용 시 OpenAI 기본 TTS 모델, 사용자 설정(Custom) 사용 시 cosyvoice3-0.5b가 기본 적용됩니다.",
            },
        ],
    },
    {
        "service_key": "app-12",
        "service_name": "역량 게임 연습장",
        "description": "게임 결과(점수는 코드가 계산)를 읽기 쉬운 해설로 풀어 주는 모델을 설정할 수 있습니다.",
        "slots": [
            {
                "slot_key": "text",
                "label": "게임 결과 해설 모델",
                "kind": "text",
                "description": "기억 짝 찾기·규칙 찾기 결과의 요약, 잘한 점, 더 연습할 점, 연습 팁을 만드는 데 사용됩니다.",
            },
        ],
    },
    {
        "service_key": "assistant",
        "service_name": "비서 챗봇",
        "description": "로그인 브리핑 인사와 비서 대화에 사용할 모델을 설정합니다.",
        "slots": [
            {
                "slot_key": "text",
                "label": "비서 대화 · 브리핑 모델",
                "kind": "text",
                "description": "날씨·뉴스 브리핑 인사와 대화 응답을 생성합니다.",
            },
        ],
    },
]

_VALID_SLOTS_BY_SERVICE: dict[str, set[str]] = {
    spec["service_key"]: {slot["slot_key"] for slot in spec["slots"]}
    for spec in SERVICE_MODEL_SPECS
}


def parse_service_models_json(raw: Optional[str]) -> dict[str, dict[str, dict[str, Optional[str]]]]:
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
    except Exception:
        return {}
    if not isinstance(parsed, dict):
        return {}
    return sanitize_service_models(parsed)


def sanitize_service_models(
    raw_map: Optional[dict[str, Any]],
) -> dict[str, dict[str, dict[str, Optional[str]]]]:
    """Normalize and keep only valid, non-empty per-service slot overrides."""
    if not isinstance(raw_map, dict):
        return {}

    cleaned: dict[str, dict[str, dict[str, Optional[str]]]] = {}
    for svc_key, slots_val in raw_map.items():
        if svc_key not in _VALID_SLOTS_BY_SERVICE or not isinstance(slots_val, dict):
            continue
        allowed_slots = _VALID_SLOTS_BY_SERVICE[svc_key]
        svc_clean: dict[str, dict[str, Optional[str]]] = {}
        for slot_key, override in slots_val.items():
            if slot_key not in allowed_slots:
                continue
            if hasattr(override, "model_dump"):
                override = override.model_dump()
            if not isinstance(override, dict):
                continue

            prov_raw = (override.get("provider") or "").strip().lower()
            prov = prov_raw if prov_raw in VALID_PROVIDERS else None
            model_raw = (override.get("model") or "").strip() or None
            url_raw = (override.get("custom_base_url") or "").strip() or None
            if url_raw and not (url_raw.startswith("http://") or url_raw.startswith("https://")):
                url_raw = None

            if prov or model_raw or url_raw:
                svc_clean[slot_key] = {
                    "provider": prov,
                    "model": model_raw[:160] if model_raw else None,
                    "custom_base_url": url_raw[:300] if url_raw else None,
                }
        if svc_clean:
            cleaned[svc_key] = svc_clean
    return cleaned


def _pick_first_available(candidates: list[str], available: list[str], fallback: str) -> str:
    avail_set = set(available)
    for cand in candidates:
        if cand in avail_set:
            return cand
    return fallback


def resolve_openai_service_default(service_key: Optional[str], slot_key: str) -> str:
    """Pick the configured OpenAI default model for each service & slot."""
    settings = get_settings()
    default_model = settings.OPENAI_DEFAULT_MODEL.strip() or "gpt-6-luna"
    available = settings._parse_models(settings.OPENAI_MODELS, default_model)

    if slot_key == "image":
        return settings.OPENAI_IMAGE_MODEL.strip() or "gpt-image-2.5-flare"

    if slot_key == "vision":
        if settings.OPENAI_VISION_MODEL.strip():
            return settings.OPENAI_VISION_MODEL.strip()
        return _pick_first_available(
            [default_model, "gpt-6-luna", "gpt-6.1-terra"],
            available,
            default_model,
        )

    # Text slots default to OPENAI_DEFAULT_MODEL (gpt-6-luna) unless a per-service env override is set
    per_service_env = {
        "app-01": settings.OPENAI_STORY_MODEL,
        "app-02": settings.OPENAI_DOCENT_TEXT_MODEL,
        "app-03": settings.OPENAI_STOCK_MODEL,
        "app-04": settings.OPENAI_INTERVIEW_MODEL,
        "app-05": settings.OPENAI_SCHEDULER_MODEL,
        "app-07": settings.OPENAI_BATTLE_MODEL,
        "app-08": settings.OPENAI_GAME_MODEL,
        "assistant": settings.OPENAI_ASSISTANT_MODEL,
    }
    override_env = (per_service_env.get(service_key or "", "") or "").strip()
    if override_env:
        return override_env

    return _pick_first_available(
        [default_model, "gpt-6-luna", "gpt-6.1-terra"],
        available,
        default_model,
    )


# Reading club + language-study apps (English/French/Japanese/Spanish) speak through NVIDIA Magpie TTS by default
MAGPIE_DEFAULT_SPEECH_SERVICES: set[str] = {"app-10", "app-11", "app-13", "app-14", "app-15"}


def resolve_default_slot_provider(
    service_key: Optional[str],
    slot_key: str,
    global_provider: str,
) -> str:
    """Provider used for a slot when the user did not pick one explicitly."""
    settings = get_settings()
    if (
        slot_key == "speech"
        and service_key in MAGPIE_DEFAULT_SPEECH_SERVICES
        and settings.is_key_configured(settings.NVIDIA_API_KEY)
    ):
        return "nvidia"
    return (global_provider or "openai").lower()


def resolve_default_slot_model(
    service_key: Optional[str],
    slot_key: str,
    provider: str,
    global_model: Optional[str] = None,
) -> str:
    """Compute default model for a (service_key, slot_key, provider) when no explicit slot model is set."""
    settings = get_settings()
    prov = (provider or "openai").lower()

    if slot_key == "image":
        if prov == "nvidia":
            return settings.NVIDIA_IMAGE_MODEL.strip() or "black-forest-labs/flux-3-image-klein"
        if prov == "custom":
            return settings.CUSTOM_AI_IMAGE_MODEL.strip() or "Qwen-Image"
        return resolve_openai_service_default(service_key, "image")

    if slot_key == "embedding":
        if prov == "nvidia":
            return settings.NVIDIA_EMBEDDING_MODEL.strip() or "nvidia/nemotron-3.5-embed-8b"
        if prov == "custom":
            return settings.CUSTOM_AI_EMBEDDING_MODEL.strip() or "qwen3-embedding-4b"
        return settings.OPENAI_EMBEDDING_MODEL.strip() or "text-embedding-3-small"

    if slot_key == "vision":
        if prov == "nvidia":
            return settings.NVIDIA_VISION_MODEL.strip() or "google/paligemma"
        if prov == "custom":
            return settings.CUSTOM_AI_VISION_MODEL.strip() or "qwen3-vl-32b"
        if settings.OPENAI_VISION_MODEL.strip():
            return settings.OPENAI_VISION_MODEL.strip()
        return (global_model or "").strip() or resolve_openai_service_default(service_key, "vision")

    if slot_key == "speech":
        if prov == "custom":
            return settings.CUSTOM_AI_SPEECH_MODEL.strip() or "cosyvoice3-0.5b"
        if prov == "nvidia":
            return settings.NVIDIA_SPEECH_MODEL.strip() or "magpie-tts-multilingual"
        return settings.OPENAI_SPEECH_MODEL.strip() or "gpt-4o-mini-tts"

    # Text slot
    if prov == "custom":
        generic_default = settings.CUSTOM_AI_DEFAULT_MODEL.strip()
        if service_key == "app-01":
            svc_default = settings.CUSTOM_AI_STORY_MODEL.strip() or "solar-open-100b"
            if not global_model or global_model == generic_default:
                return svc_default
        elif service_key == "app-05":
            svc_default = settings.CUSTOM_AI_SCHEDULER_MODEL.strip() or "solar-open-100b"
            if not global_model or global_model == generic_default:
                return svc_default
        return (global_model or "").strip() or generic_default

    if prov == "nvidia":
        return (global_model or "").strip() or settings.NVIDIA_DEFAULT_MODEL.strip()

    # OpenAI: use per-service optimal default when global model is unset or at generic OPENAI_DEFAULT_MODEL
    generic_openai_default = settings.OPENAI_DEFAULT_MODEL.strip()
    if not global_model or global_model.strip() == generic_openai_default:
        return resolve_openai_service_default(service_key, "text")
    return global_model.strip()


def build_active_ai_config(
    db: Session,
    user_id: int,
    service_key: Optional[str] = None,
) -> ActiveAIConfig:
    """Build ActiveAIConfig for a user + service_key including all per-service slot overrides."""
    settings = get_settings()
    record = (
        db.query(UserAISetting)
        .filter(UserAISetting.user_id == user_id)
        .first()
    )

    if record is None:
        return ActiveAIConfig(
            provider="openai",
            model=settings.OPENAI_DEFAULT_MODEL.strip(),
            custom_base_url=None,
            temperature=0.7,
            service_key=service_key,
            slot_overrides={},
        )

    all_service_models = parse_service_models_json(getattr(record, "service_models_json", "{}"))
    slot_overrides = all_service_models.get(service_key, {}) if service_key else {}

    return ActiveAIConfig(
        provider=record.provider,
        model=record.model,
        custom_base_url=record.custom_base_url,
        temperature=record.temperature,
        service_key=service_key,
        slot_overrides=slot_overrides,
    )
