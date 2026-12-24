"""그림일기(app-09): the backend only does the AI work; diaries are stored by the browser."""

import hashlib
import hmac
import json
import math
import secrets
import shutil
import subprocess
from pathlib import Path

import pytest

from app.ai_modules.picture_diary.paragraphs import split_diary_paragraphs
from app.core.service_model_specs import resolve_default_slot_model


def _register_and_login(client, username: str) -> dict[str, str]:
    res = client.post(
        "/api/auth/register",
        json={
            "username": username,
            "name": "일기유저",
            "email": f"{username}@example.com",
            "password": "Password!123",
        },
    )
    assert res.status_code == 201
    login = client.post(
        "/api/auth/login",
        json={"username": username, "password": "Password!123"},
    )
    assert login.status_code == 200
    return {"Authorization": f"Bearer {login.json()['access_token']}"}


def test_embedding_default_models_per_provider():
    assert resolve_default_slot_model("app-09", "embedding", "openai") == "text-embedding-3-small"
    assert (
        resolve_default_slot_model("app-09", "embedding", "nvidia")
        == "nvidia/nemotron-3.5-embed-8b"
    )
    assert resolve_default_slot_model("app-09", "embedding", "custom") == "qwen3-embedding-4b"
    # Image model defaults match Storybook Studio (app-01) across all providers
    for prov in ("openai", "nvidia", "custom"):
        assert resolve_default_slot_model("app-09", "image", prov) == resolve_default_slot_model(
            "app-01", "image", prov
        )


def test_picture_diary_has_same_image_defaults_but_independent_override_from_storybook(client):
    headers = _register_and_login(client, "diary_indep_user")

    # 1) Updating Storybook Studio (app-01) image slot does NOT overwrite Picture Diary (app-09)
    put_res = client.put(
        "/api/ai-settings/me",
        json={
            "provider": "openai",
            "model": "gpt-6-luna",
            "temperature": 0.7,
            "service_models": {
                "app-01": {
                    "image": {
                        "provider": "custom",
                        "model": "Qwen-Image",
                    }
                }
            },
        },
        headers=headers,
    )
    assert put_res.status_code == 200
    specs = {s["service_key"]: s for s in put_res.json()["service_specs"]}
    story_img = next(sl for sl in specs["app-01"]["slots"] if sl["slot_key"] == "image")
    diary_img = next(sl for sl in specs["app-09"]["slots"] if sl["slot_key"] == "image")
    assert story_img["effective_provider"] == "custom"
    assert story_img["effective_model"] == "Qwen-Image"
    assert diary_img["effective_provider"] == "openai"
    assert diary_img["effective_model"] == "gpt-image-2.5-flare"

    # 2) Picture Diary (app-09) can independently configure its own image provider/model
    put_res2 = client.put(
        "/api/ai-settings/me",
        json={
            "provider": "openai",
            "model": "gpt-6-luna",
            "temperature": 0.7,
            "service_models": {
                "app-01": {
                    "image": {
                        "provider": "custom",
                        "model": "Qwen-Image",
                    }
                },
                "app-09": {
                    "image": {
                        "provider": "nvidia",
                        "model": "Qwen-Image",
                    }
                },
            },
        },
        headers=headers,
    )
    assert put_res2.status_code == 200
    init_res = client.post(
        "/api/ai-apps/app-09/run",
        json={"action": "init"},
        headers=headers,
    )
    assert init_res.status_code == 200
    res = init_res.json()["result"]
    assert res["image_provider"] == "custom"
    assert res["image_model"] == "Qwen-Image"


def _run(client, headers, **payload):
    return client.post("/api/ai-apps/app-09/run", json=payload, headers=headers)


def test_init_returns_date_weather_and_models_only(client):
    headers = _register_and_login(client, "diary_init_user")
    res = _run(client, headers, action="init")
    assert res.status_code == 200
    data = res.json()["result"]
    assert len(data["today_date"]) == 10
    assert data["weather_text"]
    assert data["embedding_model"] == "text-embedding-3-small"
    # Storage lives in the browser now: no server-side folder or diary list
    for removed in ("storage_dir", "storage_configured", "entries", "today_diary"):
        assert removed not in data


def test_prepare_diary_returns_payloads_to_store_in_the_browser(client):
    headers = _register_and_login(client, "diary_prepare_user")
    content = (
        "오늘 제주도 협재 해변을 따라 오래 산책했다.\n\n"
        "바다가 보이는 창가 카페에서 시원한 감귤 라떼를 마셨다.\n\n"
        "해 질 녘 붉은 노을이 수평선 위로 번지는 모습이 정말 아름다웠다."
    )
    res = _run(
        client,
        headers,
        action="prepare_diary",
        entry_date="2026-08-14",
        weather="제주 · 맑음 27°C",
        title="제주도 협재 해변의 하루",
        content=content,
    )
    assert res.status_code == 200
    data = res.json()["result"]
    diary = data["diary_payload"]
    emb = data["embeddings_payload"]
    assert diary["entry_id"].startswith("2026-08-14_")
    assert diary["entry_id"] == emb["entry_id"]
    assert diary["content"] == content
    assert diary["paragraphs"] == split_diary_paragraphs(content)
    assert diary["image_url"].startswith("data:image/")
    assert diary["created_at"] == diary["updated_at"]
    assert emb["paragraph_count"] == 3
    assert len(emb["paragraphs"]) == 3
    assert all(len(p["vector"]) >= 64 for p in emb["paragraphs"])
    assert emb["embedding_dims"] == len(emb["paragraphs"][0]["vector"])
    # Embeddings are stored unencrypted, so they must not carry the diary text
    assert "협재" not in json.dumps(emb, ensure_ascii=False)


def test_prepare_diary_update_keeps_entry_id_and_created_at(client):
    headers = _register_and_login(client, "diary_update_user")
    res = _run(
        client,
        headers,
        action="prepare_diary",
        entry_id="2026-08-14_abcd1234",
        created_at="2026-08-14T01:02:03+00:00",
        entry_date="2026-08-14",
        content="수정한 일기 첫 문장.\n두 번째 문장.",
    )
    assert res.status_code == 200
    diary = res.json()["result"]["diary_payload"]
    assert diary["entry_id"] == "2026-08-14_abcd1234"
    assert diary["created_at"] == "2026-08-14T01:02:03+00:00"
    assert diary["updated_at"] != diary["created_at"]
    assert diary["title"] == "수정한 일기 첫 문장."  # empty title -> first paragraph


@pytest.mark.parametrize("bad_id", ["../../evil", "a/b", "x" * 81, "드라이브:C"])
def test_prepare_diary_rejects_unsafe_entry_ids(client, bad_id):
    headers = _register_and_login(client, f"diary_badid_{abs(hash(bad_id)) % 10000}")
    res = _run(client, headers, action="prepare_diary", entry_id=bad_id, entry_date="2026-08-14", content="본문")
    assert res.status_code == 200
    assert res.json()["result"]["diary_payload"]["entry_id"].startswith("2026-08-14_")


def test_prepare_diary_requires_content(client):
    headers = _register_and_login(client, "diary_empty_user")
    res = _run(client, headers, action="prepare_diary", content="   ")
    assert res.status_code == 400


@pytest.mark.parametrize("action", ["save_diary", "list_diaries", "read_diary", "set_storage_dir", "pick_storage_dir"])
def test_removed_server_storage_actions(client, action):
    headers = _register_and_login(client, f"diary_removed_{action}")
    assert _run(client, headers, action=action).status_code == 400


def test_embed_query_returns_paragraph_vectors(client):
    headers = _register_and_login(client, "diary_embed_user")
    res = _run(client, headers, action="embed_query", content="첫 문단입니다.\n두 번째 문단입니다.")
    assert res.status_code == 200
    data = res.json()["result"]
    assert data["query_paragraph_count"] == 2
    assert len(data["vectors"]) == 2
    assert data["embedding_dims"] == len(data["vectors"][0])

    empty = _run(client, headers, action="embed_query", content="").json()["result"]
    assert empty["vectors"] == [] and empty["query_paragraph_count"] == 0


def _cosine(a, b):
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0


def test_seed_test_diaries_payloads_rank_by_cosine_similarity(client):
    headers = _register_and_login(client, "diary_seed_user")
    seed = _run(client, headers, action="seed_test_diaries")
    assert seed.status_code == 200
    data = seed.json()["result"]
    assert data["created_count"] == 5
    assert data["seeded_titles"] == [
        "부산여행",
        "제주도 여행",
        "제주도에서 자동차 사고",
        "여행 중 병원 방문",
        "감기로 병원 방문",
    ]
    items = data["items"]
    assert {it["diary_payload"]["entry_date"][:7] for it in items} == {
        "2026-04",
        "2026-05",
        "2026-06",
        "2026-07",
    }

    def top_title(query: str) -> str:
        q = _run(client, headers, action="embed_query", content=query).json()["result"]["vectors"]
        best = max(
            items,
            key=lambda it: max(
                _cosine(qv, p["vector"]) for qv in q for p in it["embeddings_payload"]["paragraphs"]
            ),
        )
        return best["diary_payload"]["title"]

    assert top_title("제주도 빗길 교차로에서 렌터카 자동차 접촉 사고가 나서 보험사 출동을 요청했다.") == "제주도에서 자동차 사고"
    assert top_title("아침부터 기침과 콧물 오한이 심해 동네 내과 병원에 방문해 감기약 처방을 받았다.") == "감기로 병원 방문"
    assert top_title("KTX 타고 부산 해운대 해수욕장과 광안리 야경을 보고 돼지국밥을 먹었다.") == "부산여행"


# --------------------------------------------------------------------------------------------
# Browser crypto (frontend/src/ai_apps/PictureDiaryApp/diaryCrypto.js) must stay byte-compatible
# with the PDR1 files written by earlier versions. Reference implementation of that format:

_MAGIC = b"PDR1"


def _ref_keys(password: str, salt: bytes) -> tuple[bytes, bytes]:
    sym = hashlib.sha256(password.encode("utf-8")).digest()
    return hashlib.sha256(sym + b":enc:" + salt).digest(), hashlib.sha256(sym + b":mac:" + salt).digest()


def _ref_xor(data: bytes, enc_key: bytes, nonce: bytes) -> bytes:
    out = bytearray()
    for counter, pos in enumerate(range(0, len(data), 32)):
        stream = hashlib.sha256(enc_key + nonce + counter.to_bytes(8, "big")).digest()
        out.extend(b ^ s for b, s in zip(data[pos : pos + 32], stream))
    return bytes(out)


def ref_encrypt(payload: dict, password: str) -> bytes:
    salt, nonce = secrets.token_bytes(16), secrets.token_bytes(16)
    enc_key, mac_key = _ref_keys(password, salt)
    ciphertext = _ref_xor(json.dumps(payload, ensure_ascii=False).encode("utf-8"), enc_key, nonce)
    tag = hmac.new(mac_key, _MAGIC + salt + nonce + ciphertext, hashlib.sha256).digest()
    return _MAGIC + salt + nonce + tag + ciphertext


def ref_decrypt(raw: bytes, password: str) -> dict:
    assert raw[:4] == _MAGIC
    salt, nonce, tag, ciphertext = raw[4:20], raw[20:36], raw[36:68], raw[68:]
    enc_key, mac_key = _ref_keys(password, salt)
    expected = hmac.new(mac_key, _MAGIC + salt + nonce + ciphertext, hashlib.sha256).digest()
    if not hmac.compare_digest(expected, tag):
        raise ValueError("wrong password")
    return json.loads(_ref_xor(ciphertext, enc_key, nonce).decode("utf-8"))


FRONTEND_DIARY_DIR = Path(__file__).resolve().parents[2] / "frontend" / "src" / "ai_apps" / "PictureDiaryApp"
NODE = shutil.which("node")

_NODE_SCRIPT = r"""
import { readFileSync, writeFileSync } from 'node:fs';
import { pathToFileURL } from 'node:url';
const [dir, work] = process.argv.slice(2);
const crypto = await import(pathToFileURL(`${dir}/diaryCrypto.js`).href);
const store = await import(pathToFileURL(`${dir}/diaryLocalStore.js`).href);
const input = JSON.parse(readFileSync(`${work}/input.json`, 'utf-8'));
const out = {};

const pyFile = new Uint8Array(readFileSync(`${work}/py.enc`));
out.decrypted = crypto.decryptDiaryPayload(pyFile, input.password);
try {
  crypto.decryptDiaryPayload(pyFile, 'wrong-password');
  out.wrongPassword = 'opened';
} catch (err) {
  out.wrongPassword = err.name;
}
writeFileSync(`${work}/js.enc`, crypto.encryptDiaryPayload(input.jsPayload, input.password));

const unlocked = input.seedItems.map((it) => [
  { ...it.embeddings_payload, year: '2026', month: '01', paragraphs: it.embeddings_payload.paragraphs },
  it.diary_payload,
]);
out.ranked = store.rankSimilarDiaries({
  queryVectors: input.queryVectors,
  queryParagraphs: ['q'],
  unlocked,
}).map((r) => r.title);
out.paragraphs = store.splitDiaryParagraphs('첫 줄\n둘째 줄');
writeFileSync(`${work}/out.json`, JSON.stringify(out));
"""


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_browser_crypto_and_ranking_match_backend(client, tmp_path):
    headers = _register_and_login(client, "diary_js_user")
    password = "일기-암호!2026"
    py_payload = {"title": "기존 일기", "content": "가" * 3000, "image_url": "data:image/png;base64," + "A" * 5000}
    (tmp_path / "py.enc").write_bytes(ref_encrypt(py_payload, password))

    seed_items = _run(client, headers, action="seed_test_diaries").json()["result"]["items"]
    query = "제주도 빗길 교차로에서 렌터카 자동차 접촉 사고가 나서 보험사 출동을 요청했다."
    query_vectors = _run(client, headers, action="embed_query", content=query).json()["result"]["vectors"]
    js_payload = {"title": "브라우저에서 저장", "content": "나" * 777}
    (tmp_path / "input.json").write_text(
        json.dumps(
            {
                "password": password,
                "jsPayload": js_payload,
                "seedItems": seed_items,
                "queryVectors": query_vectors,
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    script = tmp_path / "check.mjs"
    script.write_text(_NODE_SCRIPT, encoding="utf-8")

    proc = subprocess.run(
        [NODE, str(script), FRONTEND_DIARY_DIR.as_posix(), tmp_path.as_posix()],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
    )
    assert proc.returncode == 0, proc.stderr
    out = json.loads((tmp_path / "out.json").read_text(encoding="utf-8"))

    # Old (Python-written) files open in the browser; wrong passwords are rejected
    assert out["decrypted"] == py_payload
    assert out["wrongPassword"] == "DiaryDecryptionError"
    # Browser-written files are valid PDR1
    js_raw = (tmp_path / "js.enc").read_bytes()
    assert ref_decrypt(js_raw, password) == js_payload
    with pytest.raises(ValueError):
        ref_decrypt(js_raw, "wrong-password")
    # Ranking in the browser matches the backend's paragraph embeddings
    assert out["ranked"][0] == "제주도에서 자동차 사고"
    assert out["paragraphs"] == split_diary_paragraphs("첫 줄\n둘째 줄")


def test_picture_diary_non_mock_weather_prompt_and_display_size(monkeypatch):
    import asyncio
    from types import SimpleNamespace
    from app.ai_modules.picture_diary import handler as pd_handler

    fake_client = SimpleNamespace(image_provider="openai")
    assert pd_handler._diary_image_size(fake_client, {"display_width": "bad", "display_height": "bad"})
    assert pd_handler._diary_image_size(fake_client, {"display_width": 900, "display_height": 600})

    monkeypatch.setattr(
        pd_handler,
        "get_settings",
        lambda: SimpleNamespace(OPENAI_MOCK_MODE=False, WEATHER_DEFAULT_CITY="서울"),
    )

    # 1) Valid weather response
    async def ok_weather(city=None, user_id=None):
        return SimpleNamespace(resolved_location="부산", city="서울", condition="흐림", temperature_c=19.6)

    monkeypatch.setattr(pd_handler, "fetch_today_weather", ok_weather)
    w1 = asyncio.run(pd_handler._fetch_auto_date_and_weather(1))
    assert w1["weather_text"] == "부산 · 흐림 20°C"
    assert w1["weather_condition"] == "흐림"

    # 2) Weather "조회 실패" fallback
    async def fail_cond_weather(city=None, user_id=None):
        return SimpleNamespace(resolved_location="", city="대구", condition="조회 실패", temperature_c=None)

    monkeypatch.setattr(pd_handler, "fetch_today_weather", fail_cond_weather)
    w2 = asyncio.run(pd_handler._fetch_auto_date_and_weather(1))
    assert w2["weather_text"] == "대구 · 맑음"
    assert w2["weather_condition"] == "맑음"

    # 3) Weather exception fallback
    async def boom_weather(city=None, user_id=None):
        raise RuntimeError("network")

    monkeypatch.setattr(pd_handler, "fetch_today_weather", boom_weather)
    w3 = asyncio.run(pd_handler._fetch_auto_date_and_weather(1))
    assert w3["weather_text"] == "서울 · 맑음"
    assert w3["temperature_c"] is None

    # 4) _build_diary_image_prompt in non-mock mode: valid reply, [Mock: fallback, exception fallback
    class FakeLLM:
        def __init__(self, reply=None, fail=False):
            self.reply = reply
            self.fail = fail

        async def chat_completion(self, **_kwargs):
            if self.fail:
                raise RuntimeError("llm down")
            return self.reply

    p_ok = asyncio.run(
        pd_handler._build_diary_image_prompt(
            client=FakeLLM('"Warm autumn park walk with golden leaves"'),
            entry_date="2026-10-01",
            weather="맑음",
            title="산책",
            content="공원을 걸었다.",
        )
    )
    assert p_ok == "Warm autumn park walk with golden leaves"

    p_mock_reply = asyncio.run(
        pd_handler._build_diary_image_prompt(
            client=FakeLLM("[Mock: ignored]"),
            entry_date="2026-10-01",
            weather="맑음",
            title="산책",
            content="공원을 걸었다.",
        )
    )
    assert "Warm hand-painted watercolor" in p_mock_reply

    p_err = asyncio.run(
        pd_handler._build_diary_image_prompt(
            client=FakeLLM(fail=True),
            entry_date="2026-10-01",
            weather="맑음",
            title="산책",
            content="공원을 걸었다.",
        )
    )
    assert "Warm hand-painted watercolor" in p_err
