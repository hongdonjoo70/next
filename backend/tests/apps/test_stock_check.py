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
import os
import sys
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.ai_modules.stock_check import MODULE, rules, team_entry
from app.ai_modules.stock_check.models import StockCheckCorp, StockCheckPrice, StockCheckQuizCase, StockCheckResult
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
        "name": "주식 정보 30초 체크 테스터",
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
    assert [s["code"] for s in result["risk_signals"]] == ["scam_phrase", "surge", "market_warning", "funding"]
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
    assert {m["type"] for m in month["markers"]} == {"surge_start", "market_warning", "funding", "received"}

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
    assert [s["code"] for s in result["risk_signals"]] == ["no_disclosure"]


def test_unknown_stock_cannot_be_verified(client):
    result = _check(client, "어떤회사 2025년 매출 1조")
    assert result["stock"] is None
    assert result["claims"][0]["grade"] == "확인 불가"
    assert result["risk_signals"] == []  # 종목을 모르면 공시 여부는 신호로 쓰지 않음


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
