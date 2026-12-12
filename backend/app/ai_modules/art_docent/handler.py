from typing import Any

from fastapi import HTTPException, status

from app.ai_modules.art_docent.catalog import (
    list_masterpieces,
    load_masterpiece_data_url,
)
from app.ai_modules.art_docent.docent_engine import (
    STYLE_PROMPTS,
    explain_artwork_with_vision,
)
from app.core.openai_client import NvidiaServiceError, get_openai_client

MAX_UPLOAD_DATA_URL_LEN = 8 * 1024 * 1024  # ~6MB binary image as base64


async def run_art_docent(payload: dict[str, Any], user_id: int) -> dict[str, Any]:
    """Entrypoint for AI Service 02 (app-02): AI Picture & Masterpiece Docent."""
    _ = user_id
    action = str(payload.get("action") or "list_artworks").strip()
    client = get_openai_client()

    if action == "list_artworks":
        return {
            "artworks": list_masterpieces(),
            "styles": [
                {"id": k, "label": v["label"]} for k, v in STYLE_PROMPTS.items()
            ],
            "provider": client.vision_provider,
            "vision_model": client.vision_model,
            "text_provider": client.provider,
            "text_model": client.default_model,
        }

    if action == "explain_image":
        artwork_id = str(payload.get("artwork_id") or "").strip()
        image_data_url = str(payload.get("image_data_url") or "").strip()
        custom_title = str(payload.get("custom_title") or "").strip() or None
        style = str(payload.get("style") or "docent").strip()
        question = str(payload.get("question") or "").strip() or None

        artwork = None
        if artwork_id:
            try:
                artwork, image_data_url = load_masterpiece_data_url(artwork_id)
            except ValueError as exc:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=str(exc),
                )
            except FileNotFoundError as exc:
                raise HTTPException(
                    status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    detail=str(exc),
                )
        else:
            if not image_data_url.startswith("data:image/"):
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="명화를 선택하거나 유효한 이미지 파일(data:image/...)을 업로드해 주세요.",
                )
            if len(image_data_url) > MAX_UPLOAD_DATA_URL_LEN:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="이미지 용량이 너무 큽니다. 6MB 이하의 이미지를 업로드해 주세요.",
                )

        try:
            return await explain_artwork_with_vision(
                image_data_url=image_data_url,
                artwork=artwork,
                custom_title=custom_title,
                style=style,
                question=question,
            )
        except NvidiaServiceError as exc:
            # Show the NVIDIA reason and what to do, instead of a generic isolated-error message
            raise HTTPException(
                status_code=(
                    status.HTTP_503_SERVICE_UNAVAILABLE if exc.is_transient else status.HTTP_502_BAD_GATEWAY
                ),
                detail=str(exc),
            ) from exc

    raise HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail=f"지원하지 않는 action입니다: {action}",
    )
