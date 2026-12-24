// 별자리·사주 공통 결과 카드: 점수, 행운 항목, 운세 글. 주간·월간이면 막대·달력도 함께 (설계서 §14).
import { PeriodChart, periodLabel } from './PeriodViews';

// 총운은 100점 게이지로 따로 보여 주고(설계서 §16), 나머지 세 점수만 별 5개로.
export const SCORE_LABELS = [
  ['work', '일'],
  ['relation', '관계'],
  ['rest', '휴식'],
];

export function Stars({ value }) {
  return (
    <span className="tracking-wider text-violet-500" aria-label={`5점 중 ${value}점`}>
      {'★'.repeat(value)}
      <span className="text-slate-200">{'★'.repeat(5 - value)}</span>
    </span>
  );
}

// 총운: 「82점 · 좋음」과 가로 막대. 막대 길이는 100점 대비 비율이다.
export function OverallGauge({ scores, isPeriod }) {
  return (
    <div data-testid="daily-pause-fortune-overall">
      <div className="flex items-baseline justify-between text-sm">
        <span className="text-slate-600">{isPeriod ? '총운 평균' : '총운'}</span>
        <span>
          <span className="text-2xl font-bold text-violet-700">{scores.overall}</span>
          <span className="text-xs text-slate-400">/100</span>
          <span className="ml-2 rounded-full bg-violet-100 px-2 py-0.5 text-xs font-medium text-violet-800">
            {scores.overall_label}
          </span>
        </span>
      </div>
      <div
        className="mt-1.5 h-2 overflow-hidden rounded-full bg-slate-100"
        role="meter"
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={scores.overall}
        aria-label={`총운 100점 중 ${scores.overall}점, ${scores.overall_label}`}
      >
        <div className="h-full rounded-full bg-gradient-to-r from-violet-300 to-violet-600" style={{ width: `${scores.overall}%` }} />
      </div>
    </div>
  );
}

export default function FortuneResult({ result, children }) {
  const isPeriod = result.period && result.period !== 'day';
  return (
    <div data-testid="daily-pause-fortune-result" className="mt-6 rounded-xl border border-violet-100 bg-violet-50/40 p-5">
      <p data-testid="daily-pause-fortune-range" className="text-xs text-slate-400 mb-2">
        {isPeriod
          ? `${periodLabel(result.period, result.offset)} · ${result.range_start} ~ ${result.range_end}`
          : `${result.date} 기준`}
      </p>
      {children}
      <PeriodChart result={result} />
      {isPeriod && <p className="mt-4 text-xs font-medium text-slate-500">기간 평균 점수</p>}

      <div className={isPeriod ? 'mt-1' : 'mt-4'}>
        <OverallGauge scores={result.scores} isPeriod={isPeriod} />
      </div>
      {/* 휴대폰: 한 줄에 하나(이름 왼쪽·별 오른쪽). 넓은 화면: 세 점수를 왼쪽에 나란히 모은다. */}
      <div className="mt-3 grid grid-cols-1 gap-y-2 text-sm sm:flex sm:flex-wrap sm:gap-x-10">
        {SCORE_LABELS.map(([key, label]) => (
          <div key={key} className="flex items-center justify-between sm:justify-start sm:gap-3">
            <span className="text-slate-600">{label}</span>
            <Stars value={result.scores[key]} />
          </div>
        ))}
      </div>

      <div className="mt-4 flex flex-wrap gap-2 text-xs">
        <span className="rounded-full bg-white border border-slate-200 px-3 py-1">행운의 색 · {result.lucky.color}</span>
        <span className="rounded-full bg-white border border-slate-200 px-3 py-1">행운의 숫자 · {result.lucky.number}</span>
        <span className="rounded-full bg-white border border-slate-200 px-3 py-1">{isPeriod ? '기간의 키워드' : '오늘의 키워드'} · {result.lucky.keyword}</span>
      </div>

      <p data-testid="daily-pause-fortune-message" className="mt-4 text-sm leading-relaxed text-slate-800">
        {result.message}
      </p>
      {result.message_source === 'fallback' && (
        <p className="mt-1 text-xs text-slate-400">AI 문장을 불러오지 못해 기본 문장을 보여 드려요.</p>
      )}
      <p className="mt-4 text-xs text-slate-400">재미로 보는 운세예요. 중요한 결정은 운세가 아닌 충분한 정보로 내려 주세요.</p>
    </div>
  );
}
