"""쉼 화분 저장·판정 (설계서 §13). 규칙(garden.py)과 기록(db.py)을 이어 '지금 화분 상태'를 만든다.

남은 물·하루 횟수·미션 완료는 화면이 아니라 여기서, 저장된 기록으로 판정한다 (§13-11).
→ 새로고침이나 창을 여러 개 열어 버튼을 다시 눌러도 방울이나 받은 물이 늘지 않는다.

portal: 포털 이용 기록(portal_usage.read_services 결과). 읽지 못했으면 None이고, 그때는 포털 미션만 '확인할 수 없음'이 된다.
"""

from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from typing import Optional

from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import garden as g
from .clock import KST
from .db import Activity, GardenKept, GardenMission, GardenPot, GardenPref, GardenWater, TarotDraw, service_session
from .portal_usage import PortalService
from .tarot_cards import TOPICS

Portal = Optional[list[PortalService]]


@dataclass
class PotState:
    pot_no: int
    seed_kind: str
    # 꽃 id는 늘 보낸다: 화면이 자라는 모습을 꽃마다 다르게 그려야 해서다(잎 모양을 보고 추측하는 재미).
    # 무작위 씨앗은 만개 전까지 이름만 None으로 숨긴다.
    flower: str
    flower_name: Optional[str]
    drops: int
    stage: g.Stage
    cheer: str  # 화분 아래 응원 글귀
    meaning: Optional[str]  # 꽃말: 만개했을 때만 (마지막 선물로 보여 준다)
    meaning_line: Optional[str]
    # 만개 뒤 계속 키우기 (§23)
    kept: bool = False  # 「계속 키우기」를 골랐는지. 만개했는데 False면 화면이 선택지를 보여 준다
    kept_days: Optional[int] = None  # 만개한 날을 1일째로 센 날수
    extra_waters: int = 0  # 만개 뒤에 준 물 (포인트·단계에는 쓰지 않음)


@dataclass
class MissionState:
    id: str
    slot: int  # 같은 미션의 몇 번째 칸인지 ('다른 서비스 써 보기'는 하루 3칸)
    title: str
    target: str  # 받을 때 보낼 서비스 slug (완료·받음일 때만). 쉼표 안 미션은 빈 문자열
    service_name: Optional[str]  # 완료한 서비스 이름, 아직이면 권하는 서비스 이름
    route: Optional[str]  # 그 서비스로 가는 주소 (포털 미션)
    tab: Optional[str]  # 그 일을 하는 쉼표 탭 (쉼표 안 미션)
    done: bool
    claimed: bool
    available: bool  # 포털 이용 기록을 못 읽었으면 False


@dataclass
class CollectionItem:
    flower: str
    first_bloomed_on: date
    count: int


@dataclass(frozen=True)
class BadgeStats:
    holders: int  # 이 뱃지를 받은 사람 수
    my_rank: int  # 나는 몇 번째로 받았나 (같은 시각이면 같은 순위)
    percent: Optional[int]  # 화분을 심어 본 사람 중 몇 %. 심어 본 사람이 적으면 None


@dataclass(frozen=True)
class PotStyleState:
    style: g.PotStyle
    unlocked: bool
    unlock_text: str


@dataclass
class GardenSnapshot:
    pot: Optional[PotState]
    today_waters: int
    water_left: int
    missions: list[MissionState]
    collection: list[CollectionItem]
    badges: list[g.Badge]
    message: str
    badge_stats: dict[str, BadgeStats] = field(default_factory=dict)
    pot_style: str = g.DEFAULT_POT_STYLE  # 지금 쓰는 화분 디자인 (§13-13)
    pot_styles: list[PotStyleState] = field(default_factory=list)


@dataclass
class Outcome:
    ok: bool
    reason: Optional[str]
    snapshot: GardenSnapshot
    stage_up: bool = False
    new_badges: list[g.Badge] = field(default_factory=list)
    new_pot_styles: list[str] = field(default_factory=list)  # 이번에 새로 열린 화분 (§13-13)


def _utc_naive(dt: datetime) -> datetime:
    # SQLite는 시간대를 저장하지 않으므로, 저장·비교는 모두 '시간대 없는 UTC'로 맞춘다.
    return dt.astimezone(timezone.utc).replace(tzinfo=None)


def _kst_day(utc_naive: datetime) -> date:
    return utc_naive.replace(tzinfo=timezone.utc).astimezone(KST).date()


def _active_pot(session: Session, user_id: int) -> Optional[GardenPot]:
    """화분에 지금 있는 꽃: 자라는 중인 화분, 없으면 만개한 채 남아 있는 화분(§23)."""
    growing = (
        session.query(GardenPot)
        .filter(GardenPot.user_id == user_id, GardenPot.collected_at.is_(None))
        .order_by(GardenPot.pot_no.desc())
        .first()
    )
    if growing is not None:
        return growing
    kept = session.get(GardenKept, user_id)
    return session.get(GardenPot, kept.pot_id) if kept else None


def _pot_waters(session: Session, pot: GardenPot) -> int:
    return session.query(func.count(GardenWater.id)).filter(GardenWater.pot_id == pot.id).scalar() or 0


def _drops(session: Session, pot: GardenPot) -> int:
    return min(_pot_waters(session, pot), g.BLOOM_DROPS)


def _settle_bloom(session: Session, user_id: int, pot: Optional[GardenPot], now: datetime) -> bool:
    """만개한 화분을 도감에 담되 꽃은 화분에 남긴다 (§23). 이미 담았거나 덜 자랐으면 아무것도 하지 않는다.

    도감·뱃지·화분 개방·포인트는 모두 collected_at으로 계산하므로, 이 한 칸을 적으면 보상이 전부 주어진다.
    선택을 미뤄도 보상은 미뤄지지 않게, 고르는 순간이 아니라 만개하는 순간에 부른다.
    """
    if pot is None or pot.collected_at is not None or _drops(session, pot) < g.BLOOM_DROPS:
        return False
    pot.collected_at = _utc_naive(now)
    session.add(GardenKept(user_id=user_id, pot_id=pot.id))
    session.flush()
    return True


def _today_waters(session: Session, user_id: int, today: date) -> int:
    return (
        session.query(func.count(GardenWater.id))
        .filter(GardenWater.user_id == user_id, GardenWater.day == today)
        .scalar()
        or 0
    )


def _last_watered(session: Session, user_id: int) -> Optional[datetime]:
    return session.query(func.max(GardenWater.watered_at)).filter(GardenWater.user_id == user_id).scalar()


def _first_bloomed(session: Session, user_id: int) -> dict[str, tuple[date, int]]:
    rows = (
        session.query(GardenPot.flower, func.min(GardenPot.collected_at), func.count(GardenPot.id))
        .filter(GardenPot.user_id == user_id, GardenPot.collected_at.is_not(None))
        .group_by(GardenPot.flower)
        .all()
    )
    return {flower: (_kst_day(first), count) for flower, first, count in rows}


# ---------- 화분 꾸미기 (§13-13) ----------
def _unlocked_ids(badges: list[g.Badge]) -> set[str]:
    return {st.id for st in g.POT_STYLES if g.pot_style_unlocked(st, badges)}


def _current_pot_style(session: Session, user_id: int, badges: list[g.Badge]) -> str:
    pref = session.get(GardenPref, user_id)
    # 고른 기록이 없거나(처음), 표에서 빠진 디자인이면 기본 토분. 뱃지는 줄지 않으므로 '열렸다 잠기는' 일은 없지만 한 번 더 확인한다.
    if pref is None or pref.pot_style not in g.POT_STYLE_BY_ID:
        return g.DEFAULT_POT_STYLE
    if not g.pot_style_unlocked(g.POT_STYLE_BY_ID[pref.pot_style], badges):
        return g.DEFAULT_POT_STYLE
    return pref.pot_style


def set_pot_style(
    user_id: int, now: datetime, style_id: str, portal: Portal = None, core_database_url: Optional[str] = None
) -> Outcome:
    """화분 디자인 고르기. 잠긴 디자인은 서버가 다시 판정해 거절한다(화면 조작으로 열 수 없음)."""
    with service_session(core_database_url) as session:
        badges = g.badges_for({f: d for f, (d, _) in _first_bloomed(session, user_id).items()})
        if not g.pot_style_unlocked(g.POT_STYLE_BY_ID[style_id], badges):
            return Outcome(False, "pot_locked", _snapshot(session, user_id, now, portal))
        pref = session.get(GardenPref, user_id)
        if pref is None:
            session.add(GardenPref(user_id=user_id, pot_style=style_id, updated_at=_utc_naive(now)))
        else:
            pref.pot_style, pref.updated_at = style_id, _utc_naive(now)
        session.flush()
        name = g.POT_STYLE_BY_ID[style_id].name
        return Outcome(True, None, _snapshot(session, user_id, now, portal, f"{name}에 옮겨 심었어요."))


def _badges(session: Session, user_id: int) -> list[g.Badge]:
    return g.badges_for({f: d for f, (d, _) in _first_bloomed(session, user_id).items()})


def _rewards(before: list[g.Badge], snap: GardenSnapshot) -> tuple[list[g.Badge], list[str]]:
    """만개 전 뱃지와 견줘 새로 생긴 뱃지와 새로 열린 화분(표 순서대로)."""
    had, had_pots = {b.id for b in before}, _unlocked_ids(before)
    return (
        [b for b in snap.badges if b.id not in had],
        [st.style.id for st in snap.pot_styles if st.unlocked and st.style.id not in had_pots],
    )


# ---------- 뱃지 통계 (§13-12) ----------
def _badge_stats(session: Session, user_id: int, badges: list[g.Badge]) -> dict[str, BadgeStats]:
    """내 뱃지마다 받은 사람 수·내 순위·%. 쉼표 전용 DB만 읽고, 다른 사람 정보는 숫자로만 쓴다."""
    if not badges:
        return {}
    # 사용자·꽃별로 처음 도감에 담은 시각 = 그 꽃 뱃지를 받은 시각 (뱃지를 따로 저장하지 않으므로 기록에서 계산)
    rows = (
        session.query(GardenPot.user_id, GardenPot.flower, func.min(GardenPot.collected_at))
        .filter(GardenPot.collected_at.is_not(None))
        .group_by(GardenPot.user_id, GardenPot.flower)
        .all()
    )
    earned: dict[str, dict[int, datetime]] = {}  # 뱃지 id → {사용자: 받은 시각}
    per_user: dict[int, dict[str, datetime]] = {}
    for uid, flower, at in rows:
        earned.setdefault(f"flower:{flower}", {})[uid] = at
        per_user.setdefault(uid, {})[flower] = at
    random_ids = [f.id for f in g.RANDOM_FLOWERS]
    for uid, firsts in per_user.items():
        if all(fid in firsts for fid in random_ids):
            # 큰 뱃지는 마지막 한 종을 담은 순간에 받는다
            earned.setdefault(g.GRAND_BADGE_ID, {})[uid] = max(firsts[fid] for fid in random_ids)

    gardeners = session.query(func.count(func.distinct(GardenPot.user_id))).scalar() or 0
    out: dict[str, BadgeStats] = {}
    for b in badges:
        holders = earned.get(b.id, {})
        mine = holders.get(user_id)
        if mine is None:
            continue
        rank = 1 + sum(1 for at in holders.values() if at < mine)
        percent = round(len(holders) * 100 / gardeners) if gardeners >= g.BADGE_PERCENT_MIN_GARDENERS else None
        out[b.id] = BadgeStats(holders=len(holders), my_rank=rank, percent=percent)
    return out


# ---------- 미션 판정 ----------
def _claimed(session: Session, user_id: int, today: date) -> list[GardenMission]:
    return (
        session.query(GardenMission)
        .filter(GardenMission.user_id == user_id, GardenMission.day == today)
        .order_by(GardenMission.mission_id, GardenMission.slot)
        .all()
    )


def _own_done(session: Session, user_id: int, today: date) -> dict[str, bool]:
    kinds = {k for (k,) in session.query(Activity.kind).filter_by(user_id=user_id, day=today).all()}
    # 오늘 타로는 원래 '오늘 고른 자리'를 저장하므로 그 기록을 그대로 쓴다 (따로 남기지 않음).
    # 주간·월간 기록의 day는 '뽑은 날'이 아니라 기간의 첫날이라 여기서 빼고, 뽑은 날 남긴 활동 표시로 판정한다.
    tarot = (
        session.query(TarotDraw.id)
        .filter(TarotDraw.user_id == user_id, TarotDraw.day == today, TarotDraw.topic.in_(tuple(TOPICS)))
        .first()
        is not None
    )
    return {"fortune": "fortune" in kinds, "tarot": tarot or "tarot" in kinds, "test": "test" in kinds}


def _explore_done(portal: Portal) -> list[PortalService]:
    """오늘 3분 이상 쓴 서비스 (오늘 처음 쓴 순서는 알 수 없어 포털 진열 순서)."""
    return [s for s in portal or [] if s.today_sec >= g.EXPLORE_MIN_SEC]


def _first_visit_done(portal: Portal, today: date) -> list[PortalService]:
    """오늘 처음 열어 본 서비스 (그 서비스의 이용 기록이 오늘 것뿐)."""
    return [s for s in portal or [] if s.first_used_on == today]


def _suggestions(portal: Portal, skip: set[str]) -> list[PortalService]:
    # 권하는 순서: 한 번도 안 써 본 서비스 → 오늘 아직 안 쓴 서비스 → 나머지 (포털 진열 순서는 유지).
    rest = [s for s in portal or [] if s.slug not in skip]
    return sorted(rest, key=lambda s: (s.first_used_on is not None, s.used_today))


def _missions(session: Session, user_id: int, today: date, portal: Portal) -> list[MissionState]:
    claimed: dict[str, list[GardenMission]] = {}
    for row in _claimed(session, user_id, today):
        claimed.setdefault(row.mission_id, []).append(row)
    own = _own_done(session, user_id, today)
    by_slug = {s.slug: s for s in portal or []}
    ok = portal is not None

    def portal_item(m: g.Mission, slot: int, svc: Optional[PortalService], target: str, done: bool, got: bool):
        # 받은 기록은 포털을 못 읽어도 그대로 보여 준다(이미 준 물이라서).
        name = svc.name if svc else (target or None)
        return MissionState(m.id, slot, m.title, target, name, svc.route if svc else None, None, done, got, ok or got)

    items: list[MissionState] = []
    for m in g.MISSIONS:
        rows = claimed.get(m.id, [])
        if m.source == "own":
            got = bool(rows)
            items.append(MissionState(m.id, 1, m.title, "", None, None, m.tab, got or own[m.id], got, True))
            continue

        # 포털 미션: 받은 칸 → 완료했지만 아직 안 받은 칸 → 권하는 서비스 칸 순서로 하루 횟수만큼 채운다.
        done_list = _explore_done(portal) if m.id == "explore" else _first_visit_done(portal, today)
        used = {r.target for r in rows}
        slots: list[MissionState] = [
            portal_item(m, i, by_slug.get(r.target), r.target, True, True) for i, r in enumerate(rows, start=1)
        ]
        for svc in done_list:
            if len(slots) >= m.per_day:
                break
            if svc.slug not in used:
                slots.append(portal_item(m, len(slots) + 1, svc, svc.slug, True, False))
                used.add(svc.slug)
        hints = _suggestions(portal, used) if m.id == "explore" else [
            s for s in _suggestions(portal, used) if s.first_used_on is None  # 처음 써 볼 서비스만 권한다
        ]
        while len(slots) < m.per_day:
            hint = hints.pop(0) if hints else None
            slots.append(portal_item(m, len(slots) + 1, hint, "", False, False))
        items.extend(slots)
    return items


def _water_left(missions: list[MissionState], today_waters: int) -> int:
    if g.water_test_mode():
        return g.TEST_WATER_LEFT
    got = sum(1 for m in missions if m.claimed)
    return max(0, min(g.BASE_WATER + got, g.DAILY_LIMIT) - today_waters)


def _snapshot(
    session: Session, user_id: int, now: datetime, portal: Portal, message: Optional[str] = None
) -> GardenSnapshot:
    today = now.date()
    pot_row = _active_pot(session, user_id)
    today_waters = _today_waters(session, user_id, today)
    missions = _missions(session, user_id, today, portal)
    left = _water_left(missions, today_waters)
    last = _last_watered(session, user_id)
    bloomed = _first_bloomed(session, user_id)

    pot = None
    if pot_row is not None:
        waters = _pot_waters(session, pot_row)
        drops = min(waters, g.BLOOM_DROPS)
        stage = g.stage_of(drops)
        kept = session.get(GardenKept, user_id)
        name_hidden = pot_row.seed_kind == "random" and stage.index < g.BLOOM_STAGE
        bloomed_now = stage.index == g.BLOOM_STAGE
        flower = g.FLOWERS[pot_row.flower]
        pot = PotState(
            pot_no=pot_row.pot_no,
            seed_kind=pot_row.seed_kind,
            flower=pot_row.flower,
            flower_name=None if name_hidden else flower.name,
            drops=drops,
            stage=stage,
            cheer=g.cheer_for(user_id, pot_row.pot_no, waters),
            meaning=flower.meaning if bloomed_now else None,
            meaning_line=flower.line if bloomed_now else None,
            kept=bool(kept and kept.chosen_at),
            kept_days=(today - _kst_day(pot_row.collected_at)).days + 1 if pot_row.collected_at else None,
            extra_waters=waters - drops,
        )

    if message is None:
        if pot is None:
            message = g.pick_message(today, "no_pot")
        elif pot.stage.index == g.BLOOM_STAGE and not pot.kept:
            message = g.bloom_message(pot.flower_name or "")
        elif today_waters >= g.DAILY_LIMIT and not g.water_test_mode():
            message = g.pick_message(today, "daily_limit")
        elif today_waters == 0 and last is not None and (today - _kst_day(last)).days >= g.WELCOME_BACK_DAYS:
            message = g.pick_message(today, "welcome_back")
        elif today_waters == 0:
            message = g.pick_message(today, "first_today")
        elif left == 0:
            message = g.pick_message(today, "no_water")
        elif pot.kept:
            message = g.pick_message(today, "kept")
        else:
            message = g.pick_message(today, "growing")

    badges = g.badges_for({flower: day for flower, (day, _) in bloomed.items()})
    return GardenSnapshot(
        pot=pot,
        today_waters=today_waters,
        water_left=left,
        missions=missions,
        collection=[
            CollectionItem(flower, day, count)
            for flower, (day, count) in sorted(bloomed.items(), key=lambda kv: (kv[1][0], kv[0]))
        ],
        badges=badges,
        message=message,
        badge_stats=_badge_stats(session, user_id, badges),
        pot_style=_current_pot_style(session, user_id, badges),
        pot_styles=[PotStyleState(st, g.pot_style_unlocked(st, badges), g.pot_unlock_text(st, badges)) for st in g.POT_STYLES],
    )


def get_garden(user_id: int, now: datetime, portal: Portal = None, core_database_url: Optional[str] = None) -> GardenSnapshot:
    try:
        with service_session(core_database_url) as session:
            # §23 이전에 만개해 두고 아직 담지 않은 화분은 처음 열 때 여기서 보상을 받는다.
            _settle_bloom(session, user_id, _active_pot(session, user_id), now)
            return _snapshot(session, user_id, now, portal)
    except IntegrityError:
        # 창 두 개가 동시에 처음 연 경우: 다른 쪽이 이미 담았으니 그 결과를 읽기만 한다.
        with service_session(core_database_url) as session:
            return _snapshot(session, user_id, now, portal)


def plant(
    user_id: int,
    now: datetime,
    seed: str,
    flower: Optional[str],
    portal: Portal = None,
    core_database_url: Optional[str] = None,
) -> Outcome:
    """새 화분 심기. 무작위면 여기서 꽃을 정해 저장한다 (한 사람이 키우는 화분은 하나뿐)."""
    try:
        with service_session(core_database_url) as session:
            if _active_pot(session, user_id) is not None:
                return Outcome(False, "pot_exists", _snapshot(session, user_id, now, portal))
            last_no = session.query(func.max(GardenPot.pot_no)).filter(GardenPot.user_id == user_id).scalar() or 0
            pot_no = last_no + 1
            if seed == "random":
                flower = g.pick_random_flower(user_id, pot_no, set(_first_bloomed(session, user_id)))
            session.add(
                GardenPot(user_id=user_id, pot_no=pot_no, seed_kind=seed, flower=flower, planted_at=_utc_naive(now))
            )
            session.flush()  # 방금 심은 화분이 아래 상태 계산에 보이도록 DB에 먼저 보낸다
            return Outcome(True, None, _snapshot(session, user_id, now, portal))
    except IntegrityError:
        # 두 요청이 같은 화분 번호로 동시에 심으려 한 경우: 먼저 심은 쪽을 따른다.
        return Outcome(False, "pot_exists", get_garden(user_id, now, portal, core_database_url))


def water(user_id: int, now: datetime, portal: Portal = None, core_database_url: Optional[str] = None) -> Outcome:
    """물 한 방울. 막히면 오류가 아니라 이유(reason)를 담아 돌려준다."""
    today = now.date()
    try:
        with service_session(core_database_url) as session:
            pot = _active_pot(session, user_id)
            if pot is None:
                return Outcome(False, "no_pot", _snapshot(session, user_id, now, portal))
            before = g.stage_of(_drops(session, pot))
            kept = session.get(GardenKept, user_id)
            # 만개한 뒤에는 「계속 키우기」를 고른 꽃에만 물을 준다: 고르기 전에 물을 헛되이 쓰지 않게.
            if before.index == g.BLOOM_STAGE and not (kept and kept.chosen_at):
                return Outcome(False, "bloomed", _snapshot(session, user_id, now, portal))
            done_today = _today_waters(session, user_id, today)
            if done_today >= g.DAILY_LIMIT and not g.water_test_mode():
                return Outcome(False, "daily_limit", _snapshot(session, user_id, now, portal))
            if _water_left(_missions(session, user_id, today, portal), done_today) <= 0:
                return Outcome(False, "no_water", _snapshot(session, user_id, now, portal))

            session.add(
                GardenWater(user_id=user_id, pot_id=pot.id, day=today, seq=done_today + 1, watered_at=_utc_naive(now))
            )
            session.flush()
            after = g.stage_of(_drops(session, pot))
            stage_up = after.index > before.index
            # 보상은 만개하는 이 한 방울에서 모두 준다 (§23). 견줄 뱃지는 도감에 담기 전에 읽어 둔다.
            blooming = stage_up and after.index == g.BLOOM_STAGE
            had = _badges(session, user_id) if blooming else []
            if blooming:
                _settle_bloom(session, user_id, pot, now)
            # 단계가 오른 순간에는 그 단계 인사를 한다 (만개는 _snapshot이 꽃 이름으로 인사).
            message = g.STAGE_UP.get(after.index) if stage_up else None
            snap = _snapshot(session, user_id, now, portal, message)
            new_badges, new_pots = _rewards(had, snap) if blooming else ([], [])
            return Outcome(True, None, snap, stage_up=stage_up, new_badges=new_badges, new_pot_styles=new_pots)
    except IntegrityError:
        # 거의 동시에 두 번 눌러 같은 seq를 쓰려다 막힌 쪽: 다른 쪽 물이 이미 들어갔으니 한 방울만 인정한다.
        return Outcome(False, "duplicate", get_garden(user_id, now, portal, core_database_url))


def claim(
    user_id: int,
    now: datetime,
    mission_id: str,
    target: Optional[str],
    portal: Portal = None,
    core_database_url: Optional[str] = None,
) -> Outcome:
    """완료한 미션의 물 받기. 완료 여부는 화면이 아니라 여기서 다시 판정한다."""
    today = now.date()
    mission = g.MISSION_BY_ID[mission_id]
    try:
        with service_session(core_database_url) as session:
            items = [m for m in _missions(session, user_id, today, portal) if m.id == mission_id]
            got = [m for m in items if m.claimed]
            if mission.source == "own":
                target = ""
                if got:
                    return Outcome(False, "claimed", _snapshot(session, user_id, now, portal))
                if not items[0].done:
                    return Outcome(False, "not_done", _snapshot(session, user_id, now, portal))
            else:
                target = target or ""
                if any(m.target == target for m in got) or len(got) >= mission.per_day:
                    return Outcome(False, "claimed", _snapshot(session, user_id, now, portal))
                if not any(m.done and m.target == target for m in items):
                    return Outcome(False, "not_done", _snapshot(session, user_id, now, portal))

            session.add(
                GardenMission(
                    user_id=user_id,
                    day=today,
                    mission_id=mission_id,
                    slot=len(got) + 1,
                    target=target,
                    claimed_at=_utc_naive(now),
                )
            )
            session.flush()
            return Outcome(True, None, _snapshot(session, user_id, now, portal, g.pick_message(today, "claimed")))
    except IntegrityError:
        # 동시에 두 번 눌러 같은 칸(slot)이나 같은 서비스를 두 번 받으려다 막힌 쪽.
        return Outcome(False, "claimed", get_garden(user_id, now, portal, core_database_url))


def keep(user_id: int, now: datetime, portal: Portal = None, core_database_url: Optional[str] = None) -> Outcome:
    """만개한 꽃을 계속 키우기로 고른다 (§23). 보상은 만개할 때 이미 받았으므로 선택만 적는다."""
    return _after_bloom(user_id, now, portal, core_database_url, leave=False)


def collect(user_id: int, now: datetime, portal: Portal = None, core_database_url: Optional[str] = None) -> Outcome:
    """새 씨앗을 심으려고 화분을 비운다 (§23). 꽃은 만개할 때 이미 도감에 담겨 있다."""
    return _after_bloom(user_id, now, portal, core_database_url, leave=True)


def _after_bloom(user_id: int, now: datetime, portal: Portal, core_database_url: Optional[str], leave: bool) -> Outcome:
    with service_session(core_database_url) as session:
        pot = _active_pot(session, user_id)
        if pot is None:
            return Outcome(False, "no_pot", _snapshot(session, user_id, now, portal))
        if _drops(session, pot) < g.BLOOM_DROPS:
            return Outcome(False, "not_bloomed", _snapshot(session, user_id, now, portal))
        _settle_bloom(session, user_id, pot, now)  # 화면을 새로 열지 않고 누른 §23 이전 화분도 보상을 놓치지 않게
        row = session.get(GardenKept, user_id)
        name = g.FLOWERS[pot.flower].name
        if leave:
            session.delete(row)
            message = f"{g.subject(name)} 도감에 남아 있어요. 새 씨앗을 심어 볼까요?"
        else:
            row.chosen_at = row.chosen_at or _utc_naive(now)
            message = f"{g.subject(name)} 앞으로도 여기 있을게요. 물도 계속 줄 수 있어요."
        session.flush()
        return Outcome(True, None, _snapshot(session, user_id, now, portal, message))
