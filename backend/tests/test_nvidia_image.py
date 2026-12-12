"""NVIDIA 그림 생성: OpenAI 호환 images.generate 대신 NVIDIA GenAI 엔드포인트로 호출합니다.

POST {NVIDIA_GENAI_BASE_URL}/{model}  (JSON: prompt, width, height, steps)
"""

import asyncio
import base64

import pytest

from app.core import openai_client as oc
from app.core.config import get_settings
from app.core.openai_client import get_openai_client

PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"\x00" * 24
PNG_B64 = base64.b64encode(PNG_BYTES).decode("ascii")
JPEG_B64 = base64.b64encode(b"\xff\xd8\xff\xe0" + b"\x00" * 24).decode("ascii")


class _FakeResp:
    def __init__(self, body, status_code=200):
        self._body = body
        self.status_code = status_code
        self.text = str(body)

    def json(self):
        return self._body


def _install_fake_http(monkeypatch, body, status_code=200):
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
            return _FakeResp(body, status_code)

    monkeypatch.setattr(oc.httpx, "AsyncClient", _FakeAsyncClient)
    return captured


def _nvidia_client():
    client = get_openai_client()
    client._mock_mode = False
    client._image_provider = "nvidia"
    client._image_client = object()
    client._image_model = "black-forest-labs/flux-3-image-klein"
    return client


def test_nvidia_image_default_model_is_flux_klein():
    assert get_settings().NVIDIA_IMAGE_MODEL == "black-forest-labs/flux-3-image-klein"


@pytest.mark.parametrize(
    "body, expected_prefix",
    [
        ({"artifacts": [{"base64": PNG_B64, "finishReason": "SUCCESS", "seed": 1}]}, "data:image/png;base64,"),
        ({"image": JPEG_B64}, "data:image/jpeg;base64,"),
        ({"data": [{"b64_json": PNG_B64}]}, "data:image/png;base64,"),
    ],
)
def test_nvidia_image_calls_genai_endpoint_with_json_payload(monkeypatch, body, expected_prefix):
    captured = _install_fake_http(monkeypatch, body)
    client = _nvidia_client()

    res = asyncio.run(client.generate_image(prompt="A cozy airport check-in counter", size="1024x768"))

    assert captured["url"] == "https://ai.api.nvidia.com/v1/genai/black-forest-labs/flux-3-image-klein"
    assert captured["headers"]["Accept"] == "application/json"
    assert captured["headers"]["Authorization"].startswith("Bearer ")
    assert captured["json"] == {
        "prompt": "A cozy airport check-in counter",
        "width": 1024,
        "height": 768,
        "steps": 50,
    }
    assert res["is_fallback"] is False
    assert res["provider"] == "nvidia"
    assert res["image_url"].startswith(expected_prefix)


@pytest.mark.parametrize(
    "body, status_code",
    [
        ({"detail": "Unauthorized"}, 401),
        ({"artifacts": [{"base64": "", "finishReason": "CONTENT_FILTERED"}]}, 200),
        ({"unexpected": True}, 200),
    ],
)
def test_nvidia_image_errors_fall_back_to_storyboard(monkeypatch, body, status_code):
    _install_fake_http(monkeypatch, body, status_code)
    client = _nvidia_client()

    res = asyncio.run(client.generate_image(prompt="scene"))

    assert res["is_fallback"] is True
    assert res["image_url"].startswith("data:image/svg+xml")
    assert "black-forest-labs/flux-3-image-klein" in res["fallback_notice"]
