// 연습 라운드에서 쓰는 작은 화면 조각들. 본 게임 화면과 섞이지 않게 따로 둡니다.

export function PracticeBanner({ onSkip }) {
  return (
    <div
      data-testid="brain-check-practice"
      className="mb-4 flex items-center justify-between rounded-xl bg-amber-50 px-4 py-2.5 text-sm text-amber-800"
    >
      <span>
        <b>연습</b> · 채점하지 않아요. 답할 때마다 맞았는지 알려 드려요.
      </span>
      <button
        type="button"
        data-testid="brain-check-practice-skip"
        onClick={onSkip}
        className="rounded-lg border border-amber-300 bg-white px-3 py-1 text-xs font-semibold text-amber-800 hover:bg-amber-100"
      >
        연습 건너뛰기
      </button>
    </div>
  );
}

export function PracticeFeedback({ feedback, onNext, isLast, doneLabel = '연습 마치기' }) {
  if (!feedback) return null;
  return (
    <div
      data-testid="brain-check-practice-feedback"
      data-correct={feedback.correct ? 'true' : 'false'}
      className={`flex flex-col items-center gap-3 rounded-2xl p-4 text-center text-sm sm:flex-row sm:justify-between sm:text-left ${
        feedback.correct ? 'bg-emerald-50 text-emerald-800' : 'bg-rose-50 text-rose-700'
      }`}
    >
      <p>
        <b>{feedback.correct ? '맞았어요!' : '아쉬워요.'}</b> {feedback.text}
      </p>
      <button
        type="button"
        data-testid="brain-check-practice-next"
        onClick={onNext}
        autoFocus
        className="shrink-0 rounded-xl bg-slate-900 px-5 py-2 font-semibold text-white"
      >
        {isLast ? doneLabel : '다음'}
      </button>
    </div>
  );
}

// 연습을 마친 뒤 본 게임을 시작하기 전 화면.
export function PracticeDone({ summary, onStart }) {
  return (
    <div data-testid="brain-check-practice-done" className="space-y-5 py-8 text-center">
      <p className="text-4xl">👍</p>
      <h2 className="text-xl font-bold text-slate-900">연습을 마쳤어요</h2>
      {summary && (
        <p className="text-sm text-slate-500">
          연습 {summary.total}개 중 {summary.correct}개를 맞혔어요. 이제 채점하는 본 게임이에요.
        </p>
      )}
      <button
        type="button"
        data-testid="brain-check-main-start"
        onClick={onStart}
        className="w-full max-w-xs rounded-xl bg-indigo-600 py-3 font-semibold text-white"
      >
        본 게임 시작
      </button>
    </div>
  );
}

export function TimerBar({ ratio }) {
  return (
    <div className="h-1.5 w-full overflow-hidden rounded-full bg-slate-100">
      <div
        className={`h-full transition-[width] duration-100 ${ratio < 0.25 ? 'bg-rose-500' : 'bg-indigo-500'}`}
        style={{ width: `${ratio * 100}%` }}
      />
    </div>
  );
}
