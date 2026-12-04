"""판정 규칙 (원칙 1: 판정은 코드와 공개 자료가 한다).

AI가 아니라 이 파일의 함수들이 등급과 위험 신호를 정합니다. 그래서 같은 입력이면 항상 같은 판정이 나오고,
테스트로 규칙 하나하나를 확인할 수 있습니다. 기준값(허용 오차, 사기 문구)은 임시 기본값이라 운영하며 조정합니다.
"""

import math
import re
from datetime import date
from typing import Optional

from .schema import Grade, RiskSignal

# "일치"로 인정할 오차: 단위를 맞춘 뒤 5% 이내 (사람이 나중에 조정)
MATCH_TOLERANCE = 0.05

# 사기·과장 문구 목록. 공백을 지운 글에서 찾으므로 띄어쓰기 차이에 강합니다.
SCAM_PHRASES = (
    "확정수익",
    "원금보장",
    "지금안사면",
    "세력매집",
    "100%상승",
    "무조건오른",
    "작전주",
    "급등임박",
    "손실없",
    "몰빵",
)

_UNIT = {"조": 10**12, "억": 10**8, "만": 10**4}
_AMOUNT_RE = re.compile(r"(\d[\d,]*(?:\.\d+)?)\s*(조|억|만)?")


def parse_amount_krw(text: Optional[str]) -> Optional[float]:
    """"1조 2,000억", "5,000억", "1.2조" 같은 표현을 원 단위 숫자로 바꿉니다. 못 읽으면 None."""
    if not text:
        return None
    total = 0.0
    found = False
    for number, unit in _AMOUNT_RE.findall(text):
        found = True
        total += float(number.replace(",", "")) * _UNIT.get(unit, 1)
    return total if found else None


def format_krw(amount: float) -> str:
    """원 단위 숫자를 사람이 읽기 쉬운 "1조 2,000억 원" 형태로 바꿉니다. 적자(음수)는 앞에 -를 붙입니다."""
    if amount < 0:
        return "-" + format_krw(-amount)
    jo, rest = divmod(round(amount), 10**12)
    eok = rest // 10**8
    parts = []
    if jo:
        parts.append(f"{jo:,}조")
    if eok or not jo:
        parts.append(f"{eok:,}억")
    return " ".join(parts) + " 원"


def grade_financial(claimed: float, actual: float, year_stated: bool) -> Grade:
    """실적 주장 판정.

    - 오차 5% 이내 + 연도를 밝힘 → 일치
    - 오차 5% 이내지만 연도를 안 밝힘 → 맥락 누락 (어느 해 숫자인지 빠져 오해 여지가 있음)
    - 그 밖 → 불일치
    """
    if actual == 0:
        return "일치" if claimed == 0 and year_stated else "불일치"
    close = abs(claimed - actual) / abs(actual) <= MATCH_TOLERANCE
    if not close:
        return "불일치"
    return "일치" if year_stated else "맥락 누락"


# ---------- 분기·반기 실적 ----------
GROWTH_TOLERANCE_PCT = 5.0  # 증감률 주장 허용 오차: 5%p

# 보고서가 확실히 나와 있는 날 = 법정 제출 기한 다음 날 (사업보고서 90일, 분기·반기 45일).
# 기한 전에 내는 회사도 많지만, '아직 안 나온 보고서'를 찾다가 자료 없음으로 오판하지 않도록 보수적으로 잡습니다.
_REPORT_READY = {"1분기": (5, 16), "반기": (8, 15), "3분기": (11, 15)}

# 주장 속 기간 → (보고서, 어떤 값과 대조하나). "3개월"은 그 분기만, "누적"은 연초부터 그 분기 끝까지.
PERIOD_TO_REPORT = {
    "연간": ("연간", "연간"),
    "1분기": ("1분기", "3개월"),
    "2분기": ("반기", "3개월"),
    "상반기": ("반기", "누적"),
    "3분기": ("3분기", "3개월"),
}


def latest_report_year(report: str, today: date) -> int:
    """연도를 밝히지 않은 주장에 쓸 '가장 최근에 나온' 보고서의 사업연도."""
    if report == "연간":
        return today.year - 1 if today >= date(today.year, 4, 1) else today.year - 2
    month, day = _REPORT_READY[report]
    return today.year if today >= date(today.year, month, day) else today.year - 1


def latest_quarter(today: date) -> tuple[int, str]:
    """'이번 분기'처럼 흐린 주장에 쓸 가장 최근 분기: (사업연도, 주장 기간 값)."""
    for report, period in (("3분기", "3분기"), ("반기", "2분기"), ("1분기", "1분기")):
        month, day = _REPORT_READY[report]
        if today >= date(today.year, month, day):
            return today.year, period
    return today.year - 1, "3분기"  # 연초~5월 중순: 4분기 단독 공시가 없으므로 작년 3분기


def grade_turnaround(claim: str, prior: float, current: float, stated: bool) -> Grade:
    """흑자전환 = 전년 동기 적자(0 이하) → 이번 흑자, 적자전환은 반대. 맞으면 일치(기간을 흐리면 맥락 누락)."""
    happened = (prior <= 0 < current) if claim == "흑자전환" else (prior >= 0 > current)
    if not happened:
        return "불일치"
    return "일치" if stated else "맥락 누락"


def growth_pct(prior: float, current: float) -> Optional[float]:
    """전년 동기 대비 증감률 %. 전년이 0 이하(적자)면 비율이 의미가 없어 None."""
    if prior <= 0:
        return None
    return (current / prior - 1) * 100


def grade_growth(claimed_pct: float, actual_pct: float, stated: bool) -> Grade:
    if abs(claimed_pct - actual_pct) > GROWTH_TOLERANCE_PCT:
        return "불일치"
    return "일치" if stated else "맥락 누락"


# ---------- 공시 시점 · 자금 조달 ----------
RECENT_DISCLOSURE_DAYS = 90  # 이 안의 공시는 '최근 소식'. 90일~1년 사이는 오래된 호재일 수 있어 맥락 누락
FUNDING_WORDS = ("전환사채권발행결정", "신주인수권부사채권발행결정", "유상증자결정")


def grade_disclosure_age(days_ago: int) -> Grade:
    return "일치" if days_ago <= RECENT_DISCLOSURE_DAYS else "맥락 누락"


def is_correction(title: str) -> bool:
    """[기재정정]·[첨부정정] 등은 같은 결정을 고친 공시라, 건수를 셀 때 빼야 중복이 안 됩니다."""
    return title.startswith("[") and "정정" in title.split("]")[0]


def funding_titles(titles: list[str]) -> list[str]:
    """전환사채·신주인수권부사채 발행, 유상증자 결정 공시 (정정 공시 제외).
    '자기전환사채 취득'처럼 회사가 사들이는 공시는 주식 수를 늘리지 않으므로 FUNDING_WORDS와 겹치지 않게 골랐습니다."""
    squashed = [(t, re.sub(r"[\sㆍ·]", "", t)) for t in titles if not is_correction(t)]
    return [t for t, s in squashed if any(w in s for w in FUNDING_WORDS)]


# ---------- 주가 ----------
PRICE_TOLERANCE_PCT = 3.0  # 주가 주장 허용 오차: 등락률 차이 3%p 이내
DEFAULT_PERIOD_DAYS = 5  # 기간을 안 밝힌 주가 주장은 5거래일로 가정
SURGE_WINDOW = 5  # 급등: 5거래일 동안
SURGE_THRESHOLD_PCT = 30.0  # +30% 이상 오르면
SURGE_LOOKBACK = 20  # 최근 20거래일 안에서 찾음
WARNING_WORDS = ("투자주의", "투자경고", "투자위험")


def price_change_pct(closes: list[float], period_days: int) -> Optional[float]:
    """마지막 거래일 종가가 period_days 거래일 전 종가보다 몇 % 변했는지. 자료가 모자라면 None."""
    if period_days <= 0 or len(closes) <= period_days or closes[-1 - period_days] == 0:
        return None
    return (closes[-1] / closes[-1 - period_days] - 1) * 100


def grade_price(claimed_pct: float, actual_pct: float, period_stated: bool) -> Grade:
    """주가 주장 판정: 3%p 이내 + 기간 명시 → 일치, 기간 없음 → 맥락 누락, 그 밖 → 불일치."""
    if abs(claimed_pct - actual_pct) > PRICE_TOLERANCE_PCT:
        return "불일치"
    return "일치" if period_stated else "맥락 누락"


def find_surge_start(closes: list[float]) -> Optional[int]:
    """최근 20거래일 안에 '5거래일 +30% 이상' 구간이 있으면, 오르기 시작한 날의 위치(인덱스)를 돌려줍니다.

    i일 종가 → i+5일 종가가 +30% 이상인 첫 구간을 찾고, 그 구간 안에서 전날보다 처음 오른 날을 시작일로 봅니다.
    (구간 첫날이 보합일 수도 있어서 i+1을 그대로 쓰면 하루 일찍 표시됩니다.)
    구간의 끝(i+5)이 최근 20거래일 안에 들어오는 것만 봅니다.
    """
    first = max(0, len(closes) - SURGE_LOOKBACK - SURGE_WINDOW)
    for i in range(first, len(closes) - SURGE_WINDOW):
        if closes[i] and (closes[i + SURGE_WINDOW] / closes[i] - 1) * 100 >= SURGE_THRESHOLD_PCT:
            return next(j for j in range(i + 1, i + SURGE_WINDOW + 1) if closes[j] > closes[j - 1])
    return None


def market_warning_titles(titles: list[str]) -> list[str]:
    """공시 제목 중 시장경보(투자주의·경고·위험) 지정으로 보이는 것. 공식 API가 없어 제목으로 대신 판단합니다."""
    return [t for t in titles if any(w in t for w in WARNING_WORDS)]


def find_scam_phrases(text: str) -> list[str]:
    squashed = re.sub(r"\s+", "", text)
    return [p for p in SCAM_PHRASES if p in squashed]


def risk_signals(
    text: str,
    has_recent_disclosure: Optional[bool],
    surge_day: Optional[str] = None,
    warnings: Optional[list[str]] = None,
    funding: Optional[list[str]] = None,
) -> list[RiskSignal]:
    """위험 신호: 사기 문구, 관련 공시 없음, 급등, 시장경보, 자금 조달. has_recent_disclosure None은 '판단 못 함'."""
    signals: list[RiskSignal] = []
    phrases = find_scam_phrases(text)
    if phrases:
        signals.append(RiskSignal(code="scam_phrase", label=f"과장·사기성 문구: {', '.join(phrases)}"))
    if has_recent_disclosure is False:
        signals.append(RiskSignal(code="no_disclosure", label="최근 90일 동안 이 회사의 DART 주요사항·거래소 공시가 없습니다"))
    if surge_day:
        signals.append(
            RiskSignal(
                code="surge",
                label=f"급등: {surge_day}부터 {SURGE_WINDOW}거래일 동안 +{SURGE_THRESHOLD_PCT:.0f}% 이상 올랐습니다",
            )
        )
    if warnings:
        signals.append(RiskSignal(code="market_warning", label=f"시장경보 공시: {', '.join(warnings)}"))
    if funding:
        # 자금 조달 자체는 정상적인 경영 활동이라, 단정하지 않고 확인할 점만 알려 줍니다.
        signals.append(
            RiskSignal(
                code="funding",
                label=f"최근 1년 전환사채·유상증자 등 결정 공시 {len(funding)}건: "
                "자금 조달 자체가 나쁜 것은 아니지만, 급등 직후라면 새 주식이 시장에 풀릴 수 있는지 확인해 보세요",
            )
        )
    return signals


# 사람들이 흔히 쓰는 줄임말 → 정식 상장 이름. 정식 이름이 상장사 목록에 있을 때만 씁니다.
# (예: "하이닉스" 안의 "이닉스", "LG엔솔" 안의 "LG"처럼 다른 회사가 잘못 잡히던 문제, 2026-12-03)
STOCK_ALIASES = {
    "하이닉스": "SK하이닉스", "하닉": "SK하이닉스", "삼전": "삼성전자",
    "현대차": "현대자동차", "기아차": "기아", "엘지전자": "LG전자", "엘지화학": "LG화학",
    "LG엔솔": "LG에너지솔루션", "엘지엔솔": "LG에너지솔루션", "엔솔": "LG에너지솔루션",
    "LG디플": "LG디스플레이", "엘지디스플레이": "LG디스플레이", "한화에어로": "한화에어로스페이스",
    "네이버": "NAVER", "포스코홀딩스": "POSCO홀딩스", "포스코": "POSCO홀딩스", "삼바": "삼성바이오로직스",
    "SK이노": "SK이노베이션", "한전": "한국전력공사", "한국전력": "한국전력공사", "두산에너빌": "두산에너빌리티",
    "카뱅": "카카오뱅크", "SK텔레콤": "SK텔레콤", "SKT": "SK텔레콤", "삼성SDS": "삼성에스디에스",
    "현대중공업": "HD현대중공업", "한국조선해양": "HD한국조선해양", "JYP": "JYP Ent.", "SM엔터": "에스엠",
    "YG": "와이지엔터테인먼트", "YG엔터": "와이지엔터테인먼트", "에코프로BM": "에코프로비엠",
}
# 회사명 뒤에 붙어도 같은 회사로 보는 조사 (예: "삼성전자가", "하이닉스는")
_PARTICLES = {
    "은", "는", "이", "가", "을", "를", "의", "도", "만", "에", "와", "과", "로", "으로", "랑", "이랑",
    "에서", "까지", "부터", "에게", "한테", "께서", "처럼", "보다", "이나", "나", "주", "株",
    # 우선주 표기: DART 회사 목록에는 우선주가 따로 없어 같은 회사로 봅니다 (예: "삼성전자우" → 삼성전자)
    "우", "우B", "우선주",
}


def _whole_word(text: str, start: int, end: int) -> bool:
    """text[start:end]가 다른 단어의 일부가 아니라 독립된 이름인지.
    앞 글자가 한글·영문·숫자면 안 되고, 뒤에는 숫자·기호·공백이나 조사만 올 수 있습니다
    ("하이닉스" 안의 "이닉스", "LG엔솔" 안의 "LG"를 거르기 위해)."""
    if start > 0 and text[start - 1].isalnum():
        return False
    tail = re.match(r"[A-Za-z가-힣]*", text[end:]).group()
    return tail == "" or tail in _PARTICLES


def _find_word(text: str, name: str) -> bool:
    return any(_whole_word(text, m.start(), m.end()) for m in re.finditer(re.escape(name), text))


def _match_name(candidate: str, corps: dict[str, str]) -> Optional[str]:
    """AI가 뽑은 이름 하나 → 정식 회사명. 정확히 같음 → 줄임말 사전 → '영문 그룹명 + 이름'(예: 하이닉스 → SK하이닉스)이
    딱 하나일 때. 애매하면 None (틀린 종목으로 판정하는 것보다 '못 찾음'이 낫다)."""
    name = candidate.strip()
    if name in corps:
        return name
    alias = STOCK_ALIASES.get(name) or STOCK_ALIASES.get(name.upper())
    if alias in corps:
        return alias
    if len(name) >= 3:
        grouped = [c for c in corps if c.endswith(name) and re.fullmatch(r"[A-Z&]{2,4}", c[: -len(name)])]
        if len(grouped) == 1:
            return grouped[0]
    return None


def recognize_stock(text: str, ai_names: list[Optional[str]], corps: dict[str, str]) -> Optional[str]:
    """종목 인식: corps는 {회사명: 종목코드}. 찾은 회사명을 돌려줍니다.

    1순위로 AI가 뽑은 회사명을 정식 이름에 맞춰 보고(_match_name), 없으면 글 안에서 회사명·줄임말을 직접 찾습니다.
    글에서 찾을 때는 독립된 단어만 인정하고(_whole_word), 긴 이름부터 봅니다
    ("삼성전자우"와 "삼성전자"처럼 짧은 이름이 긴 이름 안에 들어 있는 경우를 피하려고).
    """
    for name in ai_names:
        if name:
            found = _match_name(name, corps)
            if found:
                return found
    names = [n for n in corps if len(n) >= 2] + [a for a, target in STOCK_ALIASES.items() if target in corps]
    for name in sorted(names, key=len, reverse=True):
        if _find_word(text, name):
            return name if name in corps else STOCK_ALIASES[name]
    return None


# ---------- 판단 훈련 ----------
QUIZ_HORIZON = 20  # 결과를 보는 기간: 판단 실행(D+1 시가) 뒤 20거래일
QUIZ_THRESHOLD_PCT = 10.0  # +10% 이상 상승, -10% 이하 하락, 그 사이 보합 (임시값)
QUIZ_BEFORE_DAYS = 260  # 문제 차트에 필요한 공시 전 거래일 수 (주봉 52주 = 약 260거래일)
VOLUME_SPIKE_RATIO = 3.0  # 직전 5일 평균 거래량이 그 전 55일 평균의 3배 이상이면 급증
MA_DAYS = 20

CHOICE_LABEL = {"up": "상승", "flat": "보합", "down": "하락"}
# 2026-12-03 이전(매수·관망·매도 질문)에 저장된 사례·답안을 읽을 때 새 값으로 바꿔 씁니다.
LEGACY_CHOICE = {"buy": "up", "hold": "flat", "sell": "down"}

# (제목 핵심어, 종류 이름, 일반적 의미). 의미 문구는 AI가 아니라 코드가 고정합니다 (설명이 사례마다 흔들리지 않게).
QUIZ_KINDS = (
    ("공급계약", "공급계약 체결", "회사가 큰 판매·공급 계약을 맺었다는 공시입니다. 매출이 늘 것이라는 기대가 생기지만, 계약 규모가 매출에 비해 얼마나 큰지와 실제로 이행되는지가 중요합니다."),
    ("유상증자결정", "유상증자", "새 주식을 발행해 돈을 모은다는 공시입니다. 주식 수가 늘어 기존 주주의 몫이 줄어들(희석) 수 있습니다."),
    ("전환사채권발행결정", "전환사채 발행", "나중에 주식으로 바꿀 수 있는 채권을 발행한다는 공시입니다. 주식으로 바뀌면 시장에 풀리는 물량이 늘 수 있습니다."),
    ("영업(잠정)실적", "잠정 실적 발표", "정식 보고서 전에 회사가 먼저 알리는 실적 추정치입니다. 시장 예상보다 좋은지 나쁜지에 따라 반응이 갈립니다."),
)


# 공시 숫자를 뽑을 수 있는 종류만 문제로 씁니다. 풍문 해명·투자주의/경고는 숫자가 없어 뺐습니다.
# 종류 이름 → 숫자를 가져오는 방법 (원문에서 뽑기 / 주요사항 API)
KIND_SOURCE = {"공급계약 체결": "supply", "유상증자": "rights", "전환사채 발행": "cb", "잠정 실적 발표": "earnings"}


def quiz_kind(title: str) -> Optional[tuple[str, str]]:
    """문제로 쓸 공시면 (종류 이름, 의미). 정정 공시는 원래 공시와 겹치므로 쓰지 않습니다.
    자회사 실적·계약 공시는 모회사 주가와 연결이 약해 쓰지 않습니다."""
    # '주권매매거래정지(단일판매공급계약)' 같은 거래정지 안내는 공시 내용이 아니라서 제외 (실제 자료 시험에서 발견)
    if is_correction(title) or "자회사" in title or "매매거래정지" in title:
        return None
    squashed = re.sub(r"[\sㆍ·]", "", title)
    for word, label, meaning in QUIZ_KINDS:
        if word in squashed:
            return label, meaning
    return None


def correct_choice(return_pct: float) -> str:
    if return_pct >= QUIZ_THRESHOLD_PCT:
        return "up"
    if return_pct <= -QUIZ_THRESHOLD_PCT:
        return "down"
    return "flat"


def quiz_path(entry: float, closes_after: list[float]) -> tuple[float, int, float, int]:
    """판단 실행 가격 대비 기간 중 최고·최저 종가 (%와 D+n). closes_after[0]이 D+1."""
    hi = max(range(len(closes_after)), key=lambda i: closes_after[i])
    lo = min(range(len(closes_after)), key=lambda i: closes_after[i])
    return (
        round((closes_after[hi] / entry - 1) * 100, 1), hi + 1,
        round((closes_after[lo] / entry - 1) * 100, 1), lo + 1,
    )


def quiz_facts(closes: list[float], volumes: list[float]) -> list[tuple[str, str]]:
    """문제를 낼 때(D-1까지) 차트에서 보이던 사실. 마지막 값이 D-1입니다.
    결과를 보기 전 정보만 쓰므로, '그때 무엇을 볼 수 있었나'를 알려 주는 근거가 됩니다."""
    facts: list[tuple[str, str]] = []
    n = len(closes)
    if n > 60 and closes[-61]:
        change = (closes[-1] / closes[-61] - 1) * 100
        facts.append(("change_60", f"공시 전 60거래일 동안 주가가 {change:+.1f}% 움직였습니다"))
    surge = find_surge_start(closes)
    if surge is not None:
        facts.append(("surge", f"공시 직전 D-{n - surge}부터 5거래일 동안 +{SURGE_THRESHOLD_PCT:.0f}% 이상 급등했습니다"))
    if len(volumes) >= 60:
        recent = sum(volumes[-5:]) / 5
        before = sum(volumes[-60:-5]) / 55
        if before and recent / before >= VOLUME_SPIKE_RATIO:
            facts.append(("volume_spike", f"공시 직전 5일 평균 거래량이 그 전보다 {recent / before:.1f}배 많았습니다"))
    if n >= MA_DAYS:
        ma = sum(closes[-MA_DAYS:]) / MA_DAYS
        gap = (closes[-1] / ma - 1) * 100
        where = "위" if gap >= 0 else "아래"
        facts.append(("ma20", f"공시 전날 종가가 20일 평균 가격보다 {abs(gap):.1f}% {where}에 있었습니다"))
    return facts


# ---------- 기술적 분석 해설 ----------
# 지표 계산과 신호 판정은 여기(코드)에서만 합니다. AI는 이 결과를 문장으로 풀기만 합니다 (원칙 1).
# 기준값은 흔히 쓰는 값으로 시작하는 임시값입니다.
RSI_DAYS = 14
RSI_HOT, RSI_COLD = 70.0, 30.0
BB_DAYS, BB_K = 20, 2.0
NEAR_52W_PCT = 5.0  # 52주 고점 대비 -5% 안쪽이면 고점 근처, 저점 대비 +5% 안쪽이면 저점 근처
MIN_52W_RANGE = 1.2  # 1년 고점/저점 비율이 이보다 작으면(거의 안 움직임) 고점·저점 위치를 따지지 않음
WICK_BODY_RATIO, WICK_RANGE_RATIO = 2.0, 0.5
STOP_LOSS_PCT = -7.0  # 진입가 대비 손실 제한선
TRAIL_PCT = -10.0  # 그때까지 최고 종가 대비 하락 기준

TONE_LABEL = {"up": "상승 쪽", "down": "하락·경계 쪽", "neutral": "중립"}


def moving_average(values: list[float], days: int) -> Optional[float]:
    return sum(values[-days:]) / days if len(values) >= days else None


def rsi(closes: list[float], days: int = RSI_DAYS) -> Optional[float]:
    """RSI(상대강도지수): 최근 오른 폭과 내린 폭의 비율을 0~100으로 나타냅니다.
    처음 14일은 단순 평균, 그 뒤로는 와일더(Wilder) 방식으로 부드럽게 이어 갑니다 (가장 널리 쓰는 계산법)."""
    if len(closes) < days + 1:
        return None
    changes = [b - a for a, b in zip(closes, closes[1:])]
    gain = sum(max(c, 0) for c in changes[:days]) / days
    loss = sum(max(-c, 0) for c in changes[:days]) / days
    for c in changes[days:]:
        gain = (gain * (days - 1) + max(c, 0)) / days
        loss = (loss * (days - 1) + max(-c, 0)) / days
    if loss == 0:
        return 100.0 if gain > 0 else 50.0  # 내린 날이 없으면 100, 아예 움직임이 없으면 중간값
    return 100 - 100 / (1 + gain / loss)


def bollinger(closes: list[float], days: int = BB_DAYS, k: float = BB_K) -> Optional[tuple[float, float, float]]:
    """(하단, 가운데, 상단). 가운데는 20일 평균, 위아래는 표준편차의 2배만큼 떨어진 선입니다."""
    if len(closes) < days:
        return None
    window = closes[-days:]
    mid = sum(window) / days
    std = (sum((c - mid) ** 2 for c in window) / days) ** 0.5
    return mid - k * std, mid, mid + k * std


def technical_signals(
    opens: list[float], highs: list[float], lows: list[float], closes: list[float]
) -> list[dict]:
    """공시 전날(D-1, 목록의 마지막)까지의 일봉으로 기술적 신호를 뽑습니다.
    각 신호: code, name, value(화면 표시용 값), tone(up/down/neutral, 코드 고정), label(풀어 쓴 한 줄)."""
    out: list[dict] = []

    def add(code: str, name: str, value: str, tone: str, label: str) -> None:
        out.append({"code": code, "name": name, "value": value, "tone": tone, "label": label})

    ma5, ma20, ma60 = (moving_average(closes, d) for d in (5, 20, 60))
    if ma60 is not None:
        if ma5 > ma20 > ma60:
            add("ma_align", "이동평균 배열", "정배열", "up",
                "5일·20일·60일 평균이 위에서부터 차례로 놓인 정배열이었습니다. 보통 오르는 추세로 봅니다.")
        elif ma5 < ma20 < ma60:
            add("ma_align", "이동평균 배열", "역배열", "down",
                "5일·20일·60일 평균이 아래에서부터 차례로 놓인 역배열이었습니다. 보통 내리는 추세로 봅니다.")
        else:
            add("ma_align", "이동평균 배열", "혼조", "neutral", "이동평균선들이 섞여 있어 뚜렷한 추세가 보이지 않았습니다.")

    value = rsi(closes)
    if value is not None:
        if value >= RSI_HOT:
            add("rsi", "RSI(14)", f"{value:.0f}", "down",
                f"RSI가 {value:.0f}로 과열 구간({RSI_HOT:.0f} 이상)이었습니다. 짧은 기간 많이 올라 쉬어 갈 수 있다고 봅니다.")
        elif value <= RSI_COLD:
            add("rsi", "RSI(14)", f"{value:.0f}", "up",
                f"RSI가 {value:.0f}로 침체 구간({RSI_COLD:.0f} 이하)이었습니다. 많이 내려 되돌림이 나올 수 있다고 봅니다.")
        else:
            add("rsi", "RSI(14)", f"{value:.0f}", "neutral", f"RSI가 {value:.0f}로 과열도 침체도 아니었습니다.")

    band = bollinger(closes)
    if band is not None:
        low_band, _, high_band = band
        if closes[-1] > high_band:
            add("bollinger", "볼린저 밴드", "상단 위", "down",
                "종가가 볼린저 밴드 상단 위에 있었습니다. 평소 움직임 범위를 벗어난 과열 경계로 봅니다.")
        elif closes[-1] < low_band:
            add("bollinger", "볼린저 밴드", "하단 아래", "up",
                "종가가 볼린저 밴드 하단 아래에 있었습니다. 평소보다 많이 내려 되돌림이 나올 수 있다고 봅니다.")

    year_high, year_low = max(highs[-250:]), min(lows[-250:])
    if year_low > 0 and year_high / year_low >= MIN_52W_RANGE:
        from_high = (closes[-1] / year_high - 1) * 100
        from_low = (closes[-1] / year_low - 1) * 100
        if from_high >= -NEAR_52W_PCT:
            add("high_52w", "52주 위치", f"고점 대비 {from_high:+.1f}%", "down",
                "1년 중 가장 높은 자리 근처였습니다. 예전에 산 사람들의 매도 물량이 나올 수 있는 자리로 봅니다.")
        elif from_low <= NEAR_52W_PCT:
            add("high_52w", "52주 위치", f"저점 대비 {from_low:+.1f}%", "neutral",
                "1년 중 가장 낮은 자리 근처였습니다. 싸 보이지만 내리는 추세가 이어지는 중일 수도 있습니다.")

    o, h, l, c = opens[-1], highs[-1], lows[-1], closes[-1]
    body, upper, lower, full = abs(c - o), h - max(o, c), min(o, c) - l, h - l
    # 윗꼬리가 몸통보다 충분히 길고, 하루 변동폭의 절반 이상이며, 아랫꼬리보다 길 때만 (꼬리만 짧게 있는 보합 캔들 제외)
    if full > 0 and upper >= WICK_BODY_RATIO * body and upper >= WICK_RANGE_RATIO * full and upper > lower:
        add("upper_wick", "D-1 캔들", "긴 윗꼬리", "down",
            "공시 전날 장중에 올랐다가 밀려 긴 윗꼬리를 남겼습니다. 위에서 파는 힘이 있었다고 봅니다.")
    return out


def _exit_pct(entry: float, close: float) -> float:
    return round((close / entry - 1) * 100, 1)


def checkpoints(entry: float, closes_before: list[float], d0_close: float, closes_after: list[float]) -> list[dict]:
    """공시 뒤(D+1~D+20) 대응 지점. 모두 종가 기준이며, 그날 종가에 나갔다면 수익률을 함께 계산합니다.
    closes_before의 마지막이 D-1, closes_after[0]이 D+1입니다."""
    out: list[dict] = []
    final = _exit_pct(entry, closes_after[-1])

    def add(code: str, name: str, day: Optional[int], label: str) -> None:
        pct = _exit_pct(entry, closes_after[day - 1]) if day else None
        out.append({"code": code, "name": name, "day": day, "exit_return_pct": pct, "label": label})

    # 20일선: D-1에 위였으면 처음 아래로, 아래였으면 처음 위로 넘어간 날. 평균은 그날까지의 20일로 매일 다시 계산
    series = closes_before + [d0_close]
    was_above = closes_before[-1] >= sum(closes_before[-MA_DAYS:]) / MA_DAYS
    cross = None
    for n, close in enumerate(closes_after, start=1):
        series.append(close)
        above = close >= sum(series[-MA_DAYS:]) / MA_DAYS
        if above != was_above:
            cross = n
            break
    name = "20일선 이탈" if was_above else "20일선 회복"
    if cross:
        pct = _exit_pct(entry, closes_after[cross - 1])
        where = "아래로 내려갔습니다" if was_above else "위로 올라섰습니다"
        add("ma20_cross", name, cross, f"D+{cross} 종가가 20일 평균 {where}. 그날 종가 기준 수익률은 {pct:+.1f}%였습니다.")
    else:
        where = "아래로 내려가지" if was_above else "위로 올라서지"
        add("ma20_cross", name, None, f"20거래일 안에 20일 평균 {where} 않았습니다.")

    stop = next((n for n, c in enumerate(closes_after, start=1) if _exit_pct(entry, c) <= STOP_LOSS_PCT), None)
    if stop:
        pct = _exit_pct(entry, closes_after[stop - 1])
        add("stop_loss", f"손실 제한 {STOP_LOSS_PCT:.0f}%", stop,
            f"D+{stop} 종가가 진입가 대비 {pct:+.1f}%로 손실 제한선에 닿았습니다. 끝까지 들고 있었다면 {final:+.1f}%였습니다.")
    else:
        add("stop_loss", f"손실 제한 {STOP_LOSS_PCT:.0f}%", None, f"20거래일 안에 진입가 대비 {STOP_LOSS_PCT:.0f}%에 닿지 않았습니다.")

    peak, trail = entry, None
    for n, close in enumerate(closes_after, start=1):
        peak = max(peak, close)
        if round((close / peak - 1) * 100, 1) <= TRAIL_PCT:  # 손실 제한선과 같이 소수 첫째 자리로 비교 (계산 오차 방지)
            trail = n
            break
    if trail:
        pct = _exit_pct(entry, closes_after[trail - 1])
        add("trailing", f"고점 대비 {TRAIL_PCT:.0f}%", trail,
            f"D+{trail} 종가가 그때까지 최고 가격보다 {abs(TRAIL_PCT):.0f}% 넘게 내려갔습니다. 그날 나갔다면 {pct:+.1f}%, "
            f"끝까지 들고 있었다면 {final:+.1f}%였습니다.")
    else:
        add("trailing", f"고점 대비 {TRAIL_PCT:.0f}%", None, f"20거래일 안에 최고 가격 대비 {abs(TRAIL_PCT):.0f}% 넘게 내려간 날이 없었습니다.")
    return out



# ---------- 공시 핵심 숫자 ----------
# 원문 글은 화면에 보내지 않고, 정해진 항목의 숫자만 뽑습니다 (원문에 회사명·주소·거래 상대방이 있어서).
# 문제 화면에는 비율·방향만(value), 원 단위 금액(amount)은 답한 뒤에만 보여 줍니다 (금액이 회사 규모를 드러내 힌트가 됨).
UNIT_WON = {"원": 1, "천원": 1_000, "백만원": 1_000_000, "억원": 100_000_000}
EARNING_METRICS = (("매출액", "매출액"), ("영업수익", "매출액"), ("영업이익", "영업이익"), ("당기순이익", "당기순이익"))
CHECK_TOLERANCE_PCT = 1.0  # 원문 증감률과 코드 계산이 이보다 많이 다르면 뽑기 오류로 보고 버림
FUND_KEYS = {
    "fdpp_fclt": "시설", "fdpp_bsninh": "영업양수", "fdpp_op": "운영", "fdpp_dtrp": "채무상환",
    "fdpp_ocsa": "타법인 증권 취득", "fdpp_etc": "기타",
}
_AMOUNT = re.compile(r"^-?[\d,]+$")  # 쉼표 숫자만 (증감 '+1,531', '(2.4%)', '4.84' 같은 칸과 구별)
_PCT = re.compile(r"^\(?([+-]?[\d,]*\.?\d+)%?\)?$")
_STATUS = ("흑자전환", "적자전환", "적자지속", "흑자지속", "적자확대", "적자축소")


def _num(raw: Optional[str]) -> Optional[float]:
    if raw is None:
        return None
    cleaned = raw.replace(",", "").strip()
    try:
        return float(cleaned)
    except ValueError:
        return None


def _change(now: float, before: float) -> tuple[Optional[float], Optional[str]]:
    """(증감률 %, 상태 글자). 비교 기간이 적자(0 이하)면 %는 의미가 없어 상태만 씁니다."""
    if before <= 0:
        if now > 0:
            return None, "흑자전환"
        return None, "적자지속"
    if now <= 0:
        return None, "적자전환"
    return round((now / before - 1) * 100, 1), None


def _row_amounts(tokens: list[str]) -> Optional[tuple[float, Optional[float], Optional[float], Optional[str]]]:
    """'당해실적' 행의 칸들 → (당기, 전기, 전년 동기, 원문 전년 대비 칸). 증감 칸 모양이 회사마다 달라
    (4.84 / -5.5% / +1,531 (+2.4%) / 적자전환) 금액 칸만 골라냅니다. 표준 5칸이면 위치로 바로 읽습니다."""
    if not tokens or not _AMOUNT.match(tokens[0]):
        return None
    now = _num(tokens[0])
    prev = _num(tokens[1]) if len(tokens) > 1 and _AMOUNT.match(tokens[1]) else None
    rest = tokens[2:]
    if len(rest) == 3:  # 표준 양식: 전기 증감 · 전년 동기 · 전년 증감
        year_ago = _num(rest[1]) if _AMOUNT.match(rest[1]) else None
        return now, prev, year_ago, rest[2]
    # 그 밖의 양식: '증감액 (증감률)'처럼 칸이 나뉜 경우. 괄호·%·부호(+)·소수·상태 글자가 아닌 금액 칸이 하나뿐이어야 함
    candidates = [
        i for i, t in enumerate(rest)
        if _AMOUNT.match(t) and not t.startswith("+") and not (i + 1 < len(rest) and rest[i + 1].startswith("("))
    ]
    if len(candidates) != 1:
        return None
    i = candidates[0]
    tail = " ".join(rest[i + 1 :])
    return now, prev, _num(rest[i]), tail or None


def _reported_pct(cell: Optional[str]) -> Optional[float]:
    """원문 증감률 칸에서 % 숫자를 읽습니다 (대조용). '+2,960 (+4.7%)'처럼 금액이 앞에 붙은 것도 괄호 안을 읽습니다."""
    if not cell:
        return None
    inside = re.search(r"\(([+-]?[\d.]+)%?\)", cell)  # '(+4.7%)'와 '(+3.6)' 둘 다 (괄호 안 %가 없는 양식도 있음)
    if inside:
        return float(inside.group(1))
    m = _PCT.match(cell.split()[0])
    return _num(m.group(1)) if m else None


def parse_earnings(text: str) -> Optional[dict]:
    """잠정 실적 원문 → {"basis", "metrics": {이름: {"now", "prev", "year_ago"}}} (원 단위).
    매출액(금융사는 영업수익)과 영업이익을 모두 뽑아야 성공입니다."""
    unit = re.search(r"단위\s*:\s*(백만원|천원|억원|원)", text)
    if not unit:
        return None
    scale = UNIT_WON[unit.group(1)]
    metrics: dict[str, dict] = {}
    for word, name in EARNING_METRICS:
        if name in metrics:
            continue
        m = re.search(word + r"\s*당해실적\s+(.*?)\s+누계실적", text)
        if not m:
            continue
        row = _row_amounts(m.group(1).split())
        if row is None:
            continue
        now, prev, year_ago, reported = row
        if year_ago is None:
            continue
        pct, _ = _change(now, year_ago)
        claimed = _reported_pct(reported)
        if pct is not None and claimed is not None and abs(pct - claimed) > CHECK_TOLERANCE_PCT:
            continue  # 칸을 잘못 읽었을 가능성 → 이 항목은 버림
        metrics[name] = {
            "now": now * scale,
            "prev": prev * scale if prev is not None else None,
            "year_ago": year_ago * scale,
        }
    if "매출액" not in metrics or "영업이익" not in metrics:
        return None
    basis = "연결" if "연결" in text[:400] else "별도"
    return {"basis": basis, "metrics": metrics}


def _change_text(now: float, before: Optional[float], label: str) -> Optional[str]:
    if before is None:
        return None
    pct, status = _change(now, before)
    return f"{label} {status}" if status else f"{label} {pct:+.1f}%"


def earnings_figures(parsed: dict) -> list[dict]:
    out = []
    for name in ("매출액", "영업이익", "당기순이익"):
        m = parsed["metrics"].get(name)
        if not m:
            continue
        parts = [_change_text(m["now"], m["year_ago"], "전년 동기 대비"), _change_text(m["now"], m["prev"], "직전 분기 대비")]
        out.append({
            "name": name,
            "value": " · ".join(p for p in parts if p),
            "basis": f"이번 분기, {parsed['basis']}",
            "amount": f"이번 분기 {format_krw(m['now'])} / 전년 동기 {format_krw(m['year_ago'])}",
        })
    sales, op = parsed["metrics"]["매출액"], parsed["metrics"]["영업이익"]
    if sales["now"] > 0 and sales["year_ago"] > 0:
        out.append({
            "name": "영업이익률",
            "value": f"{op['now'] / sales['now'] * 100:.1f}% (전년 동기 {op['year_ago'] / sales['year_ago'] * 100:.1f}%)",
            "basis": "영업이익 ÷ 매출액",
            "amount": "",
        })
    return out


def parse_supply(text: str) -> Optional[dict]:
    """공급계약 원문 → {"ratio", "amount", "sales", "months", "conditional"}. 매출 대비 %가 없으면(금액 유보) None."""
    amount = _num((re.search(r"계약금액\s*총액\s*\(원\)\s*([\d,]+)", text) or [None, None])[1])
    sales = _num((re.search(r"최근\s*매출액\s*\(원\)\s*([\d,]+)", text) or [None, None])[1])
    ratio = _num((re.search(r"매출액\s*대비\s*\(%\)\s*([\d.]+)", text) or [None, None])[1])
    if ratio is None and amount and sales:
        ratio = round(amount / sales * 100, 2)
    if ratio is None:
        return None
    period = re.search(r"시작일\s*(\d{4})-(\d{2})-(\d{2})\s*종료일\s*(\d{4})-(\d{2})-(\d{2})", text)
    months = None
    if period:
        y1, m1, d1, y2, m2, d2 = (int(x) for x in period.groups())
        months = max(1, round(((date(y2, m2, d2) - date(y1, m1, d1)).days + 1) / 30.44))
    conditional = re.search(r"조건부\s*계약여부\s*(해당|미해당)", text)
    return {
        "ratio": ratio, "amount": amount, "sales": sales, "months": months,
        "conditional": bool(conditional and conditional.group(1) == "해당"),
    }


def supply_figures(parsed: dict) -> list[dict]:
    amount = (
        f"계약금액 {format_krw(parsed['amount'])} / 최근 매출액 {format_krw(parsed['sales'])}"
        if parsed["amount"] and parsed["sales"] else ""
    )
    out = [{
        "name": "계약 규모",
        "value": f"최근 매출액 대비 {parsed['ratio']:.1f}%",
        "basis": "조건부 계약 포함" if parsed["conditional"] else "확정 계약",
        "amount": amount,
    }]
    if parsed["months"]:
        # 시작·종료 날짜는 공시 시점을 드러내므로 기간(개월)만 보여 줍니다 (원칙 4)
        out.append({"name": "계약 기간", "value": f"{parsed['months']}개월", "basis": "시작일~종료일", "amount": ""})
    return out


def _funds(row: dict) -> Optional[str]:
    """자금 목적별 금액 → '채무상환 80% · 운영 20%' (큰 순서)."""
    amounts = {label: _num(row.get(key)) or 0 for key, label in FUND_KEYS.items()}
    total = sum(amounts.values())
    if total <= 0:
        return None
    parts = sorted(((v / total * 100, k) for k, v in amounts.items() if v > 0), reverse=True)
    return " · ".join(f"{k} {pct:.0f}%" for pct, k in parts)


def _mark_corrected(row: dict, figures: list[dict]) -> list[dict]:
    """정정 공시 최종본으로 채운 값이면 첫 줄 기준에 표시합니다 (원래 공시 숫자와 다를 수 있어서)."""
    if row.get("_corrected") and figures:
        figures[0]["basis"] = (figures[0]["basis"] + " · " if figures[0]["basis"] else "") + "정정 공시 반영 값"
    return figures


def cb_figures(row: dict, d1_close: float, market_cap: float) -> Optional[list[dict]]:
    """전환사채 주요사항 API 응답 → 숫자. 전환 시 주식 비율이 없으면 None (핵심 숫자가 없음)."""
    ratio = _num(row.get("cvisstk_tisstk_vs"))
    if ratio is None:
        return None
    total = _num(row.get("bd_fta"))
    out = [{
        "name": "전환 시 늘어나는 주식",
        "value": f"발행주식의 {ratio:.1f}%",
        "basis": "모두 주식으로 바뀔 때",
        "amount": f"발행 총액 {format_krw(total)}" if total else "",
    }]
    if total and market_cap > 0:
        out.append({"name": "발행 규모", "value": f"시가총액의 {total / market_cap * 100:.1f}%", "basis": "공시 전날 시가총액", "amount": ""})
    price = _num(row.get("cv_prc"))
    if price and d1_close > 0:
        out.append({"name": "전환가액", "value": f"공시 전날 종가 대비 {(price / d1_close - 1) * 100:+.1f}%", "basis": "1주를 바꿔 주는 가격", "amount": ""})
    funds = _funds(row)
    if funds:
        out.append({"name": "자금 목적", "value": funds, "basis": "조달 금액 비중", "amount": ""})
    method = (row.get("bdis_mthn") or "").strip()
    rates = f"표면 {row.get('bd_intr_ex', '-')}% / 만기 {row.get('bd_intr_sf', '-')}%"
    out.append({"name": "발행 방식·이율", "value": f"{method or '-'} · {rates}", "basis": "", "amount": ""})
    return _mark_corrected(row, out)


SMALL_ISSUE_PCT = 1.0  # 희석률이 이보다 작으면 '소규모 발행'으로 표시 (희석 효과가 거의 없음)


def approx_shares(n: float) -> str:
    """주식 수를 앞 두 자리만 남겨 어림합니다: 5,431 → '5,400주', 1,234,567 → '120만 주'."""
    digits = len(str(int(n)))
    rounded = round(n, -(digits - 2)) if digits > 2 else round(n)
    if rounded >= 10_000:
        return f"{rounded / 10_000:,.0f}만 주" if rounded % 10_000 == 0 else f"{rounded / 10_000:,.1f}만 주"
    return f"{rounded:,.0f}주"


def dilution_pct(pct: float) -> str:
    """희석률 자릿수: 1% 이상은 소수 첫째 자리, 0.01~1%는 둘째 자리, 그보다 작으면 '0.01% 미만'.
    왜: 소수 첫째 자리로만 반올림하면 작은 발행이 '0.0%'로 보여 '없음'과 구분되지 않았습니다."""
    if pct >= 1:
        return f"{pct:.1f}%"
    if pct >= 0.01:
        return f"{pct:.2f}%"
    return "0.01% 미만"


def rights_figures(row: dict) -> Optional[list[dict]]:
    """유상증자 주요사항 API 응답 → 숫자. 신주 수·기존 주식 수를 못 읽으면 None."""
    new = (_num(row.get("nstk_ostk_cnt")) or 0) + (_num(row.get("nstk_estk_cnt")) or 0)
    old = (_num(row.get("bfic_tisstk_ostk")) or 0) + (_num(row.get("bfic_tisstk_estk")) or 0)
    if new <= 0 or old <= 0:
        return None
    ratio = new / old * 100
    small = " (소규모 발행)" if ratio < SMALL_ISSUE_PCT else ""
    out = [{
        "name": "새로 발행하는 주식",
        # 문제 화면: 어림한 주식 수 + 희석률. 정확한 주식 수는 검색하면 회사를 찾을 수 있는 단서라 답한 뒤에만 보여 줍니다.
        "value": f"신주 약 {approx_shares(new)} · 기존 발행주식의 {dilution_pct(ratio)}{small}",
        "basis": "주식 수 기준 (희석률)",
        "amount": f"신주 {new:,.0f}주 / 기존 {old:,.0f}주",
    }]
    method = (row.get("ic_mthn") or "").strip()
    if method:
        out.append({"name": "증자 방식", "value": method, "basis": "누구에게 새 주식을 파는지", "amount": ""})
    funds = _funds(row)
    if funds:
        out.append({"name": "자금 목적", "value": funds, "basis": "조달 금액 비중", "amount": ""})
    return _mark_corrected(row, out)


# ---------------- 모의투자 대응 훈련 ----------------
# 체결·비용·손익·비교 기준·습관 판정을 모두 여기서 계산합니다. AI는 이 결과를 설명만 합니다 (원칙 1).
SIM_CASH = 10_000_000  # 가상 자금 (원)
SIM_UNIT = 10_000  # 주문 금액 단위 (1만 원)
SIM_DECISION_DAYS = (-1, 5, 10)  # 주문을 내는 시점: D-1·D+5·D+10 종가까지 본 뒤
# 체결일: 첫 주문은 D0를 건너뛰고 D+1 시가 (공시 시각을 몰라 결과 예상과 같은 가정), 나머지는 다음 거래일 시가
SIM_FILL_DAYS = (1, 6, 11)
SIM_BUY_COST = 0.00015  # 매수 수수료 0.015%
SIM_SELL_COST = 0.00015 + 0.002  # 매도 수수료 0.015% + 거래세 0.2% (단순화한 임시값)
SIM_REFERENCE_PCT = 50  # 시작 때 사지 않았을 때 비교용으로 가정하는 매수 비율
CHASE_MOVE_PCT = 3.0  # '결과 추종'으로 볼 직전 구간 움직임 크기
OVERTRADE_TURNOVER_PCT = 150.0  # '과잉 거래'로 볼 회전율


def sim_fill(side: str, amount: int, cash: float, shares: int, price: float, sell_all: bool = False) -> dict:
    """주문 1건 체결. 수량은 정수 주라서 입력 금액과 체결 금액이 다를 수 있습니다.

    - 매수: 입력 금액을 '이 금액 안에서 최대한'으로 봅니다. 수수료까지 금액 안에 들어가게 수량을 내림합니다.
      그래서 시가가 올라 출발해도 현금이 모자라지 않습니다.
    - 매도: 입력 금액에 닿을 만큼 수량을 올림하되, 보유 수량을 넘으면 보유 수량까지만 팝니다.
    """
    if side == "buy":
        budget = cash if sell_all else min(amount, cash)
        qty = math.floor(budget / (price * (1 + SIM_BUY_COST)))
        gross = qty * price
        fee = gross * SIM_BUY_COST
        return {"qty": qty, "gross": gross, "fee": fee, "cash": cash - gross - fee, "shares": shares + qty,
                "note": "" if qty else "too_small"}
    wanted = shares if sell_all else math.ceil(amount / price)
    qty = min(wanted, shares)
    gross = qty * price
    fee = gross * SIM_SELL_COST
    note = "too_small" if qty == 0 else ("capped" if wanted > shares and not sell_all else "")
    return {"qty": qty, "gross": gross, "fee": fee, "cash": cash + gross - fee, "shares": shares - qty, "note": note}


def sim_replay(orders: list[dict], opens: list[float], closes: list[float]) -> dict:
    """주문 목록을 처음부터 다시 체결해 결과를 냅니다. opens/closes는 D+1~D+20 (index 0 = D+1).

    orders: [{"stage", "side", "amount", "all"}]. 같은 입력이면 늘 같은 결과라서, 단계별 응답을 따로 저장하지 않고
    필요할 때마다 다시 계산합니다 (되돌아가서 다시 주문하기를 막는 것은 저장된 주문 목록이 합니다).
    """
    cash, shares, cost_basis = float(SIM_CASH), 0, 0.0
    fills, traded = [], 0.0
    fill_days = {n: k for k, n in enumerate(SIM_FILL_DAYS)}  # 체결일(D+n) → 단계
    by_stage = {o["stage"]: o for o in orders}
    equity = []
    for n in range(1, len(opens) + 1):
        stage = fill_days.get(n)
        order = by_stage.get(stage) if stage is not None else None
        if order and order["side"] != "hold":
            f = sim_fill(order["side"], order.get("amount") or 0, cash, shares, opens[n - 1], order.get("all", False))
            if order["side"] == "buy":
                cost_basis += f["gross"] + f["fee"]
            elif shares:
                cost_basis *= f["shares"] / shares  # 판 만큼 평균 단가 기준 원가를 줄임
            cash, shares = f["cash"], f["shares"]
            traded += f["gross"]
            fills.append({"stage": stage, "day": n, "side": order["side"], "requested": order.get("amount") or 0,
                          "all": order.get("all", False), "qty": f["qty"], "price": opens[n - 1],
                          "gross": f["gross"], "fee": f["fee"], "note": f["note"]})
        equity.append(cash + shares * closes[n - 1])
    return {"cash": cash, "shares": shares, "cost_basis": cost_basis, "fills": fills, "equity": equity,
            "traded": traded}


def sim_portfolio(cash: float, shares: int, close: float, cost_basis: float) -> dict:
    stock = shares * close
    total = cash + stock
    return {
        "cash": round(cash), "stock_value": round(stock), "total": round(total),
        "weight_pct": round(stock / total * 100, 1) if total else 0.0,
        "pnl": round(total - SIM_CASH), "pnl_pct": round((total / SIM_CASH - 1) * 100, 2),
        "position_pnl_pct": round((stock / cost_basis - 1) * 100, 1) if shares and cost_basis else None,
    }


def max_drawdown_pct(equity: list[float]) -> float:
    """평가금액 기준 최대 낙폭 (시작 자금도 고점 후보로 넣음)."""
    peak, worst = float(SIM_CASH), 0.0
    for v in equity:
        peak = max(peak, v)
        worst = min(worst, (v / peak - 1) * 100)
    return round(worst, 1)


def _exit_rule(qty: int, cash: float, opens: list[float], closes: list[float], rule: str) -> float:
    """처음 산 수량을 들고 있다가 규칙에 닿은 다음 날 시가에 모두 판다고 가정한 최종 평가금액."""
    entry = opens[0]
    peak = entry
    for n, close in enumerate(closes, start=1):
        peak = max(peak, close)
        hit = (rule == "stop_loss" and round((close / entry - 1) * 100, 1) <= STOP_LOSS_PCT) or (
            rule == "trailing" and round((close / peak - 1) * 100, 1) <= TRAIL_PCT
        )
        if hit and n < len(closes):  # 마지막 날 닿으면 어차피 그날 종가로 평가
            gross = qty * opens[n]
            return cash + gross - gross * SIM_SELL_COST
    return cash + qty * closes[-1]


def sim_benchmarks(first_fill: Optional[dict], opens: list[float], closes: list[float]) -> list[dict]:
    """비교 기준. 시작 때 사지 않았으면 '자금 50% 매수'를 가정한 참고 기준으로 계산합니다."""
    reference = first_fill is None or first_fill["side"] != "buy" or first_fill["qty"] == 0
    if reference:
        first = sim_fill("buy", SIM_CASH * SIM_REFERENCE_PCT // 100, float(SIM_CASH), 0, opens[0])
    else:
        first = {"qty": first_fill["qty"], "cash": SIM_CASH - first_fill["gross"] - first_fill["fee"]}
    qty, cash = first["qty"], first["cash"]
    suffix = f" (참고: 시작 때 자금 {SIM_REFERENCE_PCT}% 매수 가정)" if reference else ""
    rows = [
        ("keep", "처음 체결 비중 그대로", cash + qty * closes[-1]),
        ("none", "미투자 (현금만)", float(SIM_CASH)),
        ("stop_loss", f"손실 제한 {STOP_LOSS_PCT:.0f}% 규칙", _exit_rule(qty, cash, opens, closes, "stop_loss")),
        ("trailing", f"고점 대비 {TRAIL_PCT:.0f}% 규칙", _exit_rule(qty, cash, opens, closes, "trailing")),
    ]
    return [
        {"code": code, "name": name + (suffix if code != "none" else ""), "final_total": round(v),
         "return_pct": round((v / SIM_CASH - 1) * 100, 2)}
        for code, name, v in rows
    ]


def sim_habits(orders: list[dict], closes_by_decision: list[float], positions: list[Optional[float]], turnover_pct: float) -> list[dict]:
    """결정 습관 표시.

    closes_by_decision: 각 결정 시점의 종가 (D-1, D+5, D+10)
    positions: 각 결정 시점의 보유분 평가손익 % (보유 없으면 None)
    """
    by_stage = {o["stage"]: o["side"] for o in orders}
    habits = []
    chase = []
    for s in (1, 2):
        move = (closes_by_decision[s] / closes_by_decision[s - 1] - 1) * 100
        side = by_stage.get(s)
        if (move >= CHASE_MOVE_PCT and side == "buy") or (move <= -CHASE_MOVE_PCT and side == "sell"):
            chase.append(f"D+{SIM_DECISION_DAYS[s]} 직전 {move:+.1f}% 뒤 {'매수' if side == 'buy' else '매도'}")
    if chase:
        habits.append({"code": "chase", "label": "결과 추종: " + ", ".join(chase) + ". 이미 움직인 방향을 따라간 주문이었습니다."})
    neglect = [
        f"D+{SIM_DECISION_DAYS[s]} 평가손실 {positions[s]:+.1f}%에서 {'추가 매수' if by_stage.get(s) == 'buy' else '그대로 유지'}"
        for s in (1, 2)
        if positions[s] is not None and positions[s] <= STOP_LOSS_PCT and by_stage.get(s) in ("buy", "hold")
    ]
    if neglect:
        habits.append({"code": "neglect", "label": "손실 방치: " + ", ".join(neglect) + ". 손실 제한 기준을 정해 두면 도움이 됩니다."})
    if all(by_stage.get(s) in ("buy", "sell") for s in range(len(SIM_DECISION_DAYS))) and turnover_pct > OVERTRADE_TURNOVER_PCT:
        habits.append({"code": "overtrade", "label": f"과잉 거래: 세 번 모두 주문했고 회전율이 {turnover_pct:.0f}%였습니다. 거래 비용도 함께 늘어납니다."})
    return habits


# ---------------- AI 해설 숫자 점검 (2026-12-04) ----------------
# 프롬프트는 "주어진 숫자만 쓴다"고 시키지만, 지키는지는 코드가 확인합니다 (원칙 1: AI는 설명만, 숫자는 코드가).
_TEXT_NUM_RE = re.compile(r"(\d[\d,]*(?:\.\d+)?)\s*(조|억|만)?")
FREE_SMALL_INT = 20  # 20 이하 정수(D+n, 개수, 20거래일 등)는 문장에 자연스럽게 나오므로 점검하지 않음
_DIFF_LIMIT = 1000  # 이 크기 이하 숫자(대부분 %)끼리는 차이(예: 1.06% - 0.83% = 0.23%p)도 입력에서 나온 숫자로 봄


def _scan_numbers(text: str) -> list[tuple[float, float, str]]:
    """(값, 허용 오차, 원문). 오차는 글에 쓴 자릿수의 반올림 폭: '8.8' → 0.05, '1,008만' → 5,000."""
    out = []
    for raw, unit in _TEXT_NUM_RE.findall(text):
        digits = raw.replace(",", "")
        decimals = len(digits.split(".")[1]) if "." in digits else 0
        scale = _UNIT.get(unit, 1)
        out.append((float(digits) * scale, 0.5 * 10**-decimals * scale, raw + unit))
    return out


def unverified_numbers(text: str, payload) -> list[str]:
    """AI 글에 나왔지만 입력(payload)에서 찾을 수 없는 숫자 목록. 비어 있으면 통과.

    부호(+/-)는 보지 않습니다 ("-3.2%"를 "3.2% 하락"으로 쓰는 것은 같은 숫자). 반올림은 글에 쓴 자릿수만큼 허용합니다.
    """
    import json as _json

    source = [v for v, _tol, _raw in _scan_numbers(_json.dumps(payload, ensure_ascii=False))]
    small = sorted({v for v in source if v <= _DIFF_LIMIT})
    allowed = set(source) | {round(abs(a - b), 6) for a in small for b in small}
    bad = []
    for value, tol, raw in _scan_numbers(text):
        if value.is_integer() and value <= FREE_SMALL_INT:
            continue
        if not any(abs(value - a) <= tol + 1e-9 for a in allowed):
            bad.append(raw)
    return bad
