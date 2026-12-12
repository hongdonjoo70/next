"""TTS 요청 형식: OpenAI는 mp3, Custom/NVIDIA(CosyVoice 등)는 처음부터 wav로 요청해 재시도 호출을 없앱니다."""

import asyncio

import pytest

from app.core.openai_client import get_openai_client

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


@pytest.mark.parametrize(
    "provider, expected_format",
    [("custom", "wav"), ("nvidia", "wav"), ("openai", "mp3")],
)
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
