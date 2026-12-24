from types import SimpleNamespace
import pytest

from app.core import openai_client as oc


def test_detect_audio_mime_covers_magic_bytes_and_fallbacks():
    assert oc._detect_audio_mime(b"RIFF\x00\x00\x00\x00WAVEfmt ") == "audio/wav"
    assert oc._detect_audio_mime(b"OggS\x00\x02") == "audio/ogg"
    assert oc._detect_audio_mime(b"fLaC\x00\x00") == "audio/flac"
    assert oc._detect_audio_mime(b"ID3\x03\x00") == "audio/mpeg"
    assert oc._detect_audio_mime(b"\xff\xfb\x90\x00") == "audio/mpeg"
    assert oc._detect_audio_mime(b"unknown", "wav") == "audio/wav"
    assert oc._detect_audio_mime(b"unknown", "opus") == "audio/opus"
    assert oc._detect_audio_mime(b"unknown", "aac") == "audio/aac"
    assert oc._detect_audio_mime(b"unknown", "flac") == "audio/flac"
    assert oc._detect_audio_mime(b"unknown", "mp3") == "audio/mpeg"


@pytest.mark.asyncio
async def test_openai_client_embeddings_vision_image_and_chat_with_fake_sdk(monkeypatch):
    class FakeAsyncOpenAI:
        def __init__(self, **kwargs):
            self.kwargs = kwargs
            self.embeddings = SimpleNamespace(create=self._create_embeddings)
            self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create_chat))
            self.images = SimpleNamespace(generate=self._generate_image)
            self.emb_calls = []
            self.chat_calls = []
            self.img_mode = "b64"
            self.emb_mode = "ok"
            self.chat_mode = "ok"

        async def _create_embeddings(self, **kwargs):
            self.emb_calls.append(kwargs)
            if self.emb_mode == "retry_extra" and "extra_body" in kwargs:
                raise RuntimeError("extra_body unsupported")
            if self.emb_mode == "mismatch":
                return SimpleNamespace(data=[])
            return SimpleNamespace(
                data=[
                    SimpleNamespace(index=i, embedding=[0.1 * (i + 1), 0.2])
                    for i in range(len(kwargs["input"]))
                ]
            )

        async def _create_chat(self, **kwargs):
            self.chat_calls.append(kwargs)
            if self.chat_mode == "paligemma_fallback" and len(self.chat_calls) == 1:
                raise RuntimeError("multimodal list unsupported")
            return SimpleNamespace(
                choices=[SimpleNamespace(message=SimpleNamespace(content="fake reply text"))]
            )

        async def _generate_image(self, **kwargs):
            if self.img_mode == "b64":
                return SimpleNamespace(data=[SimpleNamespace(b64_json="QUJD", url=None)])
            if self.img_mode == "url":
                return SimpleNamespace(data=[SimpleNamespace(b64_json=None, url="https://ex/img.png")])
            if self.img_mode == "empty":
                return SimpleNamespace(data=[SimpleNamespace(b64_json=None, url=None)])
            raise RuntimeError("image error")

    monkeypatch.setattr(oc, "AsyncOpenAI", FakeAsyncOpenAI)
    monkeypatch.setenv("OPENAI_MOCK_MODE", "false")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-real-looking-test-key-1234567890")
    monkeypatch.setenv("NVIDIA_API_KEY", "")
    oc.get_settings.cache_clear()

    try:
        # 1) OpenAI provider embeddings, vision, image, and chat
        wrapper = oc.OpenAIClientWrapper(
            oc.ActiveAIConfig(provider="openai", model="gpt-5", temperature=0.3)
        )
        assert (await wrapper.create_embeddings([]))["vectors"] == []

        emb_ok = await wrapper.create_embeddings(["hello", "world"])
        assert emb_ok["is_fallback"] is False
        assert emb_ok["vectors"] == [[0.1, 0.2], [0.2, 0.2]]

        wrapper._embedding_client.emb_mode = "mismatch"
        emb_fb = await wrapper.create_embeddings(["hello"])
        assert emb_fb["is_fallback"] is True

        vis_ok = await wrapper.vision_completion(
            prompt="describe",
            image_data_url="data:image/png;base64,QUJD",
            system_prompt="You are a vision helper.",
        )
        assert vis_ok["text"] == "fake reply text" and vis_ok["is_mock"] is False

        # PaliGemma fallback branch on custom provider
        wrapper._vision_client.chat_calls.clear()
        wrapper._vision_client.chat_mode = "paligemma_fallback"
        vis_pg = await wrapper.vision_completion(
            prompt="describe",
            image_data_url="data:image/png;base64,QUJD",
            model="google/paligemma",
        )
        assert vis_pg["text"] == "fake reply text"
        assert len(wrapper._vision_client.chat_calls) == 2

        # Image generation: b64 -> url -> empty fallback -> exception fallback
        img_b64 = await wrapper.generate_image("a lighthouse")
        assert img_b64["image_url"] == "data:image/png;base64,QUJD" and img_b64["is_fallback"] is False

        wrapper._image_client.img_mode = "url"
        img_url = await wrapper.generate_image("a lighthouse")
        assert img_url["image_url"] == "https://ex/img.png" and img_url["is_fallback"] is False

        wrapper._image_client.img_mode = "empty"
        img_empty = await wrapper.generate_image("a lighthouse")
        assert img_empty["is_fallback"] is True

        wrapper._image_client.img_mode = "error"
        img_err = await wrapper.generate_image("a lighthouse")
        assert img_err["is_fallback"] is True

        # Chat completion non-mock
        wrapper._client.chat_mode = "ok"
        assert await wrapper.chat_completion([{"role": "user", "content": "hi"}]) == "fake reply text"

        # 2) NVIDIA provider without API key -> graceful fallbacks / clear errors
        nv_wrapper = oc.OpenAIClientWrapper(oc.ActiveAIConfig(provider="nvidia", model="nv-model"))
        assert nv_wrapper.image_provider == "custom"
        nv_emb = await nv_wrapper.create_embeddings(["test"])
        assert nv_emb["is_fallback"] is True
        nv_wrapper._image_client = None
        nv_img = await nv_wrapper.generate_image("a cat")
        assert nv_img["is_fallback"] is True
        with pytest.raises(RuntimeError, match="API Key"):
            await nv_wrapper.vision_completion(prompt="hi", image_data_url="data:image/png;base64,QUJD")

        # 3) Custom provider resolution & NVIDIA extra_body retry fallback
        custom_wrapper = oc.OpenAIClientWrapper(
            oc.ActiveAIConfig(provider="custom", model="qwen3", custom_base_url="http://local.test/v1")
        )
        assert custom_wrapper._base_url == "http://local.test/v1"
        custom_wrapper._embedding_provider = "nvidia"
        custom_wrapper._embedding_client.emb_mode = "retry_extra"
        retry_emb = await custom_wrapper.create_embeddings(["retry me"])
        assert retry_emb["is_fallback"] is False
        assert len(custom_wrapper._embedding_client.emb_calls) == 2
    finally:
        monkeypatch.setenv("OPENAI_MOCK_MODE", "true")
        oc.get_settings.cache_clear()


@pytest.mark.asyncio
async def test_openai_client_vision_retries_nvidia_chat_and_helpers(monkeypatch):
    import httpx
    from openai import BadRequestError

    # Helper functions: SVG palettes, mime detection, image extraction, VLM text SSE/JSON, size fitting
    for cue in ("midnight dark night", "sunset dusk", "forest garden", "bright city"):
        uri = oc._build_storyboard_svg_data_uri(cue, "openai", "gpt-image", {"title": cue})
        assert uri.startswith("data:image/svg+xml;base64,")

    assert oc._image_mime_from_bytes(b"\x89PNG\r\n\x1a\n123") == "image/png"
    assert oc._image_mime_from_bytes(b"\xff\xd8\xff123") == "image/jpeg"
    assert oc._image_mime_from_bytes(b"RIFF0000WEBP") == "image/webp"
    assert oc._image_mime_from_bytes(b"other") == "image/png"

    assert oc.fit_image_size_to_display("openai", 0, 0) == "1024x1024"
    assert oc.fit_image_size_to_display("openai", 1600, 900) == "1536x1024"
    assert oc.fit_image_size_to_display("custom", 800, 600).count("x") == 1

    sse_resp = SimpleNamespace(
        headers={"content-type": "text/event-stream"},
        text='data: {"choices":[{"delta":{"content":"안녕 "}}]}\ndata: bad\ndata: {"choices":[{"delta":{"content":"세계"}}]}\ndata: [DONE]\n',
    )
    assert oc._extract_nvidia_vlm_text(sse_resp) == "안녕 세계"
    json_resp = SimpleNamespace(headers={"content-type": "application/json"}, json=lambda: {"choices": [{"message": {"content": "설명"}}]})
    assert oc._extract_nvidia_vlm_text(json_resp) == "설명"

    assert oc._extract_nvidia_genai_image({"artifacts": [{"base64": "QUJD"}]}) == "data:image/png;base64,QUJD"
    assert oc._extract_nvidia_genai_image({"images": ["https://ex/a.png"]}) == "https://ex/a.png"
    with pytest.raises(RuntimeError, match="거부"):
        oc._extract_nvidia_genai_image({"artifacts": [{"finishReason": "CONTENT_FILTERED"}]})
    with pytest.raises(RuntimeError, match="유효한"):
        oc._extract_nvidia_genai_image({})
    with pytest.raises(RuntimeError, match="형식이 올바르지"):
        oc._extract_nvidia_genai_image("bad")

    # vision_completion BadRequestError retry (temperature + max_tokens->max_completion_tokens) & block content
    def _bad_req(msg: str) -> BadRequestError:
        req = httpx.Request("POST", "https://api.openai.com/v1/chat/completions")
        resp = httpx.Response(400, request=req)
        return BadRequestError(msg, response=resp, body={"error": {"message": msg}})

    class RetryFakeOpenAI:
        def __init__(self, **_kw):
            self.calls = []
            self.mode = "retry_both"
            self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))
            self.embeddings = SimpleNamespace(create=None)
            self.images = SimpleNamespace(generate=None)

        async def _create(self, **kwargs):
            self.calls.append(dict(kwargs))
            if self.mode == "retry_both" and len(self.calls) == 1:
                raise _bad_req("temperature is unsupported and max_tokens must use max_completion_tokens")
            if self.mode == "list_blocks":
                return SimpleNamespace(
                    choices=[
                        SimpleNamespace(
                            message=SimpleNamespace(content=[{"text": "줄1"}, SimpleNamespace(text="줄2")]),
                            finish_reason="stop",
                        )
                    ]
                )
            if self.mode == "empty":
                return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=""), finish_reason="length")])
            if self.mode == "chat_temp_retry" and len(self.calls) == 1:
                raise _bad_req("unsupported temperature parameter")
            return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content="ok"), finish_reason="stop")])

    monkeypatch.setattr(oc, "AsyncOpenAI", RetryFakeOpenAI)
    monkeypatch.setenv("OPENAI_MOCK_MODE", "false")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-real-looking-test-key-1234567890")
    monkeypatch.setenv("NVIDIA_API_KEY", "nvapi-real-looking-test-key-1234567890")
    oc.get_settings.cache_clear()

    try:
        w = oc.OpenAIClientWrapper(oc.ActiveAIConfig(provider="openai", model="gpt-5", temperature=0.5))
        res_retry = await w.vision_completion(prompt="p", image_data_url="data:image/png;base64,QUJD")
        assert res_retry["text"] == "ok" and len(w._vision_client.calls) == 2
        assert "temperature" not in w._vision_client.calls[1]
        assert "max_completion_tokens" in w._vision_client.calls[1]

        w._vision_client.mode = "list_blocks"
        res_blocks = await w.vision_completion(prompt="p", image_data_url="data:image/png;base64,QUJD")
        assert res_blocks["text"] == "줄1\n줄2"

        w._vision_client.mode = "empty"
        with pytest.raises(RuntimeError, match="빈 응답"):
            await w.vision_completion(prompt="p", image_data_url="data:image/png;base64,QUJD")

        w._client.calls.clear()
        w._client.mode = "chat_temp_retry"
        assert await w.chat_completion([{"role": "user", "content": "hi"}], temperature=0.8) == "ok"
        assert len(w._client.calls) == 2

        # _vision_completion_nvidia_chat: transient 503 retry -> 200, non-200 error, empty response
        monkeypatch.setattr(oc, "NVIDIA_TRANSIENT_RETRY_DELAYS", (0,))
        nv_state = {"calls": 0, "mode": "retry_ok"}

        def nv_handler(_req):
            nv_state["calls"] += 1
            if nv_state["mode"] == "retry_ok" and nv_state["calls"] == 1:
                return httpx.Response(503, text="busy")
            if nv_state["mode"] == "fail_400":
                return httpx.Response(400, text="bad payload")
            if nv_state["mode"] == "empty":
                return httpx.Response(200, json={"choices": [{"message": {"content": ""}}]})
            return httpx.Response(200, json={"choices": [{"message": {"content": "NVIDIA 설명"}}]})

        real_http = httpx.AsyncClient
        monkeypatch.setattr(
            oc.httpx,
            "AsyncClient",
            lambda **kw: real_http(transport=httpx.MockTransport(nv_handler), **kw),
        )
        nv_w = oc.OpenAIClientWrapper(
            oc.ActiveAIConfig(provider="nvidia", model="nvidia/nemotron-3-nano-omni-30b-a3b-reasoning")
        )
        nv_ok = await nv_w.vision_completion(
            prompt="설명해줘",
            image_data_url="data:image/png;base64,QUJD",
            system_prompt="도슨트",
        )
        assert nv_ok["text"] == "NVIDIA 설명" and nv_state["calls"] == 2

        nv_state["mode"] = "fail_400"
        with pytest.raises(oc.NvidiaServiceError):
            await nv_w.vision_completion(prompt="설명해줘", image_data_url="data:image/png;base64,QUJD")

        nv_state["mode"] = "empty"
        with pytest.raises(RuntimeError, match="설명 텍스트가 없습니다"):
            await nv_w.vision_completion(prompt="설명해줘", image_data_url="data:image/png;base64,QUJD")
    finally:
        monkeypatch.setenv("OPENAI_MOCK_MODE", "true")
        oc.get_settings.cache_clear()
