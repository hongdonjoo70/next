"""외부 공개 자료(DART) 조회. 실제 구현과 가짜 구현이 같은 메서드를 가집니다.

왜 둘로 나누나:
- 테스트·오프라인 개발(EXTERNAL_DATA_MOCK_MODE=true)에서는 실제 API를 부르면 안 됩니다 (키·호출 한도·결과 변동).
- 핸들러는 어느 쪽인지 모른 채 같은 메서드만 부르므로, 판정 로직을 가짜 데이터로 그대로 시험할 수 있습니다.
"""

import io
import logging
import math
import random
import re
import zipfile
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Optional, Protocol
from xml.etree import ElementTree

import httpx

from ._compat import data_go_kr_key

logger = logging.getLogger(__name__)

DART_BASE = "https://opendart.fss.or.kr/api"
DART_VIEW_URL = "https://dart.fss.or.kr/dsaf001/main.do?rcpNo={rcept_no}"
# DART 보고서 코드. 분기·반기 보고서는 그 분기 3개월치(thstrm_amount)와 누적(thstrm_add_amount)을 함께 줍니다.
REPORT_CODES = {"연간": "11011", "1분기": "11013", "반기": "11012", "3분기": "11014"}
# 실제 계정명은 회사마다 조금씩 다릅니다 (예: 삼성전자 "당기순이익(손실)"). 앞부분이 같으면 같은 지표로 봅니다.
METRIC_PREFIXES = {"매출액": ("매출액", "수익(매출액)", "영업수익"), "영업이익": ("영업이익",), "당기순이익": ("당기순이익",)}
# 회사별 공시는 지분공시(D)가 대부분이라(삼성전자 1년 2,900건 중 2,800건) 판정에 필요한 유형만 따로 받습니다.
# B 주요사항보고(유상증자·전환사채), C 발행공시, I 거래소공시(공급계약·시장경보·해명)
DISCLOSURE_TYPES = ("B", "C", "I")
DISCLOSURE_MAX_PAGES = 3  # 유형별 최대 300건. 한 번 체크에 DART 호출이 너무 늘지 않게 막음


@dataclass(frozen=True)
class Corp:
    corp_code: str  # DART 고유번호 (8자리)
    stock_code: str  # 종목코드 (6자리)
    corp_name: str


@dataclass(frozen=True)
class MetricValue:
    """한 지표의 값 (원). 연간 보고서는 누적 값이 없어 current와 같게 둡니다."""

    current: Optional[float]  # 이번 기간 (분기 보고서면 그 분기 3개월)
    current_cum: Optional[float]  # 이번 누적 (1월부터)
    prior: Optional[float]  # 전년 동기 (3개월)
    prior_cum: Optional[float]  # 전년 동기 누적


@dataclass(frozen=True)
class Financial:
    year: int
    report: str  # "연간" / "1분기" / "반기" / "3분기"
    metrics: dict[str, MetricValue]  # {"매출액": ..., "영업이익": ..., "당기순이익": ...}
    basis: str  # "연결" 또는 "별도"
    url: str  # 근거 보고서 원문


@dataclass(frozen=True)
class Disclosure:
    title: str
    date: str  # YYYYMMDD
    url: str


@dataclass(frozen=True)
class DisclosureHit:
    """회사를 정하지 않은 공시 검색 결과 1건 (판단 훈련 문제 후보)."""

    corp_code: str
    stock_code: str
    corp_name: str
    title: str
    date: str  # YYYYMMDD
    rcept_no: str
    url: str


@dataclass(frozen=True)
class Price:
    day: date
    open: float
    high: float
    low: float
    close: float
    volume: float
    market_cap: float = 0.0  # 시가총액(원). 전환사채 규모 비율, 소형주 거래 이상 신호에 씀 (없으면 0)


@dataclass(frozen=True)
class InsiderReport:
    """임원·주요주주 소유 보고 1건 (DART elestock). 보고자 이름은 쓰지 않고 직위만 둡니다."""

    date: str  # YYYYMMDD (접수일)
    role: str  # 예: "대표이사", "10%이상주주"
    change: float  # 소유 증감 주식 수. 음수 = 감소
    url: str
    # 회사 전체 주식 대비 지분율 증감(%p). DART가 소수 둘째 자리로 반올림해 줘서 작은 매도는 0.00으로 옵니다.
    # None = 값 없음(이때는 규모로 거르지 않음)
    rate_change: Optional[float] = None


class DataProvider(Protocol):
    async def list_corps(self) -> list[Corp]: ...
    async def financial(self, corp_code: str, year: int, report: str) -> Optional[Financial]: ...
    async def recent_disclosures(self, corp_code: str, days: int) -> list[Disclosure]: ...
    async def daily_prices(self, stock_code: str, start: date, end: date) -> list[Price]: ...
    async def quiz_candidates(self) -> list[DisclosureHit]: ...
    async def disclosure_text(self, rcept_no: str) -> Optional[str]: ...
    async def major_report(self, api: str, corp_code: str, yyyymmdd: str, rcept_no: str) -> Optional[dict]: ...
    async def insider_reports(self, corp_code: str) -> list[InsiderReport]: ...
    def today(self) -> date: ...


# ---------------- 가짜 구현 (테스트·Mock 모드) ----------------
# 실제 회사와 혼동되지 않도록 가상의 회사와 9로 시작하는 가짜 코드만 씁니다.
FAKE_CORPS = [
    Corp("00900001", "900001", "한빛전자"),
    Corp("00900002", "900002", "푸른바이오"),
]
_E = 10**8  # 억 원


def _annual(cur: float, prior: float) -> MetricValue:
    return MetricValue(cur * _E, cur * _E, prior * _E, prior * _E)


def _quarter(cur: float, cur_cum: float, prior: float, prior_cum: float) -> MetricValue:
    return MetricValue(cur * _E, cur_cum * _E, prior * _E, prior_cum * _E)


def _fake_fin(year: int, report: str, rcept: str, **metrics: MetricValue) -> Financial:
    names = {"revenue": "매출액", "op": "영업이익", "net": "당기순이익"}
    return Financial(year, report, {names[k]: v for k, v in metrics.items()}, "연결", DART_VIEW_URL.format(rcept_no=rcept))


# 한빛전자 (단위: 억 원)
# - 2025 연간: 매출 5,000 / 영업이익 400 / 순이익 300 (2024: 4,200 / 300 / 250)
# - 2026 3분기: 3개월 매출 1,500(전년 동기 1,000 → +50%), 누적 4,100
#               3개월 영업이익 120(전년 동기 -30 → 흑자전환), 3개월 순이익 90(전년 동기 -40)
FAKE_FINANCIALS = {
    ("00900001", 2025, "연간"): _fake_fin(
        2025, "연간", "20260301000001", revenue=_annual(5000, 4200), op=_annual(400, 300), net=_annual(300, 250)
    ),
    ("00900001", 2024, "연간"): _fake_fin(
        2024, "연간", "20250301000001", revenue=_annual(4200, 3900), op=_annual(300, 280), net=_annual(250, 200)
    ),
    ("00900001", 2026, "3분기"): _fake_fin(
        2026, "3분기", "20261114000001",
        revenue=_quarter(1500, 4100, 1000, 3200), op=_quarter(120, 310, -30, 200), net=_quarter(90, 230, -40, 150),
    ),
}
FAKE_DISCLOSURES = {
    # 최신순. FAKE_TODAY(2026-11-30) 기준 며칠 전인지가 판정에 쓰입니다.
    "00900001": [
        Disclosure("단일판매ㆍ공급계약체결", "20261120", DART_VIEW_URL.format(rcept_no="20261120000001")),  # 10일 전
        Disclosure("[거래소]투자주의종목지정", "20261110", DART_VIEW_URL.format(rcept_no="20261110800001")),
        Disclosure(
            "[기재정정]주요사항보고서(전환사채권발행결정)", "20261105", DART_VIEW_URL.format(rcept_no="20261105000001")
        ),  # 정정 공시 → 자금 조달 건수에서 빠져야 함
        Disclosure("주요사항보고서(전환사채권발행결정)", "20261103", DART_VIEW_URL.format(rcept_no="20261103000001")),
        Disclosure("유상증자결정", "20261015", DART_VIEW_URL.format(rcept_no="20261015000001")),
        Disclosure("회사합병결정", "20260514", DART_VIEW_URL.format(rcept_no="20260514000001")),  # 200일 전
        Disclosure("타법인주식및출자증권취득결정", "20251015", DART_VIEW_URL.format(rcept_no="20251015000001")),  # 1년 넘음
    ],
    "00900002": [],  # 공시 없는 회사 → "관련 공시 없음" 신호 확인용
}

FAKE_TODAY = date(2026, 11, 30)  # 가짜 데이터의 '오늘'. 실제 날짜를 쓰면 시간이 지나 테스트 결과가 바뀝니다


def _fake_trading_days(count: int) -> list[date]:
    """FAKE_TODAY 전날부터 거꾸로 평일만 count개 (공휴일은 무시). 시세는 전일 종가 기준이라 오늘은 뺍니다."""
    days, d = [], FAKE_TODAY
    while len(days) < count:
        d -= timedelta(days=1)
        if d.weekday() < 5:
            days.append(d)
    return list(reversed(days))


def _fake_series(closes: list[float], surge: range = range(0), shares: float = 0, busy: range = range(0)) -> list[Price]:
    """surge 구간은 거래량 50만, busy 구간은 40만, 나머지는 10만. shares를 주면 시가총액 = 종가 × 주식 수."""
    days = _fake_trading_days(len(closes))
    out, prev = [], closes[0]
    for i, (d, close) in enumerate(zip(days, closes)):
        volume = 500_000 if i in surge else 400_000 if i in busy else 100_000
        out.append(Price(d, prev, max(prev, close) * 1.01, min(prev, close) * 0.99, close, volume, close * shares))
        prev = close
    return out


# 한빛전자 60거래일: 40일 보합(10,000) → 5일 급등(13,500, 시작 전날 대비 +35%) → 15일 완만한 하락(12,000)
# 마지막 5거래일 등락률 = 12,000 / 12,500 - 1 = -4.0%  (테스트 기대값의 근거)
# 시가총액 2,400억(2천만 주): 소형주지만 최근 5일 거래량은 평소와 같아 거래 이상 신호는 없음
_HANBIT = [10_000.0] * 40 + [10_500.0, 11_200.0, 12_000.0, 12_800.0, 13_500.0] + [13_500.0 - 100 * k for k in range(1, 16)]
FAKE_PRICES = {
    "900001": _fake_series(_HANBIT, surge=range(40, 45), shares=20_000_000),
    # 푸른바이오: 보합(급등 없음), 시가총액 500억(1천만 주), 최근 5일 거래량이 그 전의 4배 → 소형주 거래 이상
    "900002": _fake_series([5_000.0] * 60, shares=10_000_000, busy=range(55, 60)),
}

# 임원·주요주주 소유 보고 (최신순). 한빛전자는 급등 시작(2026-11-02) 나흘 뒤 대표이사 지분 감소 → 급등 전후 내부자 매도
FAKE_INSIDER = {
    "00900001": [
        InsiderReport("20261106", "대표이사", -50_000, DART_VIEW_URL.format(rcept_no="20261106000009"), -0.25),
        InsiderReport("20260302", "이사", 10_000, DART_VIEW_URL.format(rcept_no="20260302000009")),  # 증가·90일 밖
    ],
}


# ---- 판단 훈련용 가짜 사례 3개. 실전 체크의 가짜 회사와 겹치지 않게 따로 둡니다. ----
def _weekdays_around(event: date, before: int, after: int) -> list[date]:
    days, d = [], event
    while len(days) < before:
        d -= timedelta(days=1)
        if d.weekday() < 5:
            days.append(d)
    days = list(reversed(days)) + [event]
    d = event
    while len(days) < before + 1 + after:
        d += timedelta(days=1)
        if d.weekday() < 5:
            days.append(d)
    return days


def _quiz_series(
    event: date, before: list[float], d0: float, after: list[float], volumes: list[float], shares: float = 10_000_000
) -> list[Price]:
    days = _weekdays_around(event, len(before), len(after))
    closes = before + [d0] + after
    out, prev = [], closes[0]
    for d, close, vol in zip(days, closes, volumes):
        out.append(Price(d, prev, max(prev, close) * 1.01, min(prev, close) * 0.99, close, vol, close * shares))
        prev = close
    return out


def _linear(start: float, end: float, n: int) -> list[float]:
    return [round(start + (end - start) * (k + 1) / n, 2) for k in range(n)]


QUIZ_CALM_DAYS = 25  # 공시 직전 이 기간은 등락 없이 둡니다 (아래 _wavy 설명)


def _wavy(base: float, n: int, amp: float, phase: float = 0.0) -> list[float]:
    """공시 전 n거래일 동안 base 근처를 오르내리다 직전 25거래일은 base로 멈추는 가짜 종가.

    왜 넣나: 1년 내내 같은 값이면 Mock 미리보기 차트가 평평한 줄로만 보여 그래프가 안 온 것처럼 보입니다.
    왜 사인파인가: 난수와 달리 늘 같은 값이 나와 테스트 결과가 바뀌지 않습니다.
    직전 25거래일을 base로 두는 이유: 20일 평균·대응 지점·D-1 종가(=지수 100)가 예전과 같게 유지됩니다.
    amp는 0.07 이하로 둡니다. 1년 고점/저점 비율이 1.2를 넘으면 52주 위치 신호가 새로 생깁니다.
    """
    moving = n - QUIZ_CALM_DAYS
    out = []
    for i in range(n):
        fade = min(1.0, max(0, moving - i) / 20)  # 멈추기 전 20거래일 동안 서서히 base로 돌아옴
        wave = 0.6 * math.sin(2 * math.pi * i / 47 + phase) + 0.4 * math.sin(2 * math.pi * i / 13 + 2 * phase)
        out.append(round(base * (1 + amp * fade * wave)))
    return out


def _wavy_volume(base: float, n: int) -> list[float]:
    """거래량도 ±30% 안에서 오르내리게 합니다. 직전 25거래일은 base 그대로."""
    return [base if i >= n - QUIZ_CALM_DAYS else round(base * (1 + 0.3 * math.sin(2 * math.pi * i / 9))) for i in range(n)]


# A 가온테크: 공급계약 뒤 20거래일 +25% → 정답 상승
_A_EVENT = date(2023, 3, 15)
_A_BEFORE = _wavy(1000.0, 260, 0.06)
_A = _quiz_series(_A_EVENT, _A_BEFORE, 1000.0, _linear(1000, 1250, 20) + [1250.0] * 10, _wavy_volume(100_000.0, 260) + [100_000.0] * 31)
# B 누리소재: 공시 2~3주 전 급등(+40%)과 직전 거래량 급증 뒤 전환사채 발행 → 20거래일 -20% → 정답 하락
_B_EVENT = date(2023, 6, 14)
_B_BEFORE = _wavy(2000.0, 245 + QUIZ_CALM_DAYS, 0.05, phase=1.0)[:245] + [2160.0, 2340.0, 2520.0, 2680.0, 2800.0] + [2800.0] * 10
_B_VOL = [100_000.0] * 245 + [500_000.0] * 5 + [100_000.0] * 5 + [450_000.0] * 5 + [100_000.0] * 31
_B = _quiz_series(_B_EVENT, _B_BEFORE, 2800.0, _linear(2800, 2240, 20) + [2240.0] * 10, _B_VOL)
# C 다솜푸드: 잠정 실적(매출 +2%, 영업이익 -3%) 뒤 ±3% 안에서 움직임 → 정답 보합
_C_EVENT = date(2023, 9, 13)
_C_AFTER = [3030.0, 2990.0, 3050.0, 2980.0, 3020.0] * 3 + [3010.0, 2970.0, 3040.0, 3000.0, 3060.0] + [3060.0] * 10
_C = _quiz_series(_C_EVENT, _wavy(3000.0, 260, 0.05, phase=2.0), 3000.0, _C_AFTER, _wavy_volume(100_000.0, 260) + [100_000.0] * 31)

FAKE_QUIZ_HITS = [
    DisclosureHit("00900101", "900101", "가온테크", "단일판매ㆍ공급계약체결", "20230315", "20230315000101",
                  DART_VIEW_URL.format(rcept_no="20230315000101")),
    DisclosureHit("00900102", "900102", "누리소재", "주요사항보고서(전환사채권발행결정)", "20230614", "20230614000102",
                  DART_VIEW_URL.format(rcept_no="20230614000102")),
    DisclosureHit("00900103", "900103", "다솜푸드", "연결재무제표기준영업(잠정)실적(공정공시)", "20230913", "20230913000103",
                  DART_VIEW_URL.format(rcept_no="20230913000103")),
]
FAKE_PRICES.update({"900101": _A, "900102": _B, "900103": _C})

# 공시 원문(글자만 뽑은 것)과 주요사항 API 응답의 가짜 값. 실제 양식을 줄여 흉내 냅니다.
FAKE_DOCUMENTS = {
    "20230315000101": (
        "가온테크/단일판매ㆍ공급계약체결 단일판매ㆍ공급계약체결 1. 판매ㆍ공급계약 내용 제조장비 공급 2. 계약내역 "
        "조건부 계약여부 미해당 확정 계약금액 35,000,000,000 조건부 계약금액 - 계약금액 총액(원) 35,000,000,000 "
        "최근 매출액(원) 100,000,000,000 매출액 대비(%) 35.0 3. 계약상대방 가상상사 5. 계약기간 시작일 2023-03-15 "
        "종료일 2025-03-14 8. 계약(수주)일자 2023-03-15"
    ),
    "20230913000103": (
        "다솜푸드/연결재무제표기준영업(잠정)실적(공정공시) 1. 연결실적내용 단위 : 백만원, % 구분 당기실적 전기실적 "
        "전기대비증감율(%) 전년동기실적 전년동기대비증감율(%) ('23.2Q) ('23.1Q) ('22.2Q) "
        "매출액 당해실적 51,000 50,000 2.0 50,000 2.0 누계실적 101,000 50,000 - 99,000 2.0 "
        "영업이익 당해실적 4,850 5,000 -3.0 5,000 -3.0 누계실적 9,850 5,000 - 9,900 -0.5 "
        "법인세비용차감전계속사업이익 당해실적 4,000 3,800 5.3 3,900 2.6 누계실적 7,800 3,800 - 7,600 2.6 "
        "당기순이익 당해실적 3,000 2,800 7.1 2,900 3.4 누계실적 5,800 2,800 - 5,700 1.8"
    ),
}
FAKE_MAJOR = {
    # 누리소재 전환사채: 발행 33.6억(시가총액 280억의 12%), 전환 시 주식 +15%, 전환가 2,240원(D-1 종가 2,800원의 -20%), 채무상환 80%
    ("cvbdIsDecsn", "20230614000102"): {
        "bd_fta": "3,360,000,000", "cvisstk_tisstk_vs": "15.00", "cv_prc": "2,240", "bdis_mthn": "사모",
        "bd_intr_ex": "0.0", "bd_intr_sf": "3.0", "fdpp_fclt": "-", "fdpp_bsninh": "-", "fdpp_op": "672,000,000",
        "fdpp_dtrp": "2,688,000,000", "fdpp_ocsa": "-", "fdpp_etc": "-",
    },
}


class FakeDartProvider:
    async def list_corps(self) -> list[Corp]:
        return list(FAKE_CORPS)

    async def financial(self, corp_code: str, year: int, report: str) -> Optional[Financial]:
        return FAKE_FINANCIALS.get((corp_code, year, report))

    async def recent_disclosures(self, corp_code: str, days: int) -> list[Disclosure]:
        since = (FAKE_TODAY - timedelta(days=days)).strftime("%Y%m%d")
        return [d for d in FAKE_DISCLOSURES.get(corp_code, []) if d.date >= since]

    async def daily_prices(self, stock_code: str, start: date, end: date) -> list[Price]:
        return [p for p in FAKE_PRICES.get(stock_code, []) if start <= p.day <= end]

    async def quiz_candidates(self) -> list[DisclosureHit]:
        return list(FAKE_QUIZ_HITS)  # 순서 고정: 테스트에서 늘 같은 문제가 같은 순서로 나옴

    async def disclosure_text(self, rcept_no: str) -> Optional[str]:
        return FAKE_DOCUMENTS.get(rcept_no)

    async def major_report(self, api: str, corp_code: str, yyyymmdd: str, rcept_no: str) -> Optional[dict]:
        return FAKE_MAJOR.get((api, rcept_no))

    async def insider_reports(self, corp_code: str) -> list[InsiderReport]:
        return list(FAKE_INSIDER.get(corp_code, []))

    def today(self) -> date:
        return FAKE_TODAY


# ---------------- 실제 구현 (DART OpenAPI) ----------------
def _to_number(raw: Optional[str]) -> Optional[float]:
    if raw is None:
        return None
    cleaned = raw.replace(",", "").strip()
    if cleaned in ("", "-"):
        return None
    try:
        return float(cleaned)
    except ValueError:
        return None


def _plain_text(raw: bytes) -> str:
    """공시 원문 XML → 태그와 줄바꿈 표시를 지우고 공백을 하나로 줄인 글자. 오래된 공시는 EUC-KR일 수 있습니다."""
    for encoding in ("utf-8", "euc-kr"):
        try:
            text = raw.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    else:
        text = raw.decode("utf-8", errors="ignore")
    text = re.sub(r"<[^>]+>", " ", text.replace("&cr;", " "))
    return re.sub(r"\s+", " ", text)


# 금융위원회_주식시세정보 V2 (2026-12 실제 호출로 확인). 예전 주소(/service/GetStockSecuritiesInfoService/getStockPriceInfo)는
# 새로 발급한 키를 "등록되지 않은 서비스키"(403)로 거부하므로, 활용신청 페이지에 나온 V2 주소와 V2 기능 이름을 씁니다.
PRICE_URL = "https://apis.data.go.kr/1160100/GetStockSecuritiesInfoService_V2/getStockPriceInfo_V2"


class DartProvider:
    """실제 공개 자료 조회: DART OpenAPI(공시·재무) + 금융위원회 주식시세정보(공공데이터포털)."""

    def __init__(self, api_key: str, data_go_kr_key: str = "", timeout: float = 15.0) -> None:
        if not api_key:
            raise RuntimeError("DART_API_KEY가 비어 있습니다. backend/.env에 직접 입력해 주세요.")
        self._key = api_key
        self._price_key = data_go_kr_key
        self._timeout = timeout

    async def daily_prices(self, stock_code: str, start: date, end: date) -> list[Price]:
        if not self._price_key:
            return []  # 시세 키가 없으면 차트·주가 대조만 빠지고 나머지 판정은 그대로 동작
        # 키는 '디코딩(Decoding)' 모양이어야 합니다 (httpx가 주소용 인코딩을 함). 인코딩 키는 data_go_kr_key가 풀어 줍니다.
        # 1년 넘는 기간은 한 페이지(500건)를 넘을 수 있어 전체 건수만큼 페이지를 넘겨 받습니다.
        rows: list[dict] = []
        async with httpx.AsyncClient(timeout=self._timeout) as client:
            for page in range(1, 6):
                r = await client.get(
                    PRICE_URL,
                    params={
                        "serviceKey": self._price_key,
                        "resultType": "json",
                        "numOfRows": "500",
                        "pageNo": str(page),
                        "likeSrtnCd": stock_code,
                        "beginBasDt": start.strftime("%Y%m%d"),
                        "endBasDt": end.strftime("%Y%m%d"),
                    },
                )
                r.raise_for_status()
                body = r.json().get("response", {}).get("body", {})
                items = body.get("items", {}) or {}
                rows += items.get("item", []) if isinstance(items, dict) else []
                if page * 500 >= int(body.get("totalCount") or 0):
                    break
        prices = []
        for row in rows:
            if row.get("srtnCd") != stock_code:  # likeSrtnCd는 '포함' 검색이라 정확히 같은 코드만 남김
                continue
            day = date(int(row["basDt"][:4]), int(row["basDt"][4:6]), int(row["basDt"][6:]))
            nums = [_to_number(row.get(k)) for k in ("mkp", "hipr", "lopr", "clpr", "trqu")]
            if None not in nums:
                prices.append(Price(day, *nums, _to_number(row.get("mrktTotAmt")) or 0.0))
        return sorted(prices, key=lambda p: p.day)

    async def quiz_candidates(self) -> list[DisclosureHit]:
        """판단 훈련 후보: 2021-02 ~ 오늘 2개월 전 사이 임의의 3개월 구간에서 주요사항(B) 또는 거래소(I) 공시 한 페이지.
        회사를 정하지 않은 공시 검색은 기간이 3개월로 제한되어 구간을 3개월로 잡습니다.
        시세 API가 2020-01부터라, 공시 전 1년 차트를 채우려면 2021년 이후 공시만 씁니다."""
        rng = random.Random()
        first, last = date(2021, 5, 1), date.today() - timedelta(days=60)
        win_end = first + timedelta(days=rng.randrange(max(1, (last - first).days)))
        params = {
            "bgn_de": (win_end - timedelta(days=89)).strftime("%Y%m%d"),
            "end_de": win_end.strftime("%Y%m%d"),
            "pblntf_ty": rng.choice(("B", "I")),
            "page_count": "100",
        }
        data = (await self._get("list.json", page_no="1", **params)).json()
        if data.get("status") != "000":
            return []
        pages = int(data.get("total_page") or 1)
        if pages > 1:
            data = (await self._get("list.json", page_no=str(rng.randint(1, pages)), **params)).json()
        hits = [
            DisclosureHit(
                item["corp_code"], item["stock_code"].strip(), item["corp_name"].strip(), item["report_nm"].strip(),
                item["rcept_dt"], item["rcept_no"], DART_VIEW_URL.format(rcept_no=item["rcept_no"]),
            )
            for item in data.get("list", [])
            if item.get("corp_cls") in ("Y", "K") and (item.get("stock_code") or "").strip()  # 코스피·코스닥 상장사만
        ]
        rng.shuffle(hits)
        return hits

    async def disclosure_text(self, rcept_no: str) -> Optional[str]:
        """공시 원문(document.xml, zip 안의 XML)을 받아 태그를 지운 글자만 돌려줍니다. 원문 자체는 화면에 보내지 않고
        rules.py가 정해진 숫자만 뽑습니다 (원문에 회사명·주소 등이 있어서)."""
        r = await self._get("document.xml", rcept_no=rcept_no)
        try:
            with zipfile.ZipFile(io.BytesIO(r.content)) as zf:
                texts = [_plain_text(zf.read(name)) for name in zf.namelist()]
        except zipfile.BadZipFile:  # 오류 응답은 zip이 아니라 XML로 옴 (예: 014 파일 없음, 020 요청 제한 초과)
            code = re.search(rb"<status>(\d+)</status>", r.content)
            logger.warning("stock-check: 공시 원문 없음 (DART 상태 %s)", code.group(1).decode() if code else "알 수 없음")
            if code and code.group(1) == b"020":  # 호출 한도 초과는 '숫자 없음'이 아니라 잠깐의 실패로 처리
                raise RuntimeError("DART 요청 제한 초과")
            return None
        return " ".join(texts)

    async def major_report(self, api: str, corp_code: str, yyyymmdd: str, rcept_no: str) -> Optional[dict]:
        """주요사항보고서 항목별 API (cvbdIsDecsn 전환사채, piicDecsn 유상증자). 같은 날 여러 건이면 접수번호로 고릅니다.
        나중에 정정 공시가 나오면 이 API는 정정된 최종본만 돌려줘서 원래 접수번호로는 찾을 수 없습니다(2026-12-03 확인).
        그때는 공시일부터 180일 안에 같은 종류가 딱 1건일 때만 그 정정본을 쓰고 "_corrected" 표시를 붙입니다."""
        data = (await self._get(f"{api}.json", corp_code=corp_code, bgn_de=yyyymmdd, end_de=yyyymmdd)).json()
        row = next((r for r in data.get("list", []) if r.get("rcept_no") == rcept_no), None)
        if row is not None:
            return row
        day = date(int(yyyymmdd[:4]), int(yyyymmdd[4:6]), int(yyyymmdd[6:]))
        wide = (
            await self._get(f"{api}.json", corp_code=corp_code, bgn_de=yyyymmdd, end_de=(day + timedelta(days=180)).strftime("%Y%m%d"))
        ).json()
        later = [r for r in wide.get("list", []) if r.get("rcept_no", "") > rcept_no]
        return {**later[0], "_corrected": True} if len(later) == 1 else None

    async def insider_reports(self, corp_code: str) -> list[InsiderReport]:
        """임원ㆍ주요주주 소유보고(elestock). 기간 조건이 없어 회사의 전체 이력이 오므로 거르기는 rules.py가 합니다.

        증감 수(sp_stock_lmp_irds_cnt)는 감소가 '-1,355'처럼 쉼표 붙은 음수 글자로 옵니다
        (2026-12-14 삼성전자·카카오·에코프로 실제 응답으로 확인, 설계서 §16-9).
        지분율 증감(sp_stock_lmp_irds_rate)은 회사 전체 대비 %p라, 대기업 임원의 소량 매도를 거르는 데 씁니다.
        """
        data = (await self._get("elestock.json", corp_code=corp_code)).json()
        if data.get("status") != "000":  # 013 = 보고 없음
            return []
        out = []
        for row in data.get("list", []):
            change = _to_number(row.get("sp_stock_lmp_irds_cnt"))
            if change is None:
                continue
            role = (row.get("isu_exctv_ofcps") or row.get("isu_main_shrholdr") or "").strip() or "임원·주요주주"
            out.append(
                InsiderReport(
                    (row.get("rcept_dt") or "").replace("-", ""), role, change,
                    DART_VIEW_URL.format(rcept_no=row.get("rcept_no", "")),
                    _to_number(row.get("sp_stock_lmp_irds_rate")),
                )
            )
        return sorted(out, key=lambda r: r.date, reverse=True)

    def today(self) -> date:
        return date.today()

    async def _get(self, path: str, **params) -> httpx.Response:
        async with httpx.AsyncClient(timeout=self._timeout) as client:
            r = await client.get(f"{DART_BASE}/{path}", params={"crtfc_key": self._key, **params})
            r.raise_for_status()
            return r

    async def list_corps(self) -> list[Corp]:
        # 전체 회사 목록은 zip 안의 XML 하나로 옵니다. 종목코드가 있는 회사(상장사)만 남깁니다.
        r = await self._get("corpCode.xml")
        with zipfile.ZipFile(io.BytesIO(r.content)) as zf:
            root = ElementTree.fromstring(zf.read(zf.namelist()[0]))
        corps = []
        for item in root.iter("list"):
            stock_code = (item.findtext("stock_code") or "").strip()
            if stock_code:
                corps.append(Corp(item.findtext("corp_code").strip(), stock_code, item.findtext("corp_name").strip()))
        return corps

    async def financial(self, corp_code: str, year: int, report: str) -> Optional[Financial]:
        r = await self._get(
            "fnlttSinglAcnt.json", corp_code=corp_code, bsns_year=str(year), reprt_code=REPORT_CODES[report]
        )
        data = r.json()
        if data.get("status") != "000":  # 013 = 자료 없음
            return None
        rows = data.get("list", [])
        # 연결재무제표(CFS)를 우선하고, 없으면 별도(OFS)를 씁니다. 자회사 실적이 합쳐진 숫자가 보통 기사·리포트 기준이기 때문.
        for fs_div, basis in (("CFS", "연결"), ("OFS", "별도")):
            picked = [row for row in rows if row.get("fs_div") == fs_div]
            if not picked:
                continue
            metrics = {}
            for metric, prefixes in METRIC_PREFIXES.items():
                row = next((x for x in picked if x.get("account_nm", "").replace(" ", "").startswith(prefixes)), None)
                if row is None:
                    continue
                cur, prior = _to_number(row.get("thstrm_amount")), _to_number(row.get("frmtrm_amount"))
                # 연간 보고서에는 누적 필드가 없으므로 이번 값 = 누적 값
                cur_cum = _to_number(row.get("thstrm_add_amount")) if report != "연간" else cur
                prior_cum = _to_number(row.get("frmtrm_add_amount")) if report != "연간" else prior
                metrics[metric] = MetricValue(cur, cur_cum, prior, prior_cum)
            return Financial(year, report, metrics, basis, DART_VIEW_URL.format(rcept_no=picked[0]["rcept_no"]))
        return None

    async def recent_disclosures(self, corp_code: str, days: int) -> list[Disclosure]:
        end = date.today()
        found: list[Disclosure] = []
        for kind in DISCLOSURE_TYPES:
            for page in range(1, DISCLOSURE_MAX_PAGES + 1):
                r = await self._get(
                    "list.json",
                    corp_code=corp_code,
                    pblntf_ty=kind,
                    bgn_de=(end - timedelta(days=days)).strftime("%Y%m%d"),
                    end_de=end.strftime("%Y%m%d"),
                    page_no=str(page),
                    page_count="100",
                )
                data = r.json()
                if data.get("status") != "000":  # 013 = 해당 유형 공시 없음
                    break
                found += [
                    Disclosure(item["report_nm"].strip(), item["rcept_dt"], DART_VIEW_URL.format(rcept_no=item["rcept_no"]))
                    for item in data.get("list", [])
                ]
                if page >= int(data.get("total_page") or 1):
                    break
        return sorted(found, key=lambda d: d.date, reverse=True)  # 최신순 (유형별로 받았으므로 다시 정렬)


def get_provider(settings) -> DataProvider:
    if settings.EXTERNAL_DATA_MOCK_MODE:
        return FakeDartProvider()
    return DartProvider(settings.DART_API_KEY, data_go_kr_key(settings))
