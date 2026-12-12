import asyncio
import base64
import hashlib
import io
import json
import math
import re
import struct
import wave
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from html import escape as html_escape
from typing import Any, Optional

import httpx
from openai import AsyncOpenAI

from app.core.config import get_settings


def _build_local_semantic_embedding(text: str, dims: int = 128) -> list[float]:
    """Deterministic local n-gram + token semantic hash embedding (L2-normalized) for mock/fallback."""
    cleaned = re.sub(r"\s+", " ", (text or "").strip().lower())
    vec = [0.0] * dims
    if not cleaned:
        return vec

    tokens = re.findall(r"[0-9a-zA-Z가-힣]+", cleaned)
    features: list[tuple[str, float]] = []
    for tok in tokens:
        features.append((f"w:{tok}", 2.2))
        if len(tok) >= 2:
            for i in range(len(tok) - 1):
                features.append((f"b:{tok[i:i+2]}", 1.1))
        if len(tok) >= 3:
            for i in range(len(tok) - 2):
                features.append((f"t:{tok[i:i+3]}", 1.4))
    for i in range(len(tokens) - 1):
        features.append((f"p:{tokens[i]}_{tokens[i+1]}", 1.8))

    if not features:
        features.append((f"raw:{cleaned[:32]}", 1.0))

    for feat, weight in features:
        digest = hashlib.sha256(feat.encode("utf-8")).digest()
        idx = int.from_bytes(digest[:2], "big") % dims
        sign = 1.0 if (digest[2] & 1) == 0 else -1.0
        vec[idx] += sign * weight
        idx2 = int.from_bytes(digest[3:5], "big") % dims
        sign2 = 1.0 if (digest[5] & 1) == 0 else -1.0
        vec[idx2] += sign2 * (weight * 0.5)

    norm = math.sqrt(sum(v * v for v in vec))
    if norm > 1e-12:
        return [round(v / norm, 6) for v in vec]
    return vec


def _build_storyboard_svg_data_uri(
    prompt: str,
    provider: str,
    image_model: str,
    metadata: Optional[dict[str, str]] = None,
) -> str:
    """Create a rich atmospheric SVG storyboard illustration matched to story time/location/mood."""
    meta = metadata or {}
    title = (meta.get("title") or "AI Story Illustration").strip()[:36]
    location = (meta.get("location_info") or "").strip()[:40]
    time_info = (meta.get("time_info") or "").strip()[:40]
    excerpt = (meta.get("excerpt") or prompt).strip().replace("\n", " ")[:78]
    combined = f"{title} {location} {time_info} {prompt}".lower()

    # Select atmospheric sky & ground palette from time/location/weather cues
    if any(k in combined for k in ("밤", "자정", "어두", "달", "새벽", "night", "midnight")):
        sky_top, sky_mid, sky_bot = "#0f172a", "#1e1b4b", "#312e81"
        orb_color, orb_glow = "#fef08a", "#fde047"
        hill_back, hill_front = "#1e293b", "#0f172a"
        accent = "#38bdf8"
        show_stars = True
    elif any(k in combined for k in ("노을", "석양", "해질", "해 질", "황혼", "저녁", "sunset", "dusk")):
        sky_top, sky_mid, sky_bot = "#3b0764", "#be185d", "#fb923c"
        orb_color, orb_glow = "#fef3c7", "#fdba74"
        hill_back, hill_front = "#4c1d95", "#2e1065"
        accent = "#fbbf24"
        show_stars = False
    elif any(k in combined for k in ("숲", "산", "나무", "정원", "초원", "forest", "garden")):
        sky_top, sky_mid, sky_bot = "#0ea5e9", "#38bdf8", "#bae6fd"
        orb_color, orb_glow = "#fef9c3", "#fde047"
        hill_back, hill_front = "#065f46", "#064e3b"
        accent = "#34d399"
        show_stars = False
    else:
        sky_top, sky_mid, sky_bot = "#1d4ed8", "#3b82f6", "#bfdbfe"
        orb_color, orb_glow = "#fffbeb", "#fde68a"
        hill_back, hill_front = "#334155", "#1e293b"
        accent = "#818cf8"
        show_stars = False

    has_rain = any(k in combined for k in ("비", "폭풍", "소나기", "rain", "storm"))
    has_sea = any(k in combined for k in ("바다", "부두", "항구", "등대", "강", "호수", "sea", "harbor"))

    stars_svg = ""
    if show_stars:
        star_coords = [
            (90, 58, 1.8), (180, 92, 1.3), (265, 45, 2.1), (360, 74, 1.4),
            (470, 52, 1.7), (585, 86, 1.2), (690, 48, 2.0), (770, 95, 1.5),
            (145, 130, 1.1), (520, 118, 1.4), (645, 128, 1.2),
        ]
        stars_svg = "".join(
            f'<circle cx="{x}" cy="{y}" r="{r}" fill="#ffffff" opacity="0.85"/>'
            for x, y, r in star_coords
        )

    rain_svg = ""
    if has_rain:
        drops = [
            f'<line x1="{x}" y1="{y}" x2="{x - 10}" y2="{y + 28}" stroke="#e0f2fe" stroke-width="1.3" opacity="0.45"/>'
            for x in range(60, 860, 55)
            for y in (70, 150, 230)
        ]
        rain_svg = "".join(drops)

    water_svg = ""
    if has_sea:
        water_svg = (
            f'<rect x="0" y="335" width="900" height="115" fill="{sky_mid}" opacity="0.55"/>'
            f'<ellipse cx="700" cy="368" rx="95" ry="10" fill="{orb_glow}" opacity="0.28"/>'
            f'<ellipse cx="700" cy="396" rx="135" ry="8" fill="{orb_glow}" opacity="0.18"/>'
        )

    meta_line = " · ".join(p for p in (location, time_info) if p) or "AI Story Scene"
    badge_text = f"{provider.upper()} · {image_model}"

    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 900 450" width="900" height="450">
  <defs>
    <linearGradient id="skyGrad" x1="0%" y1="0%" x2="0%" y2="100%">
      <stop offset="0%" stop-color="{sky_top}"/>
      <stop offset="55%" stop-color="{sky_mid}"/>
      <stop offset="100%" stop-color="{sky_bot}"/>
    </linearGradient>
    <radialGradient id="orbGlow" cx="50%" cy="50%" r="50%">
      <stop offset="0%" stop-color="{orb_glow}" stop-opacity="0.7"/>
      <stop offset="100%" stop-color="{orb_glow}" stop-opacity="0"/>
    </radialGradient>
    <linearGradient id="captionGrad" x1="0%" y1="0%" x2="0%" y2="100%">
      <stop offset="0%" stop-color="#020617" stop-opacity="0"/>
      <stop offset="100%" stop-color="#020617" stop-opacity="0.88"/>
    </linearGradient>
  </defs>
  <rect width="900" height="450" fill="url(#skyGrad)"/>
  {stars_svg}
  <circle cx="700" cy="128" r="95" fill="url(#orbGlow)"/>
  <circle cx="700" cy="128" r="34" fill="{orb_color}"/>
  <path d="M0 325 Q160 235 320 295 T640 270 T900 310 L900 450 L0 450 Z" fill="{hill_back}" opacity="0.88"/>
  <path d="M0 365 Q210 295 430 345 T900 330 L900 450 L0 450 Z" fill="{hill_front}"/>
  {water_svg}
  {rain_svg}
  <rect x="0" y="305" width="900" height="145" fill="url(#captionGrad)"/>
  <rect x="28" y="24" width="330" height="32" rx="16" fill="#0f172a" fill-opacity="0.7" stroke="{accent}" stroke-opacity="0.5"/>
  <text x="46" y="45" fill="#f8fafc" font-family="sans-serif" font-size="13" font-weight="700">{html_escape(badge_text)}</text>
  <text x="34" y="360" fill="#f8fafc" font-family="sans-serif" font-size="22" font-weight="700">{html_escape(title)}</text>
  <text x="34" y="388" fill="{orb_color}" font-family="sans-serif" font-size="14" font-weight="600">{html_escape(meta_line)}</text>
  <text x="34" y="416" fill="#cbd5e1" font-family="sans-serif" font-size="13">{html_escape(excerpt)}</text>
</svg>"""
    encoded = base64.b64encode(svg.encode("utf-8")).decode("ascii")
    return f"data:image/svg+xml;base64,{encoded}"


def _build_mock_wav_data_uri(text: str = "") -> str:
    """Create a tiny valid WAV audio chime data URI for mock/test TTS responses."""
    sample_rate = 16000
    duration_sec = 0.28
    num_samples = int(sample_rate * duration_sec)
    freq = 523.25 if len(text or "") % 2 == 0 else 587.33
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        frames = bytearray()
        for i in range(num_samples):
            env = math.sin(math.pi * i / max(1, num_samples - 1))
            val = int(6000 * env * math.sin(2.0 * math.pi * freq * i / sample_rate))
            frames.extend(struct.pack("<h", val))
        wf.writeframes(bytes(frames))
    encoded = base64.b64encode(buf.getvalue()).decode("ascii")
    return f"data:audio/wav;base64,{encoded}"


# study language -> (Riva language code, female voice, male voice)
MAGPIE_VOICES: dict[str, tuple[str, str, str]] = {
    "en": ("en-US", "Magpie-Multilingual.EN-US.Mia", "Magpie-Multilingual.EN-US.Leo"),
    "fr": ("fr-FR", "Magpie-Multilingual.FR-FR.Mia", "Magpie-Multilingual.FR-FR.Leo"),
    "ja": ("ja-JP", "Magpie-Multilingual.JA-JP.Siwei", "Magpie-Multilingual.JA-JP.HouZhen"),
    "es": ("es-US", "Magpie-Multilingual.ES-US.Mia", "Magpie-Multilingual.ES-US.Leo"),
}


def _wrap_pcm16_as_wav(pcm: bytes, sample_rate: int, channels: int = 1) -> bytes:
    """Wrap raw 16-bit little-endian PCM (Riva LINEAR_PCM) in a WAV container for browser playback."""
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(channels)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm[: len(pcm) - (len(pcm) % 2)])
    return buf.getvalue()


# Temporary NVIDIA-side failures (e.g. 503 "content safety screening is temporarily unavailable")
NVIDIA_TRANSIENT_STATUS_CODES: frozenset[int] = frozenset({429, 502, 503, 504})
NVIDIA_TRANSIENT_RETRY_DELAYS: tuple[float, ...] = (1.0, 2.0)


class NvidiaServiceError(RuntimeError):
    """NVIDIA API returned an error; message is user-facing Korean text."""

    def __init__(self, message: str, status_code: int = 0):
        super().__init__(message)
        self.status_code = status_code

    @property
    def is_transient(self) -> bool:
        return self.status_code in NVIDIA_TRANSIENT_STATUS_CODES


def _describe_nvidia_error(status_code: int, body_text: str, what: str) -> str:
    """User-facing Korean explanation of an NVIDIA API error (keeps the raw reason for debugging)."""
    raw = (body_text or "")[:160]
    if status_code in (401, 403):
        hint = "NVIDIA API Key가 올바르지 않거나 이 모델 사용 권한이 없습니다. backend/.env의 NVIDIA_API_KEY를 확인해 주세요."
    elif status_code == 429:
        hint = "NVIDIA 호출 한도를 초과했습니다. 잠시 후 다시 시도해 주세요."
    elif status_code in (502, 503, 504):
        if "content safety" in raw.lower():
            hint = "NVIDIA의 콘텐츠 안전 심사 서비스가 일시적으로 중단되었습니다(NVIDIA 서버 측 장애). 잠시 후 다시 시도하거나 AI 모델 설정에서 다른 공급자를 선택해 주세요."
        else:
            hint = "NVIDIA 서버가 일시적으로 응답하지 않습니다. 잠시 후 다시 시도하거나 AI 모델 설정에서 다른 공급자를 선택해 주세요."
    else:
        hint = "NVIDIA 요청이 거절되었습니다."
    return f"{what} 호출 실패 (HTTP {status_code}): {hint} [원본: {raw}]"


# NVIDIA VLM accepts inline base64 images only below this size (larger ones need asset upload)
NVIDIA_VLM_INLINE_B64_LIMIT = 180_000


def _shrink_image_data_url(data_url: str, max_b64_len: int) -> str:
    """Return a JPEG data URI whose base64 payload fits max_b64_len (downscaling if needed)."""
    header, sep, b64 = (data_url or "").partition(",")
    if not sep or not header.startswith("data:image/"):
        raise RuntimeError("그림 해석에는 data:image/... 형식의 이미지가 필요합니다.")
    if len(b64) <= max_b64_len:
        return data_url
    try:
        from PIL import Image
    except ImportError as exc:  # pragma: no cover - pillow is in requirements.txt
        raise RuntimeError("큰 이미지를 줄이려면 Pillow 패키지가 필요합니다 (pip install pillow).") from exc

    img = Image.open(io.BytesIO(base64.b64decode(b64)))
    img = img.convert("RGB")
    for max_side, quality in ((1024, 85), (896, 80), (768, 80), (640, 75), (512, 70), (448, 65), (384, 60)):
        candidate = img.copy()
        candidate.thumbnail((max_side, max_side))
        buf = io.BytesIO()
        candidate.save(buf, format="JPEG", quality=quality, optimize=True)
        encoded = base64.b64encode(buf.getvalue()).decode("ascii")
        if len(encoded) <= max_b64_len:
            return f"data:image/jpeg;base64,{encoded}"
    raise RuntimeError("이미지를 NVIDIA 비전 모델 전송 크기 이하로 줄이지 못했습니다.")


def _extract_nvidia_vlm_text(resp: Any) -> str:
    """Read text from an NVIDIA VLM response (JSON chat completion or SSE stream)."""
    content_type = str(resp.headers.get("content-type", "")).lower() if hasattr(resp, "headers") else ""
    if "text/event-stream" in content_type:
        parts: list[str] = []
        for line in resp.text.splitlines():
            line = line.strip()
            if not line.startswith("data:"):
                continue
            data = line[5:].strip()
            if not data or data == "[DONE]":
                continue
            try:
                chunk = json.loads(data)
            except ValueError:
                continue
            choice = (chunk.get("choices") or [{}])[0]
            piece = (choice.get("delta") or {}).get("content") or (choice.get("message") or {}).get("content")
            if piece:
                parts.append(piece)
        return "".join(parts).strip()
    body = resp.json()
    choice = (body.get("choices") or [{}])[0] if isinstance(body, dict) else {}
    message = choice.get("message") or {}
    return str(message.get("content") or choice.get("text") or "").strip()


# OpenAI image models only accept these fixed sizes
_OPENAI_IMAGE_SIZES: tuple[tuple[int, int], ...] = ((1024, 1024), (1536, 1024), (1024, 1536))


def fit_image_size_to_display(provider: str, display_width: float, display_height: float) -> str:
    """Pick a generation size ("WxH") whose aspect ratio matches the on-screen display box.

    - openai: closest of 1024x1024 / 1536x1024 / 1024x1536
    - nvidia / custom: ~1 megapixel at the display aspect, each side a multiple of 64 (512~1536)
    """
    if not display_width or not display_height or display_width <= 0 or display_height <= 0:
        return "1024x1024"
    aspect = max(0.5, min(2.0, float(display_width) / float(display_height)))
    if (provider or "").lower() == "openai":
        w, h = min(_OPENAI_IMAGE_SIZES, key=lambda s: abs(math.log((s[0] / s[1]) / aspect)))
        return f"{w}x{h}"
    area = 1024 * 1024

    def _round64(v: float) -> int:
        return int(max(512, min(1536, round(v / 64) * 64)))

    # Round the width first, then derive the height from the display aspect (keeps the ratio closest)
    width = _round64(math.sqrt(area * aspect))
    height = _round64(width / aspect)
    return f"{width}x{height}"


def _parse_image_size(size: str, default: int = 1024) -> tuple[int, int]:
    """'1024x768' -> (1024, 768); falls back to a square default."""
    m = re.match(r"^\s*(\d+)\s*[xX*]\s*(\d+)\s*$", size or "")
    if not m:
        return default, default
    return int(m.group(1)), int(m.group(2))


def _image_mime_from_bytes(raw: bytes) -> str:
    if raw[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if raw[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        return "image/webp"
    return "image/png"


def _extract_nvidia_genai_image(body: Any) -> str:
    """Turn an NVIDIA GenAI image response into a data URI (or URL).

    Handles {"artifacts": [{"base64": ..., "finishReason": ...}]}, {"image": ...},
    {"images": [...]} and OpenAI-like {"data": [{"b64_json"|"url": ...}]} shapes.
    """
    if not isinstance(body, dict):
        raise RuntimeError("이미지 생성 응답 형식이 올바르지 않습니다.")
    candidate: Any = None
    artifacts = body.get("artifacts")
    if isinstance(artifacts, list) and artifacts:
        first = artifacts[0] if isinstance(artifacts[0], dict) else {}
        reason = str(first.get("finishReason") or "").upper()
        if reason in ("CONTENT_FILTERED", "ERROR"):
            raise RuntimeError(f"이미지 생성이 거부되었습니다 (finishReason={reason}).")
        candidate = first.get("base64") or first.get("image")
    if candidate is None:
        candidate = body.get("image")
    if candidate is None and isinstance(body.get("images"), list) and body["images"]:
        candidate = body["images"][0]
    if candidate is None and isinstance(body.get("data"), list) and body["data"]:
        first = body["data"][0] if isinstance(body["data"][0], dict) else {}
        candidate = first.get("b64_json") or first.get("url")
    if isinstance(candidate, dict):
        candidate = candidate.get("base64") or candidate.get("b64_json") or candidate.get("url")
    if not isinstance(candidate, str) or not candidate.strip():
        raise RuntimeError("이미지 생성 응답에 유효한 이미지 데이터가 없습니다.")
    candidate = candidate.strip()
    if candidate.startswith(("data:", "http://", "https://")):
        return candidate
    raw = base64.b64decode(candidate[:64] + "=" * (-len(candidate[:64]) % 4))
    return f"data:{_image_mime_from_bytes(raw)};base64,{candidate}"


def _detect_audio_mime(raw_bytes: bytes, fallback_format: str = "mp3") -> str:
    if len(raw_bytes) >= 12 and raw_bytes[:4] == b"RIFF" and raw_bytes[8:12] == b"WAVE":
        return "audio/wav"
    if raw_bytes[:4] == b"OggS":
        return "audio/ogg"
    if raw_bytes[:4] == b"fLaC":
        return "audio/flac"
    if raw_bytes[:3] == b"ID3" or (len(raw_bytes) >= 2 and raw_bytes[0] == 0xFF and (raw_bytes[1] & 0xE0) == 0xE0):
        return "audio/mpeg"
    fmt = (fallback_format or "mp3").lower().strip()
    if fmt == "wav":
        return "audio/wav"
    if fmt == "opus":
        return "audio/opus"
    if fmt == "aac":
        return "audio/aac"
    if fmt == "flac":
        return "audio/flac"
    return "audio/mpeg"


@dataclass(frozen=True)
class ActiveAIConfig:
    provider: str
    model: str
    custom_base_url: Optional[str] = None
    temperature: float = 0.7
    service_key: Optional[str] = None
    slot_overrides: Optional[dict[str, dict[str, Optional[str]]]] = None


_active_ai_config: ContextVar[Optional[ActiveAIConfig]] = ContextVar(
    "active_ai_config", default=None
)


@contextmanager
def use_active_ai_config(config: Optional[ActiveAIConfig]):
    token = _active_ai_config.set(config)
    try:
        yield
    finally:
        _active_ai_config.reset(token)


def get_active_ai_config() -> Optional[ActiveAIConfig]:
    return _active_ai_config.get()


class OpenAIClientWrapper:
    """Common multi-provider OpenAI-compatible wrapper (OpenAI / NVIDIA / Custom).

    All API keys are strictly loaded from backend/.env; active provider & model are
    automatically resolved from the logged-in user's AI settings when bound via
    use_active_ai_config().
    """

    def _resolve_provider_connection(
        self,
        provider: str,
        custom_base_url: Optional[str],
    ) -> tuple[str, Optional[str], str, bool, Optional[AsyncOpenAI]]:
        settings = get_settings()
        prov = (provider or "openai").lower()
        if prov == "nvidia":
            base_url: Optional[str] = settings.NVIDIA_BASE_URL.strip() or "https://integrate.api.nvidia.com/v1"
            api_key = settings.NVIDIA_API_KEY.strip()
            key_configured = settings.is_key_configured(api_key)
        elif prov == "custom":
            base_url = (
                (custom_base_url or "").strip()
                or settings.CUSTOM_AI_BASE_URL.strip()
                or "http://localhost:11434/v1"
            )
            api_key = settings.CUSTOM_AI_API_KEY.strip()
            key_configured = settings.is_key_configured(api_key)
        else:
            prov = "openai"
            base_url = settings.OPENAI_BASE_URL.strip() or None
            api_key = settings.OPENAI_API_KEY.strip()
            key_configured = settings.is_key_configured(api_key)

        async_client: Optional[AsyncOpenAI] = None
        if not self._mock_mode:
            if prov == "nvidia" and not key_configured:
                async_client = None
            else:
                effective_key = api_key if key_configured else "not-required"
                client_kwargs: dict[str, Any] = {"api_key": effective_key}
                if base_url:
                    client_kwargs["base_url"] = base_url
                async_client = AsyncOpenAI(**client_kwargs)

        return prov, base_url, api_key, key_configured, async_client

    def __init__(self, active_config: Optional[ActiveAIConfig] = None) -> None:
        settings = get_settings()
        cfg = active_config or _active_ai_config.get()

        self._mock_mode = settings.OPENAI_MOCK_MODE
        self._default_temperature = cfg.temperature if cfg else 0.7
        self._service_key = cfg.service_key if cfg else None
        slot_overrides = (cfg.slot_overrides if cfg and cfg.slot_overrides else {}) or {}

        global_provider = (cfg.provider if cfg else "openai").lower()
        global_model = (cfg.model if cfg else "").strip()
        global_custom_url = cfg.custom_base_url if cfg else None

        # 1) Text slot (chat_completion)
        text_ov = slot_overrides.get("text") or {}
        text_prov_raw = (text_ov.get("provider") or global_provider).lower()
        text_custom_url = text_ov.get("custom_base_url") or global_custom_url
        (
            self._provider,
            self._base_url,
            self._api_key,
            self._key_configured,
            self._client,
        ) = self._resolve_provider_connection(text_prov_raw, text_custom_url)

        explicit_text_model = (text_ov.get("model") or "").strip()
        if explicit_text_model:
            self._default_model = explicit_text_model
        else:
            from app.core.service_model_specs import resolve_default_slot_model

            same_prov_as_global = self._provider == global_provider
            base_candidate = global_model if same_prov_as_global else None
            self._default_model = resolve_default_slot_model(
                service_key=self._service_key,
                slot_key="text",
                provider=self._provider,
                global_model=base_candidate,
            )

        # 2) Image slot (generate_image)
        img_ov = slot_overrides.get("image") or {}
        img_prov_raw = (img_ov.get("provider") or global_provider).lower()
        img_custom_url = img_ov.get("custom_base_url") or global_custom_url
        if img_prov_raw == self._provider and img_custom_url == text_custom_url:
            self._image_provider = self._provider
            self._image_client = self._client
        else:
            (
                self._image_provider,
                _,
                _,
                _,
                self._image_client,
            ) = self._resolve_provider_connection(img_prov_raw, img_custom_url)

        explicit_img_model = (img_ov.get("model") or "").strip()
        if explicit_img_model:
            self._image_model = explicit_img_model
        elif self._image_provider == "nvidia":
            self._image_model = settings.NVIDIA_IMAGE_MODEL.strip() or "black-forest-labs/flux-3-image-klein"
        elif self._image_provider == "custom":
            self._image_model = settings.CUSTOM_AI_IMAGE_MODEL.strip() or "Qwen-Image"
        else:
            self._image_model = settings.OPENAI_IMAGE_MODEL.strip() or "gpt-image-2.5-flare"

        # 3) Vision slot (vision_completion)
        vis_ov = slot_overrides.get("vision") or {}
        vis_prov_raw = (vis_ov.get("provider") or global_provider).lower()
        vis_custom_url = vis_ov.get("custom_base_url") or global_custom_url
        if vis_prov_raw == self._provider and vis_custom_url == text_custom_url:
            self._vision_provider = self._provider
            self._vision_client = self._client
        else:
            (
                self._vision_provider,
                _,
                _,
                _,
                self._vision_client,
            ) = self._resolve_provider_connection(vis_prov_raw, vis_custom_url)

        explicit_vis_model = (vis_ov.get("model") or "").strip()
        if explicit_vis_model:
            self._vision_model = explicit_vis_model
        else:
            from app.core.service_model_specs import resolve_default_slot_model

            same_vis_prov = self._vision_provider == global_provider
            self._vision_model = resolve_default_slot_model(
                service_key=self._service_key,
                slot_key="vision",
                provider=self._vision_provider,
                global_model=global_model if same_vis_prov else None,
            )

        # 4) Embedding slot (create_embeddings)
        emb_ov = slot_overrides.get("embedding") or {}
        emb_prov_raw = (emb_ov.get("provider") or global_provider).lower()
        emb_custom_url = emb_ov.get("custom_base_url") or global_custom_url
        if emb_prov_raw == self._provider and emb_custom_url == text_custom_url:
            self._embedding_provider = self._provider
            self._embedding_client = self._client
        else:
            (
                self._embedding_provider,
                _,
                _,
                _,
                self._embedding_client,
            ) = self._resolve_provider_connection(emb_prov_raw, emb_custom_url)

        explicit_emb_model = (emb_ov.get("model") or "").strip()
        if explicit_emb_model:
            self._embedding_model = explicit_emb_model
        else:
            from app.core.service_model_specs import resolve_default_slot_model

            self._embedding_model = resolve_default_slot_model(
                service_key=self._service_key,
                slot_key="embedding",
                provider=self._embedding_provider,
                global_model=None,
            )

        # 5) Speech / TTS slot (generate_speech)
        speech_ov = slot_overrides.get("speech") or {}
        from app.core.service_model_specs import resolve_default_slot_provider

        # Language-study apps speak through NVIDIA Magpie TTS unless the user picked a speech provider
        default_speech_prov = resolve_default_slot_provider(self._service_key, "speech", global_provider)
        speech_prov_raw = (speech_ov.get("provider") or default_speech_prov).lower()
        speech_custom_url = speech_ov.get("custom_base_url") or global_custom_url
        if speech_prov_raw == self._provider and speech_custom_url == text_custom_url:
            self._speech_provider = self._provider
            self._speech_base_url = self._base_url
            self._speech_client = self._client
        else:
            (
                self._speech_provider,
                self._speech_base_url,
                _,
                _,
                self._speech_client,
            ) = self._resolve_provider_connection(speech_prov_raw, speech_custom_url)

        explicit_speech_model = (speech_ov.get("model") or "").strip()
        if explicit_speech_model:
            self._speech_model = explicit_speech_model
        else:
            from app.core.service_model_specs import resolve_default_slot_model

            self._speech_model = resolve_default_slot_model(
                service_key=self._service_key,
                slot_key="speech",
                provider=self._speech_provider,
                global_model=None,
            )

    @property
    def provider(self) -> str:
        return self._provider

    @property
    def default_model(self) -> str:
        return self._default_model

    @property
    def image_provider(self) -> str:
        return self._image_provider

    @property
    def image_model(self) -> str:
        return self._image_model

    @property
    def vision_provider(self) -> str:
        return self._vision_provider

    @property
    def vision_model(self) -> str:
        return self._vision_model

    @property
    def embedding_provider(self) -> str:
        return self._embedding_provider

    @property
    def embedding_model(self) -> str:
        return self._embedding_model

    @property
    def speech_provider(self) -> str:
        return self._speech_provider

    @property
    def speech_model(self) -> str:
        return self._speech_model

    @property
    def speech_base_url(self) -> Optional[str]:
        return self._speech_base_url

    async def generate_speech(
        self,
        text: str,
        model: Optional[str] = None,
        voice: Optional[str] = None,
        gender: Optional[str] = None,
        tone: Optional[str] = None,
        response_format: Optional[str] = None,
        language: Optional[str] = None,
    ) -> dict[str, Any]:
        """Synthesize spoken audio using the configured Speech/TTS slot.

        - openai -> OPENAI_SPEECH_MODEL (gpt-4o-mini-tts)
        - custom -> CUSTOM_AI_SPEECH_MODEL (cosyvoice3-0.5b)
        - gender: 'male' selects male voice, otherwise female voice
        - tone: 'date' selects a warmer, more intimate voice/pacing/instructions
        - language: study language code (en/fr/ja/es) used to pick the NVIDIA Magpie voice
        - response_format: defaults to mp3 for OpenAI and CUSTOM_AI_SPEECH_FORMAT (wav) for
          custom/NVIDIA endpoints, which often reject mp3 and would otherwise need a retry call
        """
        settings = get_settings()
        cleaned = re.sub(r"\s+", " ", (text or "").strip())[:1500]
        if not cleaned:
            raise ValueError("읽어줄 영어 문장이 비어 있습니다.")

        target_model = (model or self._speech_model).strip() or "cosyvoice3-0.5b"
        speech_prov = self._speech_provider
        if not response_format:
            response_format = (
                "mp3"
                if speech_prov == "openai"
                else (settings.CUSTOM_AI_SPEECH_FORMAT.strip().lower() or "wav")
            )
        norm_gender = "male" if str(gender or "").strip().lower() == "male" else "female"
        norm_tone = "date" if str(tone or "").strip().lower() in ("date", "intimate", "warm") else "default"
        is_date_tone = norm_tone == "date"

        if voice and str(voice).strip():
            target_voice = str(voice).strip()
        elif speech_prov == "openai":
            if is_date_tone:
                target_voice = (
                    settings.OPENAI_SPEECH_VOICE_DATE_MALE.strip()
                    if norm_gender == "male"
                    else settings.OPENAI_SPEECH_VOICE_DATE_FEMALE.strip()
                ) or ("echo" if norm_gender == "male" else "shimmer")
            else:
                target_voice = (
                    settings.OPENAI_SPEECH_VOICE_MALE.strip()
                    if norm_gender == "male"
                    else settings.OPENAI_SPEECH_VOICE_FEMALE.strip()
                ) or ("onyx" if norm_gender == "male" else "nova")
        else:
            if is_date_tone:
                target_voice = (
                    settings.CUSTOM_AI_SPEECH_VOICE_DATE_MALE.strip()
                    if norm_gender == "male"
                    else settings.CUSTOM_AI_SPEECH_VOICE_DATE_FEMALE.strip()
                ) or ("echo" if norm_gender == "male" else "shimmer")
            else:
                target_voice = (
                    settings.CUSTOM_AI_SPEECH_VOICE_MALE.strip()
                    if norm_gender == "male"
                    else (
                        settings.CUSTOM_AI_SPEECH_VOICE_FEMALE.strip()
                        or settings.CUSTOM_AI_SPEECH_VOICE.strip()
                    )
                ) or ("onyx" if norm_gender == "male" else "nova")

        if self._mock_mode:
            return {
                "audio_url": _build_mock_wav_data_uri(cleaned),
                "mime_type": "audio/wav",
                "speech_provider": speech_prov,
                "speech_model": target_model,
                "voice": target_voice,
                "gender": norm_gender,
                "tone": norm_tone,
                "base_url": self._speech_base_url,
                "is_mock": True,
                "is_fallback": False,
                "fallback_notice": None,
            }

        if self._speech_client is None:
            return {
                "audio_url": None,
                "mime_type": None,
                "speech_provider": speech_prov,
                "speech_model": target_model,
                "voice": target_voice,
                "gender": norm_gender,
                "tone": norm_tone,
                "base_url": self._speech_base_url,
                "is_mock": False,
                "is_fallback": True,
                "fallback_notice": (
                    f"선택한 음성 공급자({speech_prov.upper()})의 API Key가 설정되지 않아 브라우저 기본 음성으로 재생합니다."
                ),
            }

        if speech_prov == "nvidia":
            return await self._synthesize_magpie(
                cleaned, language=language, gender=norm_gender, tone=norm_tone, voice=voice
            )

        try:
            speech_kwargs: dict[str, Any] = {
                "model": target_model,
                "voice": target_voice,
                "input": cleaned,
                "response_format": response_format,
            }
            if is_date_tone:
                speech_kwargs["speed"] = 0.95
                if speech_prov == "openai" and "gpt-4o" in target_model.lower():
                    speech_kwargs["instructions"] = (
                        "Speak in a warm, affectionate, relaxed, and friendly conversational tone "
                        "like a close romantic partner on a pleasant date."
                    )

            try:
                response = await self._speech_client.audio.speech.create(**speech_kwargs)
            except Exception:
                # Fallback if custom/legacy TTS endpoint rejects instructions, speed, or response_format
                response = await self._speech_client.audio.speech.create(
                    model=target_model,
                    voice=target_voice,
                    input=cleaned,
                )

            raw_bytes = getattr(response, "content", None)
            if not raw_bytes and hasattr(response, "aread"):
                raw_bytes = await response.aread()
            if not raw_bytes and hasattr(response, "read"):
                raw_bytes = response.read()
            if not raw_bytes:
                raise RuntimeError("음성 생성 응답에 오디오 데이터가 없습니다.")

            mime_type = _detect_audio_mime(raw_bytes, fallback_format=response_format)
            encoded = base64.b64encode(raw_bytes).decode("ascii")
            return {
                "audio_url": f"data:{mime_type};base64,{encoded}",
                "mime_type": mime_type,
                "speech_provider": speech_prov,
                "speech_model": target_model,
                "voice": target_voice,
                "gender": norm_gender,
                "tone": norm_tone,
                "base_url": self._speech_base_url,
                "is_mock": False,
                "is_fallback": False,
                "fallback_notice": None,
            }
        except Exception as exc:
            return {
                "audio_url": None,
                "mime_type": None,
                "speech_provider": speech_prov,
                "speech_model": target_model,
                "voice": target_voice,
                "gender": norm_gender,
                "tone": norm_tone,
                "base_url": self._speech_base_url,
                "is_mock": False,
                "is_fallback": True,
                "fallback_notice": (
                    f"음성 모델({speech_prov.upper()} · {target_model}) 호출 실패로 브라우저 기본 음성으로 재생합니다: {str(exc)[:160]}"
                ),
            }

    async def _synthesize_magpie(
        self,
        text: str,
        language: Optional[str],
        gender: str,
        tone: str,
        voice: Optional[str] = None,
    ) -> dict[str, Any]:
        """Synthesize speech via NVIDIA Magpie TTS (NVCF Riva HTTP /v1/audio/synthesize)."""
        settings = get_settings()
        lang_key = (language or "en").strip().lower()
        if lang_key not in MAGPIE_VOICES:
            # e.g. Korean: no Magpie voice configured -> let the browser's own voice read it
            return {
                "audio_url": None,
                "mime_type": None,
                "speech_provider": "nvidia",
                "speech_model": self._speech_model,
                "voice": None,
                "language": lang_key,
                "gender": gender,
                "tone": tone,
                "base_url": settings.NVIDIA_TTS_URL.strip(),
                "is_mock": False,
                "is_fallback": True,
                "fallback_notice": (
                    f"NVIDIA Magpie TTS에 '{lang_key}' 언어 음성이 없어 브라우저 기본 음성으로 읽어 드립니다."
                ),
            }
        lang_code, female_voice, male_voice = MAGPIE_VOICES[lang_key]
        target_voice = (
            str(voice).strip()
            if voice and str(voice).strip().startswith("Magpie")
            else (male_voice if gender == "male" else female_voice)
        )
        sample_rate = int(settings.NVIDIA_TTS_SAMPLE_RATE_HZ or 44100)
        url = settings.NVIDIA_TTS_URL.strip()
        base_info = {
            "speech_provider": "nvidia",
            "speech_model": self._speech_model,
            "voice": target_voice,
            "language": lang_code,
            "gender": gender,
            "tone": tone,
            "base_url": url,
            "is_mock": False,
        }
        try:
            async with httpx.AsyncClient(timeout=60) as http:
                resp = await http.post(
                    url,
                    headers={"Authorization": f"Bearer {settings.NVIDIA_API_KEY.strip()}"},
                    files={
                        "text": (None, text),
                        "language": (None, lang_code),
                        "voice": (None, target_voice),
                        "encoding": (None, "LINEAR_PCM"),
                        "sample_rate_hz": (None, str(sample_rate)),
                    },
                )
            if resp.status_code != 200:
                raise RuntimeError(f"HTTP {resp.status_code}: {resp.text[:120]}")
            raw_bytes = resp.content
            if not raw_bytes:
                raise RuntimeError("음성 생성 응답에 오디오 데이터가 없습니다.")
            if raw_bytes[:4] != b"RIFF":
                raw_bytes = _wrap_pcm16_as_wav(raw_bytes, sample_rate)
            encoded = base64.b64encode(raw_bytes).decode("ascii")
            return {
                **base_info,
                "audio_url": f"data:audio/wav;base64,{encoded}",
                "mime_type": "audio/wav",
                "is_fallback": False,
                "fallback_notice": None,
            }
        except Exception as exc:
            return {
                **base_info,
                "audio_url": None,
                "mime_type": None,
                "is_fallback": True,
                "fallback_notice": (
                    f"음성 모델(NVIDIA · Magpie TTS) 호출 실패로 브라우저 기본 음성으로 재생합니다: {str(exc)[:160]}"
                ),
            }

    async def create_embeddings(
        self,
        texts: list[str],
        model: Optional[str] = None,
        input_type: str = "passage",
    ) -> dict[str, Any]:
        """Compute embedding vectors for one or more text paragraphs.

        Provider defaults:
        - openai -> text-embedding-3-small
        - nvidia -> nvidia/nemotron-3.5-embed-8b
        - custom -> qwen3-embedding-4b
        """
        cleaned = [str(t or "").strip() for t in texts if str(t or "").strip()]
        target_model = (model or self._embedding_model).strip()
        emb_prov = self._embedding_provider

        if not cleaned:
            return {
                "vectors": [],
                "provider": emb_prov,
                "embedding_model": target_model,
                "is_fallback": False,
                "fallback_notice": None,
            }

        if self._mock_mode or self._embedding_client is None:
            is_fb = not self._mock_mode
            return {
                "vectors": [_build_local_semantic_embedding(t) for t in cleaned],
                "provider": emb_prov,
                "embedding_model": target_model,
                "is_fallback": is_fb,
                "fallback_notice": (
                    f"선택한 공급자({emb_prov.upper()}) API Key가 미설정되어 로컬 시맨틱 임베딩으로 계산했습니다."
                    if is_fb
                    else None
                ),
            }

        try:
            create_kwargs: dict[str, Any] = {
                "model": target_model,
                "input": cleaned,
            }
            if emb_prov == "nvidia":
                create_kwargs["extra_body"] = {
                    "input_type": "query" if input_type == "query" else "passage",
                    "truncate": "END",
                }
            try:
                response = await self._embedding_client.embeddings.create(**create_kwargs)
            except Exception:
                if "extra_body" not in create_kwargs:
                    raise
                create_kwargs.pop("extra_body", None)
                response = await self._embedding_client.embeddings.create(**create_kwargs)

            items = sorted(list(response.data or []), key=lambda x: getattr(x, "index", 0))
            vectors = [[float(v) for v in item.embedding] for item in items]
            if len(vectors) != len(cleaned):
                raise RuntimeError("임베딩 응답 벡터 개수가 입력 문단 수와 일치하지 않습니다.")
            return {
                "vectors": vectors,
                "provider": emb_prov,
                "embedding_model": target_model,
                "is_fallback": False,
                "fallback_notice": None,
            }
        except Exception as exc:
            return {
                "vectors": [_build_local_semantic_embedding(t) for t in cleaned],
                "provider": emb_prov,
                "embedding_model": target_model,
                "is_fallback": True,
                "fallback_notice": (
                    f"임베딩 모델({target_model}) 호출 실패로 로컬 시맨틱 임베딩을 대신 사용했습니다: {str(exc)[:160]}"
                ),
            }

    async def vision_completion(
        self,
        *,
        prompt: str,
        image_data_url: str,
        system_prompt: Optional[str] = None,
        model: Optional[str] = None,
        temperature: Optional[float] = None,
        max_tokens: int = 1200,
    ) -> dict[str, Any]:
        """Analyze and describe an image using the provider's configured Vision model.

        - openai -> OpenAI default model (e.g. gpt-4o-mini)
        - nvidia -> google/paligemma via NVIDIA VLM endpoint ({NVIDIA_VLM_BASE_URL}/{model})
        - custom -> qwen3-vl-32b
        """
        target_model = (model or self._vision_model).strip()
        target_temp = self._default_temperature if temperature is None else temperature

        if self._mock_mode:
            return {
                "text": f"[MockVision:{self._vision_provider}:{target_model}] {prompt}",
                "provider": self._vision_provider,
                "vision_model": target_model,
                "is_mock": True,
            }

        if self._vision_client is None:
            raise RuntimeError(
                f"선택한 공급자({self._vision_provider.upper()})의 API Key가 backend/.env에 설정되어 있지 않습니다."
            )

        if self._vision_provider == "nvidia":
            return await self._vision_completion_nvidia_vlm(
                prompt=prompt,
                image_data_url=image_data_url,
                system_prompt=system_prompt,
                target_model=target_model,
                temperature=target_temp,
                max_tokens=max_tokens,
            )

        is_paligemma = "paligemma" in target_model.lower()
        if is_paligemma:
            # NVIDIA NIM google/paligemma works best with a single user turn (no separate system role)
            combined_prompt = (
                f"{system_prompt}\n\n{prompt}".strip() if system_prompt else prompt
            )
            messages: list[dict[str, Any]] = [
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": combined_prompt},
                        {"type": "image_url", "image_url": {"url": image_data_url}},
                    ],
                }
            ]
        else:
            messages = []
            if system_prompt:
                messages.append({"role": "system", "content": system_prompt})
            messages.append(
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": prompt},
                        {"type": "image_url", "image_url": {"url": image_data_url}},
                    ],
                }
            )

        try:
            response = await self._vision_client.chat.completions.create(
                model=target_model,
                messages=messages,
                temperature=target_temp,
                max_tokens=max_tokens,
            )
            text = (response.choices[0].message.content or "").strip()
        except Exception:
            if not is_paligemma:
                raise
            # Fallback for classic NVIDIA NIM PaliGemma inline <img> tag payload format
            fallback_prompt = (
                f"{prompt} <img src=\"{image_data_url}\" />"
            )
            response = await self._vision_client.chat.completions.create(
                model=target_model,
                messages=[{"role": "user", "content": fallback_prompt}],
                temperature=min(target_temp, 0.4),
                max_tokens=max_tokens,
            )
            text = (response.choices[0].message.content or "").strip()

        return {
            "text": text,
            "provider": self._vision_provider,
            "vision_model": target_model,
            "is_mock": False,
        }

    async def _vision_completion_nvidia_vlm(
        self,
        *,
        prompt: str,
        image_data_url: str,
        system_prompt: Optional[str],
        target_model: str,
        temperature: float,
        max_tokens: int,
    ) -> dict[str, Any]:
        """Image understanding via NVIDIA VLM (POST {NVIDIA_VLM_BASE_URL}/{model}).

        Single user turn with text + inline image (image_url is a plain data-URI string).
        Images above NVIDIA's inline limit are downscaled first.
        """
        settings = get_settings()
        combined_prompt = f"{system_prompt}\n\n{prompt}".strip() if system_prompt else prompt
        inline_image = _shrink_image_data_url(image_data_url, NVIDIA_VLM_INLINE_B64_LIMIT)
        url = f"{settings.NVIDIA_VLM_BASE_URL.strip().rstrip('/')}/{target_model.strip('/')}"
        payload: dict[str, Any] = {
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": combined_prompt},
                        {"type": "image_url", "image_url": inline_image},
                    ],
                }
            ],
            "max_tokens": max(1, min(int(max_tokens), int(settings.NVIDIA_VISION_MAX_TOKENS or 512))),
            "temperature": float(temperature),
            "top_p": float(settings.NVIDIA_VISION_TOP_P),
            "stream": False,
        }
        headers = {
            "Authorization": f"Bearer {settings.NVIDIA_API_KEY.strip()}",
            "Accept": "application/json",
        }
        async with httpx.AsyncClient(timeout=120) as http:
            for attempt in range(len(NVIDIA_TRANSIENT_RETRY_DELAYS) + 1):
                resp = await http.post(url, headers=headers, json=payload)
                if resp.status_code not in NVIDIA_TRANSIENT_STATUS_CODES:
                    break
                if attempt < len(NVIDIA_TRANSIENT_RETRY_DELAYS):
                    await asyncio.sleep(NVIDIA_TRANSIENT_RETRY_DELAYS[attempt])
        if resp.status_code != 200:
            raise NvidiaServiceError(
                _describe_nvidia_error(resp.status_code, resp.text, f"NVIDIA 비전 모델({target_model})"),
                status_code=resp.status_code,
            )
        text = _extract_nvidia_vlm_text(resp)
        if not text:
            raise RuntimeError(f"NVIDIA 비전 모델({target_model}) 응답에 설명 텍스트가 없습니다.")
        return {
            "text": text,
            "provider": "nvidia",
            "vision_model": target_model,
            "is_mock": False,
        }

    async def generate_image(
        self,
        prompt: str,
        model: Optional[str] = None,
        size: str = "1024x1024",
        metadata: Optional[dict[str, str]] = None,
    ) -> dict[str, Any]:
        """Generate an illustration using the provider's configured image model.

        - openai -> gpt-image-2.5-flare (never text LLM)
        - nvidia -> black-forest-labs/flux-3-image-klein (NVIDIA GenAI endpoint, not OpenAI-compatible)
        - custom -> Qwen-Image
        """
        target_model = (model or self._image_model).strip()
        img_prov = self._image_provider

        if self._mock_mode:
            return {
                "image_url": _build_storyboard_svg_data_uri(
                    prompt=prompt,
                    provider=img_prov,
                    image_model=target_model,
                    metadata=metadata,
                ),
                "image_model": target_model,
                "provider": img_prov,
                "image_prompt": prompt,
                "is_fallback": False,
                "fallback_notice": None,
            }

        if self._image_client is None:
            return {
                "image_url": _build_storyboard_svg_data_uri(
                    prompt=prompt,
                    provider=img_prov,
                    image_model=target_model,
                    metadata=metadata,
                ),
                "image_model": target_model,
                "provider": img_prov,
                "image_prompt": prompt,
                "is_fallback": True,
                "fallback_notice": (
                    f"선택한 공급자({img_prov.upper()})의 API Key가 설정되지 않아 "
                    f"{target_model} 대신 스토리보드 삽화로 표시했습니다."
                ),
            }

        if img_prov == "nvidia":
            return await self._generate_image_nvidia_genai(prompt, target_model, size, metadata)

        try:
            response = await self._image_client.images.generate(
                model=target_model,
                prompt=prompt,
                size=size,
                n=1,
            )
            first = response.data[0] if getattr(response, "data", None) else None
            b64_data = getattr(first, "b64_json", None) if first is not None else None
            url_data = getattr(first, "url", None) if first is not None else None

            if b64_data:
                image_url = f"data:image/png;base64,{b64_data}"
            elif url_data:
                image_url = url_data
            else:
                raise RuntimeError("이미지 생성 응답에 유효한 이미지 데이터가 없습니다.")

            return {
                "image_url": image_url,
                "image_model": target_model,
                "provider": img_prov,
                "image_prompt": prompt,
                "is_fallback": False,
                "fallback_notice": None,
            }
        except Exception as exc:
            return {
                "image_url": _build_storyboard_svg_data_uri(
                    prompt=prompt,
                    provider=img_prov,
                    image_model=target_model,
                    metadata=metadata,
                ),
                "image_model": target_model,
                "provider": img_prov,
                "image_prompt": prompt,
                "is_fallback": True,
                "fallback_notice": (
                    f"이미지 모델({target_model}) 호출 중 응답 오류로 스토리보드 삽화를 대신 표시했습니다: {str(exc)[:180]}"
                ),
            }

    async def _generate_image_nvidia_genai(
        self,
        prompt: str,
        target_model: str,
        size: str,
        metadata: Optional[dict[str, str]],
    ) -> dict[str, Any]:
        """Text-to-image via NVIDIA GenAI (POST {NVIDIA_GENAI_BASE_URL}/{model}, JSON body)."""
        settings = get_settings()
        width, height = _parse_image_size(size)
        url = f"{settings.NVIDIA_GENAI_BASE_URL.strip().rstrip('/')}/{target_model.strip('/')}"
        payload: dict[str, Any] = {
            "prompt": prompt,
            "width": width,
            "height": height,
            "steps": int(settings.NVIDIA_IMAGE_STEPS or 50),
        }
        try:
            async with httpx.AsyncClient(timeout=180) as http:
                resp = await http.post(
                    url,
                    headers={
                        "Authorization": f"Bearer {settings.NVIDIA_API_KEY.strip()}",
                        "Accept": "application/json",
                    },
                    json=payload,
                )
            if resp.status_code != 200:
                raise RuntimeError(f"HTTP {resp.status_code}: {resp.text[:160]}")
            image_url = _extract_nvidia_genai_image(resp.json())
            return {
                "image_url": image_url,
                "image_model": target_model,
                "provider": "nvidia",
                "image_prompt": prompt,
                "is_fallback": False,
                "fallback_notice": None,
            }
        except Exception as exc:
            return {
                "image_url": _build_storyboard_svg_data_uri(
                    prompt=prompt,
                    provider="nvidia",
                    image_model=target_model,
                    metadata=metadata,
                ),
                "image_model": target_model,
                "provider": "nvidia",
                "image_prompt": prompt,
                "is_fallback": True,
                "fallback_notice": (
                    f"이미지 모델({target_model}) 호출 중 응답 오류로 스토리보드 삽화를 대신 표시했습니다: {str(exc)[:180]}"
                ),
            }

    async def chat_completion(
        self,
        messages: list[dict[str, str]],
        model: Optional[str] = None,
        temperature: Optional[float] = None,
        **kwargs: Any,
    ) -> str:
        target_model = model or self._default_model
        target_temp = self._default_temperature if temperature is None else temperature

        if self._mock_mode:
            last_user = next(
                (m["content"] for m in reversed(messages) if m.get("role") == "user"),
                "",
            )
            return f"[Mock:{self._provider}:{target_model}] {last_user}"

        if self._client is None:
            raise RuntimeError(
                f"선택한 공급자({self._provider.upper()})의 API Key가 backend/.env에 설정되어 있지 않습니다."
            )

        response = await self._client.chat.completions.create(
            model=target_model,
            messages=messages,
            temperature=target_temp,
            **kwargs,
        )
        return response.choices[0].message.content or ""


def get_openai_client() -> OpenAIClientWrapper:
    return OpenAIClientWrapper()
