"""차트 응답 만들기: 일봉을 주봉·월봉으로 묶고, 표시 지점을 각 봉에 붙입니다.

서버에서 묶는 이유: 화면 코드보다 pytest로 확인하기 쉽고, 훈련 문제에서는 묶은 뒤에 가격을 지수로 바꿔야
실제 가격이 화면으로 새지 않기 때문입니다.
"""

from dataclasses import dataclass
from datetime import date, timedelta
from typing import Optional

from .providers import Price
from .schema import Candle, Chart, ChartMarker, ChartSeries

SHOW = {"day": 60, "week": 52, "month": 12}  # 봉 단위별로 보여 줄 개수 (일봉 60거래일, 주봉 1년, 월봉 1년)
FAKE_START = date(2000, 1, 3)  # 훈련 문제의 가짜 날짜 시작점 (차트 라이브러리는 날짜가 꼭 필요함)


@dataclass(frozen=True)
class Bar:
    first_day: date  # 봉에 들어간 첫 거래일 (차트의 시간 값)
    last_day: date  # 마지막 거래일 (표시 지점이 이 봉에 속하는지 볼 때 씀)
    open: float
    high: float
    low: float
    close: float
    volume: float


def _key(day: date, unit: str):
    if unit == "week":
        return day - timedelta(days=day.weekday())  # 그 주 월요일
    if unit == "month":
        return (day.year, day.month)
    return day


def aggregate(prices: list[Price], unit: str) -> list[Bar]:
    """일봉 → 봉: 첫날 시가, 기간 최고가·최저가, 마지막 날 종가, 거래량 합."""
    bars: list[Bar] = []
    group: list[Price] = []
    for p in prices:
        if group and _key(p.day, unit) != _key(group[0].day, unit):
            bars.append(_merge(group))
            group = []
        group.append(p)
    if group:
        bars.append(_merge(group))
    return bars


def _merge(group: list[Price]) -> Bar:
    return Bar(
        first_day=group[0].day,
        last_day=group[-1].day,
        open=group[0].open,
        high=max(p.high for p in group),
        low=min(p.low for p in group),
        close=group[-1].close,
        volume=sum(p.volume for p in group),
    )


@dataclass(frozen=True)
class Mask:
    """훈련 문제용 가림: 가격은 base_close = 100, 거래량은 base_volume = 100 지수, 날짜는 D-n 글자."""

    base_close: float
    base_volume: float
    d_index: dict[date, int]  # 거래일 → n (공시일 D0 기준)


def _label(n: int) -> str:
    return "D0" if n == 0 else f"D{n:+d}"


def build_chart(
    prices: list[Price],
    markers: list[tuple[date, str, str]],  # (날짜, 종류, 글자)
    mask: Optional[Mask] = None,
    show: Optional[dict[str, int]] = None,
) -> Optional[Chart]:
    if not prices:
        return None
    series = {}
    for unit, count in (show or SHOW).items():
        bars = aggregate(prices, unit)[-count:]
        candles = []
        for k, b in enumerate(bars):
            if mask is None:
                candles.append(
                    Candle(time=b.first_day.isoformat(), open=b.open, high=b.high, low=b.low, close=b.close, volume=b.volume)
                )
                continue
            ratio = 100 / mask.base_close
            candles.append(
                Candle(
                    # 가짜 날짜를 하루씩 늘려 씁니다. 라이브러리는 날짜 간격과 상관없이 봉을 같은 폭으로 그립니다.
                    time=(FAKE_START + timedelta(days=k)).isoformat(),
                    open=round(b.open * ratio, 2),
                    high=round(b.high * ratio, 2),
                    low=round(b.low * ratio, 2),
                    close=round(b.close * ratio, 2),
                    volume=round(b.volume / mask.base_volume * 100, 1),
                    label=_label(mask.d_index[b.last_day]),
                )
            )
        series[unit] = ChartSeries(candles=candles, markers=_snap_markers(bars, candles, markers))
    return Chart(series=series)


def _snap_markers(bars: list[Bar], candles: list[Candle], markers: list[tuple[date, str, str]]) -> list[ChartMarker]:
    """표시 지점을 그 날이 속한 봉에 붙입니다. 보여 주는 범위 밖(더 오래된 날)은 뺍니다.
    휴일처럼 거래일이 아닌 날은 바로 다음 봉에 붙입니다."""
    out = []
    for day, kind, label in markers:
        for b, c in zip(bars, candles):
            if day <= b.last_day:
                if day >= bars[0].first_day:
                    out.append(ChartMarker(time=c.time, type=kind, label=label))
                break
    out.sort(key=lambda m: m.time)  # 차트 라이브러리 요구사항: 시간순
    return out
