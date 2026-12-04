"""입출력 형식(스키마). 요청·응답 모양은 모두 이 파일에서 정합니다.

세 종류로 나뉩니다.
1. 요청(StockCheckRequest): 라우터가 이 형식으로 먼저 검사하고, 어긋나면 422로 돌려보냅니다.
2. AI 출력(SplitResult, Explanations): chat_json이 이 형식으로만 답하게 강제합니다.
   OpenAI 구조화 출력 규칙상 모든 필드를 기본값 없이 required로 둡니다 (없으면 null).
3. 응답(StockCheckResponse): 화면이 받는 최종 결과. 등급(grade)은 코드만 채웁니다.
"""

from typing import Literal, Optional, Union

from pydantic import BaseModel, Field, RootModel, model_validator

ClaimKind = Literal["실적", "공시", "주가", "전망", "기타"]
Grade = Literal["일치", "맥락 누락", "불일치", "확인 불가", "판단 제외"]
Metric = Literal["매출액", "영업이익", "당기순이익"]
# 실적이 가리키는 기간. "2분기"는 반기 보고서의 3개월치, "상반기"는 반기 보고서의 누적(1~6월)입니다.
# "4분기"는 단독 공시가 없어 확인 불가로 처리하지만, AI가 다른 값으로 잘못 넣지 않도록 선택지에 둡니다.
Period = Literal["연간", "1분기", "2분기", "3분기", "4분기", "상반기", "최근 분기"]
Turnaround = Literal["흑자전환", "적자전환"]

DISCLAIMER = (
    "이 서비스는 매수·매도를 추천하지 않습니다. "
    "공개 자료(DART)와 대조한 결과일 뿐이며, 투자 판단과 책임은 이용자에게 있습니다."
)


# ---------- 1. 요청 ----------
class CheckRequest(BaseModel):
    action: Literal["check"] = "check"  # 예전 요청(action 없이 text만)도 받도록 기본값을 둡니다
    text: str = Field(min_length=1, max_length=4000)


class QuizNextRequest(BaseModel):
    action: Literal["quiz_next"]


Choice = Literal["up", "flat", "down"]  # 상승 / 보합 / 하락 (20거래일 뒤 결과 예측)


class QuizAnswerRequest(BaseModel):
    action: Literal["quiz_answer"]
    quiz_id: str = Field(min_length=8, max_length=64)
    choice: Choice


SimSide = Literal["buy", "sell", "hold"]  # 매수 / 매도 / 그대로 유지


class SimStartRequest(BaseModel):
    action: Literal["sim_start"]


class SimDecideRequest(BaseModel):
    action: Literal["sim_decide"]
    sim_id: str = Field(min_length=8, max_length=64)
    stage: int = Field(ge=0, le=2)
    side: SimSide
    # 1만 원 단위 (multiple_of). 현금·평가액을 넘는지는 그때 상태를 알아야 해서 sim.py가 검사합니다.
    amount: Optional[int] = Field(default=None, gt=0, multiple_of=10_000)
    all: bool = False  # 매수는 현금 전부, 매도는 보유 전량

    @model_validator(mode="after")
    def _need_amount(self):
        if self.side != "hold" and not self.all and self.amount is None:
            raise ValueError("매수·매도에는 금액(amount)이나 전부(all)가 필요합니다.")
        return self


class StockCheckRequest(
    RootModel[Union[CheckRequest, QuizNextRequest, QuizAnswerRequest, SimStartRequest, SimDecideRequest]]
):
    """포털은 서비스마다 요청 모델을 하나만 받으므로, action 값에 따라 세 형식 중 하나로 검사합니다.
    어느 형식에도 맞지 않으면 라우터가 422로 돌려보냅니다. 핸들러에서는 req.root로 실제 요청을 꺼냅니다."""


# ---------- 2. AI 출력 ----------
class SplitClaim(BaseModel):
    text: str  # 원문에서 뽑은 주장 한 개 (짧게 다듬은 문장)
    kind: ClaimKind
    stock_name: Optional[str]  # 주장에 나온 회사 이름 (없으면 null)
    metric: Optional[Metric]  # 실적 주장일 때 어떤 숫자인지
    amount_text: Optional[str]  # 숫자 표현 원문 그대로 (예: "5,000억", "1.2조"). 단위 변환은 코드가 함
    year: Optional[int]  # 주장이 가리키는 사업연도 (예: 2025). 없으면 null
    disclosure_keyword: Optional[str]  # 공시 주장일 때 공시 제목에 나올 핵심어 (예: "공급계약")
    change_pct: Optional[float]  # 주가 주장의 등락률 % (오름 +, 내림 -). 예: "30% 급등" → 30
    period_days: Optional[int]  # 주가 주장의 기간(거래일). 예: "5일 만에" → 5. 없으면 null
    period: Optional[Period]  # 실적 주장의 기간. 연도만 있거나 기간이 없으면 null(=연간)
    turnaround: Optional[Turnaround]  # "흑자전환"·"적자전환" 주장이면 그 값
    growth_pct: Optional[float]  # 실적 증감률 % (예: "2배" → 100, "30% 감소" → -30)


class SplitResult(BaseModel):
    claims: list[SplitClaim]


class ClaimExplanation(BaseModel):
    index: int
    explanation: str


class Explanations(BaseModel):
    items: list[ClaimExplanation]


# ---------- 3. 응답 ----------
class Stock(BaseModel):
    code: str  # 6자리 종목코드
    name: str


class Evidence(BaseModel):
    source: str  # 예: "DART 사업보고서 2025 (연결)"
    value: Optional[str] = None  # 공개 자료의 실제 값 (예: "5,000억 원")
    url: Optional[str] = None  # DART 원문 링크 (불일치면 필수)


class ClaimResult(BaseModel):
    text: str
    kind: ClaimKind
    grade: Grade
    evidence: Optional[Evidence] = None
    explanation: str = ""


class RiskSignal(BaseModel):
    code: str  # 예: "no_disclosure", "scam_phrase"
    label: str


class Candle(BaseModel):
    time: str  # YYYY-MM-DD (차트 라이브러리가 이 형식을 그대로 받음). 훈련 문제에서는 가짜 날짜
    open: float
    high: float
    low: float
    close: float
    volume: float
    label: Optional[str] = None  # 훈련 문제의 눈금 글자 (예: "D-5"). 실제 날짜를 숨길 때만 채움


MarkerType = Literal[
    "surge_start", "market_warning", "funding", "received",  # 실전 체크
    "event", "entry", "high", "low", "exit",  # 훈련 정답 공개 (공시일, 판단 실행, 최고, 최저, 20거래일 뒤)
    "ma20_cross", "stop_loss", "trailing",  # 기술적 대응 지점 (20일선, 손실 제한선, 고점 대비 하락)
    "sim_buy", "sim_sell",  # 모의 대응 체결 지점
]


class ChartMarker(BaseModel):
    time: str
    type: MarkerType
    label: str


class ChartSeries(BaseModel):
    candles: list[Candle]
    markers: list[ChartMarker] = []


class Chart(BaseModel):
    # 봉 단위별 캔들: day(일봉) / week(주봉) / month(월봉). 주·월봉은 서버가 일봉을 묶어 만듭니다.
    series: dict[Literal["day", "week", "month"], ChartSeries]


class StockCheckResponse(BaseModel):
    stock: Optional[Stock]
    claims: list[ClaimResult]
    risk_signals: list[RiskSignal]
    chart: Optional[Chart] = None  # 종목을 못 찾았거나 시세가 없으면 null
    notices: list[str] = []  # 외부 조회 실패로 건너뛴 판정 안내 (예: "주식시세 조회에 실패해 ...")
    disclaimer: str = DISCLAIMER
    cached: bool = False  # 같은 입력을 저장된 결과로 돌려줬는지 (비용 절감 확인용)


# ---------- 4. 판단 훈련 ----------
class QuizFigure(BaseModel):
    """공시 핵심 숫자. 문제 화면에는 비율·방향만 담습니다 (원 단위 금액은 회사 규모가 드러나 힌트가 됨)."""

    name: str  # 예: "영업이익"
    value: str  # 예: "전년 동기 대비 -36.9% · 직전 분기 대비 -40.9%"
    basis: str = ""  # 예: "이번 분기, 연결"


class QuizRevealFigure(QuizFigure):
    amount: str = ""  # 답한 뒤에만 공개하는 금액 글자, 예: "이번 분기 223억 원 / 전년 동기 354억 원"


class QuizDisclosure(BaseModel):
    title: str  # 공시 제목 (회사명이 들어 있지 않은 것만 문제로 씀)
    kind_label: str  # 예: "전환사채 발행"
    meaning: str  # 공시 종류의 일반적 의미 (코드 고정 문구)
    figures: list[QuizFigure] = []


class QuizChoiceOption(BaseModel):
    value: Choice
    label: str


class QuizQuestion(BaseModel):
    quiz_id: str
    company: str = "A사"
    disclosure: QuizDisclosure
    chart: Chart  # D-1까지, 가격 지수(D-1 종가 = 100), 날짜는 가짜 + D-n 눈금
    question: str
    choices: list[QuizChoiceOption]


class QuizNextResponse(BaseModel):
    question: Optional[QuizQuestion]
    message: Optional[str] = None  # 문제를 만들지 못했을 때 안내
    disclaimer: str = ""


class QuizFact(BaseModel):
    code: str
    label: str


class QuizPath(BaseModel):
    high_pct: float  # 판단 실행 가격 대비 기간 중 최고 종가 %
    high_day: int  # D+n
    low_pct: float
    low_day: int


class QuizReveal(BaseModel):
    figures: list[QuizRevealFigure] = []  # 공시 핵심 숫자 + 금액
    stock: Stock
    event_date: str  # YYYY-MM-DD
    title: str
    url: str  # DART 원문


class TechSignal(BaseModel):
    """공시 전(D-1까지) 기술적 신호. 값·판정(tone)은 코드가 정합니다."""

    code: str
    name: str  # 예: "RSI(14)"
    value: str  # 화면 표시용 값, 예: "72"
    tone: Literal["up", "down", "neutral"]  # 보통 상승 쪽 / 하락·경계 쪽 / 중립으로 읽는 신호
    label: str


class Checkpoint(BaseModel):
    """공시 뒤 대응 지점. day가 없으면 20거래일 안에 닿지 않음."""

    code: str
    name: str
    day: Optional[int]  # D+n
    exit_return_pct: Optional[float]  # 그날 종가에 나갔다면 진입가 대비 %
    label: str


class QuizAnswerResponse(BaseModel):
    choice: Choice
    correct_choice: Choice
    is_correct: bool
    return_pct: float  # D+1 시가 → D+20 종가
    path: QuizPath
    facts: list[QuizFact]  # 문제를 낼 때(D-1까지) 보이던 사실 (코드가 뽑음)
    model_answer: str  # AI 설명 (사실·정답은 바꾸지 못함)
    technical: list[TechSignal] = []  # 예전 사례에서 시세를 다시 받지 못하면 빈 목록
    checkpoints: list[Checkpoint] = []
    technical_answer: str = ""  # AI가 쓴 기술적 분석 해설
    reveal: QuizReveal
    chart: Chart  # 실제 날짜·가격, D-60 ~ D+20
    caution: str
    disclaimer: str = ""


# AI 출력: 모범답안 설명(text)과 기술적 분석 해설(technical). 둘 다 필수 (기본값을 두지 않음).
# docstring 대신 주석으로 두는 이유: docstring은 JSON 스키마의 "description"으로 들어가 AI에게 그대로 보이는데,
# 실제로 모델이 그 스키마부터 따라 쓰고 답을 이어 붙여 JSON 검사에 실패했습니다 (2026-12-04 로그로 확인).
class ModelAnswer(BaseModel):
    text: str
    technical: str


# ---------- 5. 모의 대응 훈련 ----------
class SimPortfolio(BaseModel):
    """자금 현황. 금액과 비율만 담습니다 (주식 수·가격은 진행 중에 보내지 않음: 1주 가격으로 종목을 짐작할 수 있어서)."""

    cash: int
    stock_value: int
    total: int
    weight_pct: float  # 주식 평가액 ÷ 총자산
    pnl: int  # 시작 자금 대비 손익 (원)
    pnl_pct: float
    position_pnl_pct: Optional[float] = None  # 보유분의 평가손익 % (보유 없으면 null)


class SimFill(BaseModel):
    """진행 중 체결 결과: 입력 금액과 실제 체결 금액만."""

    stage: int
    day: str  # 체결일 글자, 예: "D+6"
    side: Literal["buy", "sell"]
    requested: int  # 입력 금액 (전부 주문이면 0)
    all: bool = False
    filled_amount: int  # 실제 체결 금액 (수수료 제외)
    note: str = ""  # 안내 문구 (예: "보유분까지만 팔아 전량 매도로 처리됨")


class SimFillDetail(SimFill):
    """종료 후 공개하는 체결 내역: 수량·체결가·비용 포함."""

    qty: int
    price: float
    fee: int


class SimResultMetrics(BaseModel):
    final_total: int
    return_pct: float
    max_drawdown_pct: float
    turnover_pct: float


class SimBenchmark(BaseModel):
    code: str
    name: str
    final_total: int
    return_pct: float


class SimHabit(BaseModel):
    code: str
    label: str


class SimFinal(BaseModel):
    result: SimResultMetrics
    fills: list[SimFillDetail]
    benchmarks: list[SimBenchmark]
    habits: list[SimHabit]
    explanation: str
    stock_return_pct: float  # 종목 자체의 D+1 시가 → D+20 종가 (참고)
    reveal: QuizReveal
    chart: Chart  # 실제 날짜·가격 D-60 ~ D+20, 내 체결 지점 표시


class SimResponse(BaseModel):
    sim_id: Optional[str] = None
    stage: int = 0  # 지금까지 낸 주문 수. 0~2는 진행 중, 3이면 종료 (final 채움)
    day_label: str = ""  # 지금 보고 있는 마지막 날, 예: "D+5"
    company: str = "A사"
    disclosure: Optional[QuizDisclosure] = None
    chart: Optional[Chart] = None  # 진행 중: 지수 차트 (공개된 날까지)
    portfolio: Optional[SimPortfolio] = None
    fills: list[SimFill] = []
    can_sell: bool = False
    message: Optional[str] = None
    final: Optional[SimFinal] = None
    disclaimer: str = ""


# AI 출력: 모의 대응 해설. 필수 필드 (기본값 없음). ModelAnswer와 같은 이유로 docstring을 쓰지 않습니다.
class SimExplanation(BaseModel):
    text: str
