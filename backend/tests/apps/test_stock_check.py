"""stock-check 단독 테스트: pytest tests/apps/test_stock_check.py

OpenAI와 DART는 모두 Mock 모드(conftest가 켬)라서 가상의 회사(한빛전자, 푸른바이오) 고정 데이터로 판정합니다.
- 한빛전자 2025 사업보고서(연결): 매출액 5,000억, 영업이익 400억, 순이익 300억
  2026 3분기보고서: 3개월 매출 1,500억(전년 동기 1,000억), 누적 4,100억, 3개월 영업이익 120억(전년 동기 -30억)
  공시(오늘=2026-11-30): 공급계약(10일 전), [거래소]투자주의종목지정(2026-11-10), 전환사채 발행(11-03, 정정 1건 별도),
  유상증자(10-15), 회사합병결정(200일 전), 타법인주식취득(1년 넘음)
  시세 60거래일: 보합 10,000 → 5일 급등(+35%) → 하락, 마지막 5거래일 등락률 -4.0%, 마지막 종가 12,000원
- 푸른바이오: 재무 자료 없음, 최근 공시 없음, 시세 보합 5,000
"""

import asyncio
import json
import os
import sys
from datetime import date
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.ai_modules.stock_check import MODULE, _compat, handler, providers, rules, team_entry
from app.ai_modules.stock_check.models import (
    StockCheckCorp,
    StockCheckPrice,
    StockCheckQuizAnswer,
    StockCheckQuizCase,
    StockCheckResult,
    StockCheckSimHabit,
)
from app.ai_modules.stock_check.schema import SplitClaim, SplitResult
from app.db.database import SessionLocal

# 외부 공개 자료(DART·시세)는 고정 샘플을 씁니다. 개발 포털은 conftest가 켜지만, 팀 포털 conftest에는 없어 여기서도 켬.
os.environ.setdefault("EXTERNAL_DATA_MOCK_MODE", "true")
# 개발 포털은 서비스 정의(MODULE)의 slug, 팀 포털은 자리 번호(app-03)로 등록됩니다.
SLUG = MODULE.slug if MODULE is not None else team_entry.TEAM_SLUG
RUN_URL = f"/api/ai-apps/{SLUG}/run"


# === 공통 도우미 ===


def _headers(client) -> dict[str, str]:
    user = {
        "username": "stock_check_user",
        "name": "주식 판단 훈련 테스터",
        "email": "stock_check_user@example.com",
        "password": "Password!123",
    }
    client.post("/api/auth/register", json=user)
    token = client.post(
        "/api/auth/login",
        json={"username": user["username"], "password": user["password"]},
    ).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def _check(client, text: str) -> dict:
    r = client.post(RUN_URL, headers=_headers(client), json={"action": "check", "text": text})
    assert r.status_code == 200, r.text
    return r.json()["result"]


def _fail(*_args, **_kwargs):
    raise RuntimeError("외부 API 거부 (테스트)")


# 가짜 사례(순서 고정): A 가온테크 공급계약 → +25%(상승), B 누리소재 급등 뒤 전환사채 → -20%(하락), C 다솜푸드 잠정 실적 → +2%(보합)
def _quiz(client, headers, **body) -> dict:
    r = client.post(RUN_URL, headers=headers, json=body)
    assert r.status_code == 200, r.text
    return r.json()["result"]


# 가짜 사례 A 가온테크: D+1 시가 1,000 → D+5 종가 1,062.5 → D+6 시가 1,062.5 → D+10 종가 1,125 → D+20 종가 1,250
def _sim(client, headers, **body) -> dict:
    return _quiz(client, headers, **body)


def _decide(client, headers, sim_id, stage, side, amount=None, all_=False):
    body = {"action": "sim_decide", "sim_id": sim_id, "stage": stage, "side": side, "all": all_}
    if amount is not None:
        body["amount"] = amount
    return client.post(RUN_URL, headers=headers, json=body)


def _login(client, username: str) -> dict:
    user = {"username": username, "name": username, "email": f"{username}@example.com", "password": "Password!123"}
    client.post("/api/auth/register", json=user)
    token = client.post("/api/auth/login", json={"username": username, "password": "Password!123"}).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


# === 실전 체크 ===


def test_parse_amount_handles_korean_units():
    assert rules.parse_amount_krw("5,000억") == 5000 * 10**8
    assert rules.parse_amount_krw("1조 2,000억") == 1.2 * 10**12
    assert rules.parse_amount_krw("1.2조") == 1.2 * 10**12
    assert rules.parse_amount_krw("숫자 없음") is None


def test_grade_financial_tolerance_and_missing_year():
    actual = 5000 * 10**8
    assert rules.grade_financial(5200 * 10**8, actual, year_stated=True) == "일치"  # 4% 차이
    assert rules.grade_financial(5300 * 10**8, actual, year_stated=True) == "불일치"  # 6% 차이
    assert rules.grade_financial(5000 * 10**8, actual, year_stated=False) == "맥락 누락"


def test_recognize_stock_prefers_longer_name():
    corps = {"삼성전자": "005930", "삼성전자우": "005935"}
    assert rules.recognize_stock("삼성전자우 매수", [None], corps) == "삼성전자우"
    assert rules.recognize_stock("아무 글", ["삼성전자"], corps) == "삼성전자"
    assert rules.recognize_stock("아무 글", [None], corps) is None


def test_recognize_stock_needs_whole_words_and_knows_nicknames():
    """실제 사례(2026-12-03): "12월 하이닉스 140만원 돌파 예상"에서 '이닉스'(452400)가 잡히던 문제."""
    corps = {"SK하이닉스": "000660", "이닉스": "452400", "LG": "003550", "LG에너지솔루션": "373220",
             "한화": "000880", "한화에어로스페이스": "012450", "삼성전자": "005930", "NAVER": "035420"}
    text = "12월 하이닉스 140만원 돌파 예상"
    assert rules.recognize_stock(text, ["하이닉스"], corps) == "SK하이닉스"  # AI 이름 → 줄임말 사전
    assert rules.recognize_stock(text, [None], corps) == "SK하이닉스"  # 글에서 찾기도 '이닉스'를 거름
    assert rules.recognize_stock("LG엔솔 수주 대박", [None], corps) == "LG에너지솔루션"
    assert rules.recognize_stock("한화에어로 수주", [None], corps) == "한화에어로스페이스"
    assert rules.recognize_stock("한화에어로 수주", ["한화에어로"], corps) == "한화에어로스페이스"
    assert rules.recognize_stock("삼전이 10만원 간다", [None], corps) == "삼성전자"
    assert rules.recognize_stock("네이버 실적", ["네이버"], corps) == "NAVER"
    assert rules.recognize_stock("LG가 지주사 할인", [None], corps) == "LG"  # 조사가 붙은 독립 단어는 인정
    assert rules.recognize_stock("이닉스 주가", [None], corps) == "이닉스"  # 진짜 이닉스는 그대로
    # 영문 그룹명 + 이름이 딱 하나면 찾음 (사전에 없어도)
    assert rules.recognize_stock("아무 글", ["에너지솔루션"], {"LG에너지솔루션": "1", "SK에너지솔루션": "2"}) is None  # 둘이면 고르지 않음


def test_scam_phrases_ignore_spacing():
    assert rules.find_scam_phrases("지금 안 사면 늦어요, 원금 보장") == ["원금보장", "지금안사면"]


def test_price_change_and_grade():
    closes = [100.0, 100.0, 110.0, 120.0]
    assert rules.price_change_pct(closes, 2) == pytest.approx(20.0)  # 실수 계산 오차 허용
    assert rules.price_change_pct(closes, 10) is None  # 자료 부족
    assert rules.grade_price(22.0, 20.0, period_stated=True) == "일치"  # 2%p 차이
    assert rules.grade_price(25.0, 20.0, period_stated=True) == "불일치"  # 5%p 차이
    assert rules.grade_price(20.0, 20.0, period_stated=False) == "맥락 누락"


def test_surge_detects_start_day_only_in_recent_window():
    flat_then_surge = [100.0] * 30 + [110.0, 120.0, 125.0, 130.0, 135.0] + [135.0] * 5
    assert rules.find_surge_start(flat_then_surge) == 30  # 오르기 시작한 날
    old_surge = [100.0] * 5 + [140.0] + [140.0] * 40  # 40거래일 전 급등은 최근 20일 밖
    assert rules.find_surge_start(old_surge) is None


def test_market_warning_titles():
    titles = ["[거래소]투자주의종목지정", "유상증자결정", "투자경고종목지정예고"]
    assert rules.market_warning_titles(titles) == ["[거래소]투자주의종목지정", "투자경고종목지정예고"]


def test_report_year_follows_filing_deadlines():
    from datetime import date

    assert rules.latest_report_year("연간", date(2026, 3, 31)) == 2024  # 사업보고서 기한(3/31) 전
    assert rules.latest_report_year("연간", date(2026, 4, 1)) == 2025
    assert rules.latest_report_year("3분기", date(2026, 11, 14)) == 2025
    assert rules.latest_report_year("3분기", date(2026, 11, 15)) == 2026
    assert rules.latest_quarter(date(2026, 11, 30)) == (2026, "3분기")
    assert rules.latest_quarter(date(2026, 9, 1)) == (2026, "2분기")
    assert rules.latest_quarter(date(2026, 2, 1)) == (2025, "3분기")  # 4분기 단독 공시는 없음


def test_turnaround_and_growth_rules():
    assert rules.grade_turnaround("흑자전환", -30, 120, stated=True) == "일치"
    assert rules.grade_turnaround("흑자전환", 10, 120, stated=True) == "불일치"  # 전년에도 흑자
    assert rules.grade_turnaround("적자전환", 10, -5, stated=False) == "맥락 누락"
    assert rules.growth_pct(1000, 1500) == pytest.approx(50.0)
    assert rules.growth_pct(-30, 120) is None  # 적자 → 흑자는 비율이 의미 없음
    assert rules.grade_growth(52.0, 50.0, stated=True) == "일치"
    assert rules.grade_growth(100.0, 50.0, stated=True) == "불일치"
    assert rules.format_krw(-30 * 10**8) == "-30억 원"


def test_funding_titles_skip_corrections_and_buybacks():
    titles = [
        "주요사항보고서(전환사채권발행결정)",
        "[기재정정]주요사항보고서(전환사채권발행결정)",  # 같은 결정의 정정 → 중복 제외
        "주요사항보고서(자기전환사채만기전취득결정)",  # 회사가 사들이는 것 → 주식 수가 늘지 않음
        "유상증자결정",
        "주요사항보고서(신주인수권부사채권발행결정)",
    ]
    assert rules.funding_titles(titles) == [titles[0], titles[3], titles[4]]


def test_stock_check_is_listed_on_dashboard(client):
    dash = client.get("/api/services/dashboard", headers=_headers(client)).json()
    assert SLUG in {s["slug"] for s in dash["all_services"]}


def test_full_check_grades_each_claim(client):
    result = _check(
        client,
        "한빛전자 2025년 매출 5,000억 달성. 한빛전자 영업이익 1000억 돌파. "
        "한빛전자 공급계약 공시 떴다. 목표가 10만원 간다. 지금 안 사면 늦습니다",
    )
    assert result["stock"] == {"code": "900001", "name": "한빛전자"}
    grades = [(c["kind"], c["grade"]) for c in result["claims"]]
    assert grades == [
        ("실적", "일치"),
        ("실적", "불일치"),
        ("공시", "일치"),
        ("전망", "판단 제외"),
        ("기타", "확인 불가"),
    ]
    mismatch = result["claims"][1]
    assert mismatch["evidence"]["url"].startswith("https://dart.fss.or.kr/")  # 불일치면 원문 링크 필수
    assert mismatch["evidence"]["value"] == "연간 400억 원"
    assert all(c["explanation"] for c in result["claims"])  # AI(Mock) 설명이 붙음
    assert [s["code"] for s in result["risk_signals"]] == [
        "scam_phrase", "surge", "market_warning", "funding", "insider_sell"
    ]
    assert "매수·매도를 추천하지 않습니다" in result["disclaimer"]


def test_price_claims_are_compared_with_closes(client):
    result = _check(
        client,
        "한빛전자 최근 5일 4% 하락. 한빛전자 주가 4% 하락. 한빛전자 5일 만에 35% 급등",
    )
    grades = [(c["kind"], c["grade"]) for c in result["claims"]]
    assert grades == [("주가", "일치"), ("주가", "맥락 누락"), ("주가", "불일치")]
    # 주가 불일치는 DART 문서가 아니라 시세 출처와 실제 값을 근거로 보여 줌
    evidence = result["claims"][2]["evidence"]
    assert evidence["url"] is None
    assert evidence["value"] == "실제 -4.0% (2026-11-27 종가 12,000원)"


def _split_claim(text: str, **fields) -> SplitClaim:
    empty = dict.fromkeys(SplitClaim.model_fields)
    return SplitClaim(**{**empty, "text": text, "kind": "실적", "stock_name": "한빛전자", "year": 2025, **fields})


def test_korean_digit_units_are_read():
    """"5천억"을 5원으로 읽으면 맞는 주장이 '불일치'가 됩니다."""
    for text, won in (
        ("5천억", 5e11), ("1조 2천억", 1.2e12), ("3백억", 3e10), ("5십억", 5e9),
        ("5,000억", 5e11), ("1.2조", 1.2e12), ("300조원", 3e14), ("3천만", 3e7), ("50만", 5e5),
    ):
        assert rules.parse_amount_krw(text) == pytest.approx(won), text


def test_unchecked_parts_finds_only_what_nobody_compared():
    both = "한빛전자 2025년 매출 5천억, 영업이익 1,000억"
    sales = _split_claim(both, metric="매출액", amount_text="5,000억")
    profit = _split_claim(both, metric="영업이익", amount_text="1,000억")
    assert rules.unchecked_parts(sales, [sales]) == ["영업이익", "1,000억"]
    # AI가 주장은 나눴지만 문장을 통째로 되풀이한 경우: 영업이익은 다른 줄에서 판정되므로 남은 것이 없음
    assert rules.unchecked_parts(sales, [sales, profit]) == []

    # 증감률·전환은 금액보다 먼저 대조되므로, 함께 적힌 금액은 대조하지 못한 것
    growth = _split_claim("2025년 매출 1조 2,000억으로 2배 증가", metric="매출액", amount_text="1조 2,000억", growth_pct=100)
    assert rules.unchecked_parts(growth, [growth]) == ["1조 2,000억"]
    turn = _split_claim("2025년 매출 5,000억, 흑자 전환", metric="매출액", amount_text="5,000억")
    assert rules.unchecked_parts(turn, [turn]) == ["흑자전환"]
    # 연도·분기 숫자나 이익률이라는 낱말은 실적 숫자로 세지 않음
    plain = _split_claim("2025년 3분기 매출 1,500억 원, 영업이익률 개선", metric="매출액", amount_text="1,500억")
    assert rules.unchecked_parts(plain, [plain]) == []


def test_bundled_financial_claim_is_never_marked_as_match(client, monkeypatch):
    """매출만 맞고 영업이익은 틀린 글이 '일치'로 나오던 문제 (2026-12-23 배포본에서 발견). 실제 영업이익은 400억."""
    text = "한빛전자 2025년 매출 5,000억, 영업이익 1,000억 달성"
    sales = _split_claim(text, metric="매출액", amount_text="5,000억")
    monkeypatch.setattr(handler, "fake_split", lambda _messages: SplitResult(claims=[sales]))
    result = _check(client, text)
    claim = result["claims"][0]
    assert claim["grade"] == "맥락 누락"
    assert "영업이익, 1,000억" in claim["evidence"]["source"]
    assert result["summary"]["level"] != "low"  # 요약 카드가 '어긋난 점 없음'이라고 하지 않음

    # 숫자마다 나뉘어 오면 매출은 일치, 영업이익은 불일치로 따로 판정
    split = [
        _split_claim("한빛전자 2025년 매출 5,000억", metric="매출액", amount_text="5,000억"),
        _split_claim("한빛전자 2025년 영업이익 1,000억 달성", metric="영업이익", amount_text="1,000억"),
    ]
    monkeypatch.setattr(handler, "fake_split", lambda _messages: SplitResult(claims=split))
    result = _check(client, text + "!")  # 글이 같으면 저장된 결과를 재사용하므로 한 글자 바꿈
    assert [c["grade"] for c in result["claims"]] == ["일치", "불일치"]
    assert result["summary"]["level"] == "high"


class _AIError(Exception):
    def __init__(self, status_code: int, body=None):
        super().__init__("제공처 원문 secret-detail")
        self.status_code, self.body = status_code, body


_CONCURRENT = {"error": "security_policy_blocked", "violation_code": "concurrent_limit"}


def _raises(exc: Exception):
    def fake(*_args, **_kwargs):
        raise exc

    return fake


def test_price_key_accepts_both_names_and_both_shapes(monkeypatch):
    """시세 키는 주식 전용 이름이 먼저, 비었으면 팀 공용 이름. 인코딩 키는 풀어서 씀."""
    key = _compat.data_go_kr_key
    assert key(SimpleNamespace(DATA_GO_KR_API_KEY="mine", PUBLIC_DATA_API_KEY="shared")) == "mine"
    assert key(SimpleNamespace(DATA_GO_KR_API_KEY=" ", PUBLIC_DATA_API_KEY="shared")) == "shared"
    assert key(SimpleNamespace(DATA_GO_KR_API_KEY="")) == ""  # 공용 이름이 없는 설정에서도 오류 없이
    assert key(SimpleNamespace(DATA_GO_KR_API_KEY="", PUBLIC_DATA_API_KEY="a%2Bb%2Fc%3D%3D")) == "a+b/c=="
    assert key(SimpleNamespace(DATA_GO_KR_API_KEY="a+b/c==")) == "a+b/c=="

    # 팀 포털에서 쓰는 설정이 환경 변수의 공용 이름을 실제로 읽고, 시세 조회까지 전달되는지
    monkeypatch.setenv("DATA_GO_KR_API_KEY", "")
    monkeypatch.setenv("PUBLIC_DATA_API_KEY", "shared%3D")
    monkeypatch.setenv("DART_API_KEY", "dart-test")
    monkeypatch.setenv("EXTERNAL_DATA_MOCK_MODE", "false")
    assert providers.get_provider(_compat.ServiceSettings())._price_key == "shared="


def test_ai_busy_is_told_apart_from_real_errors():
    assert _compat.is_ai_busy(_AIError(429)) and _compat.is_ai_busy(_AIError(503))
    assert _compat.is_ai_busy(_AIError(403, _CONCURRENT))
    assert not _compat.is_ai_busy(_AIError(403, {"error": "invalid_api_key"}))  # 잘못된 키는 '붐빔'으로 숨기지 않음
    assert not _compat.is_ai_busy(RuntimeError("boom"))


def test_busy_ai_returns_429_instead_of_502(client, monkeypatch):
    """주장 나누기나 캡처 옮기기가 한도에 걸리면 '잠시 뒤 다시' 안내, 그 밖의 오류는 지금처럼 502."""
    body = {"action": "check", "text": "한빛전자 2025년 매출 5,000억 (한도 테스트)"}
    monkeypatch.setattr(handler, "fake_split", _raises(_AIError(403, _CONCURRENT)))
    r = client.post(RUN_URL, headers=_headers(client), json=body)
    assert r.status_code == 429
    assert r.json()["detail"] == handler.AI_BUSY_MESSAGE  # 제공처 오류 원문은 싣지 않음

    monkeypatch.setattr(handler, "fake_split", _raises(_AIError(401)))
    r = client.post(RUN_URL, headers=_headers(client), json=body)
    assert r.status_code == 502
    assert "secret-detail" not in r.text

    monkeypatch.setattr(_compat.JsonChat, "read_image_text", _raises(_AIError(429)))
    image = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
    r = client.post(RUN_URL, headers=_headers(client), json={"action": "extract_text", "image_data_url": image})
    assert r.status_code == 429


def test_grades_survive_when_only_explanation_fails(client, monkeypatch):
    """판정은 코드가 이미 끝냈으므로 설명 실패로 버리지 않음. 저장하지 않아 다음 체크에서 설명이 나옴."""
    text = "한빛전자 2025년 매출 5,000억 (설명 실패 테스트)"
    with monkeypatch.context() as m:
        m.setattr(handler, "fake_explain", _raises(_AIError(403, _CONCURRENT)))
        result = _check(client, text)
    assert [c["grade"] for c in result["claims"]] == ["일치"]
    assert not result["claims"][0]["explanation"]
    assert result["notices"] == [handler.NO_EXPLANATION_NOTICE]
    assert result["chart"] and result["summary"]

    again = _check(client, text)
    assert again["cached"] is False and again["claims"][0]["explanation"] and again["notices"] == []


def test_future_price_claim_is_not_compared_with_past_closes(client):
    """미래 예측을 지난 등락률과 비교하면 엉뚱한 '불일치'가 나와서, 코드가 전망(판단 제외)으로 바로잡음 (2026-12-14 실제 모드에서 발견)."""
    assert rules.is_future_price_claim("이번 주 안에 30% 이상 오릅니다")
    assert rules.is_future_price_claim("내일 상한가 갑니다")
    assert not rules.is_future_price_claim("이번 주 안에 30% 올랐다")  # 과거 표현이 있으면 과거 주장
    assert not rules.is_future_price_claim("한빛전자 5일 만에 35% 급등")

    # Mock AI는 '%'만 보고 주가로 분류하지만, 결과는 전망·판단 제외여야 함
    result = _check(client, "한빛전자 이번 주 안에 30% 이상 오릅니다. 한빛전자 5일 만에 35% 급등")
    assert [(c["kind"], c["grade"]) for c in result["claims"]] == [("전망", "판단 제외"), ("주가", "불일치")]


def test_chart_has_day_week_month_series_and_markers(client):
    series = _check(client, "한빛전자 대박")["chart"]["series"]
    day = series["day"]
    assert len(day["candles"]) == 60  # 가짜 시세 60거래일 전부 (일봉은 최근 60개까지)
    assert day["candles"][-1]["time"] == "2026-11-27" and day["candles"][-1]["close"] == 12000
    times = [m["time"] for m in day["markers"]]
    assert times == sorted(times)  # 차트 라이브러리 요구사항: 시간순
    assert {m["type"]: m["time"] for m in day["markers"]} == {
        "surge_start": day["candles"][40]["time"],  # 60일 중 41번째 날
        "market_warning": "2026-11-10",
        "funding": "2026-11-03",  # 전환사채 발행결정 (정정 공시 제외). 10-15 유상증자는 일봉 범위(60일) 안이라 함께 표시
        "insider_sell": "2026-11-06",  # 대표이사 지분 감소 보고 (90일 안의 감소만)
        "received": "2026-11-27",
    } | {"funding": "2026-11-03"}  # 딕셔너리는 같은 종류의 마지막 값만 남으므로, 조달 두 건은 아래에서 따로 확인
    assert [m["time"] for m in day["markers"] if m["type"] == "funding"] == ["2026-10-15", "2026-11-03"]

    # 주봉: 같은 주의 일봉을 묶음 (첫날 시가, 최고·최저, 마지막 날 종가, 거래량 합)
    week = series["week"]["candles"]
    assert len(week) == 12 and week[-1]["close"] == 12000
    assert sum(c["volume"] for c in week) == sum(c["volume"] for c in day["candles"])
    # 월봉: 9~11월 세 개, 표시 지점은 그 날이 속한 달의 첫 거래일에 붙음
    month = series["month"]
    assert [c["time"][:7] for c in month["candles"]] == ["2026-09", "2026-10", "2026-11"]
    assert {m["type"] for m in month["markers"]} == {"surge_start", "market_warning", "funding", "insider_sell", "received"}

    db = SessionLocal()
    try:
        assert db.query(StockCheckPrice).filter(StockCheckPrice.stock_code == "900001").count() == 60
    finally:
        db.close()


def test_aggregate_week_and_month():
    from datetime import date

    from app.ai_modules.stock_check.charting import aggregate
    from app.ai_modules.stock_check.providers import Price

    days = [date(2026, 3, 27), date(2026, 3, 30), date(2026, 3, 31), date(2026, 4, 1)]  # 금 / 월 화 수
    prices = [Price(d, 10 + i, 20 + i, 5 + i, 11 + i, 100) for i, d in enumerate(days)]
    weeks = aggregate(prices, "week")
    assert [(w.first_day, w.open, w.high, w.low, w.close, w.volume) for w in weeks] == [
        (days[0], 10, 20, 5, 11, 100),
        (days[1], 11, 23, 6, 14, 300),
    ]
    months = aggregate(prices, "month")
    assert [(m.first_day, m.last_day, m.close) for m in months] == [(days[0], days[2], 13), (days[3], days[3], 14)]


def test_price_fetch_failure_skips_only_price_parts(client, monkeypatch):
    from app.ai_modules.stock_check.providers import FakeDartProvider

    async def failing_prices(self, *args):
        _fail()

    monkeypatch.setattr(FakeDartProvider, "daily_prices", failing_prices)
    result = _check(client, "한빛전자 2025년 매출 5,000억 달성. 한빛전자 최근 5일 4% 하락")
    # 시세가 실패해도 DART 재무 대조는 그대로 동작
    assert [c["grade"] for c in result["claims"]] == ["일치", "확인 불가"]
    assert result["chart"] is None
    assert result["notices"] == ["주식시세 조회에 실패해 관련 판정을 건너뛰었습니다. 잠시 뒤 다시 시도해 주세요."]

    db = SessionLocal()
    try:
        assert db.query(StockCheckResult).count() == 0  # 일부 실패한 결과는 저장(재사용)하지 않음
    finally:
        db.close()


def test_disclosure_failure_does_not_raise_false_no_disclosure_signal(client, monkeypatch):
    from app.ai_modules.stock_check.providers import FakeDartProvider

    async def failing_disclosures(self, *args):
        _fail()

    monkeypatch.setattr(FakeDartProvider, "recent_disclosures", failing_disclosures)
    result = _check(client, "푸른바이오 공급계약 공시 나옴")
    assert result["claims"][0]["evidence"]["source"] == "DART 공시 조회에 실패했습니다"
    # 조회 실패를 '공시 없음'으로 오해해 위험 신호를 띄우면 안 됨
    assert "no_disclosure" not in {s["code"] for s in result["risk_signals"]}
    assert any("DART 공시 조회" in n for n in result["notices"])


def test_flat_stock_has_no_surge_and_unknown_stock_has_no_chart(client):
    assert "surge" not in {s["code"] for s in _check(client, "푸른바이오 좋아요")["risk_signals"]}
    assert _check(client, "어떤회사 좋아요")["chart"] is None


def test_quarterly_claims_use_quarter_report(client):
    result = _check(
        client,
        "한빛전자 2026년 3분기 매출 1,500억. "
        "한빛전자 2026년 3분기 매출 4,100억. "
        "한빛전자 2026년 3분기 영업이익 흑자전환. "
        "한빛전자 3분기 영업이익 흑자전환. "
        "한빛전자 2026년 3분기 매출 50% 증가. "
        "한빛전자 2026년 3분기 매출 2배. "
        "한빛전자 이번 분기 순이익 90억. "
        "한빛전자 4분기 매출 2,000억",
    )
    claims = result["claims"]
    assert [c["grade"] for c in claims] == [
        "일치",  # 3개월치와 같음
        "일치",  # 누적과 같음 (3개월치가 안 맞으면 누적과도 비교)
        "일치",  # 전년 동기 -30억 → 120억
        "맥락 누락",  # 연도를 안 밝힘
        "일치",  # 실제 +50%
        "불일치",  # "2배"(+100%) ≠ +50%
        "맥락 누락",  # '이번 분기' → 가장 최근 분기(2026 3분기)와 대조하지만 흐린 표현
        "확인 불가",  # 4분기 단독 실적은 공시 없음
    ]
    assert claims[0]["evidence"]["value"] == "3개월 1,500억 원"
    assert claims[0]["evidence"]["source"] == "DART 2026년 3분기보고서 (연결) 매출액"
    assert claims[1]["evidence"]["value"] == "누적 4,100억 원"
    assert claims[2]["evidence"]["value"] == "3개월 120억 원 (전년 같은 기간 -30억 원)"
    assert claims[5]["evidence"]["url"].startswith("https://dart.fss.or.kr/")  # 불일치면 원문 링크
    assert "4분기" in claims[7]["evidence"]["source"]


def test_net_income_and_growth_against_annual_report(client):
    result = _check(client, "한빛전자 2025년 순이익 300억. 한빛전자 2025년 영업이익 흑자전환")
    assert [c["grade"] for c in result["claims"]] == ["일치", "불일치"]  # 2024년에도 흑자(300억)


def test_old_disclosure_is_context_missing(client):
    result = _check(client, "한빛전자 합병 공시 나왔다. 한빛전자 인수 공시 나왔다. 한빛전자 전환사채 공시 나왔다")
    old, missing, recent = result["claims"]
    assert old["grade"] == "맥락 누락" and "200일 전 공시" in old["evidence"]["source"]
    assert missing["grade"] == "확인 불가"  # 타법인주식취득은 1년이 넘었고 제목에 '인수'도 없음
    assert recent["grade"] == "일치"
    funding = next(s for s in result["risk_signals"] if s["code"] == "funding")
    assert "2건" in funding["label"]  # 전환사채 1 + 유상증자 1 (정정 공시 제외)


def test_missing_year_is_context_missing(client):
    result = _check(client, "한빛전자 매출 5,000억")
    assert result["claims"][0]["grade"] == "맥락 누락"


def test_company_without_disclosure_raises_signal(client):
    result = _check(client, "푸른바이오 공급계약 공시 나옴")
    assert result["stock"]["name"] == "푸른바이오"
    assert result["claims"][0]["grade"] == "확인 불가"
    # 푸른바이오는 시가총액 500억 소형주에 최근 5일 거래량이 4배 → 소형주 거래 이상도 함께
    assert [s["code"] for s in result["risk_signals"]] == ["no_disclosure", "thin_volume"]
    thin = result["risk_signals"][1]["label"]
    assert "500억 원" in thin and "4.0배" in thin


def test_unknown_stock_cannot_be_verified(client):
    result = _check(client, "어떤회사 2025년 매출 1조")
    assert result["stock"] is None
    assert result["claims"][0]["grade"] == "확인 불가"
    assert result["risk_signals"] == []  # 종목을 모르면 공시 여부는 신호로 쓰지 않음


# === 8차: 30초 요약 카드 · 수법/내부자/거래 이상 신호 (§16) ===


def test_lure_paid_and_unlisted_rules():
    text = "VIP 리딩방 입장 open.kakao.com/o/abc 문의 010-1234-5678, bit.ly/xyz 가입비 선입금"
    assert rules.find_lures(text) == ["오픈채팅 링크", "단축 링크", "전화번호"]
    assert rules.find_lures("텔레그램 t.me/room 으로 오세요") == ["텔레그램"]
    assert rules.find_lures("카톡방 들어오세요") == ["메신저방 유도"]
    assert rules.find_lures("삼성전자 2025년 매출 300조") == []  # 숫자만 있는 글은 전화번호로 보지 않음
    assert rules.find_paid_words(text) == ["VIP", "가입비", "선입금"]
    assert rules.find_paid_words("vip 회원 전용") == ["VIP", "회원전용"]  # 대소문자·띄어쓰기 무시
    assert "비상장" in rules.unlisted_offer("비상장 주식 상장 예정", stock_found=False)
    assert rules.unlisted_offer("이 종목 지금 담으세요", stock_found=False).startswith("상장 종목 목록에서")
    assert rules.unlisted_offer("이 종목 지금 담으세요", stock_found=True) is None  # 상장 종목 권유는 이 신호 아님
    assert rules.unlisted_offer("어떤회사 매출 1조", stock_found=False) is None


def test_insider_owner_change_and_thin_volume_rules():
    from datetime import date

    from app.ai_modules.stock_check.providers import InsiderReport

    today = date(2026, 11, 30)
    reports = [
        InsiderReport("20261106", "대표이사", -50_000, "u1"),
        InsiderReport("20261020", "10%이상주주", 30_000, "u2"),  # 증가는 제외
        InsiderReport("20260801", "이사", -1_000, "u3"),  # 90일 밖
        # 대기업 임원 소량 매도: 지분율이 0.00(반올림)이면 규모가 작아 제외 (2026-12-14 실제 DART에서 확인한 형태)
        InsiderReport("20261103", "전무", -1_355, "u4", 0.0),
        # 지분율이 크게 줄었으면 포함. 총 주식 수 변화로 부호가 +로 와도 크기로 판단
        InsiderReport("20261101", "최대주주", -200_000, "u5", -0.04),
        InsiderReport("20261025", "임원", -100_000, "u6", 0.04),
        InsiderReport("20261024", "부사장", -1_618, "u7", -100.0),  # 소량 매도가 -100%p로 온 입력 오류는 제외
    ]
    sells = rules.recent_insider_sells(reports, today)
    assert [r.url for r in sells] == ["u1", "u5", "u6"]
    assert rules.near_surge(["20261106"], "2026-11-02") is True
    assert rules.near_surge(["20261106"], "2026-08-01") is False
    assert rules.near_surge(["20261106"], None) is False
    titles = ["최대주주변경", "[기재정정]최대주주변경", "최대주주등소유주식변동신고서"]
    assert rules.owner_change_titles(titles) == ["최대주주변경"]  # 정정·소유 변동 신고는 제외

    calm, busy = [100.0] * 55, [400.0] * 5
    assert rules.thin_volume(500 * 10**8, calm + busy) == 4.0
    assert rules.thin_volume(5_000 * 10**8, calm + busy) is None  # 소형주 아님
    assert rules.thin_volume(0, calm + busy) is None  # 시가총액 자료 없음
    assert rules.thin_volume(500 * 10**8, calm + [250.0] * 5) is None  # 2.5배 < 3배
    assert rules.thin_volume(500 * 10**8, busy) is None  # 60거래일 미만


def _claim(grade: str, url: str | None = None):
    from app.ai_modules.stock_check.schema import ClaimResult, Evidence

    return ClaimResult(text="x", kind="기타", grade=grade, evidence=Evidence(source="s", url=url) if url else None)


def test_summary_level_and_checklist_rules():
    from app.ai_modules.stock_check.schema import RiskSignal

    low = rules.summarize([_claim("일치"), _claim("판단 제외")], [])
    assert (low.level, low.signal_count, low.checklist) == ("low", 0, [])
    assert low.grade_counts == {"일치": 1, "불일치": 0, "맥락 누락": 0, "확인 불가": 0, "판단 제외": 1}

    # 판단 대상 2개 중 1개가 확인 불가(절반) → caution, 약한 신호만 있어도 caution
    assert rules.summarize([_claim("일치"), _claim("확인 불가")], []).level == "caution"
    assert rules.summarize([_claim("일치")], [RiskSignal(code="funding", label="")]).level == "caution"
    # 불일치 하나 또는 강한 신호 하나면 high
    mismatch = rules.summarize([_claim("불일치", "https://dart/x")], [])
    assert mismatch.level == "high" and mismatch.checklist[0].url == "https://dart/x"

    signals = [
        RiskSignal(code=c, label="", url="https://dart/insider" if c == "insider_sell" else None)
        for c in ("surge", "insider_sell", "paid_room", "lure_channel", "scam_phrase")
    ]
    s = rules.summarize([_claim("불일치")], signals)
    assert s.level == "high" and s.signal_count == 5
    # 우선순위 순 최대 3개, 유도·유료방은 한 항목으로 묶고 파인 조회 링크
    assert [c.code for c in s.checklist] == ["lure_channel", "insider_sell", "surge"]
    assert s.checklist[0].url == rules.FINE_URL and s.checklist[1].url == "https://dart/insider"
    for item in s.checklist:  # 확인 행동만 말하고 매매를 권하지 않음 (원칙 2)
        assert not any(w in item.text for w in ("매수하", "매도하", "사세요", "파세요"))


def test_check_summary_and_insider_signal(client):
    result = _check(client, "한빛전자 2025년 매출 5,000억 달성. 지금 안 사면 늦습니다")
    summary = result["summary"]
    assert summary["level"] == "high" and summary["headline"].startswith("확인할 것이 많습니다")
    assert summary["signal_count"] == len(result["risk_signals"])
    assert summary["grade_counts"]["일치"] == 1
    assert [c["code"] for c in summary["checklist"]] == ["insider_sell", "market_warning", "scam_phrase"]
    insider = next(s for s in result["risk_signals"] if s["code"] == "insider_sell")
    assert insider["label"] == "최근 90일 임원·주요주주 지분 감소 보고 1건 (급등 전후)"
    assert insider["url"] == "https://dart.fss.or.kr/dsaf001/main.do?rcpNo=20261106000009"


def test_check_lure_signals_do_not_echo_contact_values(client):
    headers = _headers(client)
    text = "어떤코인 지금 담으세요 VIP방 open.kakao.com/o/secret123 문의 010-9876-5432"
    r = client.post(RUN_URL, headers=headers, json={"action": "check", "text": text})
    assert r.status_code == 200
    result = r.json()["result"]
    assert [s["code"] for s in result["risk_signals"]] == ["lure_channel", "paid_room", "unlisted_offer"]
    assert result["summary"]["checklist"][0]["url"] == rules.FINE_URL
    # 개인정보: 신호·요약에는 입력한 전화번호·링크 값을 다시 싣지 않음 (종류만 표시).
    # 주장 카드는 이용자가 넣은 글을 그대로 보여 주는 곳이라 여기서 보지 않음.
    import json as _json

    shown = _json.dumps([result["risk_signals"], result["summary"]], ensure_ascii=False)
    assert "9876" not in shown and "secret123" not in shown and "오픈채팅 링크" in shown


def test_insider_fetch_failure_skips_only_that_signal(client, monkeypatch):
    from app.ai_modules.stock_check.providers import FakeDartProvider

    async def failing(self, *args):
        _fail()

    monkeypatch.setattr(FakeDartProvider, "insider_reports", failing)
    result = _check(client, "한빛전자 2025년 매출 5,000억 달성")
    codes = {s["code"] for s in result["risk_signals"]}
    assert "insider_sell" not in codes and {"surge", "market_warning", "funding"} <= codes
    assert any("임원·주요주주 소유보고" in n for n in result["notices"])


def test_same_input_reuses_saved_result(client):
    first = _check(client, "한빛전자 2025년 매출 5,000억")
    second = _check(client, "한빛전자   2025년 매출 5,000억")  # 공백만 다름
    assert first["cached"] is False and second["cached"] is True
    assert first["claims"] == second["claims"]

    db = SessionLocal()
    try:
        assert db.query(StockCheckResult).count() == 1
        assert db.query(StockCheckCorp).count() == 2  # 가짜 상장사 목록이 캐시됨
    finally:
        db.close()


def test_stock_check_rejects_invalid_payload(client):
    headers = _headers(client)
    assert client.post(RUN_URL, headers=headers, json={}).status_code == 422
    assert client.post(RUN_URL, headers=headers, json={"text": ""}).status_code == 422
    assert client.post(RUN_URL, headers=headers, json={"action": "buy", "text": "x"}).status_code == 422


def test_unverified_numbers_rules():
    payload = {"result": {"return_pct": 0.83}, "benchmarks": [{"return_pct": 1.06}], "facts": ["직전 60거래일 +8.8%"],
               "final_total": 10_082_724}
    # 입력에 있는 숫자, 두 % 숫자의 차이(0.23%p), 반올림한 금액(1,008만), 20 이하 정수는 통과
    assert rules.unverified_numbers("60거래일 +8.8%, 0.83%로 1.06%보다 0.23%포인트 낮았고 D+5에 1,008만 원", payload) == []
    # 입력에 없는 숫자(지어낸 수익률·연도)는 걸림
    assert rules.unverified_numbers("이후 25.3% 올랐고 2021년이었습니다", payload) == ["25.3", "2021"]


# ---- 팀 포털 입구(team_entry)와 환경 차이(_compat) ----
def _user_id(client) -> int:
    from app.models.user import User

    _headers(client)  # 테스트 사용자 가입
    with SessionLocal() as db:
        return db.query(User).filter(User.username == "stock_check_user").one().id


def _run_team(payload, user_id):
    return asyncio.run(team_entry.run_team(payload, user_id))


def test_run_team_checks_input_user_and_returns_plain_result(client):
    """팀 라우터는 입력 검사·세션을 해 주지 않으므로 입구가 직접 함: 422, 없는 사용자 401, 정상이면 일반 dict."""
    user_id = _user_id(client)
    with pytest.raises(HTTPException) as bad:
        _run_team({"action": "buy", "text": "x"}, user_id)
    assert bad.value.status_code == 422
    with pytest.raises(HTTPException) as nobody:
        _run_team({"action": "check", "text": "한빛전자 매출 5,000억"}, 999_999)
    assert nobody.value.status_code == 401

    result = _run_team({"action": "check", "text": "한빛전자 2025년 매출 5,000억 달성"}, user_id)
    assert isinstance(result, dict)  # pydantic 객체가 아닌 일반 dict (세션을 닫은 뒤에도 안전)
    assert result["claims"][0]["grade"] == "일치"


def test_run_team_hides_error_detail_and_rolls_back(client, monkeypatch):
    """내부 예외는 내용 없는 502로 바꿔 던짐: 팀 라우터가 str(exc)를 응답에 싣지 못하게. 하던 DB 변경은 롤백."""
    user_id = _user_id(client)

    async def broken_run(_req, ctx):
        ctx.db.add(StockCheckCorp(corp_code="99999999", stock_code="999999", corp_name="롤백확인"))
        ctx.db.flush()
        raise RuntimeError("https://opendart.fss.or.kr/api?crtfc_key=SECRETKEY123456 실패")

    monkeypatch.setattr(team_entry, "run", broken_run)
    with pytest.raises(HTTPException) as err:
        _run_team({"action": "check", "text": "한빛전자 매출"}, user_id)
    assert err.value.status_code == 502
    assert "SECRETKEY" not in err.value.detail and "crtfc_key" not in err.value.detail
    with SessionLocal() as db:
        assert db.get(StockCheckCorp, "99999999") is None


def test_missing_training_files_answer_404(client, monkeypatch):
    """판단 훈련 파일(quiz.py·sim.py)이 없어도 실전 체크는 돌고, 훈련 요청만 404 (기능을 나눠 합칠 수 있게)."""
    monkeypatch.setitem(sys.modules, "app.ai_modules.stock_check.quiz", None)  # import하면 ImportError가 나게 함
    monkeypatch.setitem(sys.modules, "app.ai_modules.stock_check.sim", None)
    headers = _headers(client)
    assert client.post(RUN_URL, headers=headers, json={"action": "quiz_next"}).status_code == 404
    assert client.post(RUN_URL, headers=headers, json={"action": "sim_start"}).status_code == 404
    assert client.post(RUN_URL, headers=headers, json={"action": "check", "text": "한빛전자 매출 5,000억"}).status_code == 200


def test_json_chat_retries_once_and_reads_fenced_json():
    """실제 모드 경로: 모델이 스키마를 따라 쓰고 답을 이어 붙이면(실제로 있었던 실패) 한 번만 다시 요청함."""
    from app.ai_modules.stock_check._compat import JsonChat
    from app.ai_modules.stock_check.schema import ModelAnswer

    class FakeBase:
        def __init__(self, replies):
            self.replies, self.calls = list(replies), []

        async def chat_completion(self, messages, **kwargs):
            self.calls.append((messages, kwargs))
            return self.replies.pop(0)

    settings = SimpleNamespace(OPENAI_MOCK_MODE=False, OPENAI_JSON_STRATEGY="json_object")
    echoed = '{"title": "ModelAnswer", "type": "object"}{"text": "a", "technical": "b"}'
    fenced = '```json\n{"text": "설명", "technical": "해설"}\n```'
    base = FakeBase([echoed, fenced])
    answer = asyncio.run(JsonChat(base, settings).chat_json([{"role": "user", "content": "q"}], ModelAnswer))
    assert (answer.text, answer.technical) == ("설명", "해설")
    assert len(base.calls) == 2
    assert base.calls[0][1]["response_format"] == {"type": "json_object"}
    assert base.calls[0][1]["temperature"] == 0.0
    assert "형식 오류" in base.calls[1][0][-1]["content"]  # 두 번째 요청에 무엇이 틀렸는지 알려 줌

    with pytest.raises(RuntimeError):  # 두 번 다 틀리면 포기 (호출한 쪽이 코드 문구로 대체)
        asyncio.run(JsonChat(FakeBase([echoed, echoed]), settings).chat_json([], ModelAnswer))


# === 9차: 캡처 업로드 (§17) ===
# 1x1 PNG. Mock 모드에서는 AI가 이미지를 보지 않고 capture.FAKE_CAPTURE_TEXT를 돌려줍니다.
PNG_URL = (
    "data:image/png;base64,"
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)


def _extract(client, headers, image_data_url):
    return client.post(RUN_URL, headers=headers, json={"action": "extract_text", "image_data_url": image_data_url})


def test_extract_text_fills_text_and_saves_nothing(client):
    headers = _headers(client)
    r = _extract(client, headers, PNG_URL)
    assert r.status_code == 200, r.text
    result = r.json()["result"]
    assert result["empty"] is False and result["truncated"] is False
    assert "한빛전자" in result["text"] and "open.kakao.com" in result["text"]
    with SessionLocal() as db:
        assert db.query(StockCheckResult).count() == 0  # 이미지·옮긴 글은 저장하지 않음

    # 옮긴 글을 그대로 체크하면(B안) 기존 판정과 오픈채팅 유도 신호가 함께 나옴
    checked = _check(client, result["text"])
    assert [c["grade"] for c in checked["claims"]][:2] == ["일치", "불일치"]
    assert "lure_channel" in {s["code"] for s in checked["risk_signals"]}


@pytest.mark.parametrize(
    "bad",
    [
        "data:image/gif;base64,R0lGODlhAQABAAAAACw=",  # 지원하지 않는 형식
        "한빛전자 매출 5,000억",  # 이미지가 아닌 글
        "data:image/png;base64,abc def",  # base64가 아닌 글자
        "data:image/png;base64," + "A" * 8_000_000,  # 상한 초과
    ],
    ids=["gif", "plain-text", "not-base64", "too-large"],  # 값이 길어 이름표를 따로 붙임
)
def test_extract_text_rejects_bad_images_before_ai(client, bad):
    assert _extract(client, _headers(client), bad).status_code == 422


def test_clean_text_strips_fence_and_truncates():
    from app.ai_modules.stock_check import capture

    out = capture.clean_text("```text\n  한빛전자 매출\n\n\n\n급등  \n```")
    assert out.text == "한빛전자 매출\n\n급등" and not out.empty and not out.truncated
    # 실제 모델처럼 줄 끝에 공백 2칸(마크다운 줄바꿈)을 붙여도 지움
    assert capture.clean_text("영업이익 1,234억  \n매수 필수입니다  \n\n문의 010").text == "영업이익 1,234억\n매수 필수입니다\n\n문의 010"
    long = capture.clean_text("가" * 4100)
    assert long.truncated and len(long.text) == 4000
    assert capture.clean_text("   ").empty


def test_extract_text_sends_image_to_vision_in_real_mode(monkeypatch):
    """실제 모드: 래퍼의 vision_completion에 이미지·지시문을 넘기고, 답 글만 꺼내 씀."""
    from app.ai_modules.stock_check import capture
    from app.ai_modules.stock_check._compat import JsonChat
    from app.ai_modules.stock_check.schema import ExtractTextRequest

    calls = {}

    class FakeWrapper:
        async def vision_completion(self, **kwargs):
            calls.update(kwargs)
            return {"text": "```\n옮긴 글\n```", "provider": "openai", "vision_model": "v", "is_mock": False}

    chat = JsonChat(FakeWrapper(), SimpleNamespace(OPENAI_MOCK_MODE=False))
    ctx = SimpleNamespace(openai=chat)
    out = asyncio.run(capture.extract_text(ExtractTextRequest(action="extract_text", image_data_url=PNG_URL), ctx))
    assert out.text == "옮긴 글"
    assert calls["image_data_url"] == PNG_URL and calls["temperature"] == 0.0
    assert "그대로 옮겨" in calls["prompt"] and "보낸 사람 이름" in calls["prompt"]


# === 결과 예상 ===


def test_quiz_question_hides_name_date_and_future(client):
    headers = _headers(client)
    raw = client.post(RUN_URL, headers=headers, json={"action": "quiz_next"}).text
    # 답하기 전 응답에는 회사명·종목코드·실제 날짜·정답이 없어야 함 (원칙 4)
    for secret in ("가온테크", "900101", "2023-03", "correct", "return_pct"):
        assert secret not in raw
    q = _quiz(client, headers, action="quiz_next")["question"]
    assert q["company"] == "A사" and q["disclosure"]["kind_label"] == "공급계약 체결"
    assert [c["value"] for c in q["choices"]] == ["up", "flat", "down"]
    day = q["chart"]["series"]["day"]["candles"]
    assert len(day) == 60 and day[-1]["label"] == "D-1" and day[0]["label"] == "D-60"
    assert day[-1]["close"] == 100.0  # D-1 종가 = 100 지수
    assert day[0]["time"].startswith("2000-")  # 가짜 날짜
    assert len(q["chart"]["series"]["week"]["candles"]) == 52


def test_quiz_answer_reveals_result_and_keeps_first_answer(client):
    headers = _headers(client)
    quiz_id = _quiz(client, headers, action="quiz_next")["question"]["quiz_id"]
    first = _quiz(client, headers, action="quiz_answer", quiz_id=quiz_id, choice="up")
    assert first["correct_choice"] == "up" and first["is_correct"] is True
    assert first["return_pct"] == 25.0
    assert first["path"] == {"high_pct": 25.0, "high_day": 20, "low_pct": 1.2, "low_day": 1}
    assert first["reveal"]["stock"] == {"code": "900101", "name": "가온테크"}
    assert first["reveal"]["event_date"] == "2023-03-15"
    assert first["model_answer"].startswith("[Mock 모범답안]")
    day = first["chart"]["series"]["day"]
    assert len(day["candles"]) == 81  # D-60 ~ D+20, 실제 날짜
    assert {m["type"] for m in day["markers"]} == {"event", "entry", "high", "low", "exit"}
    # 기술적 해설: 1년 동안 ±6% 안에서만 오르내린 가온테크는 추세 신호가 없고, 오르기만 해 대응 지점에 닿지 않음
    assert [(t["code"], t["value"], t["tone"]) for t in first["technical"]] == [
        ("ma_align", "혼조", "neutral"), ("rsi", "56", "neutral")
    ]
    assert [c["day"] for c in first["checkpoints"]] == [None, None, None]
    assert first["technical_answer"].startswith("[Mock 기술적 해설]")

    # 답을 바꿔 다시 보내도 처음 답이 유지됨
    again = _quiz(client, headers, action="quiz_answer", quiz_id=quiz_id, choice="down")
    assert again["choice"] == "up" and again["is_correct"] is True


def test_quiz_cases_follow_code_rules_and_run_out(client):
    headers = _headers(client)
    expected = [("가온테크", "up"), ("누리소재", "down"), ("다솜푸드", "flat")]
    for name, correct in expected:
        q = _quiz(client, headers, action="quiz_next")["question"]
        result = _quiz(client, headers, action="quiz_answer", quiz_id=q["quiz_id"], choice="flat")
        assert result["reveal"]["stock"]["name"] == name
        assert result["correct_choice"] == correct
        if name == "누리소재":  # 공시 2~3주 전 급등과 직전 거래량 급증이 '당시 보이던 사실'로 잡혀야 함
            assert {"surge", "volume_spike", "ma20", "change_60"} <= {f["code"] for f in result["facts"]}
    # 가짜 후보 3개를 다 풀면 새 문제를 만들 수 없음
    done = _quiz(client, headers, action="quiz_next")
    assert done["question"] is None and "만들지 못했습니다" in done["message"]

    db = SessionLocal()
    try:
        from app.ai_modules.stock_check.models import StockCheckQuizCase

        assert db.query(StockCheckQuizCase).count() == 3  # 사례는 저장되어 다른 사람도 다시 씀
    finally:
        db.close()


def test_quiz_model_answer_falls_back_when_ai_fails(client, monkeypatch):
    from app.ai_modules.stock_check import quiz

    def broken(_messages):
        raise RuntimeError("AI 실패 (테스트)")

    monkeypatch.setattr(quiz, "fake_model_answer", broken)
    headers = _headers(client)
    quiz_id = _quiz(client, headers, action="quiz_next")["question"]["quiz_id"]
    result = _quiz(client, headers, action="quiz_answer", quiz_id=quiz_id, choice="up")
    assert "결과는 '상승'이었습니다" in result["model_answer"]  # 코드로 만든 대체 설명
    assert result["technical_answer"].startswith("공시 전 기술적 신호는 상승 쪽 0개, 하락·경계 쪽 0개")
    db = SessionLocal()
    try:  # AI가 실패한 해설은 저장하지 않아 다음에 다시 시도
        assert db.get(StockCheckQuizCase, quiz_id).model_answer == ""
    finally:
        db.close()


def test_quiz_technical_signals_and_checkpoints_for_overheated_case(client):
    """누리소재(급등 뒤 전환사채, -20%): 정배열이지만 RSI 과열·52주 고점 근처 → 실제로 하락, 대응 지점이 차트에 찍힘."""
    headers = _headers(client)
    for _ in range(3):
        q = _quiz(client, headers, action="quiz_next")["question"]
        result = _quiz(client, headers, action="quiz_answer", quiz_id=q["quiz_id"], choice="down")
        if result["reveal"]["stock"]["name"] == "누리소재":
            break
    tones = {t["code"]: t["tone"] for t in result["technical"]}
    assert tones == {"ma_align": "up", "rsi": "down", "high_52w": "down"}
    cps = {c["code"]: (c["day"], c["exit_return_pct"]) for c in result["checkpoints"]}
    assert cps == {"ma20_cross": (4, -4.0), "stop_loss": (7, -7.0), "trailing": (10, -10.0)}
    types = {m["type"] for m in result["chart"]["series"]["day"]["markers"]}
    assert {"ma20_cross", "stop_loss", "trailing"} <= types


def test_quiz_converts_legacy_buy_hold_sell_cases(client):
    """2026-12-03 이전 '매수·관망·매도' 값으로 저장된 사례도 새 '상승·보합·하락'으로 보여야 함."""
    headers = _headers(client)
    quiz_id = _quiz(client, headers, action="quiz_next")["question"]["quiz_id"]
    db = SessionLocal()
    try:  # 예전 버전이 저장한 것처럼 값을 되돌려 둠
        case = db.get(StockCheckQuizCase, quiz_id)
        case.correct_choice, case.model_answer = "buy", "예전 모범답안"
        import json as _json

        question = _json.loads(case.question_json)  # 문제의 선택지도 예전 값으로 저장돼 있었음
        question["choices"] = [{"value": v, "label": label} for v, label in (("buy", "매수"), ("hold", "현금 관망"), ("sell", "매도"))]
        case.question_json = _json.dumps(question, ensure_ascii=False)
        db.commit()
    finally:
        db.close()
    again = _quiz(client, headers, action="quiz_next")["question"]
    assert again["quiz_id"] == quiz_id and [c["label"] for c in again["choices"]] == ["상승", "보합", "하락"]
    result = _quiz(client, headers, action="quiz_answer", quiz_id=quiz_id, choice="up")
    assert result["correct_choice"] == "up" and result["is_correct"] is True
    assert result["model_answer"] != "예전 모범답안"  # 예전 관점의 설명은 새로 씀


def test_quiz_fills_technical_for_cases_without_signals(client):
    """기술적 신호 기능 전에 만든 사례(기술적 신호 없음, 글자 모범답안)는 답할 때 시세를 다시 받아 채우고 해설도 새로 씀."""
    import json

    headers = _headers(client)
    quiz_id = _quiz(client, headers, action="quiz_next")["question"]["quiz_id"]
    db = SessionLocal()
    try:
        case = db.get(StockCheckQuizCase, quiz_id)
        data = json.loads(case.reveal_json)
        del data["technical"], data["checkpoints"]
        case.reveal_json, case.model_answer = json.dumps(data, ensure_ascii=False), "예전 글자 모범답안"
        db.commit()
    finally:
        db.close()
    result = _quiz(client, headers, action="quiz_answer", quiz_id=quiz_id, choice="up")
    assert [t["code"] for t in result["technical"]] == ["ma_align", "rsi"]
    assert len(result["checkpoints"]) == 3 and result["technical_answer"]
    db = SessionLocal()
    try:
        case = db.get(StockCheckQuizCase, quiz_id)
        assert "technical" in json.loads(case.reveal_json)  # 채운 값을 저장해 다음엔 다시 받지 않음
        assert json.loads(case.model_answer)["v"] == 3
    finally:
        db.close()


def test_quiz_rejects_unknown_id_and_bad_choice(client):
    headers = _headers(client)
    r = client.post(RUN_URL, headers=headers, json={"action": "quiz_answer", "quiz_id": "0" * 32, "choice": "up"})
    assert r.status_code == 404
    r = client.post(RUN_URL, headers=headers, json={"action": "quiz_answer", "quiz_id": "0" * 32, "choice": "all-in"})
    assert r.status_code == 422


def test_quiz_rules():
    assert rules.correct_choice(10.0) == "up" and rules.correct_choice(-10.0) == "down"
    assert rules.correct_choice(9.9) == "flat"
    assert rules.quiz_path(100, [101, 99, 120, 90]) == (20.0, 3, -10.0, 4)
    assert rules.quiz_kind("[기재정정]주요사항보고서(전환사채권발행결정)") is None  # 정정 공시는 문제로 안 씀
    assert rules.quiz_kind("주요사항보고서(전환사채권발행결정)")[0] == "전환사채 발행"


def test_indicator_math():
    assert rules.moving_average([1, 2, 3, 4], 2) == 3.5 and rules.moving_average([1], 2) is None
    assert rules.rsi([10.0] * 20) == 50.0  # 움직임 없음
    assert rules.rsi([float(i) for i in range(20)]) == 100.0  # 오르기만 함
    assert rules.rsi([float(20 - i) for i in range(20)]) == 0.0  # 내리기만 함
    low, mid, high = rules.bollinger([10.0, 12.0] * 10)
    assert (low, mid, high) == (9.0, 11.0, 13.0)  # 표준편차 1 → 위아래 2


def test_technical_signals_read_trend_and_heat():
    up = [100.0 + i for i in range(260)]  # 꾸준히 오름: 정배열, RSI 과열, 52주 고점 근처
    sig = {s["code"]: s for s in rules.technical_signals(up, [c * 1.01 for c in up], [c * 0.99 for c in up], up)}
    assert sig["ma_align"]["value"] == "정배열" and sig["ma_align"]["tone"] == "up"
    assert sig["rsi"]["tone"] == "down" and sig["high_52w"]["tone"] == "down"
    down = [400.0 - i for i in range(260)]
    sig = {s["code"]: s for s in rules.technical_signals(down, down, down, down)}
    assert sig["ma_align"]["value"] == "역배열" and sig["rsi"]["tone"] == "up"
    # 긴 윗꼬리: 시가 100, 고가 110, 저가 99, 종가 101
    flat = [100.0] * 259
    sig = {s["code"] for s in rules.technical_signals(flat + [100.0], flat + [110.0], flat + [99.0], flat + [101.0])}
    assert "upper_wick" in sig and "high_52w" not in sig  # 1년 내내 거의 안 움직여 위치는 따지지 않음


def test_checkpoints_find_exit_days():
    before = [100.0] * 30
    after = [100.0 - 2 * n for n in range(1, 21)]  # 매일 -2%p: D+4 = -8%, D+5 = -10%
    cps = {c["code"]: c for c in rules.checkpoints(100.0, before, 100.0, after)}
    assert cps["ma20_cross"]["day"] == 1 and cps["ma20_cross"]["name"] == "20일선 이탈"
    assert (cps["stop_loss"]["day"], cps["stop_loss"]["exit_return_pct"]) == (4, -8.0)
    assert (cps["trailing"]["day"], cps["trailing"]["exit_return_pct"]) == (5, -10.0)
    rising = rules.checkpoints(100.0, before, 100.0, [100.0 + n for n in range(1, 21)])
    assert all(c["day"] is None for c in rising)


# 실제 잠정 실적 원문의 양식 4가지를 줄인 예시 (회사마다 증감률 칸 모양이 다름)
EARN_PLAIN = (
    "연결재무제표 기준 영업(잠정)실적 단위 : 백만원, % 구분 당기실적 전기실적 전기대비증감율(%) 전년동기실적 전년동기대비증감율(%) "
    "매출액 당해실적 157,268 150,005 4.84 147,364 6.72 누계실적 1 1 - 1 1 "
    "영업이익 당해실적 16,242 14,253 13.95 20,769 -21.80 누계실적 1 1 - 1 1 "
    "당기순이익 당해실적 13,279 11,405 16.43 15,000 -11.47 누계실적 1"
)


EARN_PERCENT_SIGN = (
    "연결 단위 : 백만원, % 매출액 당해실적 890,090 941,911 -5.5% 864,237 3.0% 누계실적 1 "
    "영업이익 당해실적 22,355 37,815 -40.9% 35,433 -36.9% 누계실적 1"
)


EARN_AMOUNT_AND_RATE = (
    "연결 구분(단위 : 백만원, %) 매출액 당해실적 65,982 64,451 +1,531 (+2.4%) 63,023 +2,960 (+4.7%) 누계실적 1 "
    "영업이익 당해실적 5,917 7,648 -1,731 (-22.6%) 8,899 -2,982 (-33.5%) 누계실적 1"
)


EARN_TURNAROUND = (
    "별도 단위 : 백만원, % 매출액 당해실적 709,786 796,328 -10.9 623,989 13.7 누계실적 1 "
    "영업이익 당해실적 -21,056 -365 -5667.4 19,195 적자전환 누계실적 1"
)


def test_parse_earnings_handles_report_formats():
    plain = rules.parse_earnings(EARN_PLAIN)
    assert plain["basis"] == "연결"
    assert plain["metrics"]["매출액"] == {"now": 157_268e6, "prev": 150_005e6, "year_ago": 147_364e6}
    assert plain["metrics"]["당기순이익"]["year_ago"] == 15_000e6
    assert rules.parse_earnings(EARN_PERCENT_SIGN)["metrics"]["영업이익"]["year_ago"] == 35_433e6
    assert rules.parse_earnings(EARN_AMOUNT_AND_RATE)["metrics"]["매출액"]["year_ago"] == 63_023e6
    turn = rules.parse_earnings(EARN_TURNAROUND)
    assert turn["basis"] == "별도" and turn["metrics"]["영업이익"]["now"] == -21_056e6
    assert rules.parse_earnings("단위 표 없음 매출액 당해실적 1 2 3") is None
    # 원문 증감률과 코드 계산이 1%p 넘게 다르면 칸을 잘못 읽은 것으로 보고 버림 (영업이익이 빠져 실패)
    assert rules.parse_earnings(EARN_PERCENT_SIGN.replace("-36.9%", "-10.0%")) is None


def test_earnings_figures_show_rates_not_amounts():
    figs = {f["name"]: f for f in rules.earnings_figures(rules.parse_earnings(EARN_TURNAROUND))}
    assert figs["매출액"]["value"] == "전년 동기 대비 +13.7% · 직전 분기 대비 -10.9%"
    assert figs["영업이익"]["value"] == "전년 동기 대비 적자전환 · 직전 분기 대비 적자지속"
    assert "억" not in figs["매출액"]["value"] and "억" in figs["매출액"]["amount"]  # 금액은 답한 뒤에만
    assert figs["영업이익률"]["value"].startswith("-3.0%")


def test_supply_rights_cb_figures():
    supply = rules.parse_supply("계약금액 총액(원) 12,000,000,000 최근 매출액(원) 106,349,899,896 매출액 대비(%) 11.28 "
                                "계약기간 시작일 2022-12-27 종료일 2023-10-31")
    assert supply["ratio"] == 11.28 and supply["months"] == 10
    assert [f["value"] for f in rules.supply_figures(supply)] == ["최근 매출액 대비 11.3%", "10개월"]
    assert rules.parse_supply("계약금액 총액(원) - 최근 매출액(원) 516,698,011,486 매출액 대비(%) -") is None  # 금액 유보
    rights = rules.rights_figures({"nstk_ostk_cnt": "5,431", "nstk_estk_cnt": "-", "bfic_tisstk_ostk": "22,726,298",
                                   "bfic_tisstk_estk": "225,732", "ic_mthn": "제3자배정증자"})
    # 작은 발행도 '0.0%'가 아니라 어림한 주식 수와 자릿수를 늘린 희석률로. 정확한 수는 답한 뒤(amount)에만
    assert rights[0]["value"] == "신주 약 5,400주 · 기존 발행주식의 0.02% (소규모 발행)"
    assert rights[0]["amount"] == "신주 5,431주 / 기존 22,952,030주"
    assert rights[1]["value"] == "제3자배정증자"
    big = rules.rights_figures({"nstk_ostk_cnt": "1,234,567", "bfic_tisstk_ostk": "8,000,000"})
    assert big[0]["value"] == "신주 약 120만 주 · 기존 발행주식의 15.4%"
    assert rules.dilution_pct(0.004) == "0.01% 미만"
    cb = rules.cb_figures({"cvisstk_tisstk_vs": "12.25", "bd_fta": "10,000,000,000", "cv_prc": "3,288",
                           "fdpp_op": "950,000,000", "fdpp_dtrp": "9,050,000,000", "bdis_mthn": "사모",
                           "bd_intr_ex": "0.0", "bd_intr_sf": "2.0"}, d1_close=3000, market_cap=50_000_000_000)
    values = {f["name"]: f["value"] for f in cb}
    assert values == {
        "전환 시 늘어나는 주식": "발행주식의 12.2%", "발행 규모": "시가총액의 20.0%", "전환가액": "공시 전날 종가 대비 +9.6%",
        "자금 목적": "채무상환 90% · 운영 10%", "발행 방식·이율": "사모 · 표면 0.0% / 만기 2.0%",
    }
    assert rules.quiz_kind("풍문또는보도에대한해명(미확정)") is None  # 숫자가 없는 종류는 문제로 안 씀
    assert rules.quiz_kind("영업(잠정)실적(공정공시)(자회사의 주요경영사항)") is None
    assert rules.quiz_kind("주권매매거래정지(단일판매공급계약)") is None


def test_quiz_shows_disclosure_figures_and_reveals_amounts_after_answer(client):
    headers = _headers(client)
    raw = client.post(RUN_URL, headers=headers, json={"action": "quiz_next"}).text
    assert "350억" not in raw and "2023-03-15" not in raw  # 금액·계약 시작일은 답하기 전에 나가지 않음
    q = _quiz(client, headers, action="quiz_next")["question"]
    assert q["disclosure"]["figures"] == [
        {"name": "계약 규모", "value": "최근 매출액 대비 35.0%", "basis": "확정 계약"},
        {"name": "계약 기간", "value": "24개월", "basis": "시작일~종료일"},
    ]
    result = _quiz(client, headers, action="quiz_answer", quiz_id=q["quiz_id"], choice="up")
    assert result["reveal"]["figures"][0]["amount"] == "계약금액 350억 원 / 최근 매출액 1,000억 원"

    by_name = {}
    for _ in range(2):  # 누리소재(전환사채), 다솜푸드(잠정 실적)
        q = _quiz(client, headers, action="quiz_next")["question"]
        r = _quiz(client, headers, action="quiz_answer", quiz_id=q["quiz_id"], choice="flat")
        by_name[r["reveal"]["stock"]["name"]] = {f["name"]: f["value"] for f in q["disclosure"]["figures"]}
    assert by_name["누리소재"] == {
        "전환 시 늘어나는 주식": "발행주식의 15.0%", "발행 규모": "시가총액의 12.0%",
        "전환가액": "공시 전날 종가 대비 -20.0%", "자금 목적": "채무상환 80% · 운영 20%",
        "발행 방식·이율": "사모 · 표면 0.0% / 만기 3.0%",
    }
    assert by_name["다솜푸드"]["매출액"] == "전년 동기 대비 +2.0% · 직전 분기 대비 +2.0%"
    assert by_name["다솜푸드"]["영업이익"] == "전년 동기 대비 -3.0% · 직전 분기 대비 -3.0%"


def test_quiz_fills_or_retires_cases_without_figures(client):
    """공시 숫자 기능 전에 만든 사례: 숫자를 뽑을 수 있으면 채워서 내고, 숫자가 없는 종류(풍문 해명 등)면 더 내지 않음."""
    import json

    headers = _headers(client)
    first = _quiz(client, headers, action="quiz_next")["question"]["quiz_id"]  # 가온테크(공급계약) 생성
    db = SessionLocal()
    try:  # 예전 버전처럼 숫자를 지우고, 종류를 '풍문 해명'으로 바꾼 사례를 하나 더 만듦
        case = db.get(StockCheckQuizCase, first)
        q = json.loads(case.question_json)
        del q["disclosure"]["figures"]
        case.question_json = json.dumps(q, ensure_ascii=False)
        retired = StockCheckQuizCase(
            id="f" * 32, rcept_no="20220101000999", stock_code="900103", corp_name="다솜푸드",
            event_date=case.event_date, correct_choice="flat", return_pct=1.0,
            question_json=case.question_json.replace(first, "f" * 32),
            reveal_json=case.reveal_json.replace("공급계약 체결", "풍문·보도 해명"),
        )
        db.add(retired)
        db.commit()
    finally:
        db.close()
    q = _quiz(client, headers, action="quiz_next")["question"]
    assert q["quiz_id"] == first and q["disclosure"]["figures"][0]["name"] == "계약 규모"  # 원문에서 다시 채움
    _quiz(client, headers, action="quiz_answer", quiz_id=first, choice="up")
    nxt = _quiz(client, headers, action="quiz_next")["question"]
    assert nxt["quiz_id"] != "f" * 32  # 풍문 해명 사례는 건너뜀
    db = SessionLocal()
    try:
        assert '"retired": true' in db.get(StockCheckQuizCase, "f" * 32).question_json
    finally:
        db.close()


def test_figures_parse_rate_without_percent_and_corrected_reports():
    # '(+3.6)'처럼 괄호 안에 %가 없는 양식도 대조가 맞아야 함 (실제 공시에서 발견)
    text = ("연결 단위 : 백만원, % 매출액 당해실적 101,394 97,881 3,513 (+3.6) 118,991 -17,597 (-14.8) 누계실적 1 "
            "영업이익 당해실적 4,838 6,033 -1,195 (-19.8) 6,260 -1,422 (-22.7) 누계실적 1")
    assert rules.parse_earnings(text)["metrics"]["매출액"]["year_ago"] == 118_991e6
    rights = rules.rights_figures({"nstk_ostk_cnt": "100", "bfic_tisstk_ostk": "1,000", "_corrected": True})
    assert rights[0]["basis"].endswith("정정 공시 반영 값")


def test_quiz_refills_old_format_rights_figures():
    """표시 형식이 바뀐 유상증자 사례(figures_v 1)만 다시 계산 대상. 다른 종류는 그대로 씀 (DART 호출 절약)."""
    from app.ai_modules.stock_check import quiz

    rights = {"disclosure": {"kind_label": "유상증자", "figures": [{"name": "새로 발행하는 주식"}]}}
    assert quiz._needs_figures(rights) is True
    assert quiz._needs_figures({**rights, "figures_v": quiz.FIGURES_VERSION}) is False
    assert quiz._needs_figures({"disclosure": {"kind_label": "전환사채 발행", "figures": []}}) is False
    assert quiz._needs_figures({"disclosure": {"kind_label": "전환사채 발행"}}) is True  # 공시 숫자 기능 전 사례


def test_model_answer_with_invented_number_falls_back(client, monkeypatch):
    from app.ai_modules.stock_check import quiz
    from app.ai_modules.stock_check.schema import ModelAnswer

    monkeypatch.setattr(quiz, "fake_model_answer", lambda _m: ModelAnswer(text="실제로는 37.5% 올랐습니다.", technical="RSI는 77이었습니다."))
    headers = _headers(client)
    quiz_id = _quiz(client, headers, action="quiz_next")["question"]["quiz_id"]
    result = _quiz(client, headers, action="quiz_answer", quiz_id=quiz_id, choice="up")
    assert "37.5" not in result["model_answer"] and "결과는 '상승'이었습니다" in result["model_answer"]
    db = SessionLocal()
    try:  # 지어낸 숫자가 있는 해설은 저장하지 않음 (다음에 다시 시도)
        assert db.get(StockCheckQuizCase, quiz_id).model_answer == ""
    finally:
        db.close()


# === 모의 투자 대응 ===


def test_sim_progress_hides_future_quantity_and_price(client):
    headers = _headers(client)
    raw = client.post(RUN_URL, headers=headers, json={"action": "sim_start"}).text
    for secret in ("가온테크", "900101", "2023-03", '"qty"', '"price"', "final_total"):
        assert secret not in raw
    import json as _json

    start = _json.loads(raw)["result"]
    assert start["stage"] == 0 and start["day_label"] == "D-1" and start["can_sell"] is False
    assert start["portfolio"]["cash"] == 10_000_000 and start["portfolio"]["weight_pct"] == 0
    assert start["chart"]["series"]["day"]["candles"][-1]["label"] == "D-1"

    # 처음에는 보유분이 없어 매도할 수 없음
    assert _decide(client, headers, start["sim_id"], 0, "sell", 1_000_000).status_code == 422
    r = _decide(client, headers, start["sim_id"], 0, "buy", 5_000_000)
    assert r.status_code == 200, r.text
    for secret in ('"qty"', '"price"', "가온테크", "1062.5"):
        assert secret not in r.text
    step = r.json()["result"]
    assert step["stage"] == 1 and step["day_label"] == "D+5" and step["can_sell"] is True
    candles = step["chart"]["series"]["day"]["candles"]
    assert candles[-1]["label"] == "D+5" and candles[-1]["close"] == 106.25  # 지수만, D+6 이후는 없음
    assert step["fills"] == [
        {"stage": 0, "day": "D+1", "side": "buy", "requested": 5_000_000, "all": False, "filled_amount": 4_999_000, "note": ""}
    ]
    p = step["portfolio"]
    assert (p["cash"], p["stock_value"], p["weight_pct"]) == (5_000_250, 5_311_438, 51.5)
    # 실제 4,999주 대신 가상 1주 가격(D-1 종가 = 10,000원) 기준 가상 수량: 4,999 × 1,000 ÷ 10,000 ≈ 500주
    assert (p["virtual_qty"], p["virtual_price"]) == (500, 10_625)
    assert {m["type"] for m in step["chart"]["series"]["day"]["markers"]} == {"sim_buy"}
    # 시점별 기록: D-1(주문 전 평가 + 그때 낸 매수), D+5(아직 주문 전)
    assert [(h["day"], h["total"], h["virtual_qty"], h["side"], h["filled_amount"]) for h in step["history"]] == [
        ("D-1", 10_000_000, 0, "buy", 4_999_000),
        ("D+5", 10_311_688, 500, None, 0),
    ]
    assert step["history"][-1]["position_pnl_pct"] == p["position_pnl_pct"]


def test_sim_full_play_reveals_result_benchmarks_and_keeps_orders(client):
    headers = _headers(client)
    sim_id = _sim(client, headers, action="sim_start")["sim_id"]
    assert _decide(client, headers, sim_id, 0, "buy", 5_000_000).status_code == 200
    assert _decide(client, headers, sim_id, 1, "sell", 2_000_000).status_code == 200
    end = _decide(client, headers, sim_id, 2, "hold").json()["result"]
    assert end["stage"] == 3 and end["chart"] is None
    final = end["final"]
    assert final["result"] == {"final_total": 10_891_636, "return_pct": 8.92, "max_drawdown_pct": 0.0, "turnover_pct": 70.0}
    assert [(f["day"], f["side"], f["qty"], f["price"]) for f in final["fills"]] == [("D+1", "buy", 4999, 1000.0), ("D+6", "sell", 1883, 1062.5)]
    assert {b["code"]: b["return_pct"] for b in final["benchmarks"]} == {
        "keep": 12.49, "none": 0.0, "stop_loss": 12.49, "trailing": 12.49
    }
    assert final["habits"] == []
    assert final["stock_return_pct"] == 25.0
    assert final["reveal"]["stock"]["name"] == "가온테크"
    assert final["explanation"].startswith("[Mock 모의 투자 대응 해설] 주문 2번")
    markers = {m["type"] for m in final["chart"]["series"]["day"]["markers"]}
    assert markers == {"event", "sim_buy", "sim_sell"}
    # 끝나면 시점별 기록이 D+20까지. 마지막 평가금액은 최종 결과와 같음
    history = end["history"]
    assert [(h["day"], h["side"]) for h in history] == [("D-1", "buy"), ("D+5", "sell"), ("D+10", "hold"), ("D+20", None)]
    assert history[-1]["total"] == 10_891_636 and history[-1]["pnl_pct"] == 8.92

    # 지난 단계 주문을 다시 보내도 바뀌지 않음 (되돌아가 다시 주문하기 방지)
    again = _decide(client, headers, sim_id, 0, "buy", 10_000_000).json()["result"]
    assert again["final"]["result"]["final_total"] == 10_891_636


def test_sim_rejects_bad_orders_and_other_users(client):
    headers = _headers(client)
    sim_id = _sim(client, headers, action="sim_start")["sim_id"]
    assert _decide(client, headers, sim_id, 0, "buy", 15_000).status_code == 422  # 1만 원 단위 아님
    assert _decide(client, headers, sim_id, 0, "buy").status_code == 422  # 금액 없음
    assert _decide(client, headers, sim_id, 0, "buy", 20_000_000).status_code == 422  # 현금 초과
    assert _decide(client, headers, sim_id, 0, "short", 10_000).status_code == 422
    assert _decide(client, headers, "0" * 32, 0, "hold").status_code == 404

    other = {"username": "sim_other", "name": "다른 사람", "email": "sim_other@example.com", "password": "Password!123"}
    client.post("/api/auth/register", json=other)
    token = client.post("/api/auth/login", json={"username": "sim_other", "password": "Password!123"}).json()["access_token"]
    assert _decide(client, {"Authorization": f"Bearer {token}"}, sim_id, 0, "hold").status_code == 404


def test_sim_buy_all_then_oversell_is_capped(client):
    headers = _headers(client)
    sim_id = _sim(client, headers, action="sim_start")["sim_id"]
    step = _decide(client, headers, sim_id, 0, "buy", all_=True).json()["result"]
    assert step["portfolio"]["weight_pct"] > 99
    # D+5 평가액 10,622,875원 → 1만 원 단위 올림 10,630,000원까지 입력 가능. D+6 시가가 같아 보유분을 넘으면 전량 처리
    assert _decide(client, headers, sim_id, 1, "sell", 10_640_000).status_code == 422
    step = _decide(client, headers, sim_id, 1, "sell", 10_630_000).json()["result"]
    assert step["fills"][-1]["note"] == "보유분까지만 팔아 전량 매도로 처리됐습니다."
    assert step["can_sell"] is False and step["portfolio"]["stock_value"] == 0


def test_sim_and_quiz_never_repeat_a_seen_case(client):
    headers = _headers(client)
    sim_id = _sim(client, headers, action="sim_start")["sim_id"]
    quiz_id = _quiz(client, headers, action="quiz_next")["question"]["quiz_id"]
    _quiz(client, headers, action="quiz_answer", quiz_id=quiz_id, choice="up")
    second = _sim(client, headers, action="sim_start")["sim_id"]
    from app.ai_modules.stock_check.models import StockCheckSimPlay

    db = SessionLocal()
    try:
        cases = [db.get(StockCheckSimPlay, sim_id).case_id, quiz_id, db.get(StockCheckSimPlay, second).case_id]
        names = [db.get(StockCheckQuizCase, c).corp_name for c in cases]
    finally:
        db.close()
    assert names == ["가온테크", "누리소재", "다솜푸드"]


def test_sim_explanation_falls_back_and_old_cases_get_prices(client, monkeypatch):
    import json as _json

    from app.ai_modules.stock_check import sim
    from app.ai_modules.stock_check.models import StockCheckSimPlay

    headers = _headers(client)
    quiz_id = _quiz(client, headers, action="quiz_next")["question"]["quiz_id"]
    db = SessionLocal()
    try:  # 모의 투자 대응 기능 전에 만든 사례처럼 시세를 지움
        case = db.get(StockCheckQuizCase, quiz_id)
        data = _json.loads(case.reveal_json)
        del data["prices"]
        case.reveal_json = _json.dumps(data, ensure_ascii=False)
        db.commit()
    finally:
        db.close()

    def broken(_messages):
        raise RuntimeError("AI 실패 (테스트)")

    monkeypatch.setattr(sim, "fake_sim_explanation", broken)
    sim_id = _sim(client, headers, action="sim_start")["sim_id"]
    for stage in range(3):
        result = _decide(client, headers, sim_id, stage, "hold").json()["result"]
    final = result["final"]
    assert final["explanation"].startswith("가상 자금 1,000만 원으로 최종 수익률 +0.00%")
    # 사지 않았으면 '자금 50% 매수'를 가정한 참고 기준을 보여 줌
    assert "참고: 시작 때 자금 50% 매수 가정" in final["benchmarks"][0]["name"]
    db = SessionLocal()
    try:
        assert "prices" in _json.loads(db.get(StockCheckQuizCase, quiz_id).reveal_json)  # 한 번 받아 저장함
        assert db.get(StockCheckSimPlay, sim_id).explanation == ""  # 실패한 해설은 저장하지 않음
    finally:
        db.close()


def test_sim_reads_legacy_choice_cases(client):
    """'매수·관망·매도' 선택지로 저장된 예전 사례도 모의 투자 대응에서 읽을 수 있어야 함 (실제 DB에서 502가 났던 경우)."""
    import json as _json

    headers = _headers(client)
    quiz_id = _quiz(client, headers, action="quiz_next")["question"]["quiz_id"]
    db = SessionLocal()
    try:  # 예전 버전이 저장한 것처럼 값을 되돌려 둠 (결과 예상 구역의 같은 이름 테스트와 같은 방식)
        case = db.get(StockCheckQuizCase, quiz_id)
        case.correct_choice = "buy"
        question = _json.loads(case.question_json)
        question["choices"] = [{"value": v, "label": label} for v, label in (("buy", "매수"), ("hold", "현금 관망"), ("sell", "매도"))]
        case.question_json = _json.dumps(question, ensure_ascii=False)
        db.commit()
    finally:
        db.close()
    assert _sim(client, headers, action="sim_start")["stage"] == 0


def test_sim_rules():
    # 매수: 수수료까지 금액 안에 들어가게 내림. 1주 값보다 작으면 체결 없음
    f = rules.sim_fill("buy", 1_000_000, 10_000_000, 0, 3000)
    assert f["qty"] == 333 and f["cash"] + f["gross"] + f["fee"] == 10_000_000
    assert rules.sim_fill("buy", 10_000, 10_000_000, 0, 20_000)["note"] == "too_small"
    # 매도: 올림, 보유 수량을 넘으면 보유분까지만
    assert rules.sim_fill("sell", 10_000, 0, 10, 3000)["qty"] == 4
    capped = rules.sim_fill("sell", 100_000, 0, 10, 3000)
    assert (capped["qty"], capped["note"]) == (10, "capped")
    assert rules.max_drawdown_pct([10_500_000, 9_450_000, 11_000_000]) == -10.0
    # 가상 수량 × 가상 가격 ≈ 실제 평가액 (70주 × 75,000원 = 525만 원), 실제 주가(71,200원)는 드러나지 않음
    v = rules.sim_virtual(70, 75_000, 71_200)
    assert v == {"virtual_qty": 498, "virtual_price": 10_534}
    assert abs(v["virtual_qty"] * v["virtual_price"] - 70 * 75_000) / (70 * 75_000) < 0.01

    hold_loss = [{"stage": 0, "side": "buy"}, {"stage": 1, "side": "hold"}, {"stage": 2, "side": "buy"}]
    habits = rules.sim_habits(hold_loss, [100, 95, 90], [None, -5.0, -10.0], 60)
    assert [h["code"] for h in habits] == ["neglect"]
    chase = [{"stage": 0, "side": "buy"}, {"stage": 1, "side": "buy"}, {"stage": 2, "side": "sell"}]
    habits = rules.sim_habits(chase, [100, 106, 100], [None, 6.0, 0.0], 200)
    assert [h["code"] for h in habits] == ["chase", "overtrade"]


def test_oldest_format_case_still_works_everywhere(client):
    """회귀 방지: 가장 처음(판단 훈련을 처음 만든 때) 형식 그대로 저장된 사례가 지금 모든 기능에서 동작해야 함.

    실제 DB에서만 드러난 502(예전 선택지 값)를 계기로 만든 테스트입니다. 가짜 데이터로 새로 만든 사례는
    늘 최신 형식이라, 형식을 바꿀 때마다 '가장 오래된 형식'을 따로 흉내 내지 않으면 같은 사고가 반복됩니다.
    형식을 또 바꾸면 아래 '예전 형식으로 되돌리기'에 그 항목을 지우는 줄을 더하십시오.
    """
    import json as _json

    first = _login(client, "legacy_quiz_user")
    quiz_id = _quiz(client, first, action="quiz_next")["question"]["quiz_id"]
    db = SessionLocal()
    try:  # 예전 형식으로 되돌리기
        case = db.get(StockCheckQuizCase, quiz_id)
        question, data = _json.loads(case.question_json), _json.loads(case.reveal_json)
        question["choices"] = [{"value": v, "label": v} for v in ("buy", "hold", "sell")]  # 처음 선택지
        question.pop("figures_v", None)
        question["disclosure"].pop("figures", None)  # 공시 숫자 없음
        for key in ("technical", "checkpoints", "prices"):  # 기술적 신호, 시세 없음
            data.pop(key, None)
        data["reveal"].pop("figures", None)
        case.question_json = _json.dumps(question, ensure_ascii=False)
        case.reveal_json = _json.dumps(data, ensure_ascii=False)
        case.correct_choice, case.model_answer = "buy", "예전 글자 모범답안"
        db.commit()
    finally:
        db.close()

    # 다른 사람의 모의 투자 대응: 숫자·시세를 채우며 끝까지 진행
    second = _login(client, "legacy_sim_user")
    sim_id = _sim(client, second, action="sim_start")["sim_id"]
    for stage in range(3):
        result = _decide(client, second, sim_id, stage, "hold").json()["result"]
    assert result["final"]["reveal"]["stock"]["name"] == "가온테크"

    # 처음 사람의 결과 예상: 예전 선택지·정답·해설이 지금 형식으로 바뀌어 보임
    q = _quiz(client, first, action="quiz_next")["question"]
    assert q["quiz_id"] == quiz_id and [c["value"] for c in q["choices"]] == ["up", "flat", "down"]
    assert q["disclosure"]["figures"]
    answer = _quiz(client, first, action="quiz_answer", quiz_id=quiz_id, choice="up")
    assert answer["correct_choice"] == "up" and answer["technical"] and answer["checkpoints"]
    assert answer["model_answer"] != "예전 글자 모범답안"


# === 10차: 판단 습관 리포트·실전 경고 (§18) ===
def _row(kind, choice, answer, overheat=False):
    return {"kind": kind, "choice": choice, "answer": answer, "overheat": overheat}


def test_weakness_rules_need_enough_records_and_give_evidence():
    two = [_row("유상증자", "up", "down"), _row("전환사채 발행", "up", "down")]
    assert rules.find_weaknesses(two, []) == []  # 2문제로는 단정하지 않음

    three = two + [_row("유상증자", "down", "down")]
    (w,) = rules.find_weaknesses(three, [])
    assert w["code"] == "funding_ignored" and w["short"] == "3문제 중 2"
    assert "3문제 중 2문제에서 상승" in w["evidence"] and "실제 하락 2" in w["evidence"]

    # 상승을 골랐지만 실제로도 다 올랐으면 '경시'가 아님
    lucky = [_row("유상증자", "up", "up")] * 3
    assert rules.find_weaknesses(lucky, []) == []

    # 기술적 신호가 없는 예전 사례(None)는 과열 판정에서 빠짐
    hot = [_row("공급계약 체결", "up", "flat", overheat=None)] * 2 + [_row("공급계약 체결", "up", "down", overheat=True)]
    codes = [w["code"] for w in rules.find_weaknesses(hot, [])]
    assert codes == ["good_news_overtrust"]

    sims = [{"chase"}, {"chase", "overtrade"}, set()]
    assert [w["code"] for w in rules.find_weaknesses([], sims)] == ["chase"]  # 3판 중 2판
    assert rules.had_overheat([{"code": "ma_align", "tone": "down"}]) is False  # 역배열은 과열이 아님
    assert rules.had_overheat([{"code": "rsi", "tone": "down"}]) is True


def test_personal_warnings_only_when_weakness_meets_this_text():
    weak = rules.find_weaknesses(
        [_row("유상증자", "up", "down")] * 3, [{"chase"}, {"chase"}, {"chase"}]
    )
    both = rules.personal_warnings(weak, {"funding", "surge"}, [])
    # 강한 약점부터, 최대 2줄 (비율·문제 수가 같으면 결과 예상 약점이 먼저)
    assert [w["code"] for w in both] == ["funding_ignored", "chase"]
    assert rules.personal_warnings(weak, {"no_disclosure"}, []) == []  # 겹치는 게 없으면 없음
    for w in both:  # 원칙 2: 확인 행동만 말하고 매수·매도를 권하지 않음
        assert not any(word in w["text"] for word in ("사세요", "파세요", "매수하", "매도하"))


def _add_cases(kind: str, answer: str, n: int, prefix: str) -> list[str]:
    """결과 예상 사례를 직접 넣습니다 (가짜 사례는 3개뿐이라 같은 종류를 여러 문제 만들 수 없어서)."""
    ids = []
    with SessionLocal() as db:
        for i in range(n):
            case_id = f"{prefix}{i:02d}".ljust(16, "x")
            db.add(StockCheckQuizCase(
                id=case_id, rcept_no=f"{prefix}{i:012d}", stock_code="900001", corp_name="한빛전자",
                event_date=date(2026, 1, 5), correct_choice=answer, return_pct=-12.0, question_json="{}",
                reveal_json=json.dumps({"kind_label": kind, "technical": [{"code": "rsi", "tone": "down"}]}),
            ))
            ids.append(case_id)
        db.commit()
    return ids


def _answer(user_id: int, case_ids: list[str], choice: str) -> None:
    with SessionLocal() as db:
        for case_id in case_ids:
            case = db.get(StockCheckQuizCase, case_id)
            db.add(StockCheckQuizAnswer(user_id=user_id, case_id=case_id, choice=choice,
                                        is_correct=choice == case.correct_choice))
        db.commit()


def _report(client, headers) -> dict:
    r = client.post(RUN_URL, headers=headers, json={"action": "report"})
    assert r.status_code == 200, r.text
    return r.json()["result"]


def test_report_without_records_is_not_enough(client):
    result = _report(client, _headers(client))
    assert result["enough"] is False and result["counts"] == {"quiz": 0, "sim": 0, "check": 0}
    assert result["choice_mine"] is None and result["weaknesses"] == [] and result["tilt"] == ""
    assert "추천이 아닙니다" in result["disclaimer"]


def test_report_finds_weakness_and_check_warns_only_that_user(client):
    headers = _headers(client)
    me = _user_id(client)
    _answer(me, _add_cases("전환사채 발행", "down", 4, "cb"), "up")
    _answer(me, _add_cases("공급계약 체결", "up", 2, "sp"), "up")

    result = _report(client, headers)
    assert result["counts"]["quiz"] == 6 and result["enough"] is True
    assert result["choice_mine"] == {"up": 100.0, "flat": 0.0, "down": 0.0}
    assert "더 많이 고르는 편" in result["tilt"]
    # 자금 조달 4문제 중 4(비율 1.0), 과열 신호(RSI 과열) 6문제 중 4문제 틀림(0.67). 공급계약은 2문제라 판정 안 함
    assert [w["code"] for w in result["weaknesses"]] == ["funding_ignored", "overheat_ignored"]
    assert "4문제 중 4문제" in result["weaknesses"][0]["evidence"]
    assert {r["kind_label"]: r["solved"] for r in result["kinds"]} == {"전환사채 발행": 4, "공급계약 체결": 2}

    text = "한빛전자 2025년 매출 5,000억 달성. 지금 안 사면 늦습니다"  # 한빛전자에는 전환사채·유상증자 공시가 있음
    mine = client.post(RUN_URL, headers=headers, json={"action": "check", "text": text}).json()["result"]
    # 한빛전자 글에는 전환사채·유상증자와 급등·시장경보 신호가 있어 두 약점이 모두 겹침
    assert [w["code"] for w in mine["personal_warnings"]] == ["funding_ignored", "overheat_ignored"]
    assert "(4문제 중 4)" in mine["personal_warnings"][0]["text"]

    # 같은 글을 다른 사람이 체크하면 저장된 결과를 다시 쓰지만 개인 경고는 붙지 않음 (이용자마다 따로 계산)
    other = client.post(RUN_URL, headers=_login(client, "report_other"), json={"action": "check", "text": text}).json()["result"]
    assert other["cached"] is True and other["personal_warnings"] == []
    with SessionLocal() as db:  # 저장된 결과에는 개인 경고가 들어가지 않음
        stored = json.loads(db.query(StockCheckResult).first().result_json)
        assert stored.get("personal_warnings", []) == []

    # 내 리포트에 다른 사람 기록은 섞이지 않음
    assert _report(client, _login(client, "report_other"))["counts"]["quiz"] == 0


def test_sim_finish_saves_habits_and_report_backfills_old_plays(client):
    headers = _headers(client)
    sim_id = _sim(client, headers, action="sim_start")["sim_id"]
    for stage in range(3):
        assert _decide(client, headers, sim_id, stage, "hold").status_code == 200
    with SessionLocal() as db:
        saved = db.get(StockCheckSimHabit, sim_id)
        assert saved is not None and saved.codes == ""  # 그대로 유지만 했으면 습관 표시 없음
        db.delete(saved)  # 이 기능 전에 끝난 판처럼 만듦
        db.commit()

    result = _report(client, headers)
    assert result["counts"]["sim"] == 1  # 리포트 첫 요청 때 다시 계산해 채움
    with SessionLocal() as db:
        assert db.get(StockCheckSimHabit, sim_id) is not None


# === 실전 매매 (§21) ===
# 가짜 사례 A의 가상 가격: D0 종가 10,000 → 하루 125원씩 올라 D+20 종가 12,500. 시가 = 전날 종가, 고가·저가는 ±1%.


def _bars(*rows):
    """(시가, 고가, 저가, 종가[, 거래량]) 목록 앞에 D0(10,000 보합)을 붙임."""
    from app.ai_modules.stock_check.trade_engine import Bar

    return [Bar(10_000, 10_000, 10_000, 10_000, 1e6)] + [Bar(*r, *(() if len(r) == 5 else (1e6,))) for r in rows]


def _o(oid, side, kind, qty, day=0, **extra):
    return {"id": oid, "day": day, "side": side, "kind": kind, "qty": qty, **extra}


def _play(events, bars, day=None):
    from app.ai_modules.stock_check import trade_engine

    return trade_engine.replay(events, bars, len(bars) - 1 if day is None else day)


def _prices(state):
    return [(f["day"], f["side"], f["qty"], f["price"]) for f in state.fills]


def test_trade_engine_order_prices():
    flat = (10_000, 10_200, 9_800, 10_000)
    # 시장가: 시가에서 1호가 불리하게 / 다음 거래일 하루만
    assert _prices(_play([_o("a", "buy", "market", 10)], _bars(flat, flat))) == [(1, "buy", 10, 10_010)]
    # 지정가: 닿으면 지정가, 시가가 더 유리하면 시가, 안 닿으면 하루 뒤 만료 (gtc면 계속 유효)
    assert _prices(_play([_o("a", "buy", "limit", 10, price=9_900)], _bars(flat))) == [(1, "buy", 10, 9_900)]
    assert _prices(_play([_o("a", "buy", "limit", 10, price=10_100)], _bars(flat))) == [(1, "buy", 10, 10_000)]
    dip = (10_000, 10_100, 9_500, 9_700)
    day_only = _play([_o("a", "buy", "limit", 10, price=9_600)], _bars(flat, dip))
    assert day_only.fills == [] and day_only.orders[0].status == "expired"
    assert _prices(_play([_o("a", "buy", "limit", 10, price=9_600, gtc=True)], _bars(flat, dip))) == [(2, "buy", 10, 9_600)]
    # 돌파 매수
    assert _prices(_play([_o("a", "buy", "stop", 10, price=10_150)], _bars(flat))) == [(1, "buy", 10, 10_160)]
    # 손절: 시가가 이미 아래로 뛰어 출발하면 손절 가격이 아니라 시가에 팔림
    buy = _o("a", "buy", "market", 10)
    stop = _o("b", "sell", "stop", 10, day=1, price=9_700, gtc=True)
    assert _prices(_play([buy, stop], _bars(flat, dip)))[-1] == (2, "sell", 10, 9_690)
    gap = (9_000, 9_100, 8_900, 9_000)
    assert _prices(_play([buy, stop], _bars(flat, gap)))[-1] == (2, "sell", 10, 8_990)


def test_trade_engine_trailing_uses_previous_high_only():
    buy = _o("a", "buy", "market", 10)
    trail = _o("b", "sell", "trailing", 10, day=1, trail_pct=5, gtc=True)
    bars = _bars((10_000, 10_000, 10_000, 10_000), (10_000, 12_000, 10_000, 11_800), (11_800, 11_900, 11_300, 11_300))
    # D+2: 고가 12,000이지만 고점은 전날까지(10,000) 기준이라 11,400에 걸리지 않음 → D+3에 11,400에서 발동
    assert _prices(_play([buy, trail], bars))[-1] == (3, "sell", 10, 11_390)


def test_trade_engine_bracket_is_conservative_and_one_cancels_other():
    buy = _o("a", "buy", "market", 10, stop_pct=5, take_pct=5)
    wide = (10_000, 11_000, 9_000, 10_000)
    # 첫날 크게 움직여도 함께 건 주문은 다음 거래일부터. 다음 날 둘 다 닿으면 손절로 봄
    state = _play([buy], _bars(wide, wide))
    assert _prices(state) == [(1, "buy", 10, 10_010), (2, "sell", 10, 9_490)]
    assert {o.label: o.status for o in state.orders if o.group} == {
        "손절(함께 건 주문)": "filled", "익절(함께 건 주문)": "cancelled"}
    assert state.shares == 0 and state.realized == pytest.approx(state.cash - rules.SIM_CASH)


def test_trade_engine_split_volume_limit_and_price_lock():
    flat = (10_000, 10_000, 10_000, 10_000)
    split = _play([_o("a", "buy", "market", 10, splits=3)], _bars(flat, flat, flat, flat))
    assert [(d, q) for d, _s, q, _p in _prices(split)] == [(1, 4), (2, 3), (3, 3)]
    thin = _play([_o("a", "buy", "market", 100)], _bars((*flat, 500)))
    assert _prices(thin) == [(1, "buy", 50, 10_000)] and "거래량" in thin.orders[0].note
    # 상한가에 하루 종일 잠기면 살 수 없고, 하한가에 잠기면 팔 수 없음
    up = _play([_o("a", "buy", "market", 10)], _bars((13_000,) * 4))
    assert up.fills == [] and "상한가" in up.orders[0].note
    down = _play([_o("a", "buy", "market", 10), _o("b", "sell", "market", 10, day=1)], _bars(flat, (7_000,) * 4))
    assert down.shares == 10 and "하한가" in down.orders[1].note
    # 시가가 뛰어 현금이 모자라면 살 수 있는 만큼만
    rich = _play([_o("a", "buy", "market", 998)], _bars((12_000, 12_000, 12_000, 12_000)))
    assert rich.shares == 833 and rich.cash >= 0


def test_trade_engine_review_and_metrics():
    from app.ai_modules.stock_check import trade_engine

    flat = (10_000, 10_000, 10_000, 10_000)
    bars = _bars(flat, *[(10_000, 10_000, 9_400, 9_400)], *[(9_400, 9_400, 9_400, 9_400)] * 5)
    events = [_o("a", "buy", "market", 10), _o("b", "sell", "stop", 10, day=1, price=9_500, gtc=True, memo="손절선"),
              {"cancel": "b", "day": 1}, _o("c", "sell", "market", 10, day=6)]
    events = [{"memo": "", **e} if "cancel" not in e else e for e in events]
    state = _play(events, bars)
    m = trade_engine.metrics(state)
    assert (m["sells"], m["wins"], m["win_rate"]) == (1, 0, 0.0) and m["avg_loss"] < 0
    codes = [r["code"] for r in trade_engine.review(state, events, bars, m)]
    assert codes == ["no_stop", "stop_removed", "no_memo"]


def _trade(client, headers, **body) -> dict:
    return _quiz(client, headers, **body)


def _trade_order(client, headers, play, **body):
    base = {"action": "trade_order", "trade_id": play["trade_id"], "day": play["day"], "side": "buy", "kind": "market"}
    return client.post(RUN_URL, headers=headers, json={**base, **body})


def test_trade_full_play_hides_then_reveals(client):
    headers = _headers(client)
    raw = client.post(RUN_URL, headers=headers, json={"action": "trade_start"}).text
    play = json.loads(raw)["result"]
    assert play["day_label"] == "D0" and play["quote"]["close"] == 10_000 and play["account"]["cash"] == 10_000_000
    candles = play["chart"]["series"]["day"]["candles"]
    assert candles[-1]["label"] == "D0" and candles[-1]["close"] == 10_000

    r = _trade_order(client, headers, play, qty=500, stop_pct=5, take_pct=10, memo="계약 규모가 커서")
    raw += r.text
    assert r.json()["result"]["account"]["available_cash"] < 5_000_000  # 걸어 둔 만큼 묶임
    r = client.post(RUN_URL, headers=headers,
                    json={"action": "trade_advance", "trade_id": play["trade_id"], "day": 0, "until_fill": True, "days": 20})
    raw += r.text
    step = r.json()["result"]
    assert step["day"] == 1 and step["chart"]["series"]["day"]["candles"][-1]["label"] == "D+1"
    assert step["account"]["qty"] == 500 and step["account"]["sellable_qty"] == 0  # 손절·익절이 묶음 (한 번만 셈)
    assert {i["code"] for i in step["indicators"]} == {
        "ma5", "ma20", "ma60", "bb_upper", "bb_lower", "rsi", "macd", "macd_signal"}
    # 같은 넘기기를 두 번 보내도 하루만 넘어감
    again = _trade(client, headers, action="trade_advance", trade_id=play["trade_id"], day=0)
    assert again["day"] == 1
    # 나갔다 와도 이어서
    resumed = _trade(client, headers, action="trade_start")
    assert resumed["resumed"] and resumed["trade_id"] == play["trade_id"] and resumed["day"] == 1
    # 진행 중 응답에는 회사명·실제 날짜·종료 정보가 없음 (가림)
    for secret in ("가온테크", "900101", "2023-03", "20230315", "reveal"):
        assert secret not in raw

    end = _trade(client, headers, action="trade_advance", trade_id=play["trade_id"], day=1, days=20)
    final = end["final"]
    assert end["day"] == 20 and end["chart"] is None and final["reveal"]["stock"]["name"] == "가온테크"
    assert [(f["day"], f["side"]) for f in end["fills"]][0] == ("D+1", "buy")
    assert end["fills"][1]["side"] == "sell" and end["fills"][1]["realized"] > 0  # 익절
    assert len(final["equity"]) == 21 and final["base_price"] == 1000
    # 복기용 지표: 공개 차트의 날짜에 맞고, 진행 중에 본 값과 같음 (가격 지표는 실제 가격 = 가상 가격 ÷ 10)
    shown = {i["code"]: i["points"] for i in end["indicators"]}
    seen = {i["code"]: i["points"] for i in step["indicators"]}
    assert set(shown) == set(seen)
    times = [c["time"] for c in final["chart"]["series"]["day"]["candles"]]
    assert all([p["time"] for p in shown[code]] == times for code in ("rsi", "macd", "ma20"))
    d1 = times[61]  # D-60부터라 D+1은 62번째
    for code, scale in (("ma20", 10), ("bb_upper", 10), ("macd", 10), ("rsi", 1)):
        value = next(p["value"] for p in shown[code] if p["time"] == d1)
        assert value * scale == pytest.approx(seen[code][-1]["value"], abs=0.1), code
    assert final["metrics"]["wins"] == 1 and final["benchmarks"][0]["return_pct"] > final["metrics"]["return_pct"]
    assert _trade_order(client, headers, end, qty=1).status_code == 409  # 끝난 판에는 주문 못 함
    rows = _trade(client, headers, action="trade_history")["rows"]
    assert [(r["company"], r["sells"]) for r in rows] == [("가온테크", 1)]
    # 본 사례는 다른 훈련에도 다시 나오지 않음
    quiz_id = _quiz(client, headers, action="quiz_next")["question"]["quiz_id"]
    db = SessionLocal()
    try:
        assert db.get(StockCheckQuizCase, quiz_id).corp_name == "누리소재"
    finally:
        db.close()


def test_trade_rejects_bad_orders_and_other_users(client):
    headers = _headers(client)
    play = _trade(client, headers, action="trade_start")
    bad = [
        {"qty": 0}, {"qty": 1, "kind": "limit"}, {"qty": 1, "price": 9_000}, {"qty": 1, "kind": "limit", "price": 9_005},
        {"qty": 1, "kind": "trailing", "trail_pct": 5}, {"qty": 1, "splits": 3}, {"qty": 5, "side": "sell", "stop_pct": 5},
        {"qty": 1000}, {"qty": 1, "side": "sell"}, {"qty": 1, "kind": "stop", "price": 9_000},
    ]
    for body in bad:
        assert _trade_order(client, headers, play, **body).status_code == 422, body
    # 걸어 둔 매수만큼 현금이 묶이고, 취소하면 풀림
    play = _trade_order(client, headers, play, qty=900, kind="limit", price=9_000, gtc=True).json()["result"]
    assert _trade_order(client, headers, play, qty=300).status_code == 422
    order_id = play["orders"][0]["id"]
    cancel = {"action": "trade_cancel", "trade_id": play["trade_id"], "day": 0, "order_id": order_id}
    assert _trade(client, headers, **cancel)["orders"][0]["status"] == "cancelled"
    assert client.post(RUN_URL, headers=headers, json=cancel).status_code == 422
    assert _trade_order(client, headers, play, qty=300, stop_pct=5).status_code == 200
    # 지난 날짜 화면에서 낸 주문은 거절
    now = _trade(client, headers, action="trade_advance", trade_id=play["trade_id"], day=0)
    assert _trade_order(client, headers, play, qty=1).status_code == 409
    # 손절이 묶은 수량은 바로 못 팔지만, 매도 예약을 취소하고 내면 됨
    assert _trade_order(client, headers, now, side="sell", qty=300).status_code == 422
    r = _trade_order(client, headers, now, side="sell", qty=300, cancel_sells=True)
    assert r.status_code == 200 and [o["status"] for o in r.json()["result"]["orders"]].count("open") == 1

    other = _login(client, "trade_other")
    assert _trade_order(client, other, now, qty=1).status_code == 404
    assert _trade(client, other, action="trade_history")["rows"] == []


def test_stock_check_quiz_edge_fallbacks_and_window_guards(monkeypatch):
    """Cover stock_check/quiz.py fallback, window rejection, figure loading, and AI error guard branches."""
    import asyncio
    from datetime import date, timedelta
    from types import SimpleNamespace
    from app.ai_modules.stock_check import quiz
    from app.ai_modules.stock_check.providers import Price
    from app.ai_modules.stock_check.schema import ModelAnswer

    # _window rejections: no date >= event, >7d gap, insufficient days, zero volume
    d0 = date(2026, 6, 1)
    assert quiz._window([], d0) is None
    assert quiz._window([Price(d0 + timedelta(days=10), 100, 110, 90, 100, 1000)], d0) is None
    short_prices = [Price(d0 - timedelta(days=5) + timedelta(days=i), 100, 110, 90, 100, 1000) for i in range(10)]
    assert quiz._window(short_prices, d0) is None
    zero_vol_prices = [Price(d0 - timedelta(days=300) + timedelta(days=i), 100, 110, 90, 100, 0 if i == 300 else 1000) for i in range(340)]
    assert quiz._window(zero_vol_prices, d0) is None

    # _needs_figures & _stored_answer
    assert quiz._needs_figures({"disclosure": {"kind_label": "공급계약 체결"}}) is True
    assert quiz._needs_figures({"disclosure": {"kind_label": "유상증자", "figures": []}, "figures_v": 1}) is True
    assert quiz._needs_figures({"disclosure": {"kind_label": "유상증자", "figures": []}, "figures_v": 2}) is False
    assert quiz._stored_answer(SimpleNamespace(model_answer="{bad")) is None
    assert quiz._stored_answer(SimpleNamespace(model_answer='{"v": 1, "text": "x", "technical": "y"}')) is None

    # _fallback_text & _fallback_technical
    fake_case = SimpleNamespace(correct_choice="up", return_pct=12.5, model_answer="")
    path = {"high_day": 5, "high_pct": 18.0, "low_day": 2, "low_pct": -3.0}
    assert "+12.5%" in quiz._fallback_text(fake_case, path)
    assert quiz._fallback_technical(fake_case, [], []) == ""
    fb_tech = quiz._fallback_technical(
        fake_case,
        [{"tone": "up"}, {"tone": "down"}],
        [{"name": "손절선", "day": 3, "exit_return_pct": -5.0}],
    )
    assert "손절선" in fb_tech and "D+3" in fb_tech

    # _fetch_figures edge returns (None text, None major_report, earnings, rights)
    class _FakeProv:
        async def disclosure_text(self, rcept_no):
            return None if rcept_no == "empty" else "매출액 100억 영업이익 20억 당기순이익 10억"

        async def major_report(self, _api, _corp, _dt, rcept_no):
            return None if rcept_no == "empty" else {"nstk_ostk_cnt": "1,000,000", "bfic_tisstk_ostk": "10,000,000", "fdpp_fclt": "10000000000"}

    d1 = Price(d0, 1000, 1100, 900, 1000, 5000, market_cap=100_000_000_000)
    assert asyncio.run(quiz._fetch_figures(_FakeProv(), "supply", "c", "empty", "20260601", d1)) is None
    assert asyncio.run(quiz._fetch_figures(_FakeProv(), "cb", "c", "empty", "20260601", d1)) is None
    assert asyncio.run(quiz._fetch_figures(_FakeProv(), "rights", "c", "ok", "20260601", d1)) is not None

    # _model_answer exception fallback & hallucinated number fallback
    data = {
        "kind_label": "전환사채 발행",
        "meaning": "자금 조달",
        "facts": [{"label": "사실1"}],
        "reveal": {"figures": [{"name": "비율", "value": "5%", "basis": "시총"}]},
        "path": path,
        "technical": [{"name": "RSI", "value": "55", "tone": "up", "label": "보통"}],
        "checkpoints": [{"name": "손절선", "day": 3, "exit_return_pct": -5.0}],
    }

    class _ErrOpenAI:
        async def chat_json(self, *_a, **_kw):
            raise RuntimeError("boom")

    class _BadNumOpenAI:
        async def chat_json(self, *_a, **_kw):
            return ModelAnswer(text="주가가 999.9% 올랐습니다.", technical="설명")

    ctx_err = SimpleNamespace(openai=_ErrOpenAI())
    t1, tech1 = asyncio.run(quiz._model_answer(ctx_err, fake_case, data))
    assert "+12.5%" in t1 and "손절선" in tech1

    ctx_bad = SimpleNamespace(openai=_BadNumOpenAI())
    t2, tech2 = asyncio.run(quiz._model_answer(ctx_bad, fake_case, data))
    assert "+12.5%" in t2 and "손절선" in tech2

