import { useCallback } from 'react';
import { PracticeFeedback, TimerBar } from './PracticeParts';
import { Tile } from './Shapes';
import useQuestionRunner from './useQuestionRunner';

const RULE_WORDS = { count: '개수', color: '색', rotate: '방향' };

// 규칙 찾기 진행 화면. 본 게임의 정답 번호는 서버에만 있으므로, 여기서는 고른 보기와 걸린 시간만 모읍니다.
// practice(연습)일 때만 문항에 정답이 들어 있어 바로 맞음·틀림을 알려 줍니다.
export default function RuleGame({ game, practice = false, doneLabel, onFinish }) {
  const { items, config } = game;
  const explain = useCallback(
    (q, choice) => {
      const changed = q.rules.map((r) => RULE_WORDS[r]).join('과 ');
      if (choice === q.answer) return `${changed}이(가) 일정하게 바뀌는 규칙이었어요.`;
      return `정답은 ${q.answer + 1}번이에요. ${changed}이(가) 일정하게 바뀌어요.`;
    },
    []
  );
  const { index, q, ratio, choose, feedback, next } = useQuestionRunner({
    items,
    limit: config.time_limit_ms,
    practice,
    explain,
    onFinish,
  });

  return (
    <div data-testid="brain-check-rule" className="flex flex-col gap-6 py-2">
      <div className="flex items-center justify-between text-sm text-slate-500">
        <span>규칙을 찾아 ? 자리에 올 그림을 고르세요</span>
        <span data-testid="brain-check-progress">
          {index + 1} / {items.length}
        </span>
      </div>
      {ratio !== null && <TimerBar ratio={ratio} />}

      <div data-testid="brain-check-rule-question" className="flex flex-wrap items-center justify-center gap-2 sm:gap-3">
        {q.sequence.map((t, i) => (
          <div key={i} className="rounded-xl border border-slate-200 bg-white p-1.5">
            <Tile tile={t} size={68} />
          </div>
        ))}
        <div className="flex h-[82px] w-[82px] items-center justify-center rounded-xl border-2 border-dashed border-indigo-300 text-3xl font-bold text-indigo-400">
          ?
        </div>
      </div>

      <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        {q.options.map((t, i) => (
          <button
            key={i}
            type="button"
            data-testid={`brain-check-rule-option-${i}`}
            onClick={() => choose(i)}
            disabled={!!feedback}
            className={`flex flex-col items-center gap-1 rounded-2xl border-2 bg-white p-3 transition hover:border-indigo-400 hover:bg-indigo-50 active:scale-95 ${
              feedback && i === q.answer ? 'border-emerald-400' : 'border-slate-200'
            }`}
          >
            <Tile tile={t} size={76} />
            <span className="text-xs font-semibold text-slate-400">{i + 1}번</span>
          </button>
        ))}
      </div>

      <PracticeFeedback feedback={feedback} onNext={next} isLast={index + 1 >= items.length} doneLabel={doneLabel} />
    </div>
  );
}
