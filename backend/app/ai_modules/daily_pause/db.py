"""서비스 전용 DB: 타로 '오늘 고른 자리'(설계서 §12-3), 쉼 화분(§13)과 오늘의 미션(§13-11) 저장 (팀 restriction.md Database-per-Service).

왜 포털 DB(app.db)를 안 쓰나: 회원 정보 테이블과 섞이지 않게, 그리고 이 서비스 기록만 따로 지우거나
옮길 수 있게 파일 자체를 나눈다. 그래서 포털의 Base·engine·get_db를 쓰지 않고 여기서 따로 만든다.
(interview-coach의 db.py와 같은 방식이다.)

DB 위치 (먼저 있는 것을 씀)
1. 환경 변수 DAILY_PAUSE_DATABASE_URL
2. 포털 DATABASE_URL이 PostgreSQL이면 같은 서버 (배포 환경)
   - 배포 서버의 파일은 다시 배포할 때 사라질 수 있어, 파일 대신 포털과 같은 외부 DB에 저장한다.
   - 표 이름이 모두 app_daily_pause_로 시작해 다른 표와 섞이지 않는다.
3. 환경 변수 SERVICE_DB_DIR / daily_pause.db
4. 포털 DATABASE_URL이 sqlite 파일이면 그 옆 service_dbs/ 폴더
   - 포털 DB가 app.db(운영·개발)면 daily_pause.db
   - 그 밖(테스트용 test_app.db 등)이면 daily_pause.<이름>.db → 테스트가 개발용 기록을 건드리지 않음
"""

import os
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Iterator, Optional

from sqlalchemy import JSON, Boolean, Date, DateTime, Integer, String, UniqueConstraint, create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker

BACKEND_DIR = Path(__file__).resolve().parents[3]
DB_NAME = "daily_pause"
KEEP_DAYS = 30  # 이보다 오래된 뽑기 기록은 지운다: 잠금은 '오늘'에만 쓰이므로 길게 둘 이유가 없다.


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class DailyPauseBase(DeclarativeBase):
    """포털 Base와 분리된 이 서비스만의 테이블 묶음."""


class TarotDraw(DailyPauseBase):
    __tablename__ = "app_daily_pause_tarot_draws"
    # 같은 날·같은 사람·같은 주제·같은 방식은 한 줄만: DB가 직접 '하루 한 번'을 지켜 준다.
    __table_args__ = (UniqueConstraint("user_id", "day", "topic", "spread"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    # 포털 users 테이블과 다른 DB 파일이라 외래키를 걸 수 없어, 검증된 user_id를 숫자로만 저장한다.
    user_id: Mapped[int] = mapped_column(Integer, index=True, nullable=False)
    day: Mapped[date] = mapped_column(Date, nullable=False)
    topic: Mapped[str] = mapped_column(String(16), nullable=False)
    spread: Mapped[str] = mapped_column(String(8), nullable=False)
    picks: Mapped[list] = mapped_column(JSON, nullable=False)  # 펼친 22장 중 고른 자리 번호 (고른 순서)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class GardenPot(DailyPauseBase):
    """쉼 화분 한 개. 무작위 씨앗의 꽃도 심을 때 정해 여기 적는다 → 화면을 다시 열어도 다시 굴릴 수 없다."""

    __tablename__ = "app_daily_pause_garden_pots"
    __table_args__ = (UniqueConstraint("user_id", "pot_no"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(Integer, index=True, nullable=False)
    pot_no: Mapped[int] = mapped_column(Integer, nullable=False)  # 그 사람의 몇 번째 화분인지 (1부터)
    seed_kind: Mapped[str] = mapped_column(String(8), nullable=False)  # "random" / "chosen"
    flower: Mapped[str] = mapped_column(String(32), nullable=False)
    # SQLite는 시간대를 저장하지 않아, 시각은 모두 '시간대 없는 UTC'로 통일해 적는다.
    planted_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    collected_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)  # 도감에 담긴 시각 = 만개한 시각 (§23). 비어 있으면 자라는 중


class GardenKept(DailyPauseBase):
    """만개한 뒤에도 화분에 남아 있는 꽃 (§23). 사람마다 한 줄, 새 씨앗을 심으려고 화분을 비우면 지운다.

    화분 표에 칸을 더하지 않고 따로 둔 이유: create_all은 이미 만들어진 표를 바꾸지 못한다.
    """

    __tablename__ = "app_daily_pause_garden_kept"

    user_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    pot_id: Mapped[int] = mapped_column(Integer, nullable=False)
    chosen_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)  # 「계속 키우기」를 고른 시각. 비면 아직 안 고름


class GardenWater(DailyPauseBase):
    """물 한 번 = 한 줄. 방울 수·대기 시간·하루 횟수를 모두 이 기록으로 계산한다."""

    __tablename__ = "app_daily_pause_garden_waters"
    # 그날 몇 번째 물인지(seq)를 유일하게 묶는다: 두 요청이 동시에 들어와 같은 seq를 쓰려 하면 DB가 하나를 막는다.
    __table_args__ = (UniqueConstraint("user_id", "day", "seq"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(Integer, index=True, nullable=False)
    # 외래키를 걸지 않는다: 팀 E2E 초기화가 외래키 검사를 켠 채 표를 만든 순서대로 비우므로, 걸면 화분 표를 먼저
    # 지우다 막힌다. 두 표를 함께 지울 때는 코드가 물 → 화분 순서로 지운다(purge_user_data).
    pot_id: Mapped[int] = mapped_column(Integer, index=True, nullable=False)
    day: Mapped[date] = mapped_column(Date, nullable=False)  # 한국 날짜
    seq: Mapped[int] = mapped_column(Integer, nullable=False)  # 그날 1~10번째
    watered_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)


class GardenPref(DailyPauseBase):
    """고른 화분 디자인 (§13-13). 사람마다 한 줄. 열렸는지는 저장하지 않고 뱃지로 계산한다."""

    __tablename__ = "app_daily_pause_garden_prefs"

    user_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    pot_style: Mapped[str] = mapped_column(String(40), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)  # 시간대 없는 UTC


class GardenMission(DailyPauseBase):
    """받은 미션 한 개 = 한 줄 (§13-11-4). 받은 기록을 남겨 두면 나중에 이용 기록이 바뀌어도 이미 준 물은 그대로다."""

    __tablename__ = "app_daily_pause_garden_missions"
    __table_args__ = (
        # slot: 그 미션을 그날 몇 번째로 받았는지(1~하루 횟수). 동시에 두 번 눌러 같은 slot을 쓰려 하면 DB가 하나를 막는다.
        UniqueConstraint("user_id", "day", "mission_id", "slot"),
        # 같은 서비스로 '다른 서비스 써 보기'를 두 번 받지 못하게 한다.
        UniqueConstraint("user_id", "day", "mission_id", "target"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(Integer, index=True, nullable=False)
    day: Mapped[date] = mapped_column(Date, nullable=False)  # 한국 날짜
    mission_id: Mapped[str] = mapped_column(String(16), nullable=False)
    slot: Mapped[int] = mapped_column(Integer, nullable=False)
    # 포털 미션이면 서비스 slug만 적는다(그 서비스에서 한 일의 내용은 저장하지 않음). 쉼표 안 미션은 빈 문자열.
    target: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    claimed_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)


class Activity(DailyPauseBase):
    """오늘 운세를 봤는지·테스트를 끝냈는지만 남긴다. 미션 판정용이라 생년월일·답변은 적지 않는다."""

    __tablename__ = "app_daily_pause_activity"
    __table_args__ = (UniqueConstraint("user_id", "day", "kind"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(Integer, index=True, nullable=False)
    day: Mapped[date] = mapped_column(Date, nullable=False)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)  # "fortune" / "test" / "tarot"(주간·월간 카드)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class GardenShowcase(DailyPauseBase):
    """쉼 화분 전시 설정 (§15). 사람마다 한 줄. 끄더라도 별명·대표 꽃은 남겨 다시 켤 때 그대로 쓴다."""

    __tablename__ = "app_daily_pause_garden_showcase"

    user_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    # 다른 사람에게 보이는 식별자. 사용자 번호 대신 쓰므로 추측할 수 없는 무작위 문자열이다.
    showcase_id: Mapped[str] = mapped_column(String(24), unique=True, nullable=False)
    nickname: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    # 같은 별명 비교용(공백 제거·소문자). 유일 조건으로 두 사람이 동시에 같은 별명을 저장하는 것도 DB가 막는다.
    nickname_key: Mapped[Optional[str]] = mapped_column(String(20), unique=True, nullable=True)
    is_on: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    flowers: Mapped[str] = mapped_column(String(120), nullable=False, default="")  # 대표 꽃 id를 쉼표로 이음
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)  # 시간대 없는 UTC
    updated_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)


class GardenHeart(DailyPauseBase):
    """응원 하트 한 번 = 한 줄 (§15). 누가 눌렀는지는 '하루 한 번' 판정에만 쓰고 응답에는 싣지 않는다."""

    __tablename__ = "app_daily_pause_garden_hearts"
    __table_args__ = (UniqueConstraint("viewer_id", "owner_id", "day"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    viewer_id: Mapped[int] = mapped_column(Integer, index=True, nullable=False)
    owner_id: Mapped[int] = mapped_column(Integer, index=True, nullable=False)
    day: Mapped[date] = mapped_column(Date, nullable=False)  # 한국 날짜
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)


class GardenDecorOwned(DailyPauseBase):
    """장식 교환 한 번 = 한 줄 (§17). 잔액 = 받은 포인트(기록에서 계산) − 여기 적힌 값의 합."""

    __tablename__ = "app_daily_pause_garden_decor_owned"
    __table_args__ = (
        # seq: 그 사람의 몇 번째 교환인지. 두 요청이 동시에 교환하려 하면 같은 seq를 쓰려다 DB가 하나를 막는다
        # → 잔액을 두 번 확인하고 둘 다 통과해 음수가 되는 일을 막는다 (물 기록의 seq와 같은 방식).
        UniqueConstraint("user_id", "seq"),
        UniqueConstraint("user_id", "decor_id"),  # 같은 장식은 한 번만
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(Integer, index=True, nullable=False)
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    decor_id: Mapped[str] = mapped_column(String(24), nullable=False)
    # 교환할 때의 값을 적어 둔다: 나중에 장식 값을 바꿔도 이미 쓴 포인트는 달라지지 않는다.
    price: Mapped[int] = mapped_column(Integer, nullable=False)
    acquired_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)  # 시간대 없는 UTC


class GardenDecorLayout(DailyPauseBase):
    """화분에 놓은 장식 (§17). 사람마다 한 줄, 자리마다 장식 하나. 화분을 바꾸거나 새로 심어도 그대로다."""

    __tablename__ = "app_daily_pause_garden_decor_layout"

    user_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    soil: Mapped[Optional[str]] = mapped_column(String(24), nullable=True)
    ground: Mapped[Optional[str]] = mapped_column(String(24), nullable=True)
    air: Mapped[Optional[str]] = mapped_column(String(24), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)


class GardenDecorPos(DailyPauseBase):
    """옮겨 둔 장식 위치 (§17-9). 사람마다 한 줄, 자리마다 (x, y). 비어 있으면 기본 위치에 그린다.

    놓은 장식 표에 칸을 더하지 않고 표를 따로 두는 이유: create_all은 이미 만들어진 표에 칸을 더하지 못한다.
    위치는 장식이 아니라 자리에 붙는다 → 같은 자리 장식을 바꿔 놓아도 옮겨 둔 곳에 그려진다.
    """

    __tablename__ = "app_daily_pause_garden_decor_pos"

    user_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    soil_x: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    soil_y: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    ground_x: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    ground_y: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    air_x: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    air_y: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)


class GardenDecorPose(DailyPauseBase):
    """장식 모양: 좌우 반전·회전 각도 (§17-10). 사람마다 한 줄, 자리마다. 비어 있으면 뒤집지 않음·0도.

    위치 표(decor_pos)에 칸을 더하지 않고 표를 따로 두는 이유는 위치 표와 같다 (create_all은 칸을 더하지 못한다).
    """

    __tablename__ = "app_daily_pause_garden_decor_pose"

    user_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    soil_flip: Mapped[Optional[bool]] = mapped_column(Boolean, nullable=True)
    soil_angle: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    ground_flip: Mapped[Optional[bool]] = mapped_column(Boolean, nullable=True)
    ground_angle: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    air_flip: Mapped[Optional[bool]] = mapped_column(Boolean, nullable=True)
    air_angle: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)


class GardenDecorPiece(DailyPauseBase):
    """가진 장식 하나 = 한 줄 (§17-11). 위치·모양·놓았는지가 장식 하나하나에 붙는다.

    왜 새 표인가: 옛 교환 표(GardenDecorOwned)에 '같은 장식은 한 번만' 규칙이 있는데, create_all은 이미 만든 표의
    규칙을 바꾸지 못한다. 그래서 여러 개 교환은 이 표에만 적고, 옛 표의 장식은 읽을 때 이 표로 옮긴다
    (origin_owned_id). 옛 표 4개는 지우지 않고 읽기만 한다.
    """

    __tablename__ = "app_daily_pause_garden_decor_piece"
    __table_args__ = (
        # 새 교환마다 그 사람의 다음 교환 번호(옛 표와 이어지는 번호)를 쓴다. 두 요청이 동시에 교환하면
        # 같은 번호를 쓰려다 DB가 하나를 막는다 → 잔액이 두 번 빠지는 일이 없다 (§17-3과 같은 방식).
        # 옛 표에서 옮긴 줄은 seq가 비어(NULL) 있고, SQLite는 NULL끼리는 겹쳐도 막지 않는다.
        UniqueConstraint("user_id", "seq"),
        # 옛 교환 한 줄은 한 번만 옮긴다 (두 요청이 동시에 옮기려 해도 하나만 남는다).
        UniqueConstraint("origin_owned_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)  # 화면이 쓰는 장식 번호
    user_id: Mapped[int] = mapped_column(Integer, index=True, nullable=False)
    seq: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    decor_id: Mapped[str] = mapped_column(String(24), nullable=False)
    # 교환할 때 쓴 포인트. 옛 표에서 옮긴 줄은 0 (쓴 포인트는 옛 표에 이미 적혀 있다).
    price: Mapped[int] = mapped_column(Integer, nullable=False)
    origin_owned_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    placed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    place_seq: Mapped[int] = mapped_column(Integer, nullable=False, default=0)  # 그리는 순서 (클수록 위)
    x: Mapped[int] = mapped_column(Integer, nullable=False)
    y: Mapped[int] = mapped_column(Integer, nullable=False)
    flip: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    angle: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    acquired_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)  # 시간대 없는 UTC
    updated_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)


class HistoryPref(DailyPauseBase):
    """지난 운세를 남길지 (§22). 줄이 없으면 꺼짐: 본인이 켜야만 저장한다."""

    __tablename__ = "app_daily_pause_history_pref"

    user_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    is_on: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)  # 시간대 없는 UTC


class History(DailyPauseBase):
    """그날 본 결과 한 개 = 한 줄 (§22). 점수나 카드만 적고 생년월일·별자리 이름·일주는 적지 않는다."""

    __tablename__ = "app_daily_pause_history"
    __table_args__ = (UniqueConstraint("user_id", "day", "kind", "slot"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(Integer, index=True, nullable=False)
    day: Mapped[date] = mapped_column(Date, nullable=False)  # 한국 날짜
    kind: Mapped[str] = mapped_column(String(8), nullable=False)  # "zodiac" / "saju" / "tarot"
    slot: Mapped[str] = mapped_column(String(24), nullable=False, default="")  # 타로만 "주제:방식"
    data: Mapped[dict] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


def _normalize_pg(url: str) -> str:
    """postgres:// 와 postgresql:// 주소를 설치된 드라이버(psycopg 3)용으로 바꾼다. 그 밖의 주소는 그대로 둔다.

    팀 포털의 normalize_database_url과 같은 규칙이다. 개발 환경 코어에는 그 함수가 없어 여기 따로 둔다.
    """
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    return url


def resolve_db_url(core_database_url: Optional[str]) -> str:
    url = _normalize_pg(os.getenv("DAILY_PAUSE_DATABASE_URL", "").strip())
    if url:
        return url
    core_url = _normalize_pg((core_database_url or os.getenv("DATABASE_URL") or "").strip())
    if core_url.startswith("postgresql"):
        return core_url
    service_dir = os.getenv("SERVICE_DB_DIR")
    if service_dir:
        return f"sqlite:///{(Path(service_dir) / f'{DB_NAME}.db').as_posix()}"

    core = core_url or "sqlite:///./app.db"
    prefix = "sqlite:///"
    if core.startswith(prefix) and core[len(prefix):] not in ("", ":memory:"):
        core_path = Path(core[len(prefix):])
        if not core_path.is_absolute():
            core_path = Path.cwd() / core_path  # SQLAlchemy도 상대 경로를 실행 폴더 기준으로 연다
        name = f"{DB_NAME}.db" if core_path.stem == "app" else f"{DB_NAME}.{core_path.stem}.db"
        return f"sqlite:///{(core_path.parent / 'service_dbs' / name).as_posix()}"
    return f"sqlite:///{(BACKEND_DIR / 'service_dbs' / f'{DB_NAME}.db').as_posix()}"


_engine: Optional[Engine] = None
_SessionLocal: Optional[sessionmaker] = None


def _get_sessionmaker(core_database_url: Optional[str]) -> sessionmaker:
    # 엔진은 처음 쓸 때 만든다. 서버 시작이나 테스트 import만으로 DB 파일이 생기지 않게 하려는 것.
    global _engine, _SessionLocal
    if _SessionLocal is None:
        url = resolve_db_url(core_database_url)
        if url.startswith("sqlite:///"):
            Path(url[len("sqlite:///"):]).parent.mkdir(parents=True, exist_ok=True)
            _engine = create_engine(url, connect_args={"check_same_thread": False})
        else:
            # pool_pre_ping: 외부 DB는 한동안 안 쓰면 연결을 끊으므로, 쓰기 전에 살아 있는지 확인하고 다시 맺는다.
            # 연결 수를 작게 두는 이유: 포털과 다른 서비스가 같은 서버의 연결 수 한도를 나눠 쓰기 때문이다.
            _engine = create_engine(url, pool_pre_ping=True, pool_size=2, max_overflow=3)
        DailyPauseBase.metadata.create_all(bind=_engine)
        _SessionLocal = sessionmaker(bind=_engine, autoflush=False, expire_on_commit=False)
    return _SessionLocal


def reset_engine() -> None:
    """엔진을 닫고 다음 사용 때 위치를 다시 정하게 한다 (테스트가 DB 위치를 바꿀 때 사용)."""
    global _engine, _SessionLocal
    if _engine is not None:
        _engine.dispose()
    _engine, _SessionLocal = None, None


@contextmanager
def service_session(core_database_url: Optional[str] = None) -> Iterator[Session]:
    """작업이 성공하면 커밋, 예외면 롤백하고 항상 닫는다."""
    session = _get_sessionmaker(core_database_url)()
    try:
        yield session
        session.commit()
    except BaseException:
        session.rollback()
        raise
    finally:
        session.close()


def _find(session: Session, user_id: int, day: date, topic: str, spread: str) -> Optional[TarotDraw]:
    return (
        session.query(TarotDraw)
        .filter_by(user_id=user_id, day=day, topic=topic, spread=spread)
        .one_or_none()
    )


def get_picks(user_id: int, day: date, topic: str, spread: str, core_database_url: Optional[str] = None) -> Optional[list[int]]:
    """오늘 이미 고른 자리 번호. 아직 안 골랐으면 None."""
    with service_session(core_database_url) as session:
        row = _find(session, user_id, day, topic, spread)
        return list(row.picks) if row else None


def lock_picks(
    user_id: int,
    day: date,
    topic: str,
    spread: str,
    picks: list[int],
    core_database_url: Optional[str] = None,
    today: Optional[date] = None,
) -> tuple[list[int], bool]:
    """처음 고른 자리를 저장하고 (실제로 쓸 자리, 이미 잠겨 있었는지)를 돌려준다.

    이미 오늘 고른 기록이 있으면 새 picks는 무시하고 저장된 것을 돌려준다 → '원하는 카드가 나올 때까지 다시 고르기'를 막는다.
    주간·월간은 day가 기간의 첫날이라 오늘과 다르다. 오래된 기록 정리는 반드시 진짜 오늘(today)을 기준으로 한다:
    다음 달 1일을 기준으로 지우면 아직 쓰는 이번 달 기록까지 지워진다.
    """
    try:
        with service_session(core_database_url) as session:
            row = _find(session, user_id, day, topic, spread)
            if row:
                return list(row.picks), True
            # 요청마다 오래된 기록을 같이 정리한다. 하루 몇 줄뿐이라 따로 예약 작업을 둘 필요가 없다.
            session.query(TarotDraw).filter(TarotDraw.day < (today or day) - timedelta(days=KEEP_DAYS)).delete()
            session.add(TarotDraw(user_id=user_id, day=day, topic=topic, spread=spread, picks=list(picks)))
    except IntegrityError:
        # 두 요청이 거의 동시에 들어와 다른 쪽이 먼저 저장한 경우: 먼저 저장된 자리를 따른다.
        saved = get_picks(user_id, day, topic, spread, core_database_url)
        if saved is None:
            raise
        return saved, True
    return list(picks), False


def purge_user_data(user_id: int, core_database_url: Optional[str] = None) -> int:
    """회원이 삭제될 때 이 서비스의 기록을 지운다 (팀 restriction.md의 정리 함수 규칙).

    포털 DB와 파일이 달라 외래키로 함께 지워지지 않으므로, 회원 삭제 흐름에서 이 함수를 불러야 한다.
    """
    with service_session(core_database_url) as session:
        removed = session.query(TarotDraw).filter(TarotDraw.user_id == user_id).delete()
        # 물 기록이 화분을 가리키므로 물을 먼저 지운다.
        removed += session.query(GardenWater).filter(GardenWater.user_id == user_id).delete()
        removed += session.query(GardenPot).filter(GardenPot.user_id == user_id).delete()
        removed += session.query(GardenKept).filter(GardenKept.user_id == user_id).delete()
        removed += session.query(GardenMission).filter(GardenMission.user_id == user_id).delete()
        removed += session.query(Activity).filter(Activity.user_id == user_id).delete()
        removed += session.query(GardenPref).filter(GardenPref.user_id == user_id).delete()
        # 전시와 하트: 내가 누른 하트와 내가 받은 하트를 모두 지운다 (§15-2)
        removed += session.query(GardenShowcase).filter(GardenShowcase.user_id == user_id).delete()
        removed += (
            session.query(GardenHeart)
            .filter((GardenHeart.viewer_id == user_id) | (GardenHeart.owner_id == user_id))
            .delete(synchronize_session=False)
        )
        # 장식: 교환 기록과 놓은 자리 (§17)
        removed += session.query(GardenDecorOwned).filter(GardenDecorOwned.user_id == user_id).delete()
        removed += session.query(GardenDecorLayout).filter(GardenDecorLayout.user_id == user_id).delete()
        removed += session.query(GardenDecorPos).filter(GardenDecorPos.user_id == user_id).delete()
        removed += session.query(GardenDecorPose).filter(GardenDecorPose.user_id == user_id).delete()
        removed += session.query(GardenDecorPiece).filter(GardenDecorPiece.user_id == user_id).delete()
        # 지난 운세 기록과 켜기 설정 (§22)
        removed += session.query(History).filter(History.user_id == user_id).delete()
        removed += session.query(HistoryPref).filter(HistoryPref.user_id == user_id).delete()
        return removed


def mark_activity(user_id: int, day: date, kind: str, core_database_url: Optional[str] = None) -> None:
    """'오늘 운세를 봤다'처럼 미션 판정에 쓸 사실을 남긴다. 이미 있으면 그대로 둔다(하루 한 줄)."""
    try:
        with service_session(core_database_url) as session:
            exists = session.query(Activity.id).filter_by(user_id=user_id, day=day, kind=kind).first()
            if exists:
                return
            # 미션 기록은 '오늘'에만 쓰이므로 오래된 줄을 함께 정리한다.
            old = day - timedelta(days=KEEP_DAYS)
            session.query(Activity).filter(Activity.day < old).delete()
            session.query(GardenMission).filter(GardenMission.day < old).delete()
            session.add(Activity(user_id=user_id, day=day, kind=kind))
    except IntegrityError:
        pass  # 거의 동시에 두 번 기록하려 한 경우: 이미 남았으니 됐다
