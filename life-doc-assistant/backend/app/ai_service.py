"""OpenAI REST 호출 (표준 urllib). 챗봇과 임베딩에서 공용으로 사용."""
import json
import os
import urllib.error
import urllib.request


class LLMError(Exception):
    pass


def has_key() -> bool:
    return bool(os.getenv("OPENAI_API_KEY", "").strip())


def _post(path: str, body: dict, timeout: int = 60) -> dict:
    key = os.getenv("OPENAI_API_KEY", "").strip()
    if not key:
        raise LLMError("OPENAI_API_KEY가 설정되지 않았습니다")
    base = os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/")
    req = urllib.request.Request(
        f"{base}{path}",
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {key}"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.load(resp)
    except urllib.error.HTTPError as e:
        try:
            detail = json.load(e).get("error", {}).get("message", "")
        except Exception:
            detail = ""
        raise LLMError(f"OpenAI 오류 {e.code}: {detail or e.reason}") from e
    except (urllib.error.URLError, TimeoutError) as e:
        raise LLMError(f"OpenAI에 연결하지 못했습니다: {e}") from e


def chat(messages: list[dict], tools: list[dict] | None = None) -> dict:
    """assistant message(dict)를 돌려준다. tool_calls가 있을 수 있다."""
    body = {"model": os.getenv("OPENAI_MODEL", "gpt-4o-mini"), "temperature": 0.2, "messages": messages}
    if tools:
        body["tools"] = tools
    data = _post("/chat/completions", body)
    try:
        return data["choices"][0]["message"]
    except (KeyError, IndexError) as e:
        raise LLMError("OpenAI 응답 형식이 올바르지 않습니다") from e


def embed(texts: list[str]) -> list[list[float]]:
    model = os.getenv("OPENAI_EMBEDDING_MODEL", "text-embedding-3-small")
    data = _post("/embeddings", {"model": model, "input": texts})
    try:
        return [item["embedding"] for item in sorted(data["data"], key=lambda x: x["index"])]
    except (KeyError, TypeError) as e:
        raise LLMError("임베딩 응답 형식이 올바르지 않습니다") from e
