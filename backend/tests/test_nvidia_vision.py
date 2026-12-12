"""NVIDIA 그림 해석: OpenAI 호환 chat.completions 대신 NVIDIA VLM 엔드포인트로 호출합니다.

POST {NVIDIA_VLM_BASE_URL}/{model}
  messages=[{role: user, content: [{type: text}, {type: image_url, image_url: "data:..."}]}]
인라인 이미지는 base64 180,000자 이하만 허용되어, 큰 그림은 자동으로 줄여서 보냅니다.
"""

import asyncio
import base64
import io
from pathlib import Path

import pytest
from PIL import Image

from app.core import openai_client as oc
from app.core.config import get_settings
from app.core.openai_client import NVIDIA_VLM_INLINE_B64_LIMIT, get_openai_client

ARTWORKS_DIR = Path(__file__).resolve().parents[2] / "frontend" / "public" / "artworks"


def _small_png_data_url() -> str:
    buf = io.BytesIO()
    Image.new("RGB", (32, 32), (200, 120, 40)).save(buf, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


class _FakeResp:
    def __init__(self, body=None, status_code=200, text="", content_type="application/json"):
        self._body = body
        self.status_code = status_code
        self.text = text or str(body)
        self.headers = {"content-type": content_type}

    def json(self):
        return self._body


def _install_fake_http(monkeypatch, resp):
    captured: dict = {}

    class _FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        async def post(self, url, headers=None, json=None):
            captured.update(url=url, headers=headers, json=json)
            return resp

    monkeypatch.setattr(oc.httpx, "AsyncClient", _FakeAsyncClient)
    return captured


def _nvidia_vision_client():
    client = get_openai_client()
    client._mock_mode = False
    client._vision_provider = "nvidia"
    client._vision_client = object()
    client._vision_model = "google/paligemma"
    return client


def test_nvidia_vision_default_model_is_paligemma():
    assert get_settings().NVIDIA_VISION_MODEL == "google/paligemma"


def test_nvidia_vision_calls_vlm_endpoint_with_single_user_turn(monkeypatch):
    captured = _install_fake_http(
        monkeypatch,
        _FakeResp({"choices": [{"message": {"role": "assistant", "content": "A painting of a starry sky."}}]}),
    )
    image = _small_png_data_url()
    client = _nvidia_vision_client()

    res = asyncio.run(
        client.vision_completion(
            prompt="Describe the image.",
            image_data_url=image,
            system_prompt="You are an art docent.",
            temperature=0.5,
            max_tokens=1200,
        )
    )

    assert captured["url"] == "https://ai.api.nvidia.com/v1/vlm/google/paligemma"
    assert captured["headers"]["Accept"] == "application/json"
    assert captured["headers"]["Authorization"].startswith("Bearer ")
    body = captured["json"]
    assert len(body["messages"]) == 1 and body["messages"][0]["role"] == "user"
    text_part, image_part = body["messages"][0]["content"]
    assert text_part == {"type": "text", "text": "You are an art docent.\n\nDescribe the image."}
    assert image_part == {"type": "image_url", "image_url": image}  # plain data-URI string
    assert body["max_tokens"] == 512  # capped to NVIDIA_VISION_MAX_TOKENS
    assert body["temperature"] == 0.5
    assert body["top_p"] == 0.7
    assert body["stream"] is False
    assert res == {
        "text": "A painting of a starry sky.",
        "provider": "nvidia",
        "vision_model": "google/paligemma",
        "is_mock": False,
    }


def test_nvidia_vision_reads_streamed_sse_response(monkeypatch):
    sse = (
        'data: {"choices":[{"delta":{"content":"A dog "}}]}\n\n'
        'data: {"choices":[{"delta":{"content":"on grass."}}]}\n\n'
        "data: [DONE]\n\n"
    )
    _install_fake_http(monkeypatch, _FakeResp(text=sse, content_type="text/event-stream"))
    res = asyncio.run(
        _nvidia_vision_client().vision_completion(prompt="Describe.", image_data_url=_small_png_data_url())
    )
    assert res["text"] == "A dog on grass."


def test_nvidia_vision_http_error_raises(monkeypatch):
    _install_fake_http(monkeypatch, _FakeResp({"detail": "Unauthorized"}, status_code=401))
    with pytest.raises(RuntimeError, match="HTTP 401"):
        asyncio.run(
            _nvidia_vision_client().vision_completion(prompt="Describe.", image_data_url=_small_png_data_url())
        )


@pytest.mark.parametrize("filename", ["01_mona_lisa.jpg", "02_starry_night.jpg"])
def test_large_artwork_is_downscaled_below_inline_limit(monkeypatch, filename):
    raw = (ARTWORKS_DIR / filename).read_bytes()
    big = "data:image/jpeg;base64," + base64.b64encode(raw).decode("ascii")
    assert len(big) > NVIDIA_VLM_INLINE_B64_LIMIT

    captured = _install_fake_http(monkeypatch, _FakeResp({"choices": [{"message": {"content": "ok"}}]}))
    asyncio.run(_nvidia_vision_client().vision_completion(prompt="Describe.", image_data_url=big))

    sent = captured["json"]["messages"][0]["content"][1]["image_url"]
    assert sent.startswith("data:image/jpeg;base64,")
    assert len(sent.split(",", 1)[1]) <= NVIDIA_VLM_INLINE_B64_LIMIT
    Image.open(io.BytesIO(base64.b64decode(sent.split(",", 1)[1]))).verify()


def _install_sequence_http(monkeypatch, responses):
    calls: list[dict] = []

    class _FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        async def post(self, url, headers=None, json=None):
            calls.append({"url": url})
            return responses[min(len(calls), len(responses)) - 1]

    async def _no_sleep(_seconds):
        return None

    monkeypatch.setattr(oc.httpx, "AsyncClient", _FakeAsyncClient)
    monkeypatch.setattr(oc.asyncio, "sleep", _no_sleep)
    return calls


SAFETY_503 = '{"error": {"message": "content safety screening is temporarily unavailable"}}'


def test_nvidia_vision_retries_transient_503_then_succeeds(monkeypatch):
    calls = _install_sequence_http(
        monkeypatch,
        [
            _FakeResp(status_code=503, text=SAFETY_503),
            _FakeResp({"choices": [{"message": {"content": "A starry night sky."}}]}),
        ],
    )
    res = asyncio.run(
        _nvidia_vision_client().vision_completion(prompt="Describe.", image_data_url=_small_png_data_url())
    )
    assert len(calls) == 2
    assert res["text"] == "A starry night sky."


def test_nvidia_vision_persistent_503_gives_friendly_message(monkeypatch):
    calls = _install_sequence_http(monkeypatch, [_FakeResp(status_code=503, text=SAFETY_503)])
    with pytest.raises(oc.NvidiaServiceError) as excinfo:
        asyncio.run(
            _nvidia_vision_client().vision_completion(prompt="Describe.", image_data_url=_small_png_data_url())
        )
    assert len(calls) == 3  # 1 try + 2 retries
    assert excinfo.value.is_transient
    assert "콘텐츠 안전 심사 서비스가 일시적으로 중단" in str(excinfo.value)
    assert "HTTP 503" in str(excinfo.value)


def test_art_docent_shows_nvidia_outage_as_503_with_guidance(client, monkeypatch):
    from app.ai_modules.art_docent import handler as docent_handler

    async def _failing_explain(**_kwargs):
        raise oc.NvidiaServiceError(
            oc._describe_nvidia_error(503, SAFETY_503, "NVIDIA 비전 모델(google/paligemma)"), status_code=503
        )

    monkeypatch.setattr(docent_handler, "explain_artwork_with_vision", _failing_explain)
    client.post(
        "/api/auth/register",
        json={"username": "docent_nv", "name": "도슨트", "email": "docent_nv@example.com", "password": "Password!123"},
    )
    token = client.post("/api/auth/login", json={"username": "docent_nv", "password": "Password!123"}).json()[
        "access_token"
    ]
    res = client.post(
        "/api/ai-apps/app-02/run",
        json={"action": "explain_image", "artwork_id": "starry-night"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert res.status_code == 503
    detail = res.json()["detail"]
    assert "격리된 오류" not in detail
    assert "콘텐츠 안전 심사 서비스가 일시적으로 중단" in detail
