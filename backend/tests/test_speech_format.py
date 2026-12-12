"""TTS 요청 방식.

- OpenAI는 mp3, Custom(CosyVoice 등)은 처음부터 wav로 요청해 재시도 호출을 없앱니다.
- NVIDIA는 Magpie TTS(/v1/audio/synthesize)로 언어별 음성(여성/남성)을 사용합니다.
- 영어·프랑스어·일본어·스페인어 공부(app-11/13/14/15)는 NVIDIA Key가 있으면 기본으로 Magpie TTS를 씁니다.
"""

import asyncio
import struct

import pytest

from app.core import openai_client as oc
from app.core.config import get_settings
from app.core.openai_client import ActiveAIConfig, OpenAIClientWrapper, get_openai_client

WAV_BYTES = b"RIFF\x24\x00\x00\x00WAVEfmt " + b"\x00" * 32


class _FakeSpeech:
    def __init__(self, reject_mp3: bool):
        self.calls: list[dict] = []
        self.reject_mp3 = reject_mp3

    async def create(self, **kwargs):
        self.calls.append(kwargs)
        if self.reject_mp3 and kwargs.get("response_format") == "mp3":
            raise RuntimeError("지원하지 않는 형식 'mp3' (wav 등)")

        class _Resp:
            content = WAV_BYTES

        return _Resp()


class _FakeClient:
    def __init__(self, reject_mp3: bool):
        self.audio = type("A", (), {})()
        self.audio.speech = _FakeSpeech(reject_mp3)


@pytest.mark.parametrize("provider, expected_format", [("custom", "wav"), ("openai", "mp3")])
def test_generate_speech_requests_provider_appropriate_format_in_one_call(provider, expected_format):
    client = get_openai_client()
    fake = _FakeClient(reject_mp3=provider != "openai")
    client._mock_mode = False
    client._speech_provider = provider
    client._speech_client = fake
    client._speech_model = "cosyvoice3-0.5b" if provider != "openai" else "gpt-4o-mini-tts"

    res = asyncio.run(client.generate_speech(text="Hi, I'd like to check in.", gender="male"))

    calls = fake.audio.speech.calls
    assert len(calls) == 1
    assert calls[0]["response_format"] == expected_format
    assert res["is_fallback"] is False
    assert res["audio_url"].startswith("data:audio/wav;base64,")


class _FakeHttpResponse:
    def __init__(self, content: bytes, status_code: int = 200):
        self.content = content
        self.status_code = status_code
        self.text = ""


@pytest.mark.parametrize(
    "language, gender, expected_lang, expected_voice",
    [
        ("en", "female", "en-US", "Magpie-Multilingual.EN-US.Mia"),
        ("en", "male", "en-US", "Magpie-Multilingual.EN-US.Leo"),
        ("fr", "female", "fr-FR", "Magpie-Multilingual.FR-FR.Mia"),
        ("fr", "male", "fr-FR", "Magpie-Multilingual.FR-FR.Leo"),
        ("ja", "female", "ja-JP", "Magpie-Multilingual.JA-JP.Siwei"),
        ("ja", "male", "ja-JP", "Magpie-Multilingual.JA-JP.HouZhen"),
        ("es", "female", "es-US", "Magpie-Multilingual.ES-US.Mia"),
        ("es", "male", "es-US", "Magpie-Multilingual.ES-US.Leo"),
    ],
)
def test_nvidia_magpie_tts_uses_language_and_gender_voice(
    monkeypatch, language, gender, expected_lang, expected_voice
):
    captured: dict = {}
    pcm = struct.pack("<4h", 0, 1000, -1000, 0)  # raw LINEAR_PCM -> wrapped into WAV

    class _FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        async def post(self, url, headers=None, files=None):
            captured.update(url=url, headers=headers, files=files)
            return _FakeHttpResponse(pcm)

    monkeypatch.setattr(oc.httpx, "AsyncClient", _FakeAsyncClient)
    client = get_openai_client()
    client._mock_mode = False
    client._speech_provider = "nvidia"
    client._speech_client = object()
    client._speech_model = "magpie-tts-multilingual"

    res = asyncio.run(client.generate_speech(text="Bonjour", gender=gender, language=language))

    fields = {k: v[1] for k, v in captured["files"].items()}
    assert captured["url"] == get_settings().NVIDIA_TTS_URL
    assert captured["headers"]["Authorization"].startswith("Bearer ")
    assert fields["language"] == expected_lang
    assert fields["voice"] == expected_voice
    assert fields["encoding"] == "LINEAR_PCM"
    assert fields["sample_rate_hz"] == "44100"
    assert res["is_fallback"] is False
    assert res["voice"] == expected_voice
    assert res["audio_url"].startswith("data:audio/wav;base64,")


def test_language_study_speech_defaults_to_nvidia_magpie_when_key_configured(monkeypatch):
    monkeypatch.setenv("NVIDIA_API_KEY", "nvapi-test-key-0001")
    get_settings.cache_clear()
    try:
        for slug in ("app-10", "app-11", "app-13", "app-14", "app-15"):
            cfg = ActiveAIConfig(provider="custom", model="gpt-oss-120b", service_key=slug)
            wrapper = OpenAIClientWrapper(cfg)
            assert wrapper.speech_provider == "nvidia"
            assert wrapper.speech_model == "magpie-tts-multilingual"

        # Explicit user choice for the speech slot is respected
        cfg = ActiveAIConfig(
            provider="custom",
            model="gpt-oss-120b",
            service_key="app-11",
            slot_overrides={"speech": {"provider": "openai"}},
        )
        assert OpenAIClientWrapper(cfg).speech_provider == "openai"

        # Other services keep following the global provider
        cfg = ActiveAIConfig(provider="custom", model="gpt-oss-120b", service_key="app-01")
        assert OpenAIClientWrapper(cfg).speech_provider == "custom"
    finally:
        get_settings.cache_clear()


def test_ai_settings_screen_shows_magpie_for_language_study_speech(client, monkeypatch):
    monkeypatch.setenv("NVIDIA_API_KEY", "nvapi-test-key-0001")
    get_settings.cache_clear()
    try:
        client.post(
            "/api/auth/register",
            json={
                "username": "magpie_user",
                "name": "음성학습자",
                "email": "magpie_user@example.com",
                "password": "Password!123",
            },
        )
        token = client.post(
            "/api/auth/login", json={"username": "magpie_user", "password": "Password!123"}
        ).json()["access_token"]
        res = client.get("/api/ai-settings/me", headers={"Authorization": f"Bearer {token}"})
        assert res.status_code == 200
        specs = {s["service_key"]: s for s in res.json()["service_specs"]}
        for slug in ("app-10", "app-11", "app-13", "app-14", "app-15"):
            speech = next(sl for sl in specs[slug]["slots"] if sl["slot_key"] == "speech")
            assert speech["effective_provider"] == "nvidia"
            assert speech["effective_model"] == "magpie-tts-multilingual"
    finally:
        get_settings.cache_clear()
