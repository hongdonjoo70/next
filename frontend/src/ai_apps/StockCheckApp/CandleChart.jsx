import { useEffect, useMemo, useRef, useState } from 'react';
import { CandlestickSeries, HistogramSeries, createChart, createSeriesMarkers } from 'lightweight-charts';

// 캔들 차트. 서버가 준 시세와 표시 지점을 그대로 그립니다 (화면에서 판정하지 않음).
// 일봉·주봉·월봉은 서버가 미리 묶어 보내고, 화면은 버튼으로 고르기만 합니다.

// 한국식 색: 오름 빨강, 내림 파랑 (미국식과 반대)
const UP = '#ef4444';
const DOWN = '#3b82f6';

const UNITS = [
  ['day', '일봉'],
  ['week', '주봉'],
  ['month', '월봉'],
];

// 차트 위 글자는 가장자리에서 잘리지 않게 짧게, 전체 설명은 차트 아래 목록에 둡니다.
const MARKER_STYLE = {
  surge_start: { color: '#f97316', shape: 'arrowUp', position: 'belowBar', text: '급등' },
  market_warning: { color: '#dc2626', shape: 'circle', position: 'aboveBar', text: '경보' },
  // 전환사채·유상증자 결정: 새 주식이 풀릴 수 있는 날이라 위험 신호와 같은 계열(보라)로 구분
  funding: { color: '#7c3aed', shape: 'square', position: 'aboveBar', text: '조달' },
  received: { color: '#334155', shape: 'arrowDown', position: 'aboveBar', text: '체크' },
  // 판단 훈련 정답 공개용
  event: { color: '#0f172a', shape: 'arrowDown', position: 'aboveBar', text: '공시' },
  entry: { color: '#059669', shape: 'arrowUp', position: 'belowBar', text: '실행' },
  high: { color: '#ef4444', shape: 'circle', position: 'aboveBar', text: '최고' },
  low: { color: '#3b82f6', shape: 'circle', position: 'belowBar', text: '최저' },
  exit: { color: '#334155', shape: 'square', position: 'aboveBar', text: 'D+20' },
  // 기술적 대응 지점
  ma20_cross: { color: '#a16207', shape: 'circle', position: 'belowBar', text: '20일선' },
  stop_loss: { color: '#1d4ed8', shape: 'square', position: 'belowBar', text: '손절' },
  trailing: { color: '#9a3412', shape: 'square', position: 'aboveBar', text: '-10%' },
  // 모의 대응 체결 지점. 매수는 아래 빨강 화살표, 매도는 위 파랑 화살표
  sim_buy: { color: '#dc2626', shape: 'arrowUp', position: 'belowBar', text: '매수' },
  sim_sell: { color: '#2563eb', shape: 'arrowDown', position: 'aboveBar', text: '매도' },
};

const DEFAULT_NOTE = '시세: 금융위원회 주식시세정보(전일 종가 기준). 차트는 과거 사실 확인용이며 매매 신호가 아닙니다.';

// 라이브러리가 넘겨주는 시간 값(문자열 또는 {year, month, day})을 'YYYY-MM-DD'로 맞춥니다.
function timeKey(time) {
  if (typeof time === 'string') return time;
  if (time && typeof time === 'object') {
    const pad = (n) => String(n).padStart(2, '0');
    return `${time.year}-${pad(time.month)}-${pad(time.day)}`;
  }
  return new Date(time * 1000).toISOString().slice(0, 10);
}

export default function CandleChart({ chart, note = DEFAULT_NOTE, testId = 'stock-check-chart' }) {
  const containerRef = useRef(null);
  const available = UNITS.filter(([key]) => chart.series[key]?.candles.length);
  const [unit, setUnit] = useState(available[0]?.[0] ?? 'day');
  const current = chart.series[unit] ?? available.map(([key]) => chart.series[key])[0];

  // 훈련 문제는 실제 날짜를 숨기고 'D-5' 같은 글자를 눈금에 씁니다. 글자가 있으면 그것으로 바꿔 보여 줍니다.
  const labels = useMemo(
    () => new Map(current.candles.filter((c) => c.label).map((c) => [c.time, c.label])),
    [current]
  );

  useEffect(() => {
    // 차트 라이브러리는 React가 아니라 DOM에 직접 그리므로, useEffect에서 만들고 정리(remove)까지 직접 합니다.
    const el = containerRef.current;
    const formatTime = (time) => labels.get(timeKey(time)) ?? '';
    const instance = createChart(el, {
      width: el.clientWidth,
      height: 280,
      layout: {
        background: { color: '#ffffff' },
        textColor: '#475569',
        attributionLogo: true, // 라이선스(Apache-2.0) 고지 조건: TradingView 로고를 끄지 않습니다
      },
      grid: { vertLines: { color: '#f1f5f9' }, horzLines: { color: '#f1f5f9' } },
      timeScale: { borderColor: '#e2e8f0', ...(labels.size ? { tickMarkFormatter: formatTime } : {}) },
      ...(labels.size ? { localization: { timeFormatter: formatTime } } : {}),
      rightPriceScale: { borderColor: '#e2e8f0' },
    });

    const candles = instance.addSeries(CandlestickSeries, {
      upColor: UP,
      downColor: DOWN,
      borderUpColor: UP,
      borderDownColor: DOWN,
      wickUpColor: UP,
      wickDownColor: DOWN,
    });
    candles.setData(current.candles.map(({ time, open, high, low, close }) => ({ time, open, high, low, close })));

    // 거래량은 같은 차트 아래쪽 20%에 막대로 겹쳐 그립니다 (별도 가격 축)
    const volume = instance.addSeries(HistogramSeries, { priceFormat: { type: 'volume' }, priceScaleId: '' });
    volume.priceScale().applyOptions({ scaleMargins: { top: 0.8, bottom: 0 } });
    volume.setData(
      current.candles.map((c) => ({ time: c.time, value: c.volume, color: c.close >= c.open ? '#fecaca' : '#bfdbfe' }))
    );

    createSeriesMarkers(
      candles,
      current.markers.map((m) => ({ time: m.time, ...MARKER_STYLE[m.type] }))
    );
    instance.timeScale().fitContent();

    // 창 크기가 바뀌거나, 숨겨진 탭이 다시 보일 때 차트 폭을 맞춥니다
    const observer = new ResizeObserver(() => instance.applyOptions({ width: el.clientWidth }));
    observer.observe(el);
    return () => {
      observer.disconnect();
      instance.remove();
    };
  }, [current, labels]);

  return (
    <div className="rounded-xl border border-slate-200 bg-white p-3">
      {available.length > 1 && (
        <div className="mb-2 flex gap-1">
          {available.map(([key, name]) => (
            <button
              key={key}
              type="button"
              data-testid={`${testId}-unit-${key}`}
              onClick={() => setUnit(key)}
              className={`rounded-md px-2.5 py-1 text-xs font-medium ${
                unit === key ? 'bg-slate-900 text-white' : 'bg-slate-100 text-slate-600'
              }`}
            >
              {name}
            </button>
          ))}
        </div>
      )}
      <div data-testid={testId} ref={containerRef} className="w-full" />
      {/* 차트 위 표시를 글로도 보여 줍니다 (화면 읽기 프로그램·테스트용) */}
      <ul className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-xs text-slate-500">
        {current.markers.map((m) => (
          <li key={`${m.type}-${m.time}-${m.label}`} data-testid={`${testId}-marker`}>
            <span style={{ color: MARKER_STYLE[m.type].color }}>●</span> {labels.get(m.time) ?? m.time} {m.label}
          </li>
        ))}
      </ul>
      <p className="mt-1 text-[11px] text-slate-400">{note}</p>
    </div>
  );
}
