import { useCallback, useState } from 'react';
import RotationGame from './RotationGame';
import RuleGame from './RuleGame';

// 틀린 문제만 다시 풀기 (설계서 §21).
// 서버에는 아무것도 보내지 않습니다. 정답을 이미 볼 수 있는 문제라 점수나 순위에 넣으면 공정하지 않기 때문입니다.
// review 응답의 문항은 연습 문항과 칸 이름이 같아, 게임 화면을 연습 방식(practice)으로 띄우면 채점까지 화면에서 됩니다.
const GAMES = { rule: RuleGame, rotation: RotationGame };
// 시간 초과로 틀린 사람도 끝까지 생각해 볼 수 있게 제한 시간을 두지 않습니다.
const NO_LIMIT = { time_limit_ms: null };

function shuffle(list) {
  const out = [...list];
  for (let i = out.length - 1; i > 0; i -= 1) {
    const j = Math.floor(Math.random() * (i + 1));
    [out[i], out[j]] = [out[j], out[i]];
  }
  return out;
}

// 규칙 찾기는 「3번이었지」처럼 번호로 맞히지 못하게 보기를 섞고, 정답 번호도 새 자리로 바꿉니다.
// 원본은 고치지 않습니다. 「틀린 문제 보기」가 같은 자료로 「내 답」을 표시하기 때문입니다.
function prepare(game, items) {
  if (game !== 'rule') return items;
  return items.map((it) => {
    const order = shuffle(it.options.map((_, i) => i));
    return { ...it, options: order.map((i) => it.options[i]), answer: order.indexOf(it.answer) };
  });
}

export default function WrongRetry({ game, items, onBack }) {
  // no: 몇 번째 도전인지. 게임 부품의 key로 써서 도전마다 첫 문제부터 새로 그립니다.
  const [round, setRound] = useState(() => ({ no: 1, items: prepare(game, items) }));
  const [left, setLeft] = useState(null); // 이번 도전에서 또 틀린 문제. null이면 아직 푸는 중
  const Game = GAMES[game];

  const finish = useCallback(
    (answers) => {
      const chosen = new Map(answers.map((a) => [a.index, a.choice]));
      setLeft(round.items.filter((it) => chosen.get(it.index) !== it.answer));
    },
    [round]
  );

  const again = () => {
    setRound({ no: round.no + 1, items: prepare(game, left) });
    setLeft(null);
  };

  const total = round.items.length;
  if (left) {
    return (
      <div data-testid="brain-check-wrong-done" className="space-y-5 py-8 text-center">
        <h2 className="text-xl font-bold text-slate-900">
          {left.length === 0
            ? total === 1
              ? '틀렸던 문제를 맞혔어요!'
              : `틀렸던 ${total}문제를 모두 맞혔어요!`
            : `${total}문제 중 ${total - left.length}문제를 맞혔어요.`}
        </h2>
        <p className="text-sm text-slate-500">다시 푼 결과는 점수와 기록에 들어가지 않아요.</p>
        <div className="mx-auto flex max-w-xs flex-col gap-3">
          {left.length > 0 && (
            <button
              type="button"
              data-testid="brain-check-wrong-again"
              onClick={again}
              className="rounded-xl bg-indigo-600 py-3 text-sm font-semibold text-white"
            >
              남은 {left.length}문제 다시 풀기
            </button>
          )}
          <button
            type="button"
            data-testid="brain-check-wrong-back"
            onClick={onBack}
            className="rounded-xl border border-slate-300 py-3 text-sm font-semibold text-slate-700"
          >
            결과로 돌아가기
          </button>
        </div>
      </div>
    );
  }

  return (
    <div data-testid="brain-check-wrong-retry">
      <div className="mb-4 flex items-center justify-between gap-3 rounded-xl bg-amber-50 px-4 py-2.5 text-sm text-amber-800">
        <span>
          <b>다시 풀기</b> · 점수에 들어가지 않아요. 시간 제한도 없어요.
        </span>
        <button
          type="button"
          data-testid="brain-check-wrong-back"
          onClick={onBack}
          className="shrink-0 rounded-lg border border-amber-300 bg-white px-3 py-1 text-xs font-semibold text-amber-800 hover:bg-amber-100"
        >
          결과로 돌아가기
        </button>
      </div>
      <Game key={round.no} game={{ items: round.items, config: NO_LIMIT }} practice doneLabel="마치기" onFinish={finish} />
    </div>
  );
}
