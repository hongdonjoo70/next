import io
import json
import urllib.error

import pytest

from app.ai_modules.life_doc import ai_service


class _Response:
    def __init__(self, value):
        self._data = json.dumps(value).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def read(self, *_args):
        return self._data


def _set_live_context(monkeypatch, **overrides):
    monkeypatch.setenv("OPENAI_MOCK_MODE", "true")
    monkeypatch.setenv("OPENAI_API_KEY", "environment-test-key")
    context = {
        "mock": False,
        "api_key": "context-test-key",
        "base_url": "https://mock.example/v1/",
        "model": "context-model",
        "embedding_model": "context-embedding-model",
        **overrides,
    }
    token = ai_service.set_active_ai_ctx(context)
    return token


def test_mock_mode_and_missing_key_block_network_calls(monkeypatch):
    monkeypatch.setenv("OPENAI_MOCK_MODE", "true")
    monkeypatch.setenv("OPENAI_API_KEY", "environment-test-key")
    assert ai_service.has_key() is False
    with pytest.raises(ai_service.LLMError, match="MOCK_MODE"):
        ai_service.chat([{"role": "user", "content": "hello"}])

    monkeypatch.setenv("OPENAI_MOCK_MODE", "false")
    monkeypatch.delenv("OPENAI_API_KEY")
    assert ai_service.has_key() is False
    with pytest.raises(ai_service.LLMError, match="MOCK_MODE"):
        ai_service.embed(["hello"])

    token = _set_live_context(monkeypatch, api_key=" ")
    try:
        with pytest.raises(ai_service.LLMError, match="API 키가 설정되지 않았습니다"):
            ai_service.chat([{"role": "user", "content": "hello"}])
    finally:
        ai_service.reset_active_ai_ctx(token)


def test_context_overrides_environment_and_chat_sends_expected_payload(monkeypatch):
    token = _set_live_context(monkeypatch)
    requests = []

    def fake_urlopen(request, timeout):
        requests.append((request, timeout))
        return _Response({"choices": [{"message": {"role": "assistant", "content": "hello"}}]})

    monkeypatch.setattr(ai_service.urllib.request, "urlopen", fake_urlopen)
    messages = [{"role": "user", "content": "hello"}]
    tools = [{"type": "function", "function": {"name": "lookup"}}]

    try:
        assert ai_service.has_key() is True
        assert ai_service.chat(messages, tools) == {"role": "assistant", "content": "hello"}
    finally:
        ai_service.reset_active_ai_ctx(token)

    request, timeout = requests[0]
    assert request.full_url == "https://mock.example/v1/chat/completions"
    assert request.get_header("Authorization") == "Bearer context-test-key"
    assert timeout == 60
    assert json.loads(request.data) == {
        "model": "context-model",
        "temperature": 0.2,
        "messages": messages,
        "tools": tools,
    }


def test_embeddings_are_sorted_by_provider_index(monkeypatch):
    token = _set_live_context(monkeypatch)
    requests = []

    def fake_urlopen(request, timeout):
        requests.append(request)
        return _Response(
            {
                "data": [
                    {"index": 1, "embedding": [0.2, 0.3]},
                    {"index": 0, "embedding": [0.1, 0.2]},
                ]
            }
        )

    monkeypatch.setattr(ai_service.urllib.request, "urlopen", fake_urlopen)
    try:
        assert ai_service.embed(["first", "second"]) == [[0.1, 0.2], [0.2, 0.3]]
    finally:
        ai_service.reset_active_ai_ctx(token)

    assert requests[0].full_url == "https://mock.example/v1/embeddings"
    assert json.loads(requests[0].data) == {
        "model": "context-embedding-model",
        "input": ["first", "second"],
    }


def test_chat_uses_safe_defaults_for_empty_context_settings(monkeypatch):
    token = _set_live_context(monkeypatch, base_url="", model="")
    requests = []

    def fake_urlopen(request, timeout):
        requests.append(request)
        return _Response({"choices": [{"message": {"content": "ok"}}]})

    monkeypatch.setattr(ai_service.urllib.request, "urlopen", fake_urlopen)
    try:
        assert ai_service.chat([{"role": "user", "content": "hello"}]) == {"content": "ok"}
    finally:
        ai_service.reset_active_ai_ctx(token)

    assert requests[0].full_url == "https://api.openai.com/v1/chat/completions"
    assert json.loads(requests[0].data)["model"] == "gpt-4o-mini"


def test_http_errors_and_connection_errors_are_reported(monkeypatch):
    token = _set_live_context(monkeypatch)
    http_error = urllib.error.HTTPError(
        "https://mock.example/v1/chat/completions",
        401,
        "Unauthorized",
        {},
        io.BytesIO(b'{"error":{"message":"invalid test key"}}'),
    )
    monkeypatch.setattr(
        ai_service.urllib.request,
        "urlopen",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(http_error),
    )
    try:
        with pytest.raises(ai_service.LLMError, match="401: invalid test key"):
            ai_service.chat([{"role": "user", "content": "hello"}])

        connection_error = urllib.error.URLError("offline")
        monkeypatch.setattr(
            ai_service.urllib.request,
            "urlopen",
            lambda *_args, **_kwargs: (_ for _ in ()).throw(connection_error),
        )
        with pytest.raises(ai_service.LLMError, match="연결하지 못했습니다"):
            ai_service.embed(["hello"])
    finally:
        ai_service.reset_active_ai_ctx(token)


def test_http_error_without_json_detail_uses_http_reason(monkeypatch):
    token = _set_live_context(monkeypatch)
    response_error = urllib.error.HTTPError(
        "https://mock.example/v1/chat/completions",
        401,
        "Unauthorized",
        {},
        io.BytesIO(b"not-json"),
    )

    def fail_request(*_args, **_kwargs):
        raise response_error

    monkeypatch.setattr(ai_service.urllib.request, "urlopen", fail_request)
    try:
        with pytest.raises(ai_service.LLMError, match="401: Unauthorized"):
            ai_service.chat([{"role": "user", "content": "hello"}])
    finally:
        ai_service.reset_active_ai_ctx(token)


def test_invalid_provider_payloads_raise_specific_errors(monkeypatch):
    token = _set_live_context(monkeypatch)
    monkeypatch.setattr(ai_service.urllib.request, "urlopen", lambda *_args, **_kwargs: _Response({}))
    try:
        with pytest.raises(ai_service.LLMError, match="AI 응답 형식"):
            ai_service.chat([{"role": "user", "content": "hello"}])

        with pytest.raises(ai_service.LLMError, match="임베딩 응답 형식"):
            ai_service.embed(["hello"])
    finally:
        ai_service.reset_active_ai_ctx(token)
