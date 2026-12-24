"""Kokoro (kokoro-onnx) local TTS: default voice for reading club + language-study apps.

The real model is never loaded here: a fake engine stands in for kokoro_onnx.Kokoro.
"""

import asyncio
import base64
import io
import wave

import pytest

np = pytest.importorskip("numpy")

from app.core import kokoro_tts
from app.core.config import get_settings
from app.core.openai_client import ActiveAIConfig, OpenAIClientWrapper

LANG_APPS = ("app-10", "app-11", "app-13", "app-14", "app-15")


@pytest.fixture
def fake_kokoro(tmp_path, monkeypatch):
    """Pretend the model files exist and record every synthesis call."""
    model = tmp_path / "kokoro-v1.0.onnx"
    voices = tmp_path / "voices-v1.0.bin"
    model.write_bytes(b"onnx")
    voices.write_bytes(b"bin")
    monkeypatch.setattr(kokoro_tts, "_MIN_MODEL_BYTES", 0)  # tiny fake files count as complete downloads
    monkeypatch.setattr(kokoro_tts, "_MIN_VOICES_BYTES", 0)
    monkeypatch.setenv("KOKORO_MODEL_PATH", str(model))
    monkeypatch.setenv("KOKORO_VOICES_PATH", str(voices))
    monkeypatch.setenv("NVIDIA_API_KEY", "")
    get_settings.cache_clear()

    calls: list[dict] = []

    class _FakeEngine:
        def create(self, text, voice, speed=1.0, lang="en-us", is_phonemes=False):
            calls.append({"text": text, "voice": voice, "speed": speed, "lang": lang, "is_phonemes": is_phonemes})
            return np.zeros(2400, dtype=np.float32), 24000

    monkeypatch.setattr(kokoro_tts, "_load_engine", lambda: _FakeEngine())
    monkeypatch.setattr(kokoro_tts, "_japanese_to_phonemes", lambda text: f"<ja-phonemes:{text}>")
    import sys, types
    monkeypatch.setitem(sys.modules, "kokoro_onnx", types.ModuleType("kokoro_onnx"))
    yield calls
    get_settings.cache_clear()


def _live_wrapper(service_key: str) -> OpenAIClientWrapper:
    wrapper = OpenAIClientWrapper(ActiveAIConfig(provider="custom", model="gpt-oss-120b", service_key=service_key))
    wrapper._mock_mode = False
    return wrapper


def test_kokoro_is_default_speech_for_reading_and_language_apps(fake_kokoro):
    for slug in LANG_APPS:
        wrapper = OpenAIClientWrapper(ActiveAIConfig(provider="custom", model="gpt-oss-120b", service_key=slug))
        assert wrapper.speech_provider == "kokoro"
        assert wrapper.speech_model == "kokoro-v1.0"
    # speech never follows the global provider any more (no OpenAI / NVIDIA / CosyVoice speech)
    for global_provider in ("openai", "nvidia", "custom"):
        other = OpenAIClientWrapper(ActiveAIConfig(provider=global_provider, model="m", service_key="app-01"))
        assert other.speech_provider == "kokoro"


def test_missing_kokoro_files_fall_back_to_browser_voice(monkeypatch, tmp_path):
    monkeypatch.setenv("KOKORO_MODEL_PATH", str(tmp_path / "missing.onnx"))
    monkeypatch.setenv("NVIDIA_API_KEY", "nvapi-test-key-0001")  # an NVIDIA key no longer matters for speech
    get_settings.cache_clear()
    try:
        w = _live_wrapper("app-11")
        assert w.speech_provider == "kokoro"
        res = asyncio.run(w.generate_speech(text="Hello.", gender="female", language="en"))
        assert res["is_fallback"] is True and res["audio_url"] is None
        assert "Kokoro 모델 파일이 없어" in res["fallback_notice"]
        assert "download_kokoro.bat" in res["fallback_notice"]
    finally:
        get_settings.cache_clear()


@pytest.mark.parametrize(
    "language, gender, expected_lang, expected_voice",
    [
        ("en", "female", "en-us", "af_heart"),
        ("en", "male", "en-us", "am_michael"),
        ("fr", "female", "fr-fr", "ff_siwis"),
        ("fr", "male", "fr-fr", "am_michael"),
        ("ja", "female", "ja", "jf_alpha"),
        ("ja", "male", "ja", "jm_kumo"),
        ("es", "female", "es", "ef_dora"),
        ("es", "male", "es", "em_alex"),
    ],
)
def test_kokoro_picks_voice_per_language_and_gender(fake_kokoro, language, gender, expected_lang, expected_voice):
    res = asyncio.run(_live_wrapper("app-11").generate_speech(text="Hello there.", gender=gender, language=language))
    call = fake_kokoro[-1]
    assert call["lang"] == expected_lang
    assert call["voice"] == expected_voice
    assert call["is_phonemes"] is (language == "ja")
    assert res["speech_provider"] == "kokoro"
    assert res["voice"] == expected_voice
    assert res["is_fallback"] is False
    assert res["audio_url"].startswith("data:audio/wav;base64,")
    wav = wave.open(io.BytesIO(base64.b64decode(res["audio_url"].split(",", 1)[1])))
    assert wav.getframerate() == 24000 and wav.getsampwidth() == 2


def test_kokoro_japanese_uses_phoneme_conversion(fake_kokoro):
    asyncio.run(_live_wrapper("app-14").generate_speech(text="窓側の席をお願いします。", gender="male", language="ja"))
    assert fake_kokoro[-1]["text"] == "<ja-phonemes:窓側の席をお願いします。>"


def test_kokoro_date_tone_speaks_slightly_slower(fake_kokoro):
    asyncio.run(_live_wrapper("app-11").generate_speech(text="Hi.", gender="female", tone="date", language="en"))
    assert fake_kokoro[-1]["speed"] == pytest.approx(0.95)


def test_kokoro_korean_falls_back_to_browser_voice(fake_kokoro):
    res = asyncio.run(_live_wrapper("app-10").generate_speech(text="안녕하세요", gender="female", language="ko"))
    assert res["is_fallback"] is True and res["audio_url"] is None
    assert "브라우저 기본 음성" in res["fallback_notice"]
    assert fake_kokoro == []


def test_kokoro_engine_error_falls_back_with_notice(fake_kokoro, monkeypatch):
    class _Broken:
        def create(self, *a, **k):
            raise RuntimeError("onnx boom")

    monkeypatch.setattr(kokoro_tts, "_load_engine", lambda: _Broken())
    res = asyncio.run(_live_wrapper("app-11").generate_speech(text="Hello.", gender="male", language="en"))
    assert res["is_fallback"] is True
    assert "Kokoro 음성 생성 실패" in res["fallback_notice"]


def test_speech_slot_overrides_are_dropped_and_kokoro_is_not_a_text_provider():
    from app.core.service_model_specs import sanitize_service_models

    cleaned = sanitize_service_models(
        {"app-11": {"speech": {"provider": "openai", "model": "gpt-4o-mini-tts"}, "text": {"provider": "kokoro"}}}
    )
    assert cleaned == {}


def test_japanese_g2p_reads_kanji_without_mojimoji():
    pytest.importorskip("misaki")
    pytest.importorskip("fugashi")
    pytest.importorskip("pyopenjtalk")
    phonemes = kokoro_tts._japanese_to_phonemes("パスポートを拝見できますか。")
    assert "letter" not in phonemes
    assert "haikeɴ" in phonemes


def test_readiness_reports_missing_and_broken_files(tmp_path, monkeypatch):
    model = tmp_path / "kokoro-v1.0.onnx"
    voices = tmp_path / "voices-v1.0.bin"
    monkeypatch.setenv("KOKORO_MODEL_PATH", str(model))
    monkeypatch.setenv("KOKORO_VOICES_PATH", str(voices))
    get_settings.cache_clear()
    try:
        problems = kokoro_tts.kokoro_readiness()
        assert sum("모델 파일 없음" in p for p in problems) == 2
        assert kokoro_tts.kokoro_available() is False

        # an HTML error page saved instead of the model (e.g. failed download) counts as broken
        model.write_bytes(b"<html>Not Found</html>")
        voices.write_bytes(b"Not Found")
        problems = kokoro_tts.kokoro_readiness()
        assert sum("손상" in p for p in problems) == 2
        assert kokoro_tts.kokoro_available() is False
    finally:
        get_settings.cache_clear()


def test_startup_logs_kokoro_warning(monkeypatch, caplog):
    import logging

    from app import main

    monkeypatch.setattr(kokoro_tts, "kokoro_readiness", lambda: ["모델 파일 없음: x.onnx"])
    with caplog.at_level(logging.WARNING, logger="uvicorn.error"):
        main._log_kokoro_readiness()
    assert "download_kokoro.bat" in caplog.text
    assert "모델 파일 없음: x.onnx" in caplog.text


def test_ai_settings_screen_loads_and_saves_with_kokoro(client, fake_kokoro):
    """Regression: the settings API failed with a 500 when the effective speech provider was 'kokoro'."""
    client.post(
        "/api/auth/register",
        json={"username": "kokoro_user", "name": "코코로", "email": "kokoro_user@example.com", "password": "Password!123"},
    )
    token = client.post("/api/auth/login", json={"username": "kokoro_user", "password": "Password!123"}).json()[
        "access_token"
    ]
    headers = {"Authorization": f"Bearer {token}"}

    res = client.get("/api/ai-settings/me", headers=headers)
    assert res.status_code == 200
    specs = {s["service_key"]: s for s in res.json()["service_specs"]}
    for slug in LANG_APPS:
        speech = next(sl for sl in specs[slug]["slots"] if sl["slot_key"] == "speech")
        assert speech["effective_provider"] == "kokoro"
        assert speech["effective_model"] == "kokoro-v1.0"

    saved = client.put(
        "/api/ai-settings/me",
        json={
            "provider": "custom",
            "model": "gpt-oss-120b",
            "service_models": {"app-11": {"speech": {"model": "anything"}, "text": {"provider": "custom"}}},
        },
        headers=headers,
    )
    assert saved.status_code == 200
    body = saved.json()
    assert "speech" not in body["service_models"]["app-11"]  # speech is fixed to Kokoro
    assert body["service_models"]["app-11"]["text"]["provider"] == "custom"

    not_text = client.put(
        "/api/ai-settings/me",
        json={"provider": "custom", "model": "m", "service_models": {"app-11": {"text": {"provider": "kokoro"}}}},
        headers=headers,
    )
    assert not_text.status_code == 422  # kokoro is not a text/image/vision provider

    bad = client.put("/api/ai-settings/me", json={"provider": "kokoro", "model": "x"}, headers=headers)
    assert bad.status_code == 422  # not allowed as the global (text) provider


def test_kokoro_load_engine_and_japanese_g2p_shim(tmp_path, monkeypatch):
    import builtins
    import sys
    import types

    model = tmp_path / "m.onnx"
    voices = tmp_path / "v.bin"
    model.write_bytes(b"onnx")
    voices.write_bytes(b"bin")
    monkeypatch.setenv("KOKORO_MODEL_PATH", str(model))
    monkeypatch.setenv("KOKORO_VOICES_PATH", str(voices))
    get_settings.cache_clear()
    kokoro_tts.reset_kokoro_engine()

    created = []

    class FakeKokoroCls:
        def __init__(self, m, v):
            created.append((m, v))

    fake_mod = types.ModuleType("kokoro_onnx")
    fake_mod.Kokoro = FakeKokoroCls
    monkeypatch.setitem(sys.modules, "kokoro_onnx", fake_mod)

    eng1 = kokoro_tts._load_engine()
    eng2 = kokoro_tts._load_engine()
    assert eng1 is eng2 and len(created) == 1
    kokoro_tts.reset_kokoro_engine()

    # Exercise _japanese_to_phonemes with mojimoji ImportError -> jaconv shim + fake misaki.ja.JAG2P
    monkeypatch.setattr(kokoro_tts, "_ja_g2p", None)
    monkeypatch.delitem(sys.modules, "mojimoji", raising=False)

    fake_jaconv = types.ModuleType("jaconv")
    fake_jaconv.z2h = lambda t, **_kw: t
    fake_jaconv.h2z = lambda t, **_kw: t
    monkeypatch.setitem(sys.modules, "jaconv", fake_jaconv)

    fake_misaki = types.ModuleType("misaki")
    fake_ja = types.ModuleType("misaki.ja")

    class FakeJAG2P:
        def __call__(self, text):
            return (f"ph:{text}", None)

    fake_ja.JAG2P = FakeJAG2P
    fake_misaki.ja = fake_ja
    monkeypatch.setitem(sys.modules, "misaki", fake_misaki)
    monkeypatch.setitem(sys.modules, "misaki.ja", fake_ja)

    real_import = builtins.__import__

    def guarded_import(name, *args, **kwargs):
        if name == "mojimoji" and "mojimoji" not in sys.modules:
            raise ImportError("no mojimoji")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", guarded_import)
    try:
        assert kokoro_tts._japanese_to_phonemes("東京") == "ph:東京"
        assert sys.modules["mojimoji"].zen_to_han("Ａ") == "Ａ"
        assert sys.modules["mojimoji"].han_to_zen("A") == "A"
    finally:
        monkeypatch.setattr(kokoro_tts, "_ja_g2p", None)
        get_settings.cache_clear()
