import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional

from sqlalchemy import DateTime, Integer, String, Text, create_engine, event
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker

BACKEND_DIR = Path(__file__).resolve().parents[3]


class EnglishStudyBase(DeclarativeBase):
    """Dedicated DeclarativeBase completely isolated from core app.db.database.Base."""


class EnglishReviewNote(EnglishStudyBase):
    __tablename__ = "english_review_notes"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    # Physical DB isolation: logical user_id index only (NO ForeignKey to core users table)
    user_id: Mapped[int] = mapped_column(Integer, index=True, nullable=False)
    location_name_ko: Mapped[str] = mapped_column(String(80), default="", nullable=False)
    situation_title_ko: Mapped[str] = mapped_column(String(200), default="", nullable=False)
    # 'correction' (awkward/incorrect) | 'alternative' (natural + better/alternative expressions)
    kind: Mapped[str] = mapped_column(String(24), default="correction", nullable=False)
    user_sentence: Mapped[str] = mapped_column(Text, nullable=False)
    recommended_expressions_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    explanation_ko: Mapped[str] = mapped_column(Text, default="", nullable=False)
    detected_issue_ko: Mapped[str] = mapped_column(String(140), default="", nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        index=True,
        nullable=False,
    )


_ENGINE_CACHE: dict[str, tuple[str, Any, Any]] = {}


def _lang_db_meta(lang: str) -> tuple[str, str]:
    from app.ai_modules.english_study.languages import get_language_profile

    profile = get_language_profile(lang)
    return profile["db_env"], profile["db_filename"]


def resolve_english_study_db_url(lang: str = "en") -> str:
    env_name, filename = _lang_db_meta(lang)
    explicit_url = os.getenv(env_name, "").strip()
    if explicit_url:
        if explicit_url.startswith("sqlite:///"):
            file_part = explicit_url.replace("sqlite:///", "", 1)
            if file_part and file_part != ":memory:":
                Path(file_part).parent.mkdir(parents=True, exist_ok=True)
        return explicit_url

    db_dir = Path(os.getenv("SERVICE_DB_DIR", str(BACKEND_DIR / "service_dbs")))
    db_dir.mkdir(parents=True, exist_ok=True)
    return f"sqlite:///{(db_dir / filename).as_posix()}"


def _ensure_engine(lang: str = "en"):
    key = (lang or "en").strip().lower()
    target_url = resolve_english_study_db_url(key)
    cached = _ENGINE_CACHE.get(key)
    if cached is not None and cached[0] == target_url:
        return cached[1], cached[2]

    if cached is not None:
        cached[1].dispose()

    connect_args = {"check_same_thread": False} if target_url.startswith("sqlite") else {}
    eng = create_engine(target_url, connect_args=connect_args)
    if target_url.startswith("sqlite"):

        @event.listens_for(eng, "connect")
        def _set_sqlite_pragma(dbapi_connection, _connection_record):
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

    EnglishStudyBase.metadata.create_all(bind=eng)
    factory = sessionmaker(autocommit=False, autoflush=False, bind=eng)
    _ENGINE_CACHE[key] = (target_url, eng, factory)
    return eng, factory


def get_english_study_session(lang: str = "en") -> Session:
    _, factory = _ensure_engine(lang)
    return factory()


def reset_english_study_engine(lang: Optional[str] = None) -> None:
    """Dispose cached engines (all languages by default)."""
    keys = list(_ENGINE_CACHE.keys()) if lang is None else [(lang or "en").strip().lower()]
    for key in keys:
        cached = _ENGINE_CACHE.pop(key, None)
        if cached is not None:
            cached[1].dispose()


def _serialize_note(row: EnglishReviewNote) -> dict[str, Any]:
    try:
        exprs = json.loads(row.recommended_expressions_json or "[]")
        if not isinstance(exprs, list):
            exprs = []
    except Exception:
        exprs = []
    created = row.created_at
    if created is not None and created.tzinfo is None:
        created = created.replace(tzinfo=timezone.utc)
    return {
        "id": row.id,
        "location_name_ko": row.location_name_ko,
        "situation_title_ko": row.situation_title_ko,
        "kind": row.kind,
        "user_sentence": row.user_sentence,
        "recommended_expressions": exprs,
        "explanation_ko": row.explanation_ko,
        "detected_issue_ko": row.detected_issue_ko,
        "created_at": created.isoformat() if created else "",
    }


def save_review_note(
    *,
    user_id: int,
    location_name_ko: str,
    situation_title_ko: str,
    kind: str,
    user_sentence: str,
    recommended_expressions: list[dict[str, str]],
    explanation_ko: str,
    detected_issue_ko: str = "",
    lang: str = "en",
) -> Optional[dict[str, Any]]:
    """Save a corrected or alternative target-language expression for 7-day review."""
    cleaned_sentence = (user_sentence or "").strip()
    if not cleaned_sentence or not recommended_expressions:
        return None

    db = get_english_study_session(lang)
    try:
        # Avoid exact duplicate within the same 10-minute window
        cutoff = datetime.now(timezone.utc) - timedelta(minutes=10)
        existing = (
            db.query(EnglishReviewNote)
            .filter(
                EnglishReviewNote.user_id == user_id,
                EnglishReviewNote.user_sentence == cleaned_sentence,
                EnglishReviewNote.created_at >= cutoff,
            )
            .first()
        )
        if existing is not None:
            return _serialize_note(existing)

        note = EnglishReviewNote(
            user_id=user_id,
            location_name_ko=(location_name_ko or "")[:80],
            situation_title_ko=(situation_title_ko or "")[:200],
            kind=kind[:24],
            user_sentence=cleaned_sentence[:1000],
            recommended_expressions_json=json.dumps(recommended_expressions, ensure_ascii=False),
            explanation_ko=(explanation_ko or "").strip()[:1000],
            detected_issue_ko=(detected_issue_ko or "").strip()[:140],
        )
        db.add(note)
        db.commit()
        db.refresh(note)
        return _serialize_note(note)
    finally:
        db.close()


def get_recent_review_notes(user_id: int, days: int = 7, lang: str = "en") -> list[dict[str, Any]]:
    """Return review notes created within the last `days` days (default: 7 days)."""
    cutoff = datetime.now(timezone.utc) - timedelta(days=max(1, days))
    db = get_english_study_session(lang)
    try:
        rows = (
            db.query(EnglishReviewNote)
            .filter(
                EnglishReviewNote.user_id == user_id,
                EnglishReviewNote.created_at >= cutoff,
            )
            .order_by(EnglishReviewNote.created_at.desc(), EnglishReviewNote.id.desc())
            .all()
        )
        return [_serialize_note(r) for r in rows]
    finally:
        db.close()


def count_recent_review_notes(user_id: int, days: int = 7, lang: str = "en") -> int:
    cutoff = datetime.now(timezone.utc) - timedelta(days=max(1, days))
    db = get_english_study_session(lang)
    try:
        return (
            db.query(EnglishReviewNote)
            .filter(
                EnglishReviewNote.user_id == user_id,
                EnglishReviewNote.created_at >= cutoff,
            )
            .count()
        )
    finally:
        db.close()


def delete_review_note(user_id: int, note_id: int, lang: str = "en") -> bool:
    db = get_english_study_session(lang)
    try:
        row = (
            db.query(EnglishReviewNote)
            .filter(
                EnglishReviewNote.user_id == user_id,
                EnglishReviewNote.id == note_id,
            )
            .first()
        )
        if row is None:
            return False
        db.delete(row)
        db.commit()
        return True
    finally:
        db.close()
