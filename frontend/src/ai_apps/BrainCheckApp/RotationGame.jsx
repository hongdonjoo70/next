import { useCallback } from 'react';
import { PracticeFeedback, TimerBar } from './PracticeParts';
import useQuestionRunner from './useQuestionRunner';
import useGameKeys from './useGameKeys';

// 칸 좌표 목록 [[x, y], ...]을 정사각형들로 그립니다. 5×5 판 가운데에 오도록 옮겨서,
// 도형 크기가 달라도 같은 자리·같은 크기 기준으로 비교할 수 있게 합니다.
export function CellShape({ cells, size = 150, color = '#334155', testId }) {
  const w = Math.max(...cells.map(([x]) => x)) + 1;
  const h = Math.max(...cells.map(([, y]) => y)) + 1;
  const ox = (5 - w) / 2;
  const oy = (5 - h) / 2;
  return (
    <svg viewBox="-0.3 -0.3 5.6 5.6" width={size} height={size} role="img" aria-label="칸을 이어 붙인 도형" data-testid={testId}>
      {cells.map(([x, y]) => (
        <rect key={`${x}-${y}`} x={x + ox} y={y + oy} width="0.94" height="0.94" rx="0.12" fill={color} />
      ))}
    </svg>
  );
}

// 도형 회전 판단 진행 화면. choice: 0 = 같아요(돌리기만 함), 1 = 뒤집혔어요(거울 모양).
export default function RotationGame({ game, practice = false, doneLabel, onFinish }) {
  const { items, config } = game;
  const explain = useCallback((q, choice) => {
    const truth = q.mirrored ? '거울로 뒤집힌 모양이었어요' : '돌리기만 한 같은 모양이었어요';
    const angle = q.angle ? ` (${q.angle}° 회전)` : '';
    return choice === -1 ? `시간이 지났어요. ${truth}${angle}.` : `${truth}${angle}.`;
  }, []);
  const { index, q, ratio, choose, feedback, next } = useQuestionRunner({
    items,
    limit: config.time_limit_ms,
    practice,
    explain,
    onFinish,
  });

  // F = 같아요, J = 뒤집혔어요. 두 손 검지가 놓이는 키라 손을 옮기지 않고 답할 수 있습니다.
  // 한글 입력 상태여도 동작하도록 자판 위치로 받습니다(useGameKeys).
  useGameKeys((key) => {
    if (key === 'f') choose(0);
    else if (key === 'j') choose(1);
    else return false;
    return true;
  });

  return (
    <div data-testid="brain-check-rotation" className="flex flex-col gap-6 py-2">
      <div className="flex items-center justify-between text-sm text-slate-500">
        <span>오른쪽 도형은 왼쪽 도형을 돌리기만 한 모양일까요?</span>
        <span data-testid="brain-check-progress">
          {index + 1} / {items.length}
        </span>
      </div>
      {ratio !== null && <TimerBar ratio={ratio} />}

      <div key={index} className="grid grid-cols-2 gap-4">
        <figure className="flex flex-col items-center gap-2 rounded-3xl border-2 border-slate-200 bg-slate-50 p-4">
          <CellShape cells={q.base} testId="brain-check-rotation-base" />
          <figcaption className="text-xs font-semibold text-slate-400">기준</figcaption>
        </figure>
        <figure className="flex flex-col items-center gap-2 rounded-3xl border-2 border-indigo-200 bg-indigo-50 p-4">
          <CellShape cells={q.compare} color="#4f46e5" testId="brain-check-rotation-compare" />
          <figcaption className="text-xs font-semibold text-indigo-400">비교</figcaption>
        </figure>
      </div>

      <div className="grid grid-cols-2 gap-3">
        {['같아요', '뒤집혔어요'].map((label, i) => (
          <button
            key={label}
            type="button"
            data-testid={`brain-check-rotation-option-${i}`}
            onClick={() => choose(i)}
            disabled={!!feedback}
            className="rounded-2xl border-2 border-slate-200 bg-white py-4 font-bold text-slate-800 transition hover:border-indigo-400 active:scale-95"
          >
            {label} <span className="text-xs font-semibold text-slate-400">({i === 0 ? 'F' : 'J'})</span>
          </button>
        ))}
      </div>

      {feedback && q.restored && (
        // 틀린 문제 다시 풀기에서만 옵니다. 말로만 「뒤집혔다」고 하면 와닿지 않아, 되돌린 그림을 기준과 견주게 합니다.
        <figure data-testid="brain-check-rotation-restored" className="flex flex-col items-center gap-1 text-xs font-semibold text-slate-500">
          <CellShape cells={q.restored} size={96} color="#4f46e5" />
          <figcaption>비교를 되돌린 모습</figcaption>
        </figure>
      )}

      <PracticeFeedback feedback={feedback} onNext={next} isLast={index + 1 >= items.length} doneLabel={doneLabel} />
    </div>
  );
}
