"""요청 흐름: 라우터 검증(schema) → 코드 판정(zodiac·saju, fortune_seed) → AI 문장(prompt) → 응답."""

import logging
from calendar import monthrange
from datetime import date, timedelta

from . import db, decor, decor_db, garden, garden_db, history_db, message_cache, portal_usage, saju, showcase_db, tarot, work_style
from ._compat import ServiceContext, with_json_chat
from . import tarot_cards as tc
from . import work_style_questions as wq
from . import work_style_types as wt
from .clock import now_kst, today_kst
from .fortune_seed import daily_lucky, daily_scores, saju_overall, seed_lucky
from .mock import mock_fortune
from .period import PICK_COUNT, WEEKDAYS, Period, average, period_of, pick_days
from .prompt import (
    build_saju_messages,
    build_saju_period_messages,
    build_zodiac_period_messages,
    period_fallback_message,
    saju_period_fallback_message,
    build_tarot_messages,
    build_tarot_period_messages,
    build_zodiac_messages,
    fallback_message,
    saju_fallback_message,
    tarot_fallback_message,
    tarot_period_fallback_message,
)
from .schema import (
    AxisOut,
    BadgeOut,
    CollectionOut,
    DecorOut,
    DecorPieceOut,
    GardenClaimRequest,
    GardenDecorBuyRequest,
    GardenDecorMoveRequest,
    GardenDecorPlaceRequest,
    GardenDecorPoseRequest,
    FlowerInfo,
    GardenCollectRequest,
    GardenKeepRequest,
    GardenPlantRequest,
    GardenPotStyleRequest,
    GardenHeartRequest,
    GardenRequest,
    GardenResult,
    GardenShowcaseListRequest,
    GardenShowcaseSetRequest,
    GardenState,
    HeartResult,
    HistoryCell,
    HistoryDayRequest,
    HistoryDayResult,
    HistoryDeleteRequest,
    HistoryDeleteResult,
    HistoryRequest,
    HistoryResult,
    HistoryScore,
    HistorySetRequest,
    HistorySetResult,
    HistoryTarot,
    MyShowcaseOut,
    ShowcaseCardOut,
    ShowcaseListResult,
    ShowcasePotOut,
    PotStyleOut,
    PointsOut,
    GardenWaterRequest,
    MissionOut,
    PotOut,
    DailyPauseRequest,
    PeerOut,
    QuestionOut,
    ScaleOption,
    SceneOut,
    TestInfo,
    TestListRequest,
    TestListResult,
    TestSubmitRequest,
    TestSubmitResult,
    TypeOut,
    DayPillarInfo,
    FortuneText,
    HourPillarInfo,
    PeriodDayOut,
    PillarInfo,
    Scores,
    RelationInfo,
    SajuRequest,
    SajuResult,
    TarotCardOut,
    TarotRequest,
    TarotResult,
    TarotTodayRequest,
    TarotTodayResult,
    ZodiacRequest,
    ZodiacResult,
    ZodiacSign,
)
from .zodiac import find_sign

logger = logging.getLogger(__name__)


async def run(req: DailyPauseRequest, ctx: ServiceContext):
    ctx = with_json_chat(ctx)  # 두 환경(하네스·팀)에서 같은 chat_json 경로를 쓰게 감쌈
    body = req.root
    if isinstance(body, ZodiacRequest):
        result = await _zodiac(body, ctx)
        _mark(ctx, "fortune")
        _keep_scores(ctx, result)
        return result
    if isinstance(body, SajuRequest):
        result = await _saju(body, ctx)
        _mark(ctx, "fortune")
        _keep_scores(ctx, result)
        return result
    # 성향테스트는 AI를 쓰지 않는다: 결과 글을 미리 써 두어 빠르고 비용이 없다.
    if isinstance(body, TestListRequest):
        return _test_list()
    if isinstance(body, TestSubmitRequest):
        result = _test_submit(body)
        _mark(ctx, "test")
        return result
    if isinstance(body, TarotTodayRequest):
        return await _tarot_today(body, ctx)
    if isinstance(body, TarotRequest):
        return await _tarot(body, ctx)
    # 지난 운세는 남겨 둔 결과를 보여 줄 뿐, AI를 다시 부르지 않는다 (§22).
    if isinstance(body, HistoryRequest):
        return _history(body, ctx)
    if isinstance(body, HistoryDayRequest):
        return _history_day(body, ctx)
    if isinstance(body, HistorySetRequest):
        history_db.set_on(ctx.user.id, body.is_on, _core_db_url(ctx))
        return HistorySetResult(is_on=body.is_on)
    if isinstance(body, HistoryDeleteRequest):
        return HistoryDeleteResult(removed=history_db.delete(ctx.user.id, body.day, _core_db_url(ctx)))
    # 쉼 화분도 AI를 쓰지 않는다: 단계·꽃·뱃지는 모두 코드가 정한다.
    if isinstance(body, GardenShowcaseListRequest):
        return _showcase_list(body, ctx)
    if isinstance(body, GardenHeartRequest):
        return _heart(body, ctx)
    if isinstance(
        body,
        (
            GardenRequest, GardenPlantRequest, GardenWaterRequest, GardenCollectRequest, GardenKeepRequest, GardenClaimRequest,
            GardenPotStyleRequest, GardenShowcaseSetRequest, GardenDecorBuyRequest, GardenDecorPlaceRequest,
            GardenDecorMoveRequest, GardenDecorPoseRequest,
        ),
    ):
        return _garden(body, ctx)
    raise ValueError(f"지원하지 않는 mode: {body.mode}")  # 스키마가 막으므로 실제로는 오지 않는다


def _mark(ctx: ServiceContext, kind: str) -> None:
    """쉼 화분 미션용으로 '오늘 운세를 봤다/테스트를 끝냈다'만 남긴다.

    기록에 실패해도 사용자가 이미 받은 운세·테스트 결과를 망치면 안 되므로 로그만 남기고 넘어간다.
    """
    try:
        # 화분과 같은 시계(now_kst)로 날짜를 정해야 '오늘 한 미션'과 '오늘 준 물'의 하루가 어긋나지 않는다.
        db.mark_activity(ctx.user.id, now_kst().date(), kind, _core_db_url(ctx))
    except Exception as exc:  # noqa: BLE001
        logger.warning("daily-pause: 미션 기록 실패 (%s)", type(exc).__name__)


# ---------- 지난 운세 남기기 (§22) ----------
def _keep_scores(ctx: ServiceContext, result: ZodiacResult | SajuResult) -> None:
    """오늘 운세의 점수 네 개만 남긴다. 별자리·일주와, 그 이름이 들어 있는 AI 글은 남기지 않는다."""
    if result.period != "day":
        return
    s = result.scores
    data = {"overall": s.overall, "work": s.work, "relation": s.relation, "rest": s.rest}
    try:
        history_db.save_first(ctx.user.id, date.fromisoformat(result.date), result.mode, "", data, _core_db_url(ctx))
    except Exception as exc:  # noqa: BLE001 - 기록에 실패해도 이미 나온 운세는 보여 준다 (_mark와 같은 원칙)
        logger.warning("daily-pause: 지난 운세 기록 실패 (%s)", type(exc).__name__)


def _keep_tarot(ctx: ServiceContext, result: TarotResult, new: bool) -> None:
    """오늘 타로의 카드와 글을 남긴다.

    new=False(이미 뽑은 카드를 다시 볼 때)에는 새로 만들지 않고 기본 문장만 AI 글로 바꾼다.
    타로 탭은 열기만 해도 오늘 카드를 다시 불러오므로, 이때도 만들면 방금 지운 기록이 되살아난다.
    """
    if result.period != "day":
        return
    day, slot, url = date.fromisoformat(result.date), f"{result.topic}:{result.spread}", _core_db_url(ctx)
    try:
        if new:
            data = {
                # 고른 자리가 아니라 나온 카드를 적는다: 나중에 섞는 규칙이 바뀌어도 지난 카드는 그대로다.
                "cards": [{"number": c.number, "reversed": c.reversed} for c in result.cards],
                "message": result.message,
                "source": result.message_source,
            }
            history_db.save_first(ctx.user.id, day, "tarot", slot, data, url)
        elif result.message_source == "ai":
            history_db.upgrade_message(ctx.user.id, day, slot, result.message, url)
    except Exception as exc:  # noqa: BLE001
        logger.warning("daily-pause: 지난 운세 기록 실패 (%s)", type(exc).__name__)


def _history(req: HistoryRequest, ctx: ServiceContext) -> HistoryResult:
    today, uid, url = today_kst(), ctx.user.id, _core_db_url(ctx)
    year, month = map(int, req.month.split("-"))
    cells: dict[str, HistoryCell] = {}
    for it in history_db.list_items(uid, date(year, month, 1), date(year, month, monthrange(year, month)[1]), url):
        cell = cells.setdefault(it.day.isoformat(), HistoryCell(date=it.day.isoformat()))
        if it.kind == "tarot":
            cell.tarot_count += 1
        else:
            setattr(cell, it.kind, HistoryScore(overall=it.data["overall"]))
    return HistoryResult(
        is_on=history_db.is_on(uid, url),
        total=history_db.count(uid, url),
        month=req.month,
        today=today.isoformat(),
        first_month=(today - timedelta(days=history_db.KEEP_DAYS)).strftime("%Y-%m"),
        days=list(cells.values()),
    )


def _history_day(req: HistoryDayRequest, ctx: ServiceContext) -> HistoryDayResult:
    out = HistoryDayResult(date=req.day.isoformat())
    for it in history_db.list_items(ctx.user.id, req.day, req.day, _core_db_url(ctx)):
        if it.kind == "tarot":
            topic, spread = it.slot.split(":")
            out.tarot.append(
                HistoryTarot(
                    spread=spread,
                    topic=topic,
                    topic_label=tarot.topic_label(topic, "day"),
                    cards=[_card_out(d) for d in tarot.restore(it.data["cards"])],
                    message=it.data["message"],
                    message_source=it.data["source"],
                )
            )
        else:
            setattr(out, it.kind, Scores(**it.data))
    return out


async def _write_message(
    ctx: ServiceContext,
    messages,
    fallback_text: str,
    cache_key: tuple[str, str, str],
    period: Period | None = None,
    today=None,
) -> tuple[str, str]:
    """AI 문장을 받아 온다. 실패해도 판정 결과는 보여 줄 수 있으므로 미리 써 둔 문장으로 바꾼다.

    같은 기간 같은 대상이면 처음 받은 AI 글을 다시 쓴다 (message_cache.py 설명 참고).
    period를 주면 그 기간이 끝날 때까지 글을 남겨 둔다 (주간 글이 매일 바뀌지 않게).
    """
    cached = message_cache.get(*cache_key)
    if cached is not None:
        return cached, "ai"
    try:
        text = await ctx.openai.chat_json(
            messages, FortuneText, mock=mock_fortune(fallback_text), temperature=0.8
        )
        if text.message.strip():
            message_cache.put(
                *cache_key,
                text.message.strip(),
                end=period.end.isoformat() if period else None,
                today=today.isoformat() if today else None,
            )
            return text.message.strip(), "ai"
    except Exception as exc:  # noqa: BLE001 - 외부 API 오류 종류가 다양해 모두 부분 결과로 처리
        # 예외 메시지(str(exc))에는 키·주소가 섞일 수 있어 종류만 남긴다.
        logger.warning("daily-pause: AI 문장 생성 실패 (%s)", type(exc).__name__)
    return fallback_text, "fallback"


def _period_text_key(p: Period, mode: str, target: str) -> tuple[str, str, str]:
    """주간·월간 글을 저장할 때 쓰는 이름표.

    offset(0 이번, 1 다음)도 넣는다: '다음 주'로 쓴 글이 그 주가 되었을 때 '이번 주' 화면에 그대로 나오면 안 된다.
    """
    return p.start.isoformat(), f"{mode}:{p.kind}:{p.offset}", target


def _period_scores(daily: list[tuple]) -> Scores:
    """기간 점수 = 그 기간 날짜들 일간 점수의 평균(반올림). daily: [(날짜, Scores)]"""
    return Scores(**{k: average([getattr(s, k) for _, s in daily]) for k in ("overall", "work", "relation", "rest")})


def _period_fields(p: Period, today, daily: list[tuple], relation_keys: list[str] | None = None) -> tuple:
    """주간·월간 응답의 공통 칸(날짜별 총운, 좋은 날·쉬어 갈 날)과, 글 쓰기에 쓸 재료를 함께 돌려준다."""
    overall_by_day = [(d, s.overall) for d, s in daily]
    count = PICK_COUNT[p.kind]
    # 이미 지난 날을 '힘내기 좋은 날'로 알려 주면 쓸모가 없으므로 오늘부터 남은 날에서 고른다.
    # 남은 날이 모자라면(일요일·말일 무렵) 좋은 날과 쉬어 갈 날을 다 채울 수 없어 기간 전체에서 고른다.
    remaining = [x for x in overall_by_day if x[0] >= today]
    best, rest = pick_days(remaining if len(remaining) >= count * 2 else overall_by_day, count)
    return dict(
        period=p.kind,
        offset=p.offset,
        range_start=p.start.isoformat(),
        range_end=p.end.isoformat(),
        days=[
            PeriodDayOut(
                date=d.isoformat(),
                weekday=WEEKDAYS[d.weekday()],
                overall=s.overall,
                relation_key=relation_keys[i] if relation_keys else None,
            )
            for i, (d, s) in enumerate(daily)
        ],
        best_days=[d.isoformat() for d in best],
        rest_days=[d.isoformat() for d in rest],
    ), overall_by_day, best, rest


async def _zodiac(req: ZodiacRequest, ctx: ServiceContext) -> ZodiacResult:
    today = today_kst()
    sign = find_sign(req.birth_month, req.birth_day)
    if req.period != "day":
        return await _zodiac_period(period_of(req.period, today, req.offset), today, sign, ctx)
    # 씨앗에 생일이 아니라 별자리 키를 넣는다: 같은 별자리면 같은 운세가 자연스럽다.
    scores = daily_scores(today, "zodiac", sign.key)
    lucky = daily_lucky(today, "zodiac", sign.key)

    message, source = await _write_message(
        ctx,
        build_zodiac_messages(sign, scores, lucky),
        fallback_message(sign.name, scores, lucky),
        (today.isoformat(), "zodiac", sign.key),
    )
    return ZodiacResult(
        date=today.isoformat(),
        sign=ZodiacSign(key=sign.key, name=sign.name, symbol=sign.symbol, period=sign.period),
        scores=scores,
        lucky=lucky,
        message=message,
        message_source=source,
    )


async def _zodiac_period(p: Period, today, sign, ctx: ServiceContext) -> ZodiacResult:
    # 날짜마다 일간과 똑같이 계산해 모은다: 주간 화면의 수요일 점수 = 수요일의 오늘 운세 점수.
    daily = [(d, daily_scores(d, "zodiac", sign.key)) for d in p.days]
    scores = _period_scores(daily)
    lucky = seed_lucky(p.seed, "zodiac", sign.key)
    fields, overall_by_day, best, rest = _period_fields(p, today, daily)
    message, source = await _write_message(
        ctx,
        build_zodiac_period_messages(sign, p, overall_by_day, scores, lucky, best, rest),
        period_fallback_message(sign.name, p, scores, lucky, best, rest),
        _period_text_key(p, "zodiac", sign.key),
        period=p,
        today=today,
    )
    return ZodiacResult(
        date=today.isoformat(),
        sign=ZodiacSign(key=sign.key, name=sign.name, symbol=sign.symbol, period=sign.period),
        scores=scores,
        lucky=lucky,
        message=message,
        message_source=source,
        **fields,
    )


def _test_list() -> TestListResult:
    return TestListResult(
        tests=[
            TestInfo(
                id=wq.TEST_ID,
                title=wq.TITLE,
                description=wq.DESCRIPTION,
                notice=wq.NOTICE,
                scale=[ScaleOption(value=v, label=label) for v, label in wq.SCALE],
                questions=[QuestionOut(id=q.id, text=q.text, a=q.a, b=q.b) for q in wq.QUESTIONS],
            )
        ]
    )


def _strength_label(strength: str, side_name: str) -> str:
    if strength == "balanced":
        return "두 성향을 오가는 균형형"
    return f"{'약간' if strength == 'slight' else '뚜렷한'} {side_name} 쪽"


def _test_submit(req: TestSubmitRequest) -> TestSubmitResult:
    code, scores = work_style.score(req.answers)
    t = wt.TYPES[code]

    axes = []
    for (key, name, left, left_name, right, right_name), s in zip(wt.AXES, scores):
        side_name = left_name if s.letter == left else right_name
        axes.append(
            AxisOut(
                key=key,
                name=name,
                left_letter=left,
                left_name=left_name,
                right_letter=right,
                right_name=right_name,
                left_percent=s.left_percent,
                letter=s.letter,
                strength=s.strength,
                strength_label=_strength_label(s.strength, side_name),
            )
        )

    mate, clash = wt.mate_of(code), wt.clash_of(code)
    return TestSubmitResult(
        test_id=req.test_id,
        type=TypeOut(
            code=code,
            name=t["name"],
            summary=t["summary"],
            strengths=t["strengths"],
            cautions=t["cautions"],
            scenes=[
                SceneOut(key=k, label=label, text=t["scenes"][k])
                for k, label in wt.SCENE_LABELS.items()
            ],
            roles=t["roles"],
            rest=t["rest"],
        ),
        axes=axes,
        mate=PeerOut(code=mate, name=wt.TYPES[mate]["name"], text=wt.MATE_REASON),
        clash=PeerOut(code=clash, name=wt.TYPES[clash]["name"], text=t["clash_tip"]),
        notice=wq.RESULT_NOTICE,
    )


def _pillar_info(p: saju.Pillar) -> dict:
    return {
        "hanja": p.hanja,
        "hangul": p.hangul,
        "stem_element": saju.ELEMENT_LABEL[p.element],
        "yin_yang": p.yin_yang,
    }


async def _saju(req: SajuRequest, ctx: ServiceContext) -> SajuResult:
    today = today_kst()
    mine = saju.day_pillar(req.birth_date)
    hour = saju.hour_pillar(mine, req.birth_hour) if req.birth_hour is not None else None
    today_p = saju.day_pillar(today)
    rel = saju.relation(mine.element, today_p.element)
    if req.period != "day":
        return await _saju_period(period_of(req.period, today, req.offset), today, mine, hour, today_p, rel, ctx)

    # 총운은 오행 관계의 구간 안에서 정하고(§16), 나머지는 '오늘 + 일주 번호' 씨앗으로 뽑는다.
    key = str(mine.index)
    scores = daily_scores(today, "saju", key, overall=saju_overall(today, key, rel.band))
    lucky = daily_lucky(today, "saju", key)

    message, source = await _write_message(
        ctx,
        build_saju_messages(mine, hour, today_p, rel, scores, lucky),
        saju_fallback_message(mine, rel, lucky),
        # 시주를 넣었는지에 따라 AI에게 주는 내용이 달라지므로 저장 기준에도 넣는다.
        (today.isoformat(), "saju", f"{key}-{hour.index if hour else 'none'}"),
    )
    image, keywords = saju.STEM_PROFILE[mine.stem]
    return SajuResult(
        date=today.isoformat(),
        day_pillar=DayPillarInfo(**_pillar_info(mine), image=image, keywords=list(keywords)),
        hour_pillar=(
            HourPillarInfo(**_pillar_info(hour), time_range=saju.hour_range(hour.branch))
            if hour
            else None
        ),
        today_pillar=PillarInfo(**_pillar_info(today_p)),
        relation=RelationInfo(key=rel.key, label=rel.label, description=rel.description),
        scores=scores,
        lucky=lucky,
        message=message,
        message_source=source,
    )


async def _saju_period(p: Period, today, mine, hour, today_p, rel, ctx: ServiceContext) -> SajuResult:
    key = str(mine.index)
    # 날마다 그날 일진과 내 일주의 관계로 총운을 정한다 (일간 사주와 같은 규칙).
    rels = [saju.relation(mine.element, saju.day_pillar(d).element) for d in p.days]
    daily = [(d, daily_scores(d, "saju", key, overall=saju_overall(d, key, r.band))) for d, r in zip(p.days, rels)]
    scores = _period_scores(daily)
    lucky = seed_lucky(p.seed, "saju", key)
    fields, overall_by_day, best, rest = _period_fields(p, today, daily, [r.key for r in rels])
    counts: dict[str, int] = {}
    for r in rels:
        counts[r.key] = counts.get(r.key, 0) + 1
    # 가장 많은 관계 (같으면 기간 안에서 먼저 나온 것): AI 글과 기본 문장의 첫 소재로 쓴다.
    top = max(rels, key=lambda r: (counts[r.key], -[x.key for x in rels].index(r.key)))
    message, source = await _write_message(
        ctx,
        build_saju_period_messages(mine, p, overall_by_day, scores, lucky, best, rest, top, counts[top.key]),
        saju_period_fallback_message(mine, p, lucky, best, rest, top, counts[top.key]),
        _period_text_key(p, "saju", f"{key}-{hour.index if hour else 'none'}"),
        period=p,
        today=today,
    )
    image, keywords = saju.STEM_PROFILE[mine.stem]
    return SajuResult(
        date=today.isoformat(),
        day_pillar=DayPillarInfo(**_pillar_info(mine), image=image, keywords=list(keywords)),
        hour_pillar=(
            HourPillarInfo(**_pillar_info(hour), time_range=saju.hour_range(hour.branch)) if hour else None
        ),
        today_pillar=PillarInfo(**_pillar_info(today_p)),
        relation=RelationInfo(key=rel.key, label=rel.label, description=rel.description),
        scores=scores,
        lucky=lucky,
        message=message,
        message_source=source,
        relation_counts=counts,
        **fields,
    )


def _card_out(d: tarot.Drawn) -> TarotCardOut:
    c = d.card
    return TarotCardOut(
        position=d.position,
        position_label=d.position_label,
        number=c.number,
        roman=c.roman,
        key=c.key,
        name=c.name,
        name_en=c.name_en,
        symbol=c.symbol,
        reversed=d.reversed,
        orientation_label="역방향 · 점검할 때" if d.reversed else "정방향",
        keywords=list(c.rev_keywords if d.reversed else c.up_keywords),
        meaning=c.rev_meaning if d.reversed else c.up_meaning,
        image=f"{c.number:02d}",
    )


def _core_db_url(ctx: ServiceContext):
    # 전용 DB 파일을 포털 DB 옆에 두기 위해 포털 DB 주소만 참고한다 (포털 DB 자체는 쓰지 않음).
    return getattr(ctx.settings, "DATABASE_URL", None)


async def _tarot_result(
    ctx: ServiceContext, today, p: Period, topic: str, spread: str, picks: list[int], locked: bool
) -> TarotResult:
    # 사용자 번호를 씨앗에 넣어 '나만의 덱'이 되게 한다. 이 번호는 AI에게 보내지 않는다.
    drawn = tarot.draw(p, ctx.user.id, topic, spread, picks)
    topic_label = tarot.topic_label(topic, p.kind)
    cards_key = tarot.cache_key(topic, spread, drawn)

    if p.kind == "day":
        message, source = await _write_message(
            ctx, build_tarot_messages(topic_label, drawn), tarot_fallback_message(drawn), (p.start.isoformat(), "tarot", cards_key)
        )
        extra = {}
    else:
        message, source = await _write_message(
            ctx,
            build_tarot_period_messages(topic_label, p, drawn),
            tarot_period_fallback_message(p, drawn),
            _period_text_key(p, "tarot", cards_key),
            period=p,
            today=today,
        )
        extra = {"range_start": p.start.isoformat(), "range_end": p.end.isoformat()}
    return TarotResult(
        date=today.isoformat(),
        spread=spread,
        topic=topic,
        topic_label=topic_label,
        cards=[_card_out(d) for d in drawn],
        message=message,
        message_source=source,
        notice=tc.NOTICE,
        period=p.kind,
        offset=p.offset,
        period_label=p.label,
        locked=locked,
        attribution=tc.ATTRIBUTION,
        **extra,
    )


async def _tarot_today(req: TarotTodayRequest, ctx: ServiceContext) -> TarotTodayResult:
    today = today_kst()
    p = period_of(req.period, today, req.offset)
    picks = db.get_picks(ctx.user.id, p.start, tarot.lock_topic(req.topic, p.kind), req.spread, _core_db_url(ctx))
    if picks is None:
        return TarotTodayResult(drawn=False, result=None)
    result = await _tarot_result(ctx, today, p, req.topic, req.spread, picks, locked=True)
    _keep_tarot(ctx, result, new=False)
    return TarotTodayResult(drawn=True, result=result)


async def _tarot(req: TarotRequest, ctx: ServiceContext) -> TarotResult:
    today = today_kst()
    p = period_of(req.period, today, req.offset)
    # 그 기간에 처음 고른 자리만 인정한다. 이미 골랐으면 새 picks는 버리고 저장된 자리로 결과를 만든다.
    picks, locked = db.lock_picks(
        ctx.user.id, p.start, tarot.lock_topic(req.topic, p.kind), req.spread, req.picks, _core_db_url(ctx), today=today
    )
    result = await _tarot_result(ctx, today, p, req.topic, req.spread, picks, locked)
    _keep_tarot(ctx, result, new=not locked)
    if p.kind != "day" and not locked:
        _mark(ctx, "tarot")  # 주간·월간 카드도 '뽑은 날'의 쉼 화분 미션으로 쳐 준다 (운세 미션과 같은 원칙, §20)
    return result


# ---------- 쉼 화분 (§13) ----------
def _badge_out(b: garden.Badge, stats: dict[str, garden_db.BadgeStats]) -> BadgeOut:
    # 통계가 없을 일은 없지만(내가 받은 뱃지는 나도 집계됨), 혹시 비면 '나 혼자 1번째'로 둔다.
    st = stats.get(b.id) or garden_db.BadgeStats(holders=1, my_rank=1, percent=None)
    return BadgeOut(
        id=b.id, kind=b.kind, flower=b.flower, name=b.name, earned_on=b.earned_on.isoformat(),
        holders=st.holders, my_rank=st.my_rank, percent=st.percent,
    )


def _pieces_out(pieces) -> list[DecorPieceOut]:
    return [
        DecorPieceOut(id=p.id, decor_id=p.decor_id, placed=p.placed, x=p.x, y=p.y, flip=p.flip, angle=p.angle)
        for p in pieces
    ]


def _garden_state(snap: garden_db.GardenSnapshot, mine: showcase_db.MyShowcase, deco: decor_db.DecorState) -> GardenState:
    pot = None
    if snap.pot is not None:
        p = snap.pot
        pot = PotOut(
            pot_no=p.pot_no,
            seed_kind=p.seed_kind,
            flower=p.flower,
            flower_name=p.flower_name,
            drops=p.drops,
            stage=p.stage.index,
            stage_name=p.stage.name,
            next_stage_at=p.stage.next_at,
            bloom_at=garden.BLOOM_DROPS,
            cheer=p.cheer,
            meaning=p.meaning,
            meaning_line=p.meaning_line,
            kept=p.kept,
            kept_days=p.kept_days,
            extra_waters=p.extra_waters,
        )
    return GardenState(
        pot=pot,
        today_waters=snap.today_waters,
        daily_limit=garden.DAILY_LIMIT,
        base_water=garden.BASE_WATER,
        water_left=snap.water_left,
        test_mode=garden.water_test_mode(),
        missions=[MissionOut(**vars(m)) for m in snap.missions],
        collection=[
            CollectionOut(
                flower=c.flower,
                name=garden.FLOWERS[c.flower].name,
                group=garden.FLOWERS[c.flower].group,
                first_bloomed_on=c.first_bloomed_on.isoformat(),
                count=c.count,
                meaning=garden.FLOWERS[c.flower].meaning,
                meaning_line=garden.FLOWERS[c.flower].line,
            )
            for c in snap.collection
        ],
        badges=[_badge_out(b, snap.badge_stats) for b in snap.badges],
        catalog=[
            FlowerInfo(id=f.id, name=f.name, group=f.group, meaning=f.meaning, meaning_line=f.line)
            for f in garden.FLOWERS.values()
        ],
        message=snap.message,
        pot_style=snap.pot_style,
        pot_styles=[
            PotStyleOut(id=st.style.id, kind=st.style.kind, name=st.style.name, unlocked=st.unlocked, unlock_text=st.unlock_text)
            for st in snap.pot_styles
        ],
        my_showcase=MyShowcaseOut(
            is_on=mine.is_on,
            nickname=mine.nickname,
            flowers=mine.flowers,
            hearts_total=mine.hearts_total,
            hearts_today=mine.hearts_today,
        ),
        points=PointsOut(earned=deco.points.earned, spent=deco.points.spent, balance=deco.points.balance),
        decor=[
            DecorOut(
                id=d.id, name=d.name, kind=d.kind, price=d.price, theme=d.theme, owned_count=deco.owned_count(d.id)
            )
            for d in decor.DECORS
        ],
        decor_pieces=_pieces_out(deco.pieces),
        decor_max_placed=decor.MAX_PLACED,
        decor_max_per_item=decor.MAX_PER_DECOR,
    )


def _garden(req, ctx: ServiceContext) -> GardenResult:
    now, url, uid = now_kst(), _core_db_url(ctx), ctx.user.id
    # 포털 미션 판정용 이용 기록. 못 읽으면 None → 포털 미션만 '확인할 수 없음', 나머지는 그대로 동작한다.
    portal = portal_usage.read_services(uid, now.date(), ctx.slug)
    # 물 주기는 포인트를 늘릴 수 있어(단계 오름·만개 때 새 뱃지), 전후 차이로 「+10 포인트」를 알린다.
    # 받은 포인트는 기록에서 계산하므로 따로 '지급'하지 않는다 (§17-1).
    gains = isinstance(req, GardenWaterRequest)
    before = decor_db.get_decor(uid, url, now).points.earned if gains else 0
    if isinstance(req, GardenPlantRequest):
        out = garden_db.plant(uid, now, req.seed, req.flower, portal, url)
    elif isinstance(req, GardenWaterRequest):
        out = garden_db.water(uid, now, portal, url)
    elif isinstance(req, GardenCollectRequest):
        out = garden_db.collect(uid, now, portal, url)
    elif isinstance(req, GardenKeepRequest):
        out = garden_db.keep(uid, now, portal, url)
    elif isinstance(req, GardenClaimRequest):
        out = garden_db.claim(uid, now, req.mission_id, req.target, portal, url)
    elif isinstance(req, GardenPotStyleRequest):
        out = garden_db.set_pot_style(uid, now, req.pot_style, portal, url)
    elif isinstance(req, GardenShowcaseSetRequest):
        # 전시 설정을 저장한 뒤, 화면이 한 번에 다시 그릴 수 있게 화분 상태 전체를 함께 돌려준다.
        res = showcase_db.set_showcase(uid, now, req.is_on, req.nickname, list(req.flowers), url)
        out = garden_db.Outcome(res.ok, res.reason, garden_db.get_garden(uid, now, portal, url))
    elif isinstance(req, GardenDecorBuyRequest):
        res = decor_db.buy(uid, now, req.decor_id, url)
        out = garden_db.Outcome(res.ok, res.reason, garden_db.get_garden(uid, now, portal, url))
    elif isinstance(req, GardenDecorPlaceRequest):
        res = decor_db.place(uid, now, req.piece_id, req.placed, url)
        out = garden_db.Outcome(res.ok, res.reason, garden_db.get_garden(uid, now, portal, url))
    elif isinstance(req, GardenDecorMoveRequest):
        res = decor_db.move(uid, now, req.piece_id, req.x, req.y, url)
        out = garden_db.Outcome(res.ok, res.reason, garden_db.get_garden(uid, now, portal, url))
    elif isinstance(req, GardenDecorPoseRequest):
        res = decor_db.pose(uid, now, req.piece_id, req.flip, req.angle, url)
        out = garden_db.Outcome(res.ok, res.reason, garden_db.get_garden(uid, now, portal, url))
    else:
        out = garden_db.Outcome(True, None, garden_db.get_garden(uid, now, portal, url))
    deco = decor_db.get_decor(uid, url, now)
    return GardenResult(
        mode=req.mode,
        ok=out.ok,
        reason=out.reason,
        stage_up=out.stage_up,
        new_badges=[_badge_out(b, out.snapshot.badge_stats) for b in out.new_badges],
        new_pot_styles=out.new_pot_styles,
        points_gained=max(0, deco.points.earned - before) if gains else 0,
        garden=_garden_state(out.snapshot, showcase_db.get_mine(uid, now.date(), url), deco),
    )


def _showcase_list(req: GardenShowcaseListRequest, ctx: ServiceContext) -> ShowcaseListResult:
    now = now_kst()
    cards, more = showcase_db.list_showcases(ctx.user.id, now.date(), req.sort, req.page, _core_db_url(ctx))
    items = [
        ShowcaseCardOut(
            showcase_id=c.showcase_id,
            nickname=c.nickname,
            pot=ShowcasePotOut(**vars(c.pot)) if c.pot else None,
            pot_style=c.pot_style,
            decor_pieces=_pieces_out(c.decor_pieces),
            flowers=c.flowers,
            badge_count=c.badge_count,
            book_count=c.book_count,
            hearts=c.hearts,
            hearted_today=c.hearted_today,
            is_mine=c.is_mine,
        )
        for c in cards
    ]
    return ShowcaseListResult(sort=req.sort, page=req.page, items=items, has_more=more)


def _heart(req: GardenHeartRequest, ctx: ServiceContext) -> HeartResult:
    out = showcase_db.give_heart(ctx.user.id, now_kst(), req.showcase_id, _core_db_url(ctx))
    return HeartResult(ok=out.ok, reason=out.reason, showcase_id=req.showcase_id, hearts=out.hearts, hearted_today=out.hearted_today)
