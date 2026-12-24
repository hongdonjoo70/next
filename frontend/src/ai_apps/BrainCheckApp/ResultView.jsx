import { useState } from 'react';
import { GAME_INFO } from './gameInfo';
import { ReviewSection } from './ReviewViews';
import { StandingLine } from './StandingViews';

// 결과 화면. 점수는 서버(코드)가 매긴 값을 그대로 보여 주고, AI 해설은 사용자가 원할 때만 부릅니다(호출 비용 절약).
const CATEGORY_LABELS = {
  target: '같은 칸 알아채기',
  non_target: '다른 칸에서 참기',
  count: '개수 규칙',
  color: '색 규칙',
  rotate: '회전 규칙',
  combo: '두 규칙 조합',
  congruent: '뜻과 색이 같은 글자',
  incongruent: '뜻과 색이 다른 글자',
  rot_small: '0·90·270° 회전',
  rot_180: '180° 회전',
  easy: '쉬운 문제',
  mid: '보통 문제',
  hard: '어려운 문제',
  forward: '바로 따라 하기',
  backward: '거꾸로 따라 하기',
};

// 게임마다 다른 추가 지표. 숫자는 모두 서버(코드)가 계산한 값입니다.
function ExtraStats({ result }) {
  const extra = result.extra || {};
  if (result.game === 'stroop') {
    const cost = extra.interference_ms;
    return (
      <section data-testid="brain-check-interference" className="rounded-2xl border border-slate-200 p-5">
        <h3 className="text-sm font-semibold text-slate-700">간섭 비용</h3>
        <p className="mt-1 text-xs text-slate-500">뜻과 색이 다른 글자에서 더 걸린 시간이에요. 작을수록 글자 뜻에 덜 흔들린 거예요.</p>
        {cost == null ? (
          <p className="mt-3 text-sm text-slate-400">맞힌 문항이 부족해 계산하지 못했어요.</p>
        ) : (
          <div className="mt-3 flex items-end gap-6 text-sm text-slate-600">
            <p className="text-3xl font-extrabold text-slate-900">
              {cost > 0 ? '+' : ''}
              {(cost / 1000).toFixed(2)}
              <span className="text-base font-semibold text-slate-400">초</span>
            </p>
            <p>같은 글자 {(extra.congruent_rt_ms / 1000).toFixed(2)}초 · 다른 글자 {(extra.incongruent_rt_ms / 1000).toFixed(2)}초</p>
          </div>
        )}
      </section>
    );
  }
  if (result.game === 'hanoi') {
    return (
      <section data-testid="brain-check-hanoi-summary" className="rounded-2xl border border-slate-200 p-5">
        <h3 className="text-sm font-semibold text-slate-700">문제별 이동 수</h3>
        <p className="mt-1 text-xs text-slate-500">
          {extra.solved}문제를 풀었어요
          {extra.avg_plan_ms != null ? ` · 첫 이동까지 평균 ${(extra.avg_plan_ms / 1000).toFixed(1)}초 생각했어요` : ''}
        </p>
        <div className="mt-3 space-y-2">
          {result.items.map((it) => (
            <div key={it.index} className="flex items-center gap-3 text-sm">
              <span className="w-12 shrink-0 text-slate-600">{it.index + 1}번</span>
              <div className="relative h-2 flex-1 overflow-hidden rounded-full bg-slate-100">
                <div
                  className={`h-full ${it.correct ? 'bg-emerald-400' : 'bg-rose-300'}`}
                  style={{ width: `${Math.min(100, (it.used / (it.min_moves * 3)) * 100)}%` }}
                />
              </div>
              <span className="w-28 text-right tabular-nums text-slate-500">
                {it.correct ? `${it.used}수 / 최소 ${it.min_moves}` : `못 풂 (최소 ${it.min_moves})`}
              </span>
            </div>
          ))}
        </div>
      </section>
    );
  }
  if (result.game === 'digits') {
    return (
      <section data-testid="brain-check-spans" className="grid grid-cols-2 gap-3">
        {[
          ['바로 따라 하기', extra.forward_span],
          ['거꾸로 따라 하기', extra.backward_span],
        ].map(([label, span]) => (
          <div key={label} className="rounded-2xl border border-slate-200 p-4 text-center">
            <p className="text-xs font-semibold text-slate-500">{label}</p>
            <p className="mt-1 text-3xl font-extrabold text-slate-900">
              {span}
              <span className="text-base font-semibold text-slate-400">자리</span>
            </p>
          </div>
        ))}
      </section>
    );
  }
  if (result.game === 'rotation' && extra.rt_by_angle) {
    const rows = Object.entries(extra.rt_by_angle);
    const max = Math.max(1, ...rows.map(([, v]) => v || 0));
    return (
      <section data-testid="brain-check-angle-times" className="rounded-2xl border border-slate-200 p-5">
        <h3 className="text-sm font-semibold text-slate-700">회전 각도별 평균 반응 시간</h3>
        <p className="mt-1 text-xs text-slate-500">맞힌 문항만 셌어요. 많이 돌아갈수록 오래 걸리는 건 자연스러운 일이에요.</p>
        <div className="mt-3 space-y-2">
          {rows.map(([angle, ms]) => (
            <div key={angle} className="flex items-center gap-3 text-sm">
              <span className="w-12 shrink-0 tabular-nums text-slate-600">{angle}°</span>
              <div className="h-2 flex-1 overflow-hidden rounded-full bg-slate-100">
                <div className="h-full bg-indigo-400" style={{ width: `${((ms || 0) / max) * 100}%` }} />
              </div>
              <span className="w-14 text-right tabular-nums text-slate-500">{ms != null ? `${(ms / 1000).toFixed(2)}초` : '—'}</span>
            </div>
          ))}
        </div>
      </section>
    );
  }
  return null;
}

// 지난번·내 최고 점수와 견준 한 줄 (설계서 §20-5). 두 점수는 서버가 계산하고, 화면은 문구만 고릅니다.
// 낮아졌을 때 「-8점」이라고 쓰지 않는 이유: 한두 문항 차이로도 오르내리는 점수라 실력이 줄었다는 뜻으로 읽히지 않게.
function compareText(score, { previous, best_before: best }) {
  if (previous == null) return '첫 기록이에요. 다음 판부터 변화를 보여 드려요.';
  if (score > best) return `내 최고 기록이에요! 이전 최고 ${best}점`;
  if (score > previous) return `지난번보다 +${score - previous}점 · 내 최고 ${best}점`;
  if (score === previous) return `지난번과 같은 점수예요 · 내 최고 ${best}점`;
  return `지난번 ${previous}점 · 내 최고 ${best}점`;
}

const fmtPlayedAt = (iso) =>
  new Date(iso).toLocaleString('ko-KR', { month: 'long', day: 'numeric', hour: 'numeric', minute: '2-digit' });

// footer: 종합 세트 안의 게임이면 「다음 게임 / 잠깐 쉬기」 버튼으로 바꿔 끼웁니다(SetViews.jsx).
export default function ResultView({ result, run, busy, onRetry, onGuide, onHome, onWrongRetry, footer }) {
  const past = Boolean(result.created_at); // 최근 기록에서 다시 연 판
  const [explanation, setExplanation] = useState(result.explanation ?? null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const info = GAME_INFO[result.game];

  const explain = async () => {
    setLoading(true);
    setError('');
    const { result: ex, error: err } = await run({ mode: 'explain', session_id: result.session_id });
    setLoading(false);
    if (ex) setExplanation(ex);
    else if (err) setError(err);
  };

  return (
    <div data-testid="brain-check-result" className="space-y-6">
      {past && (
        <p data-testid="brain-check-past-note" className="text-center text-sm text-slate-500">
          {fmtPlayedAt(result.created_at)}에 한 판
        </p>
      )}
      <div className="rounded-2xl bg-gradient-to-br from-indigo-50 to-white border border-indigo-100 p-6 text-center">
        <p className="text-sm font-medium text-indigo-500">
          {info.title}
          {result.adaptive ? ' · 자동 단계' : result.level ? ` · ${result.level}단계` : ''}
        </p>
        <p className="mt-1 text-5xl font-extrabold text-slate-900">
          <span data-testid="brain-check-score">{result.score}</span>
          <span className="text-xl font-semibold text-slate-400">점</span>
        </p>
        {result.compare && (
          <p data-testid="brain-check-compare" className="mt-2 text-sm font-semibold text-indigo-700">
            {compareText(result.score, result.compare)}
          </p>
        )}
        <div className="mt-3 flex justify-center gap-6 text-sm text-slate-600">
          <span>정확도 {Math.round(result.accuracy * 100)}%</span>
          <span>평균 반응 {result.avg_rt_ms != null ? `${(result.avg_rt_ms / 1000).toFixed(2)}초` : '—'}</span>
        </div>
      </div>

      {result.adaptive ? (
        // 판 도중 단계가 바뀌어 다른 판·다른 사람과 견줄 수 없으므로 위치 구간 대신 단계 흐름을 보여 줍니다.
        <div data-testid="brain-check-adaptive-flow" className="rounded-xl border border-slate-200 px-4 py-3 text-sm text-slate-700">
          <p>
            단계 흐름: <strong>{result.adaptive.levels.map((n) => `${n}단계`).join(' → ')}</strong>
          </p>
          <p className="mt-1 text-xs text-slate-500">
            구간 점수 {result.adaptive.scores.map((s) => `${s}점`).join(' · ')} · 자동 단계 판은 리더보드·내 위치 비교에
            들어가지 않아요.
          </p>
        </div>
      ) : (
        <StandingLine run={run} target={{ session_id: result.session_id }} label={past ? '이 점수는' : '이번 점수는'} />
      )}

      {result.next_level && (
        <p
          data-testid="brain-check-next-level"
          className="rounded-xl bg-indigo-50 px-4 py-3 text-center text-sm text-indigo-800"
        >
          {/* 추천 기준(85점 이상 ↑, 60점 미만 ↓)은 서버 games.recommend_level이 정합니다. */}
          {result.next_level > result.level
            ? `잘했어요! 다음 판은 ${result.next_level}단계에 도전해 보세요.`
            : result.next_level < result.level
              ? `${result.next_level}단계에서 감을 먼저 잡아 보면 좋아요.`
              : `${result.level}단계를 한 번 더 연습해 보세요. 85점을 넘으면 다음 단계를 추천해요.`}
        </p>
      )}

      <ExtraStats result={result} />

      <section>
        <h3 className="mb-2 text-sm font-semibold text-slate-700">유형별 정답</h3>
        <div className="space-y-2">
          {Object.entries(result.by_category)
            .filter(([, v]) => v.total > 0)
            .map(([key, v]) => (
              <div key={key} className="flex items-center gap-3 text-sm">
                <span className="w-32 shrink-0 text-slate-600">{CATEGORY_LABELS[key] ?? key}</span>
                <div className="h-2 flex-1 overflow-hidden rounded-full bg-slate-100">
                  <div className="h-full bg-indigo-500" style={{ width: `${(v.correct / v.total) * 100}%` }} />
                </div>
                <span className="w-12 text-right tabular-nums text-slate-500">
                  {v.correct}/{v.total}
                </span>
              </div>
            ))}
        </div>
      </section>

      <section>
        <h3 className="mb-2 text-sm font-semibold text-slate-700">문항별 결과</h3>
        {result.adaptive ? (
          // 자동 단계는 구간마다 앞의 비교용 칸이 판정에서 빠져 번호가 띄엄띄엄해집니다. 구간별로 1번부터 다시 매깁니다.
          <div className="space-y-2">
            {result.adaptive.levels.map((lv, b) => (
              <div key={b} data-testid={`brain-check-items-block-${b}`} className="flex flex-wrap items-center gap-1.5">
                <span className="w-24 text-xs text-slate-500">
                  구간 {b + 1} · {lv}단계
                </span>
                {result.items
                  .filter((it) => it.block === b)
                  .map((it, i) => (
                    <ItemMark key={it.index} item={it} label={i + 1} />
                  ))}
              </div>
            ))}
          </div>
        ) : (
          <div className="flex flex-wrap gap-1.5">
            {result.items.map((it) => (
              <ItemMark key={it.index} item={it} label={it.index + 1} />
            ))}
          </div>
        )}
        {result.flags.length > 0 && (
          <p data-testid="brain-check-flags" className="mt-2 text-xs text-amber-700">
            사람이 반응하기 어려운 속도(0.15초 미만)로 누른 응답 {result.flags.length}개는 오답으로 처리했어요.
          </p>
        )}
      </section>

      <ReviewSection result={result} run={run} onWrongRetry={onWrongRetry} />

      <section className="rounded-2xl border border-slate-200 p-5">
        {!explanation && (
          <button
            type="button"
            data-testid="brain-check-explain"
            onClick={explain}
            disabled={loading}
            className="w-full rounded-xl bg-slate-900 py-3 text-sm font-semibold text-white disabled:opacity-50"
          >
            {loading ? 'AI가 기록을 읽는 중…' : 'AI 해설 보기'}
          </button>
        )}
        {error && <p className="mt-2 text-sm text-rose-600">{error}</p>}
        {explanation && (
          <div data-testid="brain-check-explanation" className="space-y-3 text-sm leading-relaxed text-slate-700">
            <p>{explanation.summary}</p>
            <div>
              <p className="font-semibold text-emerald-700">잘한 점</p>
              <ul className="list-disc pl-5">
                {explanation.strengths.map((s) => <li key={s}>{s}</li>)}
              </ul>
            </div>
            <div>
              <p className="font-semibold text-rose-600">더 연습할 점</p>
              <ul className="list-disc pl-5">
                {explanation.improvements.map((s) => <li key={s}>{s}</li>)}
              </ul>
            </div>
            <p className="rounded-lg bg-indigo-50 p-3 text-indigo-800">💡 {explanation.practice_tip}</p>
            {explanation.source === 'basic' && (
              <p className="text-xs text-slate-400">AI 연결이 원활하지 않아 기본 해설을 보여 드려요.</p>
            )}
          </div>
        )}
      </section>

      <p className="text-center text-xs text-slate-400">
        이 결과는 연습용 참고 자료이며 실제 채용 평가 결과를 예측하지 않습니다.
      </p>

      {footer ?? (
      <div className="space-y-3">
      <div className="flex gap-3">
        <button
          type="button"
          data-testid="brain-check-retry"
          onClick={onRetry}
          disabled={busy}
          className="flex-1 rounded-xl bg-indigo-600 py-3 text-sm font-semibold text-white disabled:opacity-50"
        >
          {result.next_level ? `${result.next_level}단계로 한 판 더` : '한 판 더'}
        </button>
        <button
          type="button"
          data-testid="brain-check-home"
          onClick={onHome}
          className="flex-1 rounded-xl border border-slate-300 py-3 text-sm font-semibold text-slate-700"
        >
          {past ? '목록으로' : '처음으로'}
        </button>
      </div>
      <button
        type="button"
        data-testid="brain-check-guide"
        onClick={onGuide}
        className="w-full py-1 text-sm font-semibold text-slate-500 hover:text-slate-700"
      >
        설명·연습 보기
      </button>
      </div>
      )}
    </div>
  );
}

function ItemMark({ item, label }) {
  return (
    <span
      title={`${label}번`}
      data-correct={item.correct}
      className={`flex h-7 w-7 items-center justify-center rounded-md text-xs font-bold ${
        item.correct ? 'bg-emerald-100 text-emerald-700' : 'bg-rose-100 text-rose-600'
      }`}
    >
      {label}
    </span>
  );
}
