// 운세 기간 3단계(설계서 §14): 기간 고르는 단추, 주간 막대, 월간 달력.
// 점수·좋은 날은 모두 서버가 정해 보내고, 화면은 그리기만 한다 (주간 수요일 점수 = 수요일의 오늘 운세 점수).
import { useState } from 'react';

const PERIODS = [
  ['day', '오늘'],
  ['week', '이번 주'],
  ['month', '이번 달'],
];

// 백엔드 saju.py의 _RELATIONS 이름과 같다. 날짜 칸에는 key만 오므로 화면에서 이름으로 바꾼다.
const RELATION_LABELS = {
  same: '같은 기운의 날',
  supported: '도움을 받는 날',
  giving: '기운을 나누는 날',
  leading: '내가 이끄는 날',
  resting: '쉬어 가는 날',
};

export function periodLabel(period, offset) {
  if (period === 'day') return '오늘';
  return `${offset ? '다음' : '이번'} ${period === 'week' ? '주' : '달'}`;
}

const seg = (on) =>
  `flex-1 rounded-lg py-1.5 text-sm transition ${
    on ? 'bg-white font-semibold text-violet-700 shadow-sm' : 'text-slate-500 hover:text-violet-600'
  }`;

export function PeriodPicker({ prefix, period, offset, onChange, disabled }) {
  return (
    <div className="space-y-1.5">
      <div role="group" aria-label="운세 기간" className="flex gap-1 rounded-xl bg-slate-100 p-1">
        {PERIODS.map(([k, label]) => (
          <button
            key={k}
            type="button"
            data-testid={`daily-pause-${prefix}-period-${k}`}
            aria-pressed={period === k}
            disabled={disabled}
            onClick={() => onChange(k, 0)}
            className={seg(period === k)}
          >
            {label}
          </button>
        ))}
      </div>
      {period !== 'day' && (
        <div role="group" aria-label="이번 또는 다음" className="flex justify-end gap-1 text-xs">
          {[0, 1].map((n) => (
            <button
              key={n}
              type="button"
              data-testid={`daily-pause-${prefix}-offset-${n}`}
              aria-pressed={offset === n}
              disabled={disabled}
              onClick={() => onChange(period, n)}
              className={`rounded-full border px-3 py-1 transition ${
                offset === n ? 'border-violet-400 bg-violet-50 text-violet-700' : 'border-slate-200 text-slate-500 hover:border-violet-300'
              }`}
            >
              {periodLabel(period, n)}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

// 날짜를 눌렀을 때 보여 줄 한 줄 설명. 서버 prompt.py _FLOW_BY_OVERALL, saju.py _RELATIONS 문구와 같게 맞춘다.
// (날짜 칸에는 점수·단계·관계 key만 오므로, 새 API 없이 화면에서 바로 설명할 수 있게 여기에도 둔다.)
// 키는 총운 '단계'(1~5): 100점을 단계로 나누는 규칙은 서버(grades.py)가 정해 day.grade로 보내 준다.
const FLOW_BY_GRADE = {
  5: '기분 좋은 흐름이 이어져요.',
  4: '차분히 해 나가면 좋은 결과가 따라와요.',
  3: '무난하게 흘러가요. 중간중간 쉬는 시간을 꼭 챙겨 주세요.',
  2: '속도를 조금 늦춰도 괜찮아요. 무리하지 말고 쉬어 가요.',
  1: '해야 할 일은 줄이고 나를 돌보는 시간을 넉넉히 챙겨 주세요.',
};
const RELATION_TEXT = {
  same: '오늘의 기운이 나와 같아 편안하게 내 속도대로 가기 좋아요.',
  supported: '오늘의 기운이 나를 살려 주는 날이에요.',
  giving: '내 기운을 주변에 나눠 주는 날이라 조금 쉽게 지칠 수 있어요.',
  leading: '내가 흐름을 이끌 수 있는 날이에요. 다만 힘을 너무 주지는 마세요.',
  resting: '바깥의 기운이 센 날이라 무리하지 않고 쉬어 가면 좋아요.',
};

export const md = (iso) => `${Number(iso.slice(5, 7))}월 ${Number(iso.slice(8, 10))}일`;

// 총운 단계 1~5를 진하기 5단계로 (1단계 30~44점 … 5단계 90~100점, 설계서 §16-3).
export const CELL = {
  // 이웃한 단계가 한눈에 구분되도록 진하기를 한 칸씩 건너뛰며 고른다 (1단계는 보라가 아닌 회색).
  1: 'bg-slate-100 text-slate-500',
  2: 'bg-violet-100 text-violet-800',
  3: 'bg-violet-300 text-violet-950',
  4: 'bg-violet-500 text-white',
  5: 'bg-violet-700 text-white',
};
export const GRADE_LEGEND = [
  [1, '30~'],
  [2, '45~'],
  [3, '60~'],
  [4, '75~'],
  [5, '90~'],
];

// 고른 날짜 한 칸의 자세한 내용. 아무것도 안 골랐으면 누르라는 안내만 보인다.
function DayDetail({ result, day }) {
  if (!day) {
    return <p className="mt-2 text-center text-[11px] text-slate-400">날짜를 누르면 그날 운세를 자세히 볼 수 있어요.</p>;
  }
  const isBest = result.best_days.includes(day.date);
  const isRest = result.rest_days.includes(day.date);
  return (
    <div
      data-testid={`daily-pause-${result.mode}-selected-day`}
      aria-live="polite"
      className="mt-2 rounded-lg bg-violet-50 px-3 py-2 text-xs text-slate-700 ring-1 ring-violet-100"
    >
      <p className="flex flex-wrap items-center gap-1.5">
        <span className="font-semibold text-violet-800">
          {md(day.date)}({day.weekday}){day.date === result.date ? ' · 오늘' : ''}
        </span>
        <span className={`rounded px-1.5 py-0.5 font-medium ${CELL[day.grade] ?? CELL[3]}`}>
          총운 {day.overall}점 · {day.label}
        </span>
        {isBest && <span className="rounded bg-amber-100 px-1.5 py-0.5 font-medium text-amber-800">★ 힘내기 좋은 날</span>}
        {isRest && <span className="rounded bg-sky-100 px-1.5 py-0.5 font-medium text-sky-800">☾ 쉬어 가기 좋은 날</span>}
      </p>
      <p className="mt-1">{FLOW_BY_GRADE[day.grade] ?? FLOW_BY_GRADE[3]}</p>
      {day.relation_key && (
        <p className="mt-1">
          <span className="font-medium text-violet-800">{RELATION_LABELS[day.relation_key]}</span> — {RELATION_TEXT[day.relation_key]}
        </p>
      )}
    </div>
  );
}

function DayMarks({ result }) {
  const best = result.best_days.map(md).join(', ');
  const rest = result.rest_days.map(md).join(', ');
  return (
    <div className="mt-3 space-y-1 text-xs">
      <p>
        <span className="mr-1 rounded bg-amber-100 px-1.5 py-0.5 font-medium text-amber-800">힘내기 좋은 날</span>
        <span data-testid={`daily-pause-${result.mode}-best-days`} className="text-slate-700">{best}</span>
      </p>
      <p>
        <span className="mr-1 rounded bg-sky-100 px-1.5 py-0.5 font-medium text-sky-800">쉬어 가기 좋은 날</span>
        <span className="text-slate-700">{rest}</span>
      </p>
    </div>
  );
}

function WeekBars({ result, selected, onSelect }) {
  const best = new Set(result.best_days);
  const rest = new Set(result.rest_days);
  return (
    <div data-testid={`daily-pause-${result.mode}-week`}>
      <div className="flex items-end gap-1.5" style={{ height: 120 }}>
        {result.days.map((d) => {
          const isToday = d.date === result.date;
          const color = best.has(d.date) ? 'bg-amber-400' : rest.has(d.date) ? 'bg-sky-300' : 'bg-violet-300';
          return (
            // 막대 한 칸 전체를 버튼으로: 손가락으로 누르기 쉽고 키보드(Tab·Enter)로도 고를 수 있다.
            <button
              type="button"
              key={d.date}
              data-testid={`daily-pause-${result.mode}-day-${d.date}`}
              aria-pressed={selected === d.date}
              aria-label={`${md(d.date)} ${d.weekday}요일 총운 ${d.overall}점`}
              onClick={() => onSelect(d.date)}
              className={`flex h-full min-w-0 flex-1 flex-col items-center justify-end gap-1 rounded-md pb-0.5 transition ${
                selected === d.date ? 'bg-violet-50 ring-2 ring-violet-400' : 'hover:bg-violet-50/60'
              }`}
            >
              <span className="text-[10px] text-slate-500">{d.overall}</span>
              {/* 막대 높이 = 총운. 가장 낮은 30점도 막대가 보이도록 20점을 바닥으로 깔고 잰다 (30점 → 8px, 100점 → 68px). */}
              <div className={`w-full rounded-t-md ${color}`} style={{ height: `${Math.round((d.overall - 20) * 0.85)}px` }} />
              <span className={`text-xs ${isToday ? 'font-bold text-violet-700' : 'text-slate-600'}`}>{d.weekday}</span>
              <span className={`text-[10px] ${isToday ? 'font-bold text-violet-700' : 'text-slate-400'}`}>
                {isToday ? '오늘' : Number(d.date.slice(8, 10))}
              </span>
            </button>
          );
        })}
      </div>
      <DayDetail result={result} day={result.days.find((d) => d.date === selected)} />
      <DayMarks result={result} />
    </div>
  );
}

function MonthCalendar({ result, selected, onSelect }) {
  const best = new Set(result.best_days);
  const rest = new Set(result.rest_days);
  // 1일이 무슨 요일인지만큼 앞을 비운다 (달력은 월요일부터 시작: 주간 운세와 같은 기준).
  const lead = '월화수목금토일'.indexOf(result.days[0].weekday);
  return (
    // 넓은 화면에서 정사각형 칸이 너무 커지지 않게 폭을 제한한다.
    <div data-testid={`daily-pause-${result.mode}-calendar`} className="mx-auto max-w-xs">
      <div className="grid grid-cols-7 gap-1 text-center text-[11px] text-slate-400">
        {'월화수목금토일'.split('').map((w) => (
          <span key={w}>{w}</span>
        ))}
      </div>
      <div className="mt-1 grid grid-cols-7 gap-1">
        {Array.from({ length: lead }, (_, i) => (
          <span key={`e${i}`} />
        ))}
        {result.days.map((d) => {
          const isToday = d.date === result.date;
          const mark = best.has(d.date) ? '★' : rest.has(d.date) ? '☾' : '';
          return (
            <button
              type="button"
              key={d.date}
              data-testid={`daily-pause-${result.mode}-day-${d.date}`}
              aria-pressed={selected === d.date}
              aria-label={`${md(d.date)} ${d.weekday}요일 총운 ${d.overall}점`}
              onClick={() => onSelect(d.date)}
              // 고른 날은 진한 테두리, 오늘은 보라 테두리. 둘이 겹치면 고른 표시가 이긴다.
              className={`relative flex aspect-square items-center justify-center rounded-md text-xs transition ${CELL[d.grade] ?? CELL[3]} ${
                selected === d.date
                  ? 'ring-2 ring-amber-500 ring-offset-1'
                  : isToday
                    ? 'ring-2 ring-violet-700 ring-offset-1'
                    : 'hover:brightness-95'
              }`}
            >
              {Number(d.date.slice(8, 10))}
              {mark && <span className={`absolute right-0.5 top-0 text-[9px] ${mark === '★' ? 'text-amber-500' : 'text-sky-600'}`}>{mark}</span>}
            </button>
          );
        })}
      </div>
      <p className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 text-[11px] text-slate-500">
        <span>총운</span>
        {GRADE_LEGEND.map(([g, text]) => (
          <span key={g} className="flex items-center gap-1">
            <span className={`inline-block h-3 w-3 rounded ${CELL[g]}`} /> {text}
          </span>
        ))}
        <span className="text-amber-500">★ 힘내기</span>
        <span className="text-sky-600">☾ 쉬어 가기</span>
      </p>
      <DayDetail result={result} day={result.days.find((d) => d.date === selected)} />
      <DayMarks result={result} />
    </div>
  );
}

function RelationCounts({ result }) {
  const items = Object.entries(result.relation_counts).sort((a, b) => b[1] - a[1]);
  if (!items.length) return null;
  return (
    <div data-testid={`daily-pause-${result.mode}-relations`} className="mt-3 flex flex-wrap gap-1.5 text-xs">
      {items.map(([k, n]) => (
        <span key={k} className="rounded-full border border-violet-200 bg-white px-2.5 py-0.5 text-violet-800">
          {RELATION_LABELS[k] ?? k} {n}일
        </span>
      ))}
    </div>
  );
}

export function PeriodChart({ result }) {
  if (!result.period || result.period === 'day') return null;
  // 기간이 바뀌면 고른 날짜를 비우려고 key로 새로 그린다 (지난 주 날짜가 남아 있지 않게).
  return <PeriodChartBody key={`${result.mode}-${result.range_start}`} result={result} />;
}

function PeriodChartBody({ result }) {
  const [selected, setSelected] = useState(null);
  // 같은 날을 다시 누르면 닫는다.
  const onSelect = (iso) => setSelected((cur) => (cur === iso ? null : iso));
  const Chart = result.period === 'week' ? WeekBars : MonthCalendar;
  return (
    <div className="mt-4 rounded-lg bg-white/70 p-3 ring-1 ring-violet-100">
      <Chart result={result} selected={selected} onSelect={onSelect} />
      <RelationCounts result={result} />
    </div>
  );
}
