from typing import Any

from app.ai_modules.english_study.handler import run_language_study


async def run_french_study(payload: dict[str, Any], user_id: int) -> dict[str, Any]:
    """Entrypoint for app-13: real-life French conversation study (프랑스어 공부).

    Shares locations, situations and scene pictures with the English study app (app-11);
    only the conversation language differs. Review notes are stored in a separate DB file.
    """
    return await run_language_study(payload, user_id, lang="fr")
