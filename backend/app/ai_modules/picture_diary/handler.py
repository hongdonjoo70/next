import asyncio
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from fastapi import HTTPException, status

from app.ai_modules.picture_diary.crypto import DiaryDecryptionError, decrypt_diary_payload
from app.ai_modules.picture_diary.db import (
    DiaryEntryIndex,
    DiaryUserConfig,
    get_picture_diary_session,
)
from app.ai_modules.picture_diary.folder_picker import (
    create_local_subdirectory,
    list_local_directories,
    open_native_folder_dialog,
)
from app.ai_modules.picture_diary.storage import (
    filter_records_by_password,
    load_user_embedding_records,
    normalize_entry_date,
    rank_similar_diaries,
    save_diary_to_local_dir,
    split_diary_paragraphs,
    try_decrypt_entry_file,
    validate_and_prepare_storage_dir,
)
from app.core.config import get_settings
from app.core.openai_client import (
    _build_storyboard_svg_data_uri,
    fit_image_size_to_display,
    get_openai_client,
)
from app.db.user_cache_db import current_kst_now
from app.services.weather import fetch_today_weather



# On-screen illustration box of the diary editor on a desktop layout (width x max-height, px).
# Used when the client does not report its actual display size.
DIARY_DEFAULT_DISPLAY_SIZE: tuple[int, int] = (734, 380)


def _diary_image_size(client, payload: dict[str, Any]) -> str:
    """Generation size matching the illustration box the user actually sees."""
    try:
        width = float(payload.get("display_width") or 0)
        height = float(payload.get("display_height") or 0)
    except (TypeError, ValueError):
        width = height = 0
    if width <= 0 or height <= 0:
        width, height = DIARY_DEFAULT_DISPLAY_SIZE
    return fit_image_size_to_display(client.image_provider, width, height)


async def _fetch_auto_date_and_weather(user_id: int) -> dict[str, Any]:
    """Fetch current KST date (YYYY-MM-DD) and current weather string gracefully."""
    now_kst = current_kst_now()
    today_date = now_kst.strftime("%Y-%m-%d")
    settings = get_settings()

    if settings.OPENAI_MOCK_MODE:
        # Fast, deterministic weather during automated mock tests (avoids slow external HTTP)
        return {
            "today_date": today_date,
            "weather_text": f"{settings.WEATHER_DEFAULT_CITY} · 맑음 18°C",
            "weather_condition": "맑음",
            "weather_city": settings.WEATHER_DEFAULT_CITY,
            "temperature_c": 18.0,
        }

    try:
        w = await fetch_today_weather(user_id=user_id)
        city_label = (w.resolved_location or w.city or settings.WEATHER_DEFAULT_CITY).strip()
        cond = (w.condition or "").strip()
        temp_part = f" {round(w.temperature_c)}°C" if w.temperature_c is not None else ""
        if cond and cond != "조회 실패":
            weather_text = f"{city_label} · {cond}{temp_part}"
        else:
            weather_text = f"{city_label} · 맑음"
        return {
            "today_date": today_date,
            "weather_text": weather_text,
            "weather_condition": cond if cond and cond != "조회 실패" else "맑음",
            "weather_city": city_label,
            "temperature_c": w.temperature_c,
        }
    except Exception:
        return {
            "today_date": today_date,
            "weather_text": f"{settings.WEATHER_DEFAULT_CITY} · 맑음",
            "weather_condition": "맑음",
            "weather_city": settings.WEATHER_DEFAULT_CITY,
            "temperature_c": None,
        }


async def _build_diary_image_prompt(
    *,
    client,
    entry_date: str,
    weather: str,
    title: str,
    content: str,
) -> str:
    """Create a rich watercolor picture-diary illustration prompt from the diary content & weather."""
    excerpt = content.strip().replace("\n", " ")[:400]
    base_prompt = (
        f"Warm hand-painted watercolor picture diary illustration, cozy storybook aesthetic, "
        f"no text or letters in the image. Date: {entry_date}, Weather: {weather}. "
        f"Scene inspired by diary '{title}': {excerpt}"
    )

    settings = get_settings()
    if settings.OPENAI_MOCK_MODE:
        return base_prompt

    try:
        llm_prompt = await client.chat_completion(
            messages=[
                {
                    "role": "system",
                    "content": (
                        "You convert a Korean personal diary entry and weather into a single vivid English "
                        "illustration prompt (max 70 words) in warm watercolor picture-diary style, with NO text "
                        "or letters inside the image. Output ONLY the English prompt."
                    ),
                },
                {
                    "role": "user",
                    "content": f"날짜: {entry_date}\n날씨: {weather}\n제목: {title}\n내용:\n{content[:700]}",
                },
            ],
            temperature=0.6,
        )
        cleaned = (llm_prompt or "").strip().strip('"').strip("'")
        if cleaned and not cleaned.startswith("[Mock:"):
            return cleaned[:500]
    except Exception:
        pass
    return base_prompt


def _serialize_unlocked_entry(
    rec: dict[str, Any],
    decrypted: dict[str, Any],
) -> dict[str, Any]:
    title = str(decrypted.get("title") or "").strip()
    raw_content = str(decrypted.get("content") or "").strip().replace("\n", " ")
    preview = raw_content[:90]
    return {
        "entry_id": rec["entry_id"],
        "entry_date": rec["entry_date"],
        "year": rec["year"],
        "month": rec["month"],
        "weather": rec["weather"],
        "title": title or f"{rec['entry_date']} 그림일기",
        "preview": preview,
        "image_url": decrypted.get("image_url"),
        "paragraph_count": len(rec.get("paragraphs") or []),
        "embedding_provider": rec.get("embedding_provider") or "",
        "embedding_model": rec.get("embedding_model") or "",
        "encrypted_file_path": rec["encrypted_file_path"],
        "embedding_file_path": rec["embedding_file_path"],
        "locked": False,
    }


def _extract_today_info(
    unlocked_pairs: list[tuple[dict[str, Any], dict[str, Any]]],
    today_date: str,
) -> tuple[Optional[str], Optional[dict[str, Any]]]:
    match = next(((r, dec) for r, dec in unlocked_pairs if r["entry_date"] == today_date), None)
    if match is None:
        return None, None
    today_rec, decrypted = match
    paras = today_rec.get("paragraphs") or []
    return today_rec["entry_id"], {
        **decrypted,
        "year": today_rec["year"],
        "month": today_rec["month"],
        "paragraph_count": len(paras),
        "embedding_dims": len(paras[0]["vector"]) if paras and paras[0].get("vector") else 0,
        "embedding_provider": today_rec.get("embedding_provider") or "",
        "embedding_model": today_rec.get("embedding_model") or "",
        "encrypted_file_path": today_rec["encrypted_file_path"],
        "embedding_file_path": today_rec["embedding_file_path"],
        "relative_dir": f"{today_rec['year']}/{today_rec['month']}",
    }


def _model_info_dict(client) -> dict[str, str]:
    return {
        "provider": client.provider,
        "model": client.default_model,
        "embedding_provider": client.embedding_provider,
        "embedding_model": client.embedding_model,
        "image_provider": client.image_provider,
        "image_model": client.image_model,
    }


SEED_TEST_DIARIES: list[dict[str, str]] = [
    {
        "slug": "seed_busan_trip",
        "entry_date": "2026-04-12",
        "weather": "부산 · 맑음 20°C",
        "title": "부산여행",
        "content": (
            "오랜만에 KTX를 타고 부산여행을 떠나 해운대 해수욕장을 따라 천천히 산책했다. "
            "푸른 바다와 따뜻한 봄바람 덕분에 기분이 한결 상쾌해졌다.\n\n"
            "저녁에는 광안리 해변 근처 식당에서 싱싱한 회와 따뜻한 돼지국밥을 먹었다. "
            "광안대교의 화려한 야경이 바다 위에 반짝이는 모습이 잊히지 않는다.\n\n"
            "돌아오는 길에 부산역에서 어묵을 사 들고 기차에 오르며 다음 바다 여행을 기약했다."
        ),
    },
    {
        "slug": "seed_jeju_trip",
        "entry_date": "2026-05-18",
        "weather": "제주 · 맑음 23°C",
        "title": "제주도 여행",
        "content": (
            "아침 일찍 비행기를 타고 제주공항에 도착해 렌터카를 빌려 제주도 여행을 시작했다. "
            "에메랄드빛 협재 해변 바다와 하얀 모래사장이 정말 아름다웠다.\n\n"
            "바다가 한눈에 내려다보이는 애월 카페에서 시원한 감귤 라떼와 디저트를 즐기며 여유로운 오후를 보냈다.\n\n"
            "해 질 무렵 성산일출봉과 오름을 산책한 뒤 흑돼지 구이로 하루를 완벽하게 마무리했다."
        ),
    },
    {
        "slug": "seed_jeju_car_accident",
        "entry_date": "2026-05-19",
        "weather": "제주 · 비 19°C",
        "title": "제주도에서 자동차 사고",
        "content": (
            "제주도 여행 둘째 날 갑자기 비가 쏟아져 해안도로 노면이 매우 미끄러웠다. "
            "렌터카를 운전해 교차로를 지나던 중 앞차가 급정거하면서 자동차 접촉 사고가 발생했다.\n\n"
            "다행히 크게 다친 사람은 없었지만 차량 앞 범퍼가 파손되어 많이 놀라고 당황스러웠다. "
            "곧바로 경찰과 렌터카 보험사에 연락해 사고 현장 사진을 찍고 보험 처리를 진행했다.\n\n"
            "빗길 운전의 위험성을 크게 깨달았고, 남은 제주도 일정에서는 더욱 천천히 안전 운전하기로 다짐했다."
        ),
    },
    {
        "slug": "seed_travel_hospital",
        "entry_date": "2026-06-07",
        "weather": "강릉 · 흐림 22°C",
        "title": "여행 중 병원 방문",
        "content": (
            "주말 여행 일정 도중 점심 식사 이후 갑자기 심한 복통과 어지럼증이 몰려왔다. "
            "일정을 계속 이어가기 어려워 낯선 여행지 근처 종합병원 응급실을 급히 방문했다.\n\n"
            "의사 선생님의 진료를 받고 급성 장염 진단을 받아 수액 링거를 맞으며 안정을 취했다. "
            "처방받은 약을 챙겨 먹으니 다행히 저녁 무렵부터 속이 조금씩 진정되었다.\n\n"
            "여행 중 갑작스럽게 병원에 가게 되어 아쉬웠지만 건강이 최우선이라는 사실을 다시 느꼈다."
        ),
    },
    {
        "slug": "seed_cold_hospital",
        "entry_date": "2026-07-03",
        "weather": "수원 · 비 24°C",
        "title": "감기로 병원 방문",
        "content": (
            "어제저녁부터 목이 칼칼하더니 오늘 아침에는 심한 기침과 콧물, 오한까지 겹쳐 몸살 감기 기운이 뚜렷했다. "
            "출근 전에 집 근처 동네 내과 병원에 방문해 진료를 받았다.\n\n"
            "체온을 재니 미열이 있어 의사 선생님이 충분한 수분 섭취와 휴식을 권하며 감기약과 해열제를 처방해 주셨다.\n\n"
            "약국에서 약을 받아 집에 돌아와 따뜻한 유자차를 마시고 이불 속에서 푹 쉬며 회복에 집중했다."
        ),
    },
]


async def run_picture_diary(payload: dict[str, Any], user_id: int) -> dict[str, Any]:
    """Entrypoint for AI Service 09 (app-09): Encrypted AI Picture Diary with Paragraph Embeddings."""
    action = str(payload.get("action") or "init").strip().lower()
    client = get_openai_client()
    db = get_picture_diary_session()

    try:
        cfg = db.query(DiaryUserConfig).filter(DiaryUserConfig.user_id == user_id).first()
        saved_storage_dir = (cfg.storage_dir or "").strip() if cfg else ""
        password = str(payload.get("password") or "")

        if action == "init":
            auto_meta = await _fetch_auto_date_and_weather(user_id)
            records = load_user_embedding_records(db, user_id, saved_storage_dir or None)
            records.sort(key=lambda r: (r["entry_date"], r["entry_id"]), reverse=True)
            unlocked_pairs, hidden_locked_count = filter_records_by_password(
                records, password or None
            )
            entries = [_serialize_unlocked_entry(r, dec) for r, dec in unlocked_pairs]
            today_entry_id, today_diary = _extract_today_info(
                unlocked_pairs, auto_meta["today_date"]
            )
            return {
                "action": "init",
                **auto_meta,
                "storage_dir": saved_storage_dir,
                "storage_configured": bool(saved_storage_dir),
                "today_entry_id": today_entry_id,
                "today_diary": today_diary,
                "entries": entries,
                "hidden_locked_count": hidden_locked_count,
                "total_stored_count": len(records),
                **_model_info_dict(client),
            }

        if action == "set_storage_dir":
            raw_dir = str(payload.get("storage_dir") or "").strip()
            today_str = current_kst_now().strftime("%Y-%m-%d")
            if not raw_dir:
                # Allow clearing storage dir explicitly
                if cfg is None:
                    cfg = DiaryUserConfig(user_id=user_id, storage_dir="")
                else:
                    cfg.storage_dir = ""
                db.add(cfg)
                db.commit()
                return {
                    "action": "set_storage_dir",
                    "storage_dir": "",
                    "storage_configured": False,
                    "today_entry_id": None,
                    "today_diary": None,
                    "entries": [],
                    "hidden_locked_count": 0,
                    "total_stored_count": 0,
                    **_model_info_dict(client),
                }

            try:
                resolved = validate_and_prepare_storage_dir(raw_dir)
            except ValueError as exc:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=str(exc),
                ) from exc

            resolved_str = str(resolved)
            if cfg is None:
                cfg = DiaryUserConfig(user_id=user_id, storage_dir=resolved_str)
            else:
                cfg.storage_dir = resolved_str
            db.add(cfg)
            db.commit()

            records = load_user_embedding_records(db, user_id, resolved_str)
            records.sort(key=lambda r: (r["entry_date"], r["entry_id"]), reverse=True)
            unlocked_pairs, hidden_locked_count = filter_records_by_password(
                records, password or None
            )
            today_entry_id, today_diary = _extract_today_info(unlocked_pairs, today_str)
            return {
                "action": "set_storage_dir",
                "storage_dir": resolved_str,
                "storage_configured": True,
                "today_entry_id": today_entry_id,
                "today_diary": today_diary,
                "entries": [_serialize_unlocked_entry(r, dec) for r, dec in unlocked_pairs],
                "hidden_locked_count": hidden_locked_count,
                "total_stored_count": len(records),
                **_model_info_dict(client),
            }

        if action == "pick_storage_dir":
            initial_dir = str(payload.get("initial_dir") or saved_storage_dir).strip() or None
            selected_path, err_msg = await asyncio.to_thread(
                open_native_folder_dialog,
                initial_dir,
                "그림일기 로컬 저장 위치 선택",
            )
            if err_msg:
                return {
                    "action": "pick_storage_dir",
                    "picked": False,
                    "canceled": False,
                    "native_supported": False,
                    "error": err_msg,
                    "storage_dir": saved_storage_dir,
                    "storage_configured": bool(saved_storage_dir),
                    **_model_info_dict(client),
                }
            if not selected_path:
                return {
                    "action": "pick_storage_dir",
                    "picked": False,
                    "canceled": True,
                    "native_supported": True,
                    "storage_dir": saved_storage_dir,
                    "storage_configured": bool(saved_storage_dir),
                    **_model_info_dict(client),
                }

            try:
                resolved = validate_and_prepare_storage_dir(selected_path)
            except ValueError as exc:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=str(exc),
                ) from exc

            resolved_str = str(resolved)
            if cfg is None:
                cfg = DiaryUserConfig(user_id=user_id, storage_dir=resolved_str)
            else:
                cfg.storage_dir = resolved_str
            db.add(cfg)
            db.commit()

            today_str = current_kst_now().strftime("%Y-%m-%d")
            records = load_user_embedding_records(db, user_id, resolved_str)
            records.sort(key=lambda r: (r["entry_date"], r["entry_id"]), reverse=True)
            unlocked_pairs, hidden_locked_count = filter_records_by_password(
                records, password or None
            )
            today_entry_id, today_diary = _extract_today_info(unlocked_pairs, today_str)
            return {
                "action": "pick_storage_dir",
                "picked": True,
                "canceled": False,
                "native_supported": True,
                "storage_dir": resolved_str,
                "storage_configured": True,
                "today_entry_id": today_entry_id,
                "today_diary": today_diary,
                "entries": [_serialize_unlocked_entry(r, dec) for r, dec in unlocked_pairs],
                "hidden_locked_count": hidden_locked_count,
                "total_stored_count": len(records),
                **_model_info_dict(client),
            }

        if action == "browse_directories":
            target_path = str(payload.get("path") or saved_storage_dir).strip() or None
            listing = list_local_directories(target_path)
            return {
                "action": "browse_directories",
                **listing,
            }

        if action == "create_directory":
            parent_path = str(payload.get("parent_path") or "").strip()
            folder_name = str(payload.get("folder_name") or "").strip()
            try:
                created = create_local_subdirectory(parent_path, folder_name)
            except ValueError as exc:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=str(exc),
                ) from exc
            listing = list_local_directories(str(created))
            return {
                "action": "create_directory",
                "created_path": str(created),
                **listing,
            }

        if action == "list_diaries":
            effective_dir = str(payload.get("storage_dir") or saved_storage_dir).strip()
            today_str = current_kst_now().strftime("%Y-%m-%d")
            records = load_user_embedding_records(db, user_id, effective_dir or None)
            records.sort(key=lambda r: (r["entry_date"], r["entry_id"]), reverse=True)
            unlocked_pairs, hidden_locked_count = filter_records_by_password(
                records, password or None
            )
            today_entry_id, today_diary = _extract_today_info(unlocked_pairs, today_str)
            return {
                "action": "list_diaries",
                "storage_dir": effective_dir,
                "storage_configured": bool(effective_dir),
                "today_entry_id": today_entry_id,
                "today_diary": today_diary,
                "entries": [_serialize_unlocked_entry(r, dec) for r, dec in unlocked_pairs],
                "hidden_locked_count": hidden_locked_count,
                "total_stored_count": len(records),
                **_model_info_dict(client),
            }

        if action == "search_similar":
            content = str(payload.get("content") or "").strip()
            exclude_id = str(payload.get("exclude_entry_id") or "").strip() or None
            active_idx_raw = payload.get("active_paragraph_index")
            active_idx = int(active_idx_raw) if isinstance(active_idx_raw, int) else None
            effective_dir = str(payload.get("storage_dir") or saved_storage_dir).strip()

            paragraphs = split_diary_paragraphs(content)
            stored_records = load_user_embedding_records(db, user_id, effective_dir or None)
            unlocked_pairs, hidden_locked_count = filter_records_by_password(
                stored_records, password or None
            )
            if not paragraphs:
                return {
                    "action": "search_similar",
                    "query_paragraph_count": 0,
                    "embedding_dims": 0,
                    "similar_diaries": [],
                    "hidden_locked_count": hidden_locked_count,
                    "total_stored_count": len(stored_records),
                    "password_provided": bool(password.strip()),
                    **_model_info_dict(client),
                }

            emb_res = await client.create_embeddings(paragraphs, input_type="query")
            vectors = emb_res["vectors"]
            dims = len(vectors[0]) if vectors and vectors[0] else 0

            similar = rank_similar_diaries(
                query_vectors=vectors,
                query_paragraphs=paragraphs,
                stored_records=stored_records,
                password=password or None,
                exclude_entry_id=exclude_id,
                active_paragraph_index=active_idx,
                top_k=6,
            )
            return {
                "action": "search_similar",
                "query_paragraph_count": len(paragraphs),
                "embedding_dims": dims,
                "embedding_fallback_notice": emb_res.get("fallback_notice"),
                "similar_diaries": similar,
                "hidden_locked_count": hidden_locked_count,
                "total_stored_count": len(stored_records),
                "password_provided": bool(password.strip()),
                **_model_info_dict(client),
            }

        if action == "save_diary":
            effective_dir_raw = str(payload.get("storage_dir") or saved_storage_dir).strip()
            if not effective_dir_raw:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="로컬 저장 위치(디렉터리)를 먼저 설정하지 않으면 그림일기를 저장할 수 없습니다.",
                )
            if not password.strip():
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="일기 암호화에 사용할 사용자 암호를 입력해 주세요.",
                )

            content = str(payload.get("content") or "").strip()
            if not content:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="저장할 일기 내용을 입력해 주세요.",
                )

            try:
                storage_path = validate_and_prepare_storage_dir(effective_dir_raw)
            except ValueError as exc:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=str(exc),
                ) from exc

            # Persist storage_dir if passed directly on save
            if str(storage_path) != saved_storage_dir:
                if cfg is None:
                    cfg = DiaryUserConfig(user_id=user_id, storage_dir=str(storage_path))
                else:
                    cfg.storage_dir = str(storage_path)
                db.add(cfg)

            now_kst = current_kst_now()
            today_str = now_kst.strftime("%Y-%m-%d")
            entry_date = normalize_entry_date(payload.get("entry_date"), today_str)
            weather = str(payload.get("weather") or "").strip() or "맑음"
            paragraphs = split_diary_paragraphs(content)
            raw_title = str(payload.get("title") or "").strip()
            title = raw_title or (paragraphs[0][:34] if paragraphs else f"{entry_date} 그림일기")

            existing_id = str(payload.get("entry_id") or "").strip()
            original_password = str(payload.get("original_password") or "")
            existing_records = load_user_embedding_records(db, user_id, str(storage_path))
            unlocked_existing, _ = filter_records_by_password(existing_records, password)
            same_date_pair = next(
                ((r, dec) for r, dec in unlocked_existing if r["entry_date"] == entry_date),
                None,
            )

            is_update = False
            prev_created_at = None
            if existing_id:
                entry_id = existing_id
                matched_rec = next((r for r in existing_records if r["entry_id"] == existing_id), None)
                if matched_rec is not None:
                    prev_dec, locked_cur = try_decrypt_entry_file(
                        matched_rec["encrypted_file_path"], password
                    )
                    if locked_cur and original_password.strip():
                        prev_dec, locked_cur = try_decrypt_entry_file(
                            matched_rec["encrypted_file_path"], original_password
                        )
                    if locked_cur or prev_dec is None:
                        raise HTTPException(
                            status_code=status.HTTP_400_BAD_REQUEST,
                            detail="기존 일기의 암호가 일치하지 않아 수정할 수 없습니다. 새 일기로 작성하거나 동일한 암호를 입력해 주세요.",
                        )
                    is_update = True
                    prev_created_at = prev_dec.get("created_at")
            elif same_date_pair is not None:
                # Same-password diary already exists for this date -> update it in place
                same_date_rec, prev_dec = same_date_pair
                entry_id = same_date_rec["entry_id"]
                is_update = True
                prev_created_at = prev_dec.get("created_at")
            else:
                entry_id = f"{entry_date}_{uuid.uuid4().hex[:8]}"

            # 1) Compute paragraph-level embedding vectors (multiple vectors per diary!)
            emb_res = await client.create_embeddings(paragraphs, input_type="passage")
            vectors = emb_res["vectors"]
            dims = len(vectors[0]) if vectors and vectors[0] else 0

            # 2) Generate diary illustration simultaneously from diary content + date + weather
            image_prompt = await _build_diary_image_prompt(
                client=client,
                entry_date=entry_date,
                weather=weather,
                title=title,
                content=content,
            )
            img_res = await client.generate_image(
                prompt=image_prompt,
                size=_diary_image_size(client, payload),
                metadata={
                    "title": title,
                    "location_info": weather,
                    "time_info": entry_date,
                    "excerpt": content[:90],
                },
            )

            now_iso = datetime.now(timezone.utc).isoformat()
            diary_payload = {
                "entry_id": entry_id,
                "user_id": user_id,
                "entry_date": entry_date,
                "weather": weather,
                "title": title,
                "content": content,
                "paragraphs": paragraphs,
                "image_url": img_res["image_url"],
                "image_prompt": img_res.get("image_prompt") or image_prompt,
                "image_model": img_res.get("image_model") or client.image_model,
                "image_provider": img_res.get("provider") or client.image_provider,
                "image_fallback_notice": img_res.get("fallback_notice"),
                "created_at": prev_created_at or now_iso,
                "updated_at": now_iso,
            }

            embeddings_payload = {
                "entry_id": entry_id,
                "user_id": user_id,
                "entry_date": entry_date,
                "weather": weather,
                "embedding_provider": emb_res["provider"],
                "embedding_model": emb_res["embedding_model"],
                "embedding_dims": dims,
                "paragraph_count": len(vectors),
                "paragraphs": [
                    {
                        "index": idx,
                        "char_length": len(paragraphs[idx]) if idx < len(paragraphs) else 0,
                        "vector": vec,
                    }
                    for idx, vec in enumerate(vectors)
                ],
                "updated_at": now_iso,
            }

            # 3) Write encrypted diary & unencrypted paragraph embeddings under <storage_dir>/<YYYY>/<MM>/
            enc_path, emb_path = save_diary_to_local_dir(
                storage_dir=storage_path,
                entry_id=entry_id,
                entry_date=entry_date,
                diary_payload=diary_payload,
                password=password,
                embeddings_payload=embeddings_payload,
            )

            # 4) Update lightweight index table
            idx_row = (
                db.query(DiaryEntryIndex)
                .filter(DiaryEntryIndex.id == entry_id, DiaryEntryIndex.user_id == user_id)
                .first()
            )
            if idx_row is None:
                idx_row = DiaryEntryIndex(
                    id=entry_id,
                    user_id=user_id,
                    entry_date=entry_date,
                    year=entry_date[:4],
                    month=entry_date[5:7],
                    weather=weather[:120],
                    encrypted_file_path=str(enc_path),
                    embedding_file_path=str(emb_path),
                    embedding_provider=emb_res["provider"],
                    embedding_model=emb_res["embedding_model"],
                    image_model=img_res.get("image_model") or client.image_model,
                    paragraph_count=len(vectors),
                )
            else:
                idx_row.entry_date = entry_date
                idx_row.year = entry_date[:4]
                idx_row.month = entry_date[5:7]
                idx_row.weather = weather[:120]
                idx_row.encrypted_file_path = str(enc_path)
                idx_row.embedding_file_path = str(emb_path)
                idx_row.embedding_provider = emb_res["provider"]
                idx_row.embedding_model = emb_res["embedding_model"]
                idx_row.image_model = img_res.get("image_model") or client.image_model
                idx_row.paragraph_count = len(vectors)
            db.add(idx_row)
            db.commit()

            records = load_user_embedding_records(db, user_id, str(storage_path))
            records.sort(key=lambda r: (r["entry_date"], r["entry_id"]), reverse=True)
            unlocked_pairs, hidden_locked_count = filter_records_by_password(records, password)

            return {
                "action": "save_diary",
                "is_update": is_update,
                "storage_dir": str(storage_path),
                "storage_configured": True,
                "diary": {
                    **diary_payload,
                    "year": entry_date[:4],
                    "month": entry_date[5:7],
                    "paragraph_count": len(vectors),
                    "embedding_dims": dims,
                    "embedding_provider": emb_res["provider"],
                    "embedding_model": emb_res["embedding_model"],
                    "encrypted_file_path": str(enc_path),
                    "embedding_file_path": str(emb_path),
                    "relative_dir": f"{entry_date[:4]}/{entry_date[5:7]}",
                },
                "entries": [_serialize_unlocked_entry(r, dec) for r, dec in unlocked_pairs],
                "hidden_locked_count": hidden_locked_count,
                "total_stored_count": len(records),
                **_model_info_dict(client),
            }

        if action == "seed_test_diaries":
            effective_dir_raw = str(payload.get("storage_dir") or saved_storage_dir).strip()
            if not effective_dir_raw:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="로컬 저장 위치(디렉터리)를 먼저 설정해야 Test 일기를 작성할 수 있습니다.",
                )
            if not password.strip():
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Test 일기 암호화에 사용할 사용자 암호를 입력해 주세요.",
                )

            try:
                storage_path = validate_and_prepare_storage_dir(effective_dir_raw)
            except ValueError as exc:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=str(exc),
                ) from exc

            if str(storage_path) != saved_storage_dir:
                if cfg is None:
                    cfg = DiaryUserConfig(user_id=user_id, storage_dir=str(storage_path))
                else:
                    cfg.storage_dir = str(storage_path)
                db.add(cfg)

            now_iso = datetime.now(timezone.utc).isoformat()
            seeded_titles: list[str] = []

            for seed_item in SEED_TEST_DIARIES:
                entry_id = f"{seed_item['slug']}_u{user_id}"
                entry_date = seed_item["entry_date"]
                weather = seed_item["weather"]
                title = seed_item["title"]
                content = seed_item["content"]
                paragraphs = split_diary_paragraphs(content)

                emb_res = await client.create_embeddings(paragraphs, input_type="passage")
                vectors = emb_res["vectors"]
                dims = len(vectors[0]) if vectors and vectors[0] else 0

                image_prompt = (
                    f"Warm watercolor picture diary illustration for '{title}', "
                    f"date {entry_date}, weather {weather}"
                )
                image_url = _build_storyboard_svg_data_uri(
                    prompt=f"{title} {weather} {content[:120]}",
                    provider=client.image_provider,
                    image_model=client.image_model,
                    metadata={
                        "title": title,
                        "location_info": weather,
                        "time_info": entry_date,
                        "excerpt": paragraphs[0][:80] if paragraphs else title,
                    },
                )

                diary_payload = {
                    "entry_id": entry_id,
                    "user_id": user_id,
                    "entry_date": entry_date,
                    "weather": weather,
                    "title": title,
                    "content": content,
                    "paragraphs": paragraphs,
                    "image_url": image_url,
                    "image_prompt": image_prompt,
                    "image_model": client.image_model,
                    "image_provider": client.image_provider,
                    "image_fallback_notice": None,
                    "created_at": now_iso,
                    "updated_at": now_iso,
                }
                embeddings_payload = {
                    "entry_id": entry_id,
                    "user_id": user_id,
                    "entry_date": entry_date,
                    "weather": weather,
                    "embedding_provider": emb_res["provider"],
                    "embedding_model": emb_res["embedding_model"],
                    "embedding_dims": dims,
                    "paragraph_count": len(vectors),
                    "paragraphs": [
                        {
                            "index": idx,
                            "char_length": len(paragraphs[idx]) if idx < len(paragraphs) else 0,
                            "vector": vec,
                        }
                        for idx, vec in enumerate(vectors)
                    ],
                    "updated_at": now_iso,
                }

                enc_path, emb_path = save_diary_to_local_dir(
                    storage_dir=storage_path,
                    entry_id=entry_id,
                    entry_date=entry_date,
                    diary_payload=diary_payload,
                    password=password,
                    embeddings_payload=embeddings_payload,
                )

                idx_row = (
                    db.query(DiaryEntryIndex)
                    .filter(DiaryEntryIndex.id == entry_id, DiaryEntryIndex.user_id == user_id)
                    .first()
                )
                if idx_row is None:
                    idx_row = DiaryEntryIndex(
                        id=entry_id,
                        user_id=user_id,
                        entry_date=entry_date,
                        year=entry_date[:4],
                        month=entry_date[5:7],
                        weather=weather[:120],
                        encrypted_file_path=str(enc_path),
                        embedding_file_path=str(emb_path),
                        embedding_provider=emb_res["provider"],
                        embedding_model=emb_res["embedding_model"],
                        image_model=client.image_model,
                        paragraph_count=len(vectors),
                    )
                else:
                    idx_row.entry_date = entry_date
                    idx_row.year = entry_date[:4]
                    idx_row.month = entry_date[5:7]
                    idx_row.weather = weather[:120]
                    idx_row.encrypted_file_path = str(enc_path)
                    idx_row.embedding_file_path = str(emb_path)
                    idx_row.embedding_provider = emb_res["provider"]
                    idx_row.embedding_model = emb_res["embedding_model"]
                    idx_row.image_model = client.image_model
                    idx_row.paragraph_count = len(vectors)
                db.add(idx_row)
                seeded_titles.append(title)

            db.commit()
            records = load_user_embedding_records(db, user_id, str(storage_path))
            records.sort(key=lambda r: (r["entry_date"], r["entry_id"]), reverse=True)
            unlocked_pairs, hidden_locked_count = filter_records_by_password(records, password)
            return {
                "action": "seed_test_diaries",
                "created_count": len(seeded_titles),
                "seeded_titles": seeded_titles,
                "storage_dir": str(storage_path),
                "storage_configured": True,
                "entries": [_serialize_unlocked_entry(r, dec) for r, dec in unlocked_pairs],
                "hidden_locked_count": hidden_locked_count,
                "total_stored_count": len(records),
                **_model_info_dict(client),
            }

        if action == "read_diary":
            entry_id = str(payload.get("entry_id") or "").strip()
            if not entry_id:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="조회할 일기 ID를 지정해 주세요.",
                )
            if not password.strip():
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="암호화된 일기를 열람하려면 사용자 암호를 입력해 주세요.",
                )

            effective_dir = str(payload.get("storage_dir") or saved_storage_dir).strip()
            records = load_user_embedding_records(db, user_id, effective_dir or None)
            match = next((r for r in records if r["entry_id"] == entry_id), None)
            if match is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="해당 일기 파일을 찾을 수 없습니다.",
                )

            enc_path = Path(match["encrypted_file_path"])
            if not enc_path.exists():
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="로컬 디렉터리에 암호화된 일기 파일이 존재하지 않습니다.",
                )

            try:
                decrypted = decrypt_diary_payload(enc_path.read_bytes(), password)
            except DiaryDecryptionError as exc:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=str(exc),
                ) from exc

            return {
                "action": "read_diary",
                "diary": {
                    **decrypted,
                    "year": match["year"],
                    "month": match["month"],
                    "paragraph_count": len(match.get("paragraphs") or []),
                    "embedding_dims": (
                        len(match["paragraphs"][0]["vector"])
                        if match.get("paragraphs") and match["paragraphs"][0].get("vector")
                        else 0
                    ),
                    "embedding_provider": match.get("embedding_provider") or "",
                    "embedding_model": match.get("embedding_model") or "",
                    "encrypted_file_path": match["encrypted_file_path"],
                    "embedding_file_path": match["embedding_file_path"],
                    "relative_dir": f"{match['year']}/{match['month']}",
                },
                **_model_info_dict(client),
            }

        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"지원하지 않는 action입니다: {action}",
        )
    finally:
        db.close()
