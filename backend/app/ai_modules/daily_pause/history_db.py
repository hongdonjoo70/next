"""지난 운세 다시 보기: 저장·조회·지우기 (설계서 §22).

지키는 것
- 본인이 켠 뒤에 본 결과만 남긴다. 끄면 저장만 멈추고, 이미 남은 기록은 본인이 지울 때까지 둔다.
- 생년월일·별자리 이름·일주는 적지 않는다. 다만 점수는 날짜와 별자리(일주)로 정해지므로 여러 날을 모으면
  거꾸로 짐작할 수 있다 → 점수도 개인 기록으로 보고 본인에게만 돌려준다.
- 모든 함수가 user_id를 받아 그 사람 줄만 다룬다. user_id는 요청이 아니라 로그인 정보에서 온다.
"""

from dataclasses import dataclass
from datetime import date, timedelta
from typing import Optional

from sqlalchemy.exc import IntegrityError

from .db import History, HistoryPref, service_session, utcnow

KEEP_DAYS = 365


@dataclass(frozen=True)
class Item:
    day: date
    kind: str  # "zodiac" / "saju" / "tarot"
    slot: str  # 타로만 "주제:방식", 운세는 빈 문자열
    data: dict


def _is_on(session, user_id: int) -> bool:
    row = session.get(HistoryPref, user_id)
    return bool(row and row.is_on)


def is_on(user_id: int, core_database_url: Optional[str] = None) -> bool:
    with service_session(core_database_url) as session:
        return _is_on(session, user_id)


def set_on(user_id: int, on: bool, core_database_url: Optional[str] = None) -> None:
    with service_session(core_database_url) as session:
        # merge: 줄이 없으면 만들고 있으면 고친다 (사람마다 한 줄).
        session.merge(HistoryPref(user_id=user_id, is_on=on, updated_at=utcnow().replace(tzinfo=None)))


def save_first(user_id: int, day: date, kind: str, slot: str, data: dict, core_database_url: Optional[str] = None) -> bool:
    """그날 첫 결과만 남긴다. 이미 있거나 꺼져 있으면 아무것도 하지 않고 False.

    처음 것만 두는 이유: 내 운세를 본 뒤 친구 생일을 넣어 봐도 내 기록이 친구 점수로 바뀌지 않게.
    """
    try:
        with service_session(core_database_url) as session:
            if not _is_on(session, user_id):
                return False
            if session.query(History.id).filter_by(user_id=user_id, day=day, kind=kind, slot=slot).first():
                return False
            # 1년 지난 기록은 새로 남길 때 그 사람 것만 함께 정리한다 (예약 작업을 따로 두지 않으려고).
            session.query(History).filter(
                History.user_id == user_id, History.day < day - timedelta(days=KEEP_DAYS)
            ).delete()
            session.add(History(user_id=user_id, day=day, kind=kind, slot=slot, data=data))
    except IntegrityError:
        return False  # 거의 동시에 두 번 저장하려 한 경우: 먼저 남은 것을 따른다
    return True


def upgrade_message(user_id: int, day: date, slot: str, message: str, core_database_url: Optional[str] = None) -> None:
    """기본 문장으로 남은 타로 기록을, 같은 날 AI 글을 받으면 그 글로 바꾼다. 없는 기록을 새로 만들지는 않는다."""
    with service_session(core_database_url) as session:
        if not _is_on(session, user_id):
            return
        row = session.query(History).filter_by(user_id=user_id, day=day, kind="tarot", slot=slot).one_or_none()
        if row and row.data.get("source") == "fallback":
            # JSON 칸은 안쪽 값만 고치면 바뀐 줄 모른다. 새 dict를 통째로 넣어야 저장된다.
            row.data = {**row.data, "message": message, "source": "ai"}


def list_items(user_id: int, start: date, end: date, core_database_url: Optional[str] = None) -> list[Item]:
    """start~end(양 끝 포함)의 내 기록, 날짜와 저장한 순서대로."""
    with service_session(core_database_url) as session:
        rows = (
            session.query(History)
            .filter(History.user_id == user_id, History.day >= start, History.day <= end)
            .order_by(History.day, History.id)
            .all()
        )
        return [Item(r.day, r.kind, r.slot, dict(r.data)) for r in rows]


def count(user_id: int, core_database_url: Optional[str] = None) -> int:
    with service_session(core_database_url) as session:
        return session.query(History.id).filter_by(user_id=user_id).count()


def delete(user_id: int, day: Optional[date] = None, core_database_url: Optional[str] = None) -> int:
    """하루치(day) 또는 전부(None) 지우고, 지운 개수를 돌려준다."""
    with service_session(core_database_url) as session:
        q = session.query(History).filter(History.user_id == user_id)
        if day is not None:
            q = q.filter(History.day == day)
        return q.delete()
