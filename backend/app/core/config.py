from pathlib import Path
from functools import lru_cache
from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[2]
ENV_FILE = BACKEND_DIR / ".env"

PLACEHOLDER_PREFIXES = (
    "change-this-",
    "sk-your-openai-api-key-here",
    "nvapi-your-nvidia-api-key-here",
    "custom-your-api-key-here",
)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(ENV_FILE),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Required secrets (no default fallback allowed)
    OPENAI_API_KEY: str
    JWT_SECRET_KEY: str
    ADMIN_PASSWORD: str

    # OpenAI configuration
    OPENAI_BASE_URL: str = ""
    OPENAI_DEFAULT_MODEL: str = "gpt-6-luna"
    OPENAI_MODELS: str = "gpt-6-luna,gpt-6.1-terra"
    OPENAI_IMAGE_MODEL: str = "gpt-image-2.5-flare"
    OPENAI_EMBEDDING_MODEL: str = "text-embedding-3-small"
    OPENAI_VISION_MODEL: str = ""
    OPENAI_STORY_MODEL: str = ""
    OPENAI_DOCENT_TEXT_MODEL: str = ""
    OPENAI_STOCK_MODEL: str = ""
    OPENAI_INTERVIEW_MODEL: str = ""
    OPENAI_SCHEDULER_MODEL: str = ""
    OPENAI_BATTLE_MODEL: str = ""
    OPENAI_GAME_MODEL: str = ""
    OPENAI_ASSISTANT_MODEL: str = ""
    OPENAI_SPEECH_MODEL: str = "gpt-4o-mini-tts"
    OPENAI_SPEECH_VOICE_FEMALE: str = "nova"
    OPENAI_SPEECH_VOICE_MALE: str = "onyx"
    OPENAI_SPEECH_VOICE_DATE_FEMALE: str = "shimmer"
    OPENAI_SPEECH_VOICE_DATE_MALE: str = "echo"
    OPENAI_MOCK_MODE: bool = False

    # NVIDIA NIM API configuration (optional API key read strictly from .env)
    NVIDIA_API_KEY: str = ""
    NVIDIA_BASE_URL: str = "https://integrate.api.nvidia.com/v1"
    NVIDIA_DEFAULT_MODEL: str = "meta/llama-3.1-70b-instruct"
    NVIDIA_MODELS: str = (
        "meta/llama-3.1-70b-instruct,"
        "meta/llama-3.3-70b-instruct,"
        "nvidia/llama-3.1-nemotron-70b-instruct,"
        "qwen/qwen2.5-72b-instruct"
    )
    # NVIDIA GenAI image model, called at {NVIDIA_GENAI_BASE_URL}/{NVIDIA_IMAGE_MODEL}
    NVIDIA_IMAGE_MODEL: str = "black-forest-labs/flux-3-image-klein"
    NVIDIA_GENAI_BASE_URL: str = "https://ai.api.nvidia.com/v1/genai"
    NVIDIA_IMAGE_STEPS: int = 50
    NVIDIA_EMBEDDING_MODEL: str = "nvidia/nemotron-3.5-embed-8b"
    # NVIDIA VLM (image understanding), called at {NVIDIA_VLM_BASE_URL}/{NVIDIA_VISION_MODEL}
    NVIDIA_VISION_MODEL: str = "google/paligemma"
    NVIDIA_VLM_BASE_URL: str = "https://ai.api.nvidia.com/v1/vlm"
    NVIDIA_VISION_MAX_TOKENS: int = 512
    NVIDIA_VISION_TOP_P: float = 0.7
    NVIDIA_SPEECH_MODEL: str = ""
    # NVIDIA Magpie TTS (NVCF Riva HTTP endpoint) used for language-study speech
    NVIDIA_TTS_URL: str = (
        "https://877104f7-e885-42b9-8de8-f6e4c6303969.invocation.api.nvcf.nvidia.com/v1/audio/synthesize"
    )
    NVIDIA_TTS_SAMPLE_RATE_HZ: int = 44100

    # Custom user-configured OpenAI-compatible API (API key read strictly from .env)
    CUSTOM_AI_API_KEY: str = ""
    CUSTOM_AI_BASE_URL: str = "http://localhost:11434/v1"
    CUSTOM_AI_DEFAULT_MODEL: str = "llama3.2"
    CUSTOM_AI_MODELS: str = "solar-open-100b,llama3.2,qwen2.5:14b,gemma2:9b"
    CUSTOM_AI_IMAGE_MODEL: str = "Qwen-Image"
    CUSTOM_AI_EMBEDDING_MODEL: str = "qwen3-embedding-4b"
    CUSTOM_AI_VISION_MODEL: str = "qwen3-vl-32b"
    CUSTOM_AI_SPEECH_MODEL: str = "cosyvoice3-0.5b"
    CUSTOM_AI_SPEECH_VOICE: str = "nova"
    CUSTOM_AI_SPEECH_VOICE_FEMALE: str = "nova"
    CUSTOM_AI_SPEECH_VOICE_MALE: str = "onyx"
    CUSTOM_AI_SPEECH_VOICE_DATE_FEMALE: str = "shimmer"
    CUSTOM_AI_SPEECH_VOICE_DATE_MALE: str = "echo"
    # Audio format requested from custom/NVIDIA (e.g. CosyVoice) TTS endpoints; many reject mp3
    CUSTOM_AI_SPEECH_FORMAT: str = "wav"
    CUSTOM_AI_STORY_MODEL: str = "solar-open-100b"
    CUSTOM_AI_SCHEDULER_MODEL: str = "solar-open-100b"

    # Database
    DATABASE_URL: str = "sqlite:///./app.db"

    # JWT
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60

    # Initial Admin account seeding
    ADMIN_USERNAME: str = "admin"
    ADMIN_NAME: str = "시스템관리자"
    ADMIN_EMAIL: str = "admin@example.com"

    # Recommendation weights & session limits
    REC_WEIGHT_CLICK: float = 0.5
    REC_WEIGHT_DURATION: float = 0.5
    MAX_SESSION_DURATION_SECONDS: int = 3600

    # CORS
    CORS_ORIGINS: str = "http://localhost:5173"

    # Today's News RSS Feed
    RSS_FEED_URL: str = "https://news.google.com/rss?hl=ko&gl=KR&ceid=KR:ko"
    RSS_NEWS_LIMIT: int = 5
    RSS_CACHE_TTL_SECONDS: int = 300

    # Today's Weather (Internet lookup, default city: 수원)
    WEATHER_DEFAULT_CITY: str = "수원"
    WEATHER_CACHE_TTL_SECONDS: int = 600

    @field_validator("OPENAI_API_KEY", "JWT_SECRET_KEY", "ADMIN_PASSWORD")
    @classmethod
    def validate_required_secret(cls, v: str, info) -> str:
        val = (v or "").strip()
        if not val:
            raise ValueError(f"{info.field_name} must be set and non-empty in .env")
        for prefix in PLACEHOLDER_PREFIXES:
            if val.startswith(prefix):
                raise ValueError(
                    f"{info.field_name} still uses a placeholder value from .env-example"
                )
        return val

    @property
    def cors_origins_list(self) -> list[str]:
        return [o.strip() for o in self.CORS_ORIGINS.split(",") if o.strip()]

    @staticmethod
    def _parse_models(raw: str, default_model: str) -> list[str]:
        items = [m.strip() for m in (raw or "").split(",") if m.strip()]
        if default_model and default_model not in items:
            items.insert(0, default_model)
        return items

    @staticmethod
    def is_key_configured(raw_key: str) -> bool:
        val = (raw_key or "").strip()
        if not val:
            return False
        for prefix in PLACEHOLDER_PREFIXES:
            if val.startswith(prefix):
                return False
        return True

    def get_provider_catalog(self) -> list[dict]:
        return [
            {
                "id": "openai",
                "label": "OPENAI API",
                "description": "OpenAI 공식 Chat Completions API (backend/.env의 OPENAI_API_KEY 사용)",
                "env_key_name": "OPENAI_API_KEY",
                "api_key_configured": self.is_key_configured(self.OPENAI_API_KEY),
                "default_base_url": self.OPENAI_BASE_URL.strip() or "https://api.openai.com/v1",
                "default_model": self.OPENAI_DEFAULT_MODEL.strip(),
                "image_model": self.OPENAI_IMAGE_MODEL.strip() or "gpt-image-2.5-flare",
                "embedding_model": self.OPENAI_EMBEDDING_MODEL.strip() or "text-embedding-3-small",
                "vision_model": self.OPENAI_VISION_MODEL.strip() or self.OPENAI_DEFAULT_MODEL.strip(),
                "speech_model": self.OPENAI_SPEECH_MODEL.strip() or "gpt-4o-mini-tts",
                "models": self._parse_models(self.OPENAI_MODELS, self.OPENAI_DEFAULT_MODEL.strip()),
                "allows_custom_base_url": False,
            },
            {
                "id": "nvidia",
                "label": "NVIDIA API",
                "description": "NVIDIA NIM OpenAI 호환 API (backend/.env의 NVIDIA_API_KEY 사용)",
                "env_key_name": "NVIDIA_API_KEY",
                "api_key_configured": self.is_key_configured(self.NVIDIA_API_KEY),
                "default_base_url": self.NVIDIA_BASE_URL.strip() or "https://integrate.api.nvidia.com/v1",
                "default_model": self.NVIDIA_DEFAULT_MODEL.strip(),
                "image_model": self.NVIDIA_IMAGE_MODEL.strip() or "black-forest-labs/flux-3-image-klein",
                "embedding_model": self.NVIDIA_EMBEDDING_MODEL.strip() or "nvidia/nemotron-3.5-embed-8b",
                "vision_model": self.NVIDIA_VISION_MODEL.strip() or "google/paligemma",
                "speech_model": self.NVIDIA_SPEECH_MODEL.strip() or "magpie-tts-multilingual",
                "models": self._parse_models(self.NVIDIA_MODELS, self.NVIDIA_DEFAULT_MODEL.strip()),
                "allows_custom_base_url": False,
            },
            {
                "id": "custom",
                "label": "사용자 설정",
                "description": "Ollama, vLLM, OpenRouter 등 OpenAI 호환 커스텀 서버 (backend/.env의 CUSTOM_AI_API_KEY 사용)",
                "env_key_name": "CUSTOM_AI_API_KEY",
                "api_key_configured": self.is_key_configured(self.CUSTOM_AI_API_KEY),
                "default_base_url": self.CUSTOM_AI_BASE_URL.strip() or "http://localhost:11434/v1",
                "default_model": self.CUSTOM_AI_DEFAULT_MODEL.strip(),
                "image_model": self.CUSTOM_AI_IMAGE_MODEL.strip() or "Qwen-Image",
                "embedding_model": self.CUSTOM_AI_EMBEDDING_MODEL.strip() or "qwen3-embedding-4b",
                "vision_model": self.CUSTOM_AI_VISION_MODEL.strip() or "qwen3-vl-32b",
                "speech_model": self.CUSTOM_AI_SPEECH_MODEL.strip() or "cosyvoice3-0.5b",
                "models": self._parse_models(self.CUSTOM_AI_MODELS, self.CUSTOM_AI_DEFAULT_MODEL.strip()),
                "allows_custom_base_url": True,
            },
        ]


@lru_cache
def get_settings() -> Settings:
    return Settings()
