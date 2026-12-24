// 지난 운세 다시 보기 (설계서 §22): 달력에서 날짜를 누르면 그날의 점수와 타로 카드를 다시 보여 준다.
// 남겨 둔 결과를 꺼내 보여 줄 뿐이라 AI를 부르지 않는다. 단계·보관 기간은 서버가 정해 보낸다.
import { useCallback, useEffect, useRef, useState } from 'react';
import { OverallGauge, SCORE_LABELS, Stars } from './FortuneResult';
import { CELL, GRADE_LEGEND, md } from './PeriodViews';
import TarotCard from './TarotCard';

const WEEKDAYS = '월화수목금토일';
const KINDS = [
  ['zodiac', '별자리'],
  ['saju', '사주'],
];

// new Date('2026-12-01')은 UTC로 읽혀 지역에 따라 하루 밀릴 수 있다. 숫자로 나눠 만들어 그 문제를 피한다.
const parts = (iso) => iso.split('-').map(Number);
const weekdayIndex = (y, m, d) => (new Date(y, m - 1, d).getDay() + 6) % 7; // 월요일 = 0
const pad = (n) => String(n).padStart(2, '0');

function shiftMonth(month, step) {
  const [y, m] = parts(month);
  const d = new Date(y, m - 1 + step, 1);
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}`;
}

// 첫 요청에 쓸 이번 달. 휴대폰 시각이 한국과 달라도 서버의 '오늘'과 같은 달을 묻도록 한국 시간으로 구한다.
const thisMonth = () =>
  new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Seoul', year: 'numeric', month: '2-digit', day: '2-digit' })
    .format(new Date())
    .slice(0, 7);

function RecordSwitch({ data, busy, onToggle }) {
  if (data.is_on) {
    return (
      <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-slate-500">
        <span>오늘 본 별자리·사주 점수와 타로 카드를 남기고 있어요.</span>
        <button
          type="button"
          data-testid="daily-pause-history-off"
          disabled={busy}
          onClick={() => onToggle(false)}
          className="rounded-full border border-slate-200 px-3 py-1 hover:border-violet-300 disabled:opacity-50"
        >
          그만 남기기
        </button>
      </div>
    );
  }
  return (
    <div data-testid="daily-pause-history-intro" className="rounded-xl border border-violet-100 bg-violet-50/60 p-4 text-sm text-slate-700">
      <p className="font-medium text-violet-900">
        {data.total > 0 ? '지금은 새로 남기지 않고 있어요' : '오늘의 운세를 달력에 남겨 보세요'}
      </p>
      <ul className="mt-2 list-disc space-y-1 pl-5 text-xs leading-relaxed text-slate-600">
        <li>켠 뒤에 본 「오늘」의 별자리·사주 점수와 새로 뽑은 타로 카드·풀이만 남아요. 하루에 처음 본 점수가 남아요.</li>
        <li>생년월일과 별자리·일주 이름은 저장하지 않아요. 다만 점수가 여러 날 모이면 별자리나 일주를 짐작할 수 있어요.</li>
        <li>나만 볼 수 있고 언제든 지울 수 있어요. 1년 지난 기록은 새 기록을 남길 때 함께 지워져요.</li>
      </ul>
      <button
        type="button"
        data-testid="daily-pause-history-on"
        disabled={busy}
        onClick={() => onToggle(true)}
        className="mt-3 rounded-lg bg-violet-600 px-4 py-2 text-sm font-medium text-white disabled:opacity-50"
      >
        기록 남기기
      </button>
    </div>
  );
}

// 지우면 되돌릴 수 없으므로 한 번 더 묻는다. 브라우저 확인 창 대신 같은 자리에서 물어 휴대폰에서도 보기 쉽게 했다.
function DeleteButton({ testid, label, question, busy, onDelete }) {
  const [asking, setAsking] = useState(false);
  if (!asking) {
    return (
      <button type="button" data-testid={testid} onClick={() => setAsking(true)} className="text-xs text-slate-400 underline hover:text-red-600">
        {label}
      </button>
    );
  }
  return (
    <span className="flex flex-wrap items-center justify-end gap-2 text-xs text-slate-600">
      {question}
      <button
        type="button"
        data-testid={`${testid}-yes`}
        disabled={busy}
        onClick={onDelete}
        className="rounded-full bg-red-600 px-3 py-1 text-white disabled:opacity-50"
      >
        지우기
      </button>
      <button type="button" onClick={() => setAsking(false)} className="rounded-full border border-slate-200 px-3 py-1">
        취소
      </button>
    </span>
  );
}

function Calendar({ data, kind, selected, onSelect }) {
  const [y, m] = parts(data.month);
  const byDate = Object.fromEntries(data.days.map((d) => [d.date, d]));
  return (
    <div data-testid="daily-pause-history-calendar" className="mx-auto max-w-sm">
      <div className="grid grid-cols-7 gap-1 text-center text-[11px] text-slate-400">
        {WEEKDAYS.split('').map((w) => (
          <span key={w}>{w}</span>
        ))}
      </div>
      <div className="mt-1 grid grid-cols-7 gap-1">
        {Array.from({ length: weekdayIndex(y, m, 1) }, (_, i) => (
          <span key={`e${i}`} />
        ))}
        {Array.from({ length: new Date(y, m, 0).getDate() }, (_, i) => {
          const date = `${data.month}-${pad(i + 1)}`;
          const cell = byDate[date];
          const score = cell?.[kind];
          const isToday = date === data.today;
          const what = [score && `총운 ${score.overall}점`, cell?.tarot_count && `타로 ${cell.tarot_count}번`].filter(Boolean).join(', ');
          return (
            <button
              type="button"
              key={date}
              data-testid={`daily-pause-history-day-${date}`}
              disabled={!cell}
              aria-pressed={selected === date}
              aria-label={`${md(date)} ${what || (cell ? '기록 있음' : '기록 없음')}`}
              onClick={() => onSelect(date)}
              // 기록이 없는 날은 빈칸으로만 둔다: 못 본 날을 세거나 나무라지 않는다.
              className={`relative flex aspect-square flex-col items-center justify-center rounded-md text-xs transition ${
                score ? CELL[score.grade] : cell ? 'border border-violet-200 bg-white text-slate-700' : 'text-slate-300'
              } ${selected === date ? 'ring-2 ring-amber-500 ring-offset-1' : isToday ? 'ring-2 ring-violet-700 ring-offset-1' : ''}`}
            >
              {i + 1}
              {/* 타로를 뽑은 날: 작은 카드 모양 */}
              {cell?.tarot_count > 0 && <span aria-hidden="true" className="mt-0.5 h-2.5 w-[7px] rounded-[2px] border border-amber-600 bg-amber-200" />}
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
        <span className="flex items-center gap-1">
          <span className="inline-block h-2.5 w-[7px] rounded-[2px] border border-amber-600 bg-amber-200" /> 타로
        </span>
      </p>
    </div>
  );
}

function DayDetail({ day, busy, onDelete }) {
  const [y, m, d] = parts(day.date);
  return (
    <div data-testid="daily-pause-history-detail" className="mt-5 rounded-xl border border-violet-100 bg-violet-50/40 p-4 sm:p-5">
      <p className="font-semibold text-violet-900">
        {md(day.date)}({WEEKDAYS[weekdayIndex(y, m, d)]})
      </p>
      {KINDS.map(
        ([kind, label]) =>
          day[kind] && (
            <div key={kind} data-testid={`daily-pause-history-${kind}`} className="mt-4">
              <p className="mb-1 text-xs font-medium text-violet-700">{label} 운세</p>
              <OverallGauge scores={day[kind]} />
              <div className="mt-2 flex flex-wrap gap-x-6 gap-y-1 text-sm">
                {SCORE_LABELS.map(([key, name]) => (
                  <span key={key} className="flex items-center gap-2">
                    <span className="text-slate-600">{name}</span>
                    <Stars value={day[kind][key]} />
                  </span>
                ))}
              </div>
            </div>
          )
      )}
      {day.tarot.map((t) => (
        <div key={`${t.topic}-${t.spread}`} data-testid={`daily-pause-history-tarot-${t.topic}-${t.spread}`} className="mt-5 border-t border-violet-100 pt-4">
          <p className="mb-2 text-xs font-medium text-violet-700">
            타로 · {t.topic_label} · {t.spread === 'one' ? '한 장' : '세 장'}
          </p>
          <div className="flex flex-wrap justify-center gap-4">
            {t.cards.map((card, i) => (
              <TarotCard key={card.key} card={card} flipped index={i} />
            ))}
          </div>
          <p className="mt-3 text-sm leading-relaxed text-slate-800">{t.message}</p>
        </div>
      ))}
      <div className="mt-4 flex justify-end">
        <DeleteButton testid="daily-pause-history-delete-day" label="이날 기록 지우기" question="이날 기록을 지울까요?" busy={busy} onDelete={onDelete} />
      </div>
    </div>
  );
}

export default function HistoryView({ run, onBack }) {
  const [month, setMonth] = useState(thisMonth);
  const [kind, setKind] = useState('zodiac');
  const [data, setData] = useState(null);
  const [day, setDay] = useState(null); // 고른 날의 자세한 내용
  const [busy, setBusy] = useState(false);
  const request = useRef(0);

  const load = useCallback(
    async (target) => {
      const id = ++request.current; // 달을 빠르게 넘길 때 늦게 온 옛 응답이 화면을 덮지 않게 한다.
      setDay(null);
      const { result } = await run({ mode: 'history', month: target });
      if (result && id === request.current) setData(result);
    },
    [run]
  );
  useEffect(() => {
    load(month);
  }, [load, month]);

  const select = async (date) => {
    if (day?.date === date) {
      setDay(null); // 같은 날을 다시 누르면 닫는다 (월간 운세 달력과 같은 방식)
      return;
    }
    const id = ++request.current;
    const { result } = await run({ mode: 'history_day', day: date });
    if (result && id === request.current) setDay(result);
  };

  // 켜기·끄기·지우기는 끝난 뒤 달력을 다시 읽어 화면과 저장된 기록이 어긋나지 않게 한다.
  const change = async (payload) => {
    setBusy(true);
    await run(payload);
    await load(month);
    setBusy(false);
  };

  return (
    <div data-testid="daily-pause-history">
      <div className="mb-4 flex items-center justify-between">
        <h2 className="text-lg font-semibold text-slate-900">지난 운세</h2>
        <button
          type="button"
          data-testid="daily-pause-history-back"
          onClick={onBack}
          className="rounded-lg border border-slate-200 px-3 py-1.5 text-sm text-slate-600 hover:border-violet-300"
        >
          ← 돌아가기
        </button>
      </div>

      {data && (
        <div className="space-y-4">
          <RecordSwitch data={data} busy={busy} onToggle={(on) => change({ mode: 'history_set', is_on: on })} />

          {(data.is_on || data.total > 0) && (
            <div>
              <div className="mx-auto mb-3 flex max-w-sm items-center justify-between">
                <div className="flex items-center gap-1">
                  <button
                    type="button"
                    data-testid="daily-pause-history-prev"
                    aria-label="이전 달"
                    disabled={month <= data.first_month}
                    onClick={() => setMonth(shiftMonth(month, -1))}
                    className="h-9 w-9 rounded-lg text-slate-600 hover:bg-violet-50 disabled:opacity-30"
                  >
                    ‹
                  </button>
                  <span data-testid="daily-pause-history-month" className="text-sm font-semibold text-slate-800">
                    {parts(data.month)[0]}년 {parts(data.month)[1]}월
                  </span>
                  <button
                    type="button"
                    data-testid="daily-pause-history-next"
                    aria-label="다음 달"
                    disabled={month >= data.today.slice(0, 7)}
                    onClick={() => setMonth(shiftMonth(month, 1))}
                    className="h-9 w-9 rounded-lg text-slate-600 hover:bg-violet-50 disabled:opacity-30"
                  >
                    ›
                  </button>
                </div>
                <div role="group" aria-label="달력에 표시할 운세" className="flex gap-1 rounded-lg bg-slate-100 p-1 text-xs">
                  {KINDS.map(([k, label]) => (
                    <button
                      key={k}
                      type="button"
                      data-testid={`daily-pause-history-kind-${k}`}
                      aria-pressed={kind === k}
                      onClick={() => setKind(k)}
                      className={`rounded-md px-2.5 py-1 ${kind === k ? 'bg-white font-semibold text-violet-700 shadow-sm' : 'text-slate-500'}`}
                    >
                      {label}
                    </button>
                  ))}
                </div>
              </div>

              <Calendar data={data} kind={kind} selected={day?.date} onSelect={select} />
              {day ? (
                <DayDetail key={day.date} day={day} busy={busy} onDelete={() => change({ mode: 'history_delete', day: day.date })} />
              ) : (
                <p data-testid="daily-pause-history-hint" className="mt-3 text-center text-xs text-slate-400">
                  {data.days.length ? '날짜를 누르면 그날의 운세를 다시 볼 수 있어요.' : '이 달에는 남긴 기록이 없어요.'}
                </p>
              )}
              {data.total > 0 && (
                <div className="mt-6 flex justify-end">
                  <DeleteButton
                    testid="daily-pause-history-delete-all"
                    label="모든 기록 지우기"
                    question={`남긴 기록 ${data.total}개를 모두 지울까요? 되돌릴 수 없어요.`}
                    busy={busy}
                    onDelete={() => change({ mode: 'history_delete', all: true })}
                  />
                </div>
              )}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
