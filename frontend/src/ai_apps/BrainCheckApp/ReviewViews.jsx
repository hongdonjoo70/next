import { useEffect, useRef, useState } from 'react';
import { CellShape } from './RotationGame';
import { Tile } from './Shapes';

// 틀린 문제 다시 보기 (설계서 §18-3). 정답은 제출한 뒤에만 서버가 주므로, 버튼을 누를 때 따로 불러옵니다.
const REVIEW_GAMES = ['rule', 'rotation'];

const REASON_TEXT = {
  timeout: '시간이 지나 답하지 못했어요.',
  too_fast: '0.15초보다 빨리 눌러 오답으로 처리했어요.',
};

// [이어 줄 때, 끝에 올 때]. 「개수와 색이」처럼 받침에 맞는 조사를 미리 적어 둡니다.
const RULE_WORDS = { count: ['개수와', '개수'], color: ['색과', '색'], rotate: ['방향과', '방향'] };

function ruleSentence(rules) {
  if (rules.length === 1) return `${RULE_WORDS[rules[0]][1]}만 일정하게 바뀌는 규칙이에요.`;
  return `${RULE_WORDS[rules[0]][0]} ${RULE_WORDS[rules[1]][1]}, 두 가지가 함께 바뀌는 규칙이에요.`;
}

function rotationSentence({ mirrored, angle }) {
  if (mirrored) return '거울로 뒤집힌 모양이라 어떻게 돌려도 기준 도형과 겹치지 않아요.';
  return angle ? `기준 도형을 시계 방향으로 ${angle}° 돌린 모양이라, 되돌리면 딱 겹쳐요.` : '돌리지 않은 똑같은 모양이에요.';
}

function RuleReview({ item }) {
  return (
    <>
      <div className="flex flex-wrap items-center gap-2">
        {item.sequence.map((t, i) => (
          <div key={i} className="rounded-lg border border-slate-200 p-1">
            <Tile tile={t} size={48} />
          </div>
        ))}
        <span className="text-slate-400" aria-hidden="true">→</span>
        <div className="rounded-lg border-2 border-emerald-400 bg-emerald-50 p-1">
          <Tile tile={item.options[item.answer]} size={48} />
        </div>
      </div>
      <ul className="grid grid-cols-4 gap-2">
        {item.options.map((t, i) => {
          const right = i === item.answer;
          const mine = i === item.choice;
          return (
            <li
              key={i}
              className={`flex flex-col items-center gap-1 rounded-lg border-2 p-1.5 text-center text-xs ${
                right ? 'border-emerald-400 text-emerald-700' : mine ? 'border-rose-300 text-rose-600' : 'border-slate-200 text-slate-400'
              }`}
            >
              <Tile tile={t} size={44} />
              {/* 색만으로 구분하지 않도록 글자로도 적습니다. */}
              <span className="font-semibold">{[mine && '내 답', right && '정답'].filter(Boolean).join(' · ') || `${i + 1}번`}</span>
            </li>
          );
        })}
      </ul>
      <p>{ruleSentence(item.rules)}</p>
    </>
  );
}

function RotationReview({ item }) {
  const label = ['같아요', '뒤집혔어요'];
  return (
    <>
      <div className="grid grid-cols-3 gap-2 text-center text-xs font-semibold text-slate-500">
        {[
          ['기준', item.base, undefined],
          ['비교', item.compare, '#4f46e5'],
          ['비교를 되돌린 모습', item.restored, '#4f46e5'],
        ].map(([name, cells, color]) => (
          <figure key={name} className="flex flex-col items-center gap-1 rounded-lg border border-slate-200 p-2">
            <CellShape cells={cells} size={72} color={color} />
            <figcaption>{name}</figcaption>
          </figure>
        ))}
      </div>
      <p>
        정답 <b className="text-emerald-700">{label[item.answer]}</b>
        {item.choice >= 0 && (
          <>
            {' '}· 내 답 <b className={item.choice === item.answer ? 'text-emerald-700' : 'text-rose-600'}>{label[item.choice]}</b>
          </>
        )}
      </p>
      <p>{rotationSentence(item)}</p>
    </>
  );
}

export function ReviewSection({ result, run, onWrongRetry }) {
  const [open, setOpen] = useState(false);
  const [data, setData] = useState(null);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);
  const mounted = useRef(true);
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);
  const wrong = result.items.filter((it) => !it.correct).length;
  if (!REVIEW_GAMES.includes(result.game) || wrong === 0) return null;

  // 보기와 다시 풀기가 같은 자료를 씁니다. 한 번 불러온 문제는 다시 부르지 않습니다.
  const load = async () => {
    if (data) return data;
    setError('');
    setLoading(true);
    const { result: r, error: err } = await run({ mode: 'review', session_id: result.session_id });
    setLoading(false);
    if (r) setData(r);
    else if (err) setError(err);
    return r;
  };

  const toggle = () => {
    setOpen(!open);
    if (!open && !loading) load();
  };

  const retryWrong = async () => {
    const r = await load();
    if (r && mounted.current) onWrongRetry(r); // 불러오는 사이 홈으로 나갔으면 화면을 바꾸지 않습니다
  };

  return (
    <section data-testid="brain-check-review" className="space-y-3">
      {/* 정답을 보기 전에 먼저 풀어 보는 편이 연습이 되므로 다시 풀기를 위에 둡니다. */}
      <button
        type="button"
        data-testid="brain-check-wrong-start"
        onClick={retryWrong}
        disabled={loading}
        className="w-full rounded-xl border border-indigo-300 bg-indigo-50 py-3 text-sm font-semibold text-indigo-700 disabled:opacity-50"
      >
        틀린 문제 다시 풀기 ({wrong})
      </button>
      <button
        type="button"
        data-testid="brain-check-review-toggle"
        aria-expanded={open}
        onClick={toggle}
        className="w-full rounded-xl border border-slate-300 py-3 text-sm font-semibold text-slate-700"
      >
        {open ? '틀린 문제 접기' : `틀린 문제 보기 (${wrong})`}
      </button>
      {error && <p className="text-sm text-rose-600">{error}</p>}
      {open && !error && !data && <p className="text-center text-sm text-slate-500">불러오는 중…</p>}
      {open && data && (
        <ol className="space-y-3">
          {data.items.map((it) => (
            <li
              key={it.index}
              data-testid="brain-check-review-item"
              className="space-y-3 rounded-xl border border-slate-200 p-4 text-sm text-slate-700"
            >
              <p className="font-semibold text-slate-900">{it.index + 1}번 문제</p>
              {data.game === 'rule' ? <RuleReview item={it} /> : <RotationReview item={it} />}
              {REASON_TEXT[it.reason] && <p className="text-xs text-amber-700">{REASON_TEXT[it.reason]}</p>}
            </li>
          ))}
        </ol>
      )}
    </section>
  );
}
