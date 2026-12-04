"""Mock 모드(OPENAI_MOCK_MODE=true)에서 AI 대신 쓰는 '결정적' 가짜 응답.

chat_json(..., mock=fake_split)으로 넘기면 테스트에서는 이 함수가 AI 역할을 합니다.
실제 AI만큼 똑똑할 필요는 없고, 같은 입력에 늘 같은 출력을 내서 판정 로직을 시험할 수 있으면 충분합니다.
"""

import json
import re

from .providers import FAKE_CORPS
from .schema import ClaimExplanation, Explanations, ModelAnswer, SimExplanation, SplitClaim, SplitResult

_KIND_KEYWORDS = (
    # 순서가 중요합니다: "매출 1조 전망"처럼 섞이면 미래 주장(전망)으로 먼저 분류합니다.
    ("전망", ("목표가", "전망", "예상", "간다", "갈 것", "오를", "기대")),
    ("실적", ("매출", "영업이익", "순이익", "흑자", "적자")),
    ("공시", ("공시", "계약", "증자", "인수", "합병", "수주")),
    ("주가", ("주가", "상승", "하락", "급등", "상한가", "%")),
)
_DISCLOSURE_KEYWORDS = ("공급계약", "유상증자", "전환사채", "인수", "합병", "수주")
_AMOUNT_RE = re.compile(r"\d[\d,.]*\s*(?:조(?:\s*\d[\d,]*\s*억)?|억)")
_YEAR_RE = re.compile(r"(20\d{2})\s*년")
_PCT_RE = re.compile(r"(\d+(?:\.\d+)?)\s*%")
_DAYS_RE = re.compile(r"(\d+)\s*(?:거래일|일)")
_DOWN_WORDS = ("하락", "급락", "빠졌", "폭락")
_QUARTER_RE = re.compile(r"([1-4])\s*분기")
_TIMES_RE = re.compile(r"(\d+(?:\.\d+)?)\s*배")
_GROWTH_RE = re.compile(r"(\d+(?:\.\d+)?)\s*%\s*(증가|성장|늘|감소|줄)")


def _financial_fields(sentence: str, kind: str) -> tuple:
    """실적 주장이면 (기간, 흑자/적자 전환, 증감률 %) 추출."""
    if kind != "실적":
        return None, None, None
    quarter = _QUARTER_RE.search(sentence)
    if quarter:
        period = f"{quarter.group(1)}분기"
    elif "상반기" in sentence:
        period = "상반기"
    elif "이번 분기" in sentence or "최근 분기" in sentence:
        period = "최근 분기"
    else:
        period = None
    squashed = sentence.replace(" ", "")
    turnaround = "흑자전환" if "흑자전환" in squashed else ("적자전환" if "적자전환" in squashed else None)
    growth = None
    if (times := _TIMES_RE.search(sentence)) is not None:
        growth = (float(times.group(1)) - 1) * 100  # "2배" → +100%
    elif (pct := _GROWTH_RE.search(sentence)) is not None:
        growth = float(pct.group(1)) * (-1 if pct.group(2) in ("감소", "줄") else 1)
    return period, turnaround, growth


def _metric(sentence: str) -> str:
    if "영업이익" in sentence:
        return "영업이익"
    if "순이익" in sentence:
        return "당기순이익"
    return "매출액"


def _price_fields(sentence: str, kind: str) -> tuple:
    """주가 주장이면 (등락률 %, 기간) 추출. 내림 표현이 있으면 음수로 바꿉니다."""
    if kind != "주가":
        return None, None
    pct = _PCT_RE.search(sentence)
    days = _DAYS_RE.search(sentence)
    value = float(pct.group(1)) if pct else None
    if value is not None and any(w in sentence for w in _DOWN_WORDS):
        value = -value
    return value, int(days.group(1)) if days else None


def _kind(sentence: str) -> str:
    for kind, words in _KIND_KEYWORDS:
        if any(w in sentence for w in words):
            return kind
    return "기타"


def fake_split(messages: list[dict]) -> SplitResult:
    text = messages[-1]["content"]
    claims = []
    for raw in re.split(r"[.!?\n]+", text):
        sentence = raw.strip()
        if len(sentence) < 2:
            continue
        kind = _kind(sentence)
        amount = _AMOUNT_RE.search(sentence)
        year = _YEAR_RE.search(sentence)
        change_pct, period_days = _price_fields(sentence, kind)
        period, turnaround, growth = _financial_fields(sentence, kind)
        claims.append(
            SplitClaim(
                text=sentence,
                kind=kind,
                stock_name=next((c.corp_name for c in FAKE_CORPS if c.corp_name in sentence), None),
                metric=_metric(sentence) if kind == "실적" else None,
                # 증감률·전환 주장의 숫자("2배", "30%")는 금액이 아니므로 금액으로 읽지 않음
                amount_text=amount.group(0) if (kind == "실적" and amount and growth is None) else None,
                year=int(year.group(1)) if year else None,
                disclosure_keyword=next((k for k in _DISCLOSURE_KEYWORDS if k in sentence), None)
                if kind == "공시"
                else None,
                change_pct=change_pct,
                period_days=period_days,
                period=period,
                turnaround=turnaround,
                growth_pct=growth,
            )
        )
    return SplitResult(claims=claims)


def fake_explain(messages: list[dict]) -> Explanations:
    items = json.loads(messages[-1]["content"])
    return Explanations(
        items=[
            ClaimExplanation(index=it["index"], explanation=f"[Mock 설명] 이 주장은 '{it['grade']}'으로 판정되었습니다.")
            for it in items
        ]
    )


def fake_model_answer(messages: list[dict]) -> ModelAnswer:
    payload = json.loads(messages[-1]["content"])
    return ModelAnswer(
        text=f"[Mock 모범답안] 결과 기준 정답은 '{payload['correct_label']}'였습니다.",
        technical=f"[Mock 기술적 해설] 공시 전 신호 {len(payload['technical'])}개, 대응 지점 {len(payload['checkpoints'])}개를 근거로 설명합니다.",
    )


def fake_sim_explanation(messages: list[dict]) -> SimExplanation:
    payload = json.loads(messages[-1]["content"])
    return SimExplanation(
        text=f"[Mock 모의 대응 해설] 주문 {sum(s['side'] != 'hold' for s in payload['stages'])}번, "
        f"최종 수익률 {payload['result']['return_pct']:+.2f}%, 비교 기준 {len(payload['benchmarks'])}개를 근거로 설명합니다."
    )
