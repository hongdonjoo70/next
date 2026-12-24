"""요청 처리 입구(run)와 check 액션(실전 체크) 처리 흐름. 판단 훈련은 quiz.py, 모의 투자 대응은 sim.py.

글 → [AI] 주장 쪼개기 → [코드] 종목 인식 → [코드] 주장별 DART 대조·등급
   → [코드] 위험 신호 → [AI] 설명 (등급은 바꿀 수 없음) → 결과 저장·응답
"""

import dataclasses
import hashlib
import importlib
import logging
import re
from datetime import date, datetime, timedelta, timezone
from typing import Optional

from fastapi import HTTPException

from . import rules
from ._compat import ServiceContext, is_ai_busy, with_json_chat
from .charting import build_chart
from .mock import fake_explain, fake_split
from .models import StockCheckCorp, StockCheckMarketCap, StockCheckPrice, StockCheckResult
from .prompt import explain_messages, split_messages
from .providers import Corp, DataProvider, Disclosure, Price, get_provider
from .schema import (
    Chart,
    CheckRequest,
    ClaimResult,
    Evidence,
    Explanations,
    SplitClaim,
    SplitResult,
    Stock,
    StockCheckRequest,
    StockCheckResponse,
)

CORP_CACHE_TTL = timedelta(days=7)  # 상장사 목록은 자주 안 바뀌므로 1주일마다 갱신
RESULT_CACHE_TTL = timedelta(hours=24)  # 같은 글은 하루 동안 저장된 결과를 재사용
PRICE_REFRESH = timedelta(hours=6)  # 같은 종목 시세는 6시간 안에 다시 받지 않음
PRICE_HISTORY_DAYS = 400  # 달력 기준 약 13개월: 주봉 52주·월봉 12개월을 채우기 위해
DISCLOSURE_DAYS = 365  # 공시는 1년 치를 봅니다. 90일 안은 '최근', 그 밖은 오래된 소식 (rules.RECENT_DISCLOSURE_DAYS)
REPORT_LABEL = {"연간": "사업보고서", "1분기": "1분기보고서", "반기": "반기보고서", "3분기": "3분기보고서"}

AI_BUSY_MESSAGE = "지금 AI 이용이 몰려 처리하지 못했습니다. 10초쯤 뒤에 다시 눌러 주세요. 입력한 내용은 그대로 있습니다."
NO_EXPLANATION_NOTICE = "AI 설명을 만들지 못해 판정과 근거만 보여 드립니다. 잠시 뒤 다시 체크하면 설명도 함께 나옵니다."

logger = logging.getLogger(__name__)
_FAILED = object()  # 외부 조회 실패 표시 (None은 '자료 없음'이라 구분이 필요함)


async def _fetch(what: str, call, notices: list[str]):
    """외부 공개 자료 조회 1건. 실패해도 체크 전체를 멈추지 않고 _FAILED를 돌려줍니다.

    왜 이렇게 하나: 시세 키 하나가 거부됐다고 DART 대조까지 못 쓰게 되면 안 되기 때문입니다.
    예외 메시지(str(exc))는 쓰지 않습니다. 요청 주소에 API 키가 들어 있어 로그·화면에 키가 새어 나갈 수 있습니다.
    """
    try:
        return await call()
    except Exception as exc:  # noqa: BLE001 - 어떤 실패든 이 자료만 건너뜀
        status = getattr(getattr(exc, "response", None), "status_code", None)
        logger.warning("stock-check: %s 실패 (%s%s)", what, type(exc).__name__, f", HTTP {status}" if status else "")
        notice = f"{what}에 실패해 관련 판정을 건너뛰었습니다. 잠시 뒤 다시 시도해 주세요."
        if notice not in notices:
            notices.append(notice)
        return _FAILED


def _as_utc(dt: datetime) -> datetime:
    # SQLite는 시간대 정보를 저장하지 않아 읽으면 naive 값이 옵니다. 저장할 때 UTC였으므로 UTC로 붙여 비교합니다.
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


# 응답 형식이나 판정 규칙이 바뀌면 올립니다. 해시에 섞여 있어서 예전 형식의 저장 결과를 재사용하지 않게 됩니다.
RESULT_VERSION = "8"  # 2: 차트·주가 대조·급등/시장경보, 3: 분기 실적·공시 1년·자금 조달, 4: 일·주·월봉, 5: 종목 인식(단어 경계·줄임말), 6: 요약 카드·수법/내부자/거래 이상 신호, 7: 미래 주가 주장은 전망, 내부자 매도 규모 기준, 8: 한 문장에 묶인 실적 숫자·"5천억" 표기


def _input_hash(text: str) -> str:
    normalized = re.sub(r"\s+", " ", text).strip()
    return hashlib.sha256(f"v{RESULT_VERSION}:{normalized}".encode("utf-8")).hexdigest()


async def _load_corps(ctx: ServiceContext, provider: DataProvider, notices: list[str]) -> dict[str, Corp]:
    """상장사 목록을 {회사명: Corp}로 돌려줍니다. 테이블이 비었거나 오래됐으면 DART에서 새로 받습니다."""
    rows = ctx.db.query(StockCheckCorp).all()
    now = datetime.now(timezone.utc)
    if not rows or min(_as_utc(r.updated_at) for r in rows) < now - CORP_CACHE_TTL:
        fresh = await _fetch("DART 상장사 목록 조회", provider.list_corps, notices)
        if fresh is _FAILED:  # 새로 못 받으면 예전 목록이라도 씁니다 (없으면 종목 인식을 건너뜀)
            return {r.corp_name: Corp(r.corp_code, r.stock_code, r.corp_name) for r in rows}
        ctx.db.query(StockCheckCorp).delete()
        ctx.db.add_all(
            StockCheckCorp(corp_code=c.corp_code, stock_code=c.stock_code, corp_name=c.corp_name, updated_at=now)
            for c in fresh
        )
        ctx.db.flush()
        return {c.corp_name: c for c in fresh}
    return {r.corp_name: Corp(r.corp_code, r.stock_code, r.corp_name) for r in rows}


async def _load_prices(
    ctx: ServiceContext, provider: DataProvider, stock_code: str, notices: list[str]
) -> list[Price]:
    """저장된 시세를 날짜순으로 돌려줍니다. 마지막으로 받은 지 6시간이 지났으면 빠진 날짜만 새로 받아 덧붙입니다.

    조회가 실패하면 저장된 시세만 돌려주고 '확인한 시각'을 남기지 않아, 다음 체크 때 다시 시도합니다.
    """
    query = ctx.db.query(StockCheckPrice).filter(StockCheckPrice.stock_code == stock_code)
    rows = query.order_by(StockCheckPrice.bas_dt).all()
    now = datetime.now(timezone.utc)
    if not rows or max(_as_utc(r.updated_at) for r in rows) < now - PRICE_REFRESH:
        today = provider.today()
        oldest = today - timedelta(days=PRICE_HISTORY_DAYS)
        # 처음이거나, 예전(100일 치만 받던 때)에 받은 범위보다 더 오래된 시세가 필요하면 처음부터 다시 받습니다.
        # 이미 있는 날짜는 아래에서 건너뛰므로 중복 저장되지 않습니다.
        start = oldest if not rows or rows[0].bas_dt > oldest + timedelta(days=14) else rows[-1].bas_dt + timedelta(days=1)
        known = {r.bas_dt for r in rows}
        fetched = await _fetch("주식시세 조회", lambda: provider.daily_prices(stock_code, start, today), notices)
        if fetched is _FAILED:
            return _with_market_cap(ctx, stock_code, rows)
        capped = [p for p in fetched if p.market_cap > 0]
        if capped:  # 가장 최근 시가총액만 종목당 한 줄로 덮어씀
            ctx.db.merge(
                StockCheckMarketCap(
                    stock_code=stock_code, bas_dt=capped[-1].day, market_cap=capped[-1].market_cap, updated_at=now
                )
            )
        for p in fetched:
            if p.day not in known:
                ctx.db.add(
                    StockCheckPrice(
                        stock_code=stock_code, bas_dt=p.day, open=p.open, high=p.high,
                        low=p.low, close=p.close, volume=p.volume, updated_at=now,
                    )
                )
        for r in rows:  # 새로 받은 날짜가 없어도 '확인한 시각'을 남겨 6시간 동안 다시 부르지 않게 함
            r.updated_at = now
        ctx.db.flush()
        rows = query.order_by(StockCheckPrice.bas_dt).all()
    return _with_market_cap(ctx, stock_code, rows)


def _with_market_cap(ctx: ServiceContext, stock_code: str, rows: list[StockCheckPrice]) -> list[Price]:
    """저장된 시세를 Price로 바꾸고, 저장해 둔 최근 시가총액을 마지막 날에만 붙입니다 (없으면 0 = 판단 안 함)."""
    prices = [Price(r.bas_dt, r.open, r.high, r.low, r.close, r.volume) for r in rows]
    cap = ctx.db.get(StockCheckMarketCap, stock_code)
    if prices and cap:
        prices[-1] = dataclasses.replace(prices[-1], market_cap=cap.market_cap)
    return prices


def _day(yyyymmdd: str) -> date:
    return date(int(yyyymmdd[:4]), int(yyyymmdd[4:6]), int(yyyymmdd[6:]))


def _snap(day: date, prices: list[Price]) -> Optional[str]:
    """차트 표시 지점은 거래일이어야 하므로, day 당일 또는 그 뒤 첫 거래일로 옮깁니다."""
    for p in prices:
        if p.day >= day:
            return p.day.isoformat()
    return None


def _build_chart(
    prices: list[Price],
    surge_idx: Optional[int],
    warnings: list[Disclosure],
    funding: list[Disclosure],
    insider_sells: Optional[list] = None,
) -> Optional[Chart]:
    """실전 체크 차트: 실제 날짜·가격 그대로 (가리지 않음). 표시 지점은 봉 단위마다 그 날이 속한 봉에 붙습니다."""
    if not prices:
        return None
    markers: list[tuple[date, str, str]] = []
    if surge_idx is not None:
        markers.append((prices[surge_idx].day, "surge_start", "급등 시작"))
    markers += [(_day(d.date), "market_warning", d.title) for d in warnings]
    markers += [(_day(d.date), "funding", d.title) for d in funding]
    markers += [(_day(r.date), "insider_sell", f"{r.role} 지분 감소 보고") for r in insider_sells or []]
    # '글 받은 날' = 체크한 날. 시세는 전일 종가 기준이라 마지막 거래일에 표시합니다.
    markers.append((prices[-1].day, "received", "글 받은 날(체크 시점)"))
    return build_chart(prices, markers)


def _grade_price_claim(claim: SplitClaim, prices: list[Price]) -> ClaimResult:
    def result(grade, evidence=None):
        return ClaimResult(text=claim.text, kind=claim.kind, grade=grade, evidence=evidence)

    if claim.change_pct is None:
        return result("확인 불가", Evidence(source="대조할 등락률(%)을 찾지 못했습니다"))
    if not prices:
        return result("확인 불가", Evidence(source="저장된 시세가 없습니다"))
    period = claim.period_days or rules.DEFAULT_PERIOD_DAYS
    actual = rules.price_change_pct([p.close for p in prices], period)
    if actual is None:
        return result("확인 불가", Evidence(source=f"{period}거래일 비교에 필요한 시세가 모자랍니다"))
    last = prices[-1]
    grade = rules.grade_price(claim.change_pct, actual, period_stated=claim.period_days is not None)
    # 주가는 공시 문서가 아니므로 DART 링크 대신 시세 출처와 실제 값을 근거로 둡니다.
    return result(
        grade,
        Evidence(
            source=f"금융위원회 주식시세정보, 최근 {period}거래일 종가 기준",
            value=f"실제 {actual:+.1f}% ({last.day.isoformat()} 종가 {last.close:,.0f}원)",
        ),
    )


async def _grade_claim(
    claim: SplitClaim,
    corp: Optional[Corp],
    provider: DataProvider,
    disclosures: Optional[list[Disclosure]],  # None = 공시 조회 실패
    financials: dict,  # {(연도, 보고서): Financial | None(자료 없음) | _FAILED(조회 실패)}
    prices: list[Price],
    notices: list[str],
) -> ClaimResult:
    """주장 1개의 등급과 근거를 정합니다. 이 함수 안에서만 grade 값이 만들어집니다 (원칙 1)."""

    if claim.kind == "주가" and rules.is_future_price_claim(claim.text):
        # 예측("이번 주 30% 오릅니다")을 지난 등락률과 비교하면 엉뚱한 '불일치'가 나옵니다. 전망으로 바로잡습니다.
        claim = claim.model_copy(update={"kind": "전망"})

    def result(grade, evidence=None):
        return ClaimResult(text=claim.text, kind=claim.kind, grade=grade, evidence=evidence)

    if claim.kind == "전망":
        return result("판단 제외", Evidence(source="미래에 대한 주장은 공개 자료로 진위를 판정할 수 없습니다"))
    if claim.kind == "기타":
        return result("확인 불가")
    if corp is None:
        return result("확인 불가", Evidence(source="글에서 상장 종목을 찾지 못했습니다"))
    if claim.kind == "주가":
        return _grade_price_claim(claim, prices)

    if claim.kind == "실적":
        return await _grade_financial_claim(claim, corp, provider, financials, notices, result)

    # 공시 주장: 최근 1년 공시 제목에 핵심어가 있는지 봅니다. 가운뎃점(ㆍ) 같은 표기 차이는 지우고 비교합니다.
    keyword = (claim.disclosure_keyword or "").replace(" ", "")
    if not keyword:
        return result("확인 불가", Evidence(source="어떤 공시인지 핵심어를 찾지 못했습니다"))
    if disclosures is None:
        return result("확인 불가", Evidence(source="DART 공시 조회에 실패했습니다"))
    for d in sorted(disclosures, key=lambda x: x.date, reverse=True):  # 같은 핵심어면 가장 최근 공시로 판정
        if keyword in re.sub(r"[\sㆍ·]", "", d.title):
            days_ago = (provider.today() - _day(d.date)).days
            grade = rules.grade_disclosure_age(days_ago)
            source = f"DART 공시 {d.date}"
            if grade != "일치":  # 오래된 호재를 새 소식처럼 전하는 글을 걸러 내기 위한 안내
                source += f" ({days_ago}일 전 공시입니다. 새 소식처럼 전하고 있지 않은지 확인해 보세요)"
            return result(grade, Evidence(source=source, value=d.title, url=d.url))
    return result(
        "확인 불가",
        Evidence(source=f"최근 1년 DART 주요사항·거래소 공시에서 '{claim.disclosure_keyword}' 공시를 찾지 못했습니다"),
    )


async def _grade_financial_claim(claim, corp, provider, financials, notices, result) -> ClaimResult:
    """실적 주장: 기간(연간·분기·반기) 보고서를 골라 금액 / 흑자·적자 전환 / 증감률 중 하나로 판정합니다."""
    if claim.metric is None:
        return result("확인 불가", Evidence(source="대조할 지표(매출액·영업이익·당기순이익)를 찾지 못했습니다"))
    claimed = rules.parse_amount_krw(claim.amount_text)
    if claimed is None and claim.turnaround is None and claim.growth_pct is None:
        return result("확인 불가", Evidence(source="대조할 숫자·증감률·흑자/적자 전환을 찾지 못했습니다"))

    period = claim.period or "연간"
    if period == "4분기":
        return result(
            "확인 불가",
            Evidence(source="4분기 단독 실적은 DART에 따로 공시되지 않습니다. 연간 사업보고서 숫자와 비교해 보세요"),
        )
    today = provider.today()
    if period == "최근 분기":  # "이번 분기"처럼 흐린 주장 → 가장 최근에 나온 분기 보고서
        year, period = rules.latest_quarter(today)
    else:
        year = claim.year or rules.latest_report_year(rules.PERIOD_TO_REPORT[period][0], today)
    # 연도와 기간을 모두 밝혀야 '일치'. 하나라도 흐리면 어느 숫자인지 오해할 수 있어 '맥락 누락'으로 둡니다.
    stated = claim.year is not None and claim.period != "최근 분기"
    report, basis = rules.PERIOD_TO_REPORT[period]

    key = (year, report)
    if key not in financials:  # 같은 보고서는 한 번만 조회
        financials[key] = await _fetch("DART 재무 조회", lambda: provider.financial(corp.corp_code, year, report), notices)
    fin = financials[key]
    if fin is _FAILED:
        return result("확인 불가", Evidence(source="DART 재무 조회에 실패했습니다"))
    mv = fin.metrics.get(claim.metric) if fin else None
    label = f"{year}년 {REPORT_LABEL[report]}"
    if mv is None:
        return result("확인 불가", Evidence(source=f"DART에 {label} {claim.metric} 자료가 없습니다"))

    # 대조할 값: 분기 주장은 그 분기 3개월치, '상반기'는 누적, 연간은 1년 값. 비교 대상은 전년 같은 기간.
    what = "누적" if basis == "누적" else ("연간" if basis == "연간" else "3개월")
    cur, prior = (mv.current_cum, mv.prior_cum) if basis == "누적" else (mv.current, mv.prior)
    source = f"DART {label} ({fin.basis}) {claim.metric}"

    def evidence(value: str) -> Evidence:
        return Evidence(source=source, value=value, url=fin.url)

    if cur is None:
        return result("확인 불가", Evidence(source=f"DART에 {label} {claim.metric} 자료가 없습니다"))

    if claim.turnaround or claim.growth_pct is not None:
        if prior is None:
            return result("확인 불가", Evidence(source=f"{label}에 전년 같은 기간 {claim.metric} 자료가 없습니다"))
        compare = f"{what} {rules.format_krw(cur)} (전년 같은 기간 {rules.format_krw(prior)})"
        if claim.turnaround:
            return result(rules.grade_turnaround(claim.turnaround, prior, cur, stated), evidence(compare))
        actual = rules.growth_pct(prior, cur)
        if actual is None:
            return result(
                "확인 불가",
                evidence(f"전년 같은 기간이 적자(0 이하)라 증감률을 계산할 수 없습니다. {compare}"),
            )
        return result(rules.grade_growth(claim.growth_pct, actual, stated), evidence(f"{actual:+.1f}%, {compare}"))

    # 금액 주장: 분기 숫자는 3개월치와 누적을 섞어 말하는 경우가 많아, 3개월치가 안 맞으면 누적과도 비교합니다.
    candidates = [(what, cur)]
    if basis == "3개월" and mv.current_cum is not None:
        candidates.append(("누적", mv.current_cum))
    picked = next(
        ((w, v) for w, v in candidates if rules.grade_financial(claimed, v, True) == "일치"), candidates[0]
    )
    grade = rules.grade_financial(claimed, picked[1], year_stated=stated)
    return result(grade, evidence(f"{picked[0]} {rules.format_krw(picked[1])}"))


def _flag_unchecked(claim: SplitClaim, claims: list[SplitClaim], graded: ClaimResult) -> ClaimResult:
    """대조하지 못한 숫자가 같은 문장에 남아 있으면 '일치'를 주지 않고, 무엇이 남았는지 근거에 적습니다."""
    if claim.kind != "실적" or graded.grade not in ("일치", "맥락 누락"):
        return graded
    left = rules.unchecked_parts(claim, claims)
    if left:
        graded.grade = "맥락 누락"
        graded.evidence.source += f" · 같은 문장의 다른 내용({', '.join(left)})은 대조하지 못했습니다"
    return graded


async def run(req: StockCheckRequest, ctx: ServiceContext):
    """요청 처리 입구. AI 제공처가 붐벼서 거절한 경우만 429(잠시 뒤 다시) 안내로 바꿉니다.

    왜 502로 두지 않나: 502는 오류 화면으로 바뀌면서 붙여 넣은 글이 사라집니다. 429는 화면이 안내 문구만 띄웁니다.
    왜 자동으로 다시 부르지 않나: 한도에 걸린 채 반복해서 부르면 제공처가 차단 시간을 늘립니다.
    """
    try:
        return await _run(req, ctx)
    except HTTPException:
        raise
    except Exception as exc:
        if not is_ai_busy(exc):
            raise
        logger.warning("stock-check: AI 호출 한도 (%s, HTTP %s)", type(exc).__name__, getattr(exc, "status_code", None))
        raise HTTPException(status_code=429, detail=AI_BUSY_MESSAGE) from None


async def _run(req: StockCheckRequest, ctx: ServiceContext):
    """action 값으로 기능을 나눕니다: check(글 판정) / extract_text(캡처 글자 옮기기) / report(내 습관)
    / quiz_next·quiz_answer(결과 예상) / sim_start·sim_decide(모의 투자 대응) / trade_*(실전 매매)."""
    ctx = with_json_chat(ctx)  # AI 호출을 두 환경 공통 경로(_compat.JsonChat)로 통일
    body = req.root
    if body.action == "extract_text":  # 캡처 → 글자 옮기기 (§17). 판정은 하지 않고 글만 돌려줌
        return await _feature("capture").extract_text(body, ctx)
    if body.action == "report":  # 내 판단 습관 리포트 (§18)
        return await _feature("report").build_report(ctx)
    if body.action in ("quiz_next", "quiz_answer"):
        quiz = _feature("quiz")
        return await (quiz.quiz_next(ctx) if body.action == "quiz_next" else quiz.quiz_answer(body, ctx))
    if body.action in ("sim_start", "sim_decide"):
        sim = _feature("sim")
        return await (sim.sim_start(ctx) if body.action == "sim_start" else sim.sim_decide(body, ctx))
    if body.action.startswith("trade_"):  # 실전 매매 (§21)
        return await _feature("trade").dispatch(body, ctx)
    response = await _check(body, ctx)
    try:
        report = importlib.import_module(f"{__package__}.report")
    except ImportError:  # 팀 포털에 리포트 기능을 아직 보내지 않았으면 개인 경고 없이 그대로
        return response
    # 개인 경고는 _check가 결과를 저장·캐시한 뒤에 붙입니다 (이용자마다 다르므로 저장하지 않음)
    return await report.attach_personal_warnings(ctx, response)


def _feature(name: str):
    """판단 훈련 모듈(quiz·sim)을 쓸 때 불러옵니다.

    왜 파일 맨 위에서 import하지 않나: 팀 포털에는 실전 체크 → 결과 예상 → 모의 투자 대응 순서로 나눠 보내므로,
    아직 보내지 않은 기능의 파일이 없어도 나머지 기능은 그대로 돌아가야 하기 때문입니다.
    """
    try:
        return importlib.import_module(f"{__package__}.{name}")
    except ImportError:
        raise HTTPException(status_code=404, detail="아직 열리지 않은 기능입니다.") from None


async def _check(req: CheckRequest, ctx: ServiceContext) -> StockCheckResponse:
    text = req.text
    digest = _input_hash(text)

    # 0) 같은 글을 최근에 체크했으면 AI·DART를 다시 부르지 않습니다 (비용 절감).
    cached = (
        ctx.db.query(StockCheckResult)
        .filter(StockCheckResult.input_hash == digest)
        .order_by(StockCheckResult.created_at.desc())
        .first()
    )
    if cached and _as_utc(cached.created_at) > datetime.now(timezone.utc) - RESULT_CACHE_TTL:
        response = StockCheckResponse.model_validate_json(cached.result_json)
        response.cached = True
        return response

    provider = get_provider(ctx.settings)
    notices: list[str] = []  # 외부 조회 실패 안내 (화면에 표시)
    corps = await _load_corps(ctx, provider, notices)

    # 1) [AI] 주장 쪼개기
    split = await ctx.openai.chat_json(split_messages(text), SplitResult, mock=fake_split)

    # 2) [코드] 종목 인식
    name = rules.recognize_stock(text, [c.stock_name for c in split.claims], {n: c.stock_code for n, c in corps.items()})
    corp = corps.get(name) if name else None
    disclosures: Optional[list[Disclosure]] = []
    if corp:
        fetched = await _fetch(
            "DART 공시 조회", lambda: provider.recent_disclosures(corp.corp_code, DISCLOSURE_DAYS), notices
        )
        disclosures = None if fetched is _FAILED else fetched
    prices = await _load_prices(ctx, provider, corp.stock_code, notices) if corp else []
    insiders: list = []
    if corp:  # 실패하면 이 신호만 건너뜀 (다른 판정은 그대로)
        fetched = await _fetch("임원·주요주주 소유보고 조회", lambda: provider.insider_reports(corp.corp_code), notices)
        insiders = [] if fetched is _FAILED else fetched

    # 3) [코드] 주장별 대조·등급
    financials: dict = {}
    claims = [
        _flag_unchecked(
            c, split.claims, await _grade_claim(c, corp, provider, disclosures, financials, prices, notices)
        )
        for c in split.claims
    ]

    # 4) [AI] 설명. AI가 돌려준 것은 explanation 글자만 쓰고, 등급·근거는 위에서 정한 값을 그대로 둡니다.
    if claims:
        items = [
            {"index": i, "text": c.text, "grade": c.grade, "evidence": c.evidence.model_dump() if c.evidence else None}
            for i, c in enumerate(claims)
        ]
        try:
            explained = await ctx.openai.chat_json(explain_messages(items), Explanations, mock=fake_explain)
        except Exception as exc:  # noqa: BLE001 - 판정은 이미 코드가 끝냈으므로 설명 때문에 결과를 버리지 않음
            logger.warning(
                "stock-check: 판정 설명 생성 실패 (%s, HTTP %s)", type(exc).__name__, getattr(exc, "status_code", None)
            )
            notices.append(NO_EXPLANATION_NOTICE)  # 안내가 있으면 저장하지 않으므로 다음 체크 때 설명을 다시 만듦
        else:
            for item in explained.items:
                if 0 <= item.index < len(claims):
                    claims[item.index].explanation = item.explanation

    # 5) [코드] 위험 신호와 차트. 종목을 모르거나 공시 조회가 실패하면 '공시 없음'을 판단하지 않습니다(None).
    #    (조회 실패를 '공시 없음'으로 보면 근거 없는 위험 신호가 뜹니다)
    surge_idx = rules.find_surge_start([p.close for p in prices]) if prices else None
    disclosure_list = disclosures or []
    today = provider.today()
    # '공시 없음'과 시장경보는 최근 90일, 자금 조달은 1년 전체를 봅니다.
    recent = [d for d in disclosure_list if (today - _day(d.date)).days <= rules.RECENT_DISCLOSURE_DAYS]
    warning_titles = set(rules.market_warning_titles([d.title for d in recent]))
    warnings = [d for d in recent if d.title in warning_titles]
    funding_set = set(rules.funding_titles([d.title for d in disclosure_list]))
    funding = [d for d in disclosure_list if d.title in funding_set]
    insider_sells = rules.recent_insider_sells(insiders, today)
    ratio = rules.thin_volume(prices[-1].market_cap, [p.volume for p in prices]) if prices else None
    signals = rules.risk_signals(
        text,
        bool(recent) if (corp and disclosures is not None) else None,
        surge_day=prices[surge_idx].day.isoformat() if surge_idx is not None else None,
        warnings=[d.title for d in warnings],
        funding=[d.title for d in funding],
        stock_found=corp is not None,
        insider_sells=insider_sells,
        owner_changes=rules.owner_change_titles([d.title for d in disclosure_list]),
        thin=(prices[-1].market_cap, ratio) if ratio else None,
    )

    response = StockCheckResponse(
        summary=rules.summarize(claims, signals),
        stock=Stock(code=corp.stock_code, name=corp.corp_name) if corp else None,
        claims=claims,
        risk_signals=signals,
        chart=_build_chart(prices, surge_idx, warnings, funding, insider_sells),
        notices=notices,
    )
    # 일부 조회가 실패한 결과는 저장하지 않습니다. 저장하면 24시간 동안 '빠진 결과'가 계속 재사용되기 때문.
    if not notices:
        ctx.db.add(StockCheckResult(user_id=ctx.user.id, input_hash=digest, result_json=response.model_dump_json()))
    ctx.db.commit()  # 라우터는 커밋하지 않으므로 서비스가 직접 확정합니다 (예외 시 라우터가 롤백)
    return response
