import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { BadgeArt, FlowerIcon, PotArt, PouringCan } from './GardenArt';
import { normAngle } from './DecorArt';
import { GARDEN_CSS, POUR_MS, reducedMotion } from './gardenMotion';
import DecorShop, { DECOR_REASON_TEXT, eulReul } from './DecorShop';
import { PotBody } from './PotStyles';
import { SHOWCASE_REASON_TEXT, ShowcaseGallery, ShowcaseSettings } from './ShowcaseViews';

const T = 'daily-pause-garden';
// duplicate(동시에 두 번 누름)는 다른 쪽 요청이 이미 처리했으므로 따로 안내하지 않는다.
const REASON_TEXT = {
  no_water: '물조리개가 비었어요. 아래 미션을 하면 물을 받을 수 있어요.',
  not_done: '아직 완료되지 않은 미션이에요.',
  claimed: '이미 받은 미션이에요.',
  daily_limit: '오늘 물은 다 줬어요. 내일 또 만나요.',
  bloomed: '활짝 피었어요. 계속 키울지 먼저 골라 주세요.',
  no_pot: '먼저 씨앗을 심어 주세요.',
  pot_exists: '이미 키우는 화분이 있어요.',
  not_bloomed: '아직 만개하지 않았어요.',
  pot_locked: '아직 잠긴 화분이에요. 뱃지를 모으면 열려요.',
  ...SHOWCASE_REASON_TEXT,
  ...DECOR_REASON_TEXT,
};

// 오늘의 미션 (§13-11). 완료 여부는 서버가 판정해 보내 주고, 화면은 '받기'와 '하러 가기'만 보여 준다.
function Missions({ missions, busy, onClaim, onGoTab }) {
  const got = missions.filter((m) => m.claimed).length;
  return (
    <div data-testid={`${T}-missions`} className="rounded-xl border border-sky-100 bg-sky-50/50 p-4">
      <p className="mb-3 text-sm font-semibold text-slate-800">
        오늘의 미션 <span className="font-normal text-slate-500">· 하나 할 때마다 물 1번 ({got}/{missions.length})</span>
      </p>
      <ul className="space-y-2">
        {missions.map((m) => {
          const key = `${m.id}-${m.slot}`;
          let action;
          if (m.claimed) {
            action = <span className="text-xs font-medium text-sky-700">✓ 받았어요</span>;
          } else if (m.done) {
            action = (
              <button
                type="button"
                data-testid={`${T}-claim-${key}`}
                disabled={busy}
                onClick={() => onClaim(m)}
                className="rounded-lg bg-sky-500 px-3 py-1 text-xs font-semibold text-white transition hover:bg-sky-600 disabled:opacity-50"
              >
                💧 물 받기
              </button>
            );
          } else if (!m.available) {
            action = <span className="text-xs text-slate-400">지금은 확인할 수 없어요</span>;
          } else if (m.tab) {
            action = (
              <button
                type="button"
                data-testid={`${T}-go-${key}`}
                onClick={() => onGoTab(m.tab)}
                className="rounded-lg border border-slate-200 bg-white px-3 py-1 text-xs text-slate-600 hover:border-violet-300"
              >
                하러 가기
              </button>
            );
          } else if (m.route) {
            // 다른 서비스로 가면 포털이 이용 시간을 기록하고, 돌아오면 서버가 그 기록으로 완료를 판정한다.
            action = (
              <Link
                to={m.route}
                data-testid={`${T}-go-${key}`}
                className="rounded-lg border border-slate-200 bg-white px-3 py-1 text-xs text-slate-600 hover:border-violet-300"
              >
                써 보러 가기
              </Link>
            );
          } else {
            action = <span className="text-xs text-slate-400">권할 서비스가 없어요</span>;
          }
          return (
            <li key={key} data-testid={`${T}-mission-${key}`} data-done={m.done ? 'true' : 'false'} className="flex items-center justify-between gap-3 text-sm">
              <span className={m.claimed ? 'text-slate-400' : 'text-slate-700'}>
                {m.title}
                {m.service_name && <span className="text-slate-500"> · {m.service_name}</span>}
              </span>
              {/* 버튼 글자(「써 보러 가기」)가 좁은 화면에서 세 줄로 접히지 않게 한 줄로 고정한다. */}
              <span className="shrink-0 whitespace-nowrap">{action}</span>
            </li>
          );
        })}
      </ul>
    </div>
  );
}

function SeedPicker({ catalog, busy, onPlant }) {
  const [choice, setChoice] = useState(null); // 'random' 또는 선택 꽃 id
  const chosen = catalog.filter((f) => f.group === 'chosen');
  const label = choice === 'random' ? '무작위 씨앗' : chosen.find((f) => f.id === choice)?.name;
  return (
    <div data-testid={`${T}-seed-picker`} className="space-y-4">
      <p className="text-sm text-slate-600">
        무작위 씨앗은 피기 전까지 이름을 몰라요. 잎과 몽우리를 보고 어떤 꽃일지 맞혀 보세요. 무작위 꽃 10종을 모두 피우면 가장 큰 뱃지를 받아요.
      </p>
      <div className="grid grid-cols-3 sm:grid-cols-6 gap-2">
        <button
          type="button"
          data-testid={`${T}-seed-random`}
          aria-pressed={choice === 'random'}
          onClick={() => setChoice('random')}
          className={`col-span-1 flex flex-col items-center rounded-xl border p-2 text-xs transition ${
            choice === 'random' ? 'border-violet-500 bg-violet-50 text-violet-700' : 'border-slate-200 hover:border-slate-300'
          }`}
        >
          <FlowerIcon flower={null} size={40} />
          <span className="mt-1 font-medium">무작위 씨앗</span>
        </button>
        {chosen.map((f) => (
          <button
            key={f.id}
            type="button"
            data-testid={`${T}-seed-${f.id}`}
            aria-pressed={choice === f.id}
            onClick={() => setChoice(f.id)}
            className={`flex flex-col items-center rounded-xl border p-2 text-xs transition ${
              choice === f.id ? 'border-violet-500 bg-violet-50 text-violet-700' : 'border-slate-200 hover:border-slate-300'
            }`}
          >
            <FlowerIcon flower={f.id} size={40} />
            <span className="mt-1">{f.name}</span>
          </button>
        ))}
      </div>
      <button
        type="button"
        data-testid={`${T}-plant`}
        disabled={!choice || busy}
        onClick={() => onPlant(choice)}
        className="w-full rounded-xl bg-violet-600 py-3 text-sm font-semibold text-white transition hover:bg-violet-700 disabled:opacity-40"
      >
        {choice ? `${label} 심기` : '씨앗을 골라 주세요'}
      </button>
    </div>
  );
}

function Collection({ catalog, collection }) {
  const got = Object.fromEntries(collection.map((c) => [c.flower, c]));
  const [open, setOpen] = useState(null); // 꽃말을 펼쳐 볼 꽃 id
  const picked = open && got[open];
  const groups = [
    { key: 'random', title: '무작위 꽃' },
    { key: 'chosen', title: '선택 꽃' },
  ];
  return (
    <div data-testid={`${T}-collection`} className="space-y-3">
      {groups.map((grp) => {
        const flowers = catalog.filter((f) => f.group === grp.key);
        const count = flowers.filter((f) => got[f.id]).length;
        return (
          <div key={grp.key}>
            <p className="mb-2 text-xs font-medium text-slate-500">
              {grp.title} {count}/{flowers.length}
            </p>
            <div className="grid grid-cols-5 sm:grid-cols-10 gap-1.5">
              {flowers.map((f) => {
                const c = got[f.id];
                return (
                  <button
                    type="button"
                    key={f.id}
                    data-testid={`${T}-book-${f.id}`}
                    data-collected={c ? 'true' : 'false'}
                    disabled={!c}
                    aria-pressed={open === f.id}
                    onClick={() => setOpen(open === f.id ? null : f.id)}
                    title={c ? `${f.name} · 눌러서 꽃말 보기` : '아직 피우지 않았어요'}
                    className={`flex flex-col items-center rounded-lg border p-1 text-[11px] ${
                      c ? 'border-violet-200 bg-violet-50 hover:border-violet-400' : 'cursor-default border-dashed border-slate-200'
                    } ${open === f.id ? 'ring-2 ring-violet-400' : ''}`}
                  >
                    <FlowerIcon flower={f.id} size={32} muted={!c} />
                    {/* 무작위 꽃은 피우기 전까지 이름도 가린다 */}
                    <span className={c ? 'text-slate-700' : 'text-slate-400'}>{c || grp.key === 'chosen' ? f.name : '?'}</span>
                    {c && c.count > 1 && <span className="text-[10px] text-violet-600">×{c.count}</span>}
                  </button>
                );
              })}
            </div>
          </div>
        );
      })}
      {picked && (
        <div data-testid={`${T}-book-detail`} className="rounded-xl border border-violet-200 bg-white px-4 py-3 text-sm">
          <p className="font-semibold text-slate-800">
            {picked.name} <span className="font-normal text-slate-400">· 처음 핀 날 {picked.first_bloomed_on} · {picked.count}번 피움</span>
          </p>
          <p className="mt-1 text-violet-700">전해 오는 꽃말: {picked.meaning}</p>
          <p className="text-slate-600">{picked.meaning_line}</p>
        </div>
      )}
    </div>
  );
}

// 뱃지 통계 문구 (§13-12). 숫자는 서버가 쉼표 전용 기록으로 계산해 준다.
function badgeStatsText(b) {
  const share = b.percent == null ? '아직 함께 키우는 사람이 적어요' : `화분 키우는 사람의 ${b.percent}%`;
  return [`${b.holders}명이 받았어요`, `나는 ${b.my_rank}번째`, share];
}

// 뱃지 하나: 마우스를 올리거나 키보드로 고르면 말풍선이 보이고, 누르면 열린 채로 고정·해제된다(휴대폰은 누르기로 토글).
function BadgeItem({ b }) {
  const [hover, setHover] = useState(false);
  const [pinned, setPinned] = useState(false);
  const [shift, setShift] = useState(0);
  const boxRef = useRef(null);
  const tipRef = useRef(null);
  const open = hover || pinned;
  // 말풍선은 뱃지 가운데에 맞추는데, 화면 끝의 뱃지면 밖으로 넘칠 수 있다(좁은 휴대폰의 맨 왼쪽 뱃지 등).
  // 그리기 직전(useLayoutEffect)에 뱃지 자리와 말풍선 폭으로 넘칠 만큼을 계산해 안쪽으로 민다.
  // 이미 민 결과(화면 위치)를 다시 재지 않으므로, 값이 서로를 바꾸며 끝없이 다시 그리는 일이 없다.
  useLayoutEffect(() => {
    if (!open || !boxRef.current || !tipRef.current) {
      setShift(0);
      return;
    }
    const margin = 8;
    const anchor = boxRef.current.getBoundingClientRect();
    const width = tipRef.current.offsetWidth; // 이동(transform·margin)과 상관없는 말풍선 폭
    const left = anchor.left + anchor.width / 2 - width / 2;
    const screen = document.documentElement.clientWidth;
    let next = 0;
    if (left < margin) next = margin - left;
    else if (left + width > screen - margin) next = screen - margin - (left + width);
    setShift(next);
  }, [open]);
  const key = b.id.replace(':', '-');
  const grand = b.kind === 'grand';
  return (
    <div ref={boxRef} className="relative" onMouseEnter={() => setHover(true)} onMouseLeave={() => setHover(false)}>
      <button
        type="button"
        data-testid={`${T}-badge-${key}`}
        aria-expanded={open}
        aria-describedby={open ? `${T}-badge-stats-${key}` : undefined}
        onClick={() => setPinned((v) => !v)}
        onFocus={() => setHover(true)}
        onBlur={() => {
          setHover(false);
          setPinned(false);
        }}
        onKeyDown={(e) => {
          if (e.key === 'Escape') {
            setHover(false);
            setPinned(false);
          }
        }}
        className="flex flex-col items-center rounded-lg px-1 text-[11px] text-slate-600 focus:outline-none focus-visible:ring-2 focus-visible:ring-violet-400"
      >
        <BadgeArt badge={b} size={grand ? 84 : 44} />
        <span className={grand ? 'mt-1 font-semibold text-amber-700' : 'mt-1'}>{b.name}</span>
      </button>
      {open && (
        <div
          id={`${T}-badge-stats-${key}`}
          data-testid={`${T}-badge-stats-${key}`}
          role="tooltip"
          ref={tipRef}
          style={{ marginLeft: shift }}
          className="absolute bottom-full left-1/2 z-10 mb-2 w-max max-w-[14rem] -translate-x-1/2 rounded-lg bg-slate-800 px-3 py-2 text-left text-xs leading-5 text-white shadow-lg"
        >
          <p className="font-semibold text-amber-200">{b.name}</p>
          {badgeStatsText(b).map((line) => (
            <p key={line}>{line}</p>
          ))}
          <p className="text-slate-400">받은 날 {b.earned_on}</p>
        </div>
      )}
    </div>
  );
}

function Badges({ badges }) {
  if (!badges.length) {
    return <p className="text-sm text-slate-400">처음 꽃을 피우면 뱃지를 받아요.</p>;
  }
  return (
    <div data-testid={`${T}-badges`} className="flex flex-wrap items-end gap-3 pt-2">
      {badges.map((b) => (
        <BadgeItem key={b.id} b={b} />
      ))}
    </div>
  );
}

// 화분 꾸미기 (§13-13): 열린 화분은 눌러서 고르고, 잠긴 화분은 눌러 보면 여는 방법을 알려 준다.
// 열렸는지는 서버가 뱃지로 판정해 보내 주므로 화면은 그대로 보여 주기만 한다.
function PotStyles({ styles, current, busy, onChoose }) {
  const [hint, setHint] = useState(null);
  const opened = styles.filter((st) => st.unlocked).length;
  const groups = [
    ['milestone', '모은 뱃지로 여는 화분'],
    ['flower', '꽃마다 받는 전용 화분'],
  ];
  return (
    <div data-testid={`${T}-potstyles`} className="space-y-3">
      <p className="text-xs text-slate-500">
        열린 화분 {opened}/{styles.length} · 고른 화분은 지금 키우는 화분과 앞으로 심을 화분에 모두 쓰여요.
      </p>
      {groups.map(([kind, label]) => (
        <div key={kind}>
          <p className="mb-1.5 text-xs font-medium text-slate-600">{label}</p>
          <div className="flex flex-wrap gap-2">
            {styles
              .filter((st) => st.kind === kind)
              .map((st) => {
                const chosen = st.id === current;
                return (
                  <button
                    key={st.id}
                    type="button"
                    data-testid={`${T}-potstyle-${st.id.replace(':', '-')}`}
                    data-unlocked={st.unlocked}
                    aria-pressed={chosen}
                    title={st.unlocked ? st.name : `${st.name} · ${st.unlock_text}`}
                    disabled={busy}
                    onClick={() => {
                      if (st.unlocked) {
                        setHint(null);
                        if (!chosen) onChoose(st.id);
                      } else {
                        setHint(`🔒 ${st.name}: ${st.unlock_text}`);
                      }
                    }}
                    className={`relative flex w-16 flex-col items-center rounded-lg border px-1 pb-1 pt-1.5 text-[10px] leading-tight transition ${
                      chosen ? 'border-violet-400 bg-violet-50 ring-2 ring-violet-300' : 'border-slate-200 bg-white hover:border-violet-200'
                    } ${st.unlocked ? 'text-slate-700' : 'text-slate-400'}`}
                  >
                    {/* 화분 부분만 잘라 보여 준다 (PotArt와 같은 좌표에서 아래쪽만) */}
                    <svg viewBox="16 95 88 54" width="52" height="32" aria-hidden="true" className={st.unlocked ? '' : 'opacity-35 grayscale'}>
                      <PotBody style={st.id} />
                    </svg>
                    {!st.unlocked && <span className="absolute right-1 top-1 text-[10px]">🔒</span>}
                    <span className="mt-1 line-clamp-2">{st.name}</span>
                  </button>
                );
              })}
          </div>
        </div>
      ))}
      {hint && (
        <p data-testid={`${T}-potstyle-hint`} className="rounded-lg bg-slate-50 px-3 py-2 text-xs text-slate-600">
          {hint}
        </p>
      )}
    </div>
  );
}

// 만개한 뒤의 선택지 (§23). 보상은 만개할 때 이미 받았으므로, 여기서는 꽃을 화분에 둘지만 고른다.
function AfterBloom({ name, kept, busy, onKeep, onLeave }) {
  // 화분에서 뺀 꽃은 다시 데려올 수 없어서, 「새 씨앗 심기」만 한 번 더 확인한다.
  const [asking, setAsking] = useState(false);
  if (asking) {
    return (
      <div data-testid={`${T}-leave-confirm`} role="group" aria-label="새 씨앗 심기 확인" className="rounded-xl border border-amber-200 bg-amber-50 p-4">
        <p className="text-sm font-semibold text-amber-900">{eulReul(name)} 화분에서 빼고 새 씨앗을 심을까요?</p>
        <p className="mt-1 text-xs text-amber-800">도감과 뱃지는 그대로 남아요. 이 꽃을 화분으로 다시 데려올 수는 없어요.</p>
        <div className="mt-3 flex flex-wrap gap-2">
          <button
            type="button"
            data-testid={`${T}-leave-yes`}
            disabled={busy}
            onClick={onLeave}
            className="rounded-lg bg-amber-600 px-3 py-2 text-sm font-semibold text-white hover:bg-amber-700 disabled:opacity-50"
          >
            네, 새 씨앗을 심을게요
          </button>
          <button
            type="button"
            data-testid={`${T}-leave-no`}
            onClick={() => setAsking(false)}
            className="rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm text-slate-700 hover:bg-slate-50"
          >
            아니요, 그대로 둘게요
          </button>
        </div>
      </div>
    );
  }
  if (kept) {
    return (
      <button
        type="button"
        data-testid={`${T}-leave`}
        disabled={busy}
        onClick={() => setAsking(true)}
        className="text-xs text-slate-500 underline hover:text-slate-700 disabled:opacity-50"
      >
        🌱 새 씨앗 심기
      </button>
    );
  }
  return (
    <div data-testid={`${T}-after-bloom`} className="space-y-2">
      <p className="text-sm font-semibold text-slate-800">이 꽃을 화분에 계속 둘까요?</p>
      <button
        type="button"
        data-testid={`${T}-keep`}
        disabled={busy}
        onClick={onKeep}
        className="w-full rounded-xl bg-violet-600 py-3 text-sm font-semibold text-white transition hover:bg-violet-700 disabled:opacity-50"
      >
        🌸 이 꽃 계속 키우기
      </button>
      <button
        type="button"
        data-testid={`${T}-leave`}
        disabled={busy}
        onClick={() => setAsking(true)}
        className="w-full rounded-xl border border-violet-200 bg-white py-3 text-sm font-semibold text-violet-700 transition hover:bg-violet-50 disabled:opacity-50"
      >
        🌱 새 씨앗 심기
      </button>
      <p className="text-xs text-slate-500">계속 키우면 물도 계속 줄 수 있고, 마음이 바뀌면 언제든 새 씨앗을 심을 수 있어요.</p>
    </div>
  );
}

export default function GardenTab({ garden, run, onGarden, active, onGoTab }) {
  const [busy, setBusy] = useState(false);
  const [pouring, setPouring] = useState(false);
  const [notice, setNotice] = useState(null);
  const [newBadges, setNewBadges] = useState([]);
  const [newPots, setNewPots] = useState([]); // 이번에 새로 열린 화분 이름
  const [error, setError] = useState(null);
  const [view, setView] = useState('mine'); // 'mine' 내 화분 / 'showcase' 전시관 (§15)
  const [showcaseNote, setShowcaseNote] = useState(null); // 전시 설정 저장 결과 안내
  const timer = useRef(null);

  useEffect(() => () => clearTimeout(timer.current), []);

  // 탭을 열 때마다 다시 불러온다: 다른 탭에서 운세를 보거나 카드를 뽑으면 미션 완료가 바뀌어 있기 때문이다.
  useEffect(() => {
    if (!active) return;
    run({ mode: 'garden' }).then(({ result, error: err }) => {
      if (result) onGarden(result.garden);
      if (err) setError(err);
    });
  }, [active, run, onGarden]);

  const act = async (payload) => {
    setBusy(true);
    setNotice(null);
    setNewBadges([]); // 뱃지 축하는 받은 직후 한 번만 보여 준다
    setNewPots([]);
    const { result, error: err } = await run(payload);
    setBusy(false);
    if (err) {
      setError(err);
      return null;
    }
    if (!result) return null;
    onGarden(result.garden);
    if (!result.ok && REASON_TEXT[result.reason]) setNotice(REASON_TEXT[result.reason]);
    return result;
  };

  const water = async () => {
    // 애니메이션과 요청을 함께 시작한다. 막힌 요청이어도 판정은 서버가 했으므로 방울은 늘지 않는다.
    const motion = !reducedMotion();
    if (motion) setPouring(true);
    const result = await act({ mode: 'garden_water' });
    if (motion) {
      clearTimeout(timer.current);
      timer.current = setTimeout(() => setPouring(false), POUR_MS);
    }
    if (!result?.ok) return;
    // 뱃지와 새 화분은 만개하는 물 한 방울에서 바로 받는다 (§23)
    setNewBadges(result.new_badges);
    const names = Object.fromEntries(result.garden.pot_styles.map((st) => [st.id, st.name]));
    setNewPots(result.new_pot_styles.map((id) => names[id]));
    // 단계가 오르면 받은 포인트도 함께 알린다 (포인트는 서버가 기록으로 계산해 차이를 보내 준다, §17)
    const plus = result.points_gained ? ` +${result.points_gained} 포인트` : '';
    setNotice(result.stage_up ? `🌱 ${result.garden.pot.stage_name} 단계가 되었어요!${plus}` : '💧 한 방울 쏙!');
  };

  const plant = (choice) =>
    act(choice === 'random' ? { mode: 'garden_plant', seed: 'random' } : { mode: 'garden_plant', seed: 'chosen', flower: choice });

  const claim = async (m) => {
    const result = await act({ mode: 'garden_claim', mission_id: m.id, target: m.target || null });
    if (result?.ok) setNotice('💧 물을 한 번 받았어요!');
  };

  const keep = () => act({ mode: 'garden_keep' });
  const leave = () => act({ mode: 'garden_collect' });

  const choosePot = (id) => act({ mode: 'garden_pot_style', pot_style: id });

  // 장식 교환·놓기 (§17). 결과 안내는 교환소 상자 바로 아래에 보여 준다.
  const [decorNote, setDecorNote] = useState(null);
  const decorAct = async (payload, okText) => {
    setDecorNote(null);
    const result = await act(payload);
    if (!result) return;
    setNotice(null);
    setDecorNote(result.ok ? okText(result.garden) : (REASON_TEXT[result.reason] ?? '바꾸지 못했어요.'));
  };
  const buyDecor = (id) =>
    decorAct({ mode: 'garden_decor_buy', decor_id: id }, (g) => {
      const d = g.decor.find((x) => x.id === id);
      // 방금 교환한 장식 = 그 장식 중 번호가 가장 큰 것. 6개가 이미 놓여 있으면 「내 장식」에 보관된다 (§17-11).
      const mine = g.decor_pieces.filter((p) => p.decor_id === id);
      const newest = mine.reduce((a, b) => (b.id > a.id ? b : a), mine[0]);
      return `✨ ${eulReul(d.name)} ${newest?.placed ? '교환해 화분에 놓았어요.' : '교환했어요. 화분이 가득 차서 「내 장식」에 넣어 두었어요.'}`;
    });
  // 장식 하나하나(번호)를 놓거나 뺀다 (§17-11).
  const placeDecor = (pieceId, placed) =>
    decorAct({ mode: 'garden_decor_place', piece_id: pieceId, placed }, () => (placed ? '화분에 놓았어요.' : '장식을 뺐어요.'));

  // 장식 자유 배치 (§17-9): 옮기기 모드에서 끌어 놓을 때마다 한 번 저장한다. x·y가 null이면 제자리로.
  const [moving, setMoving] = useState(false);
  const moveDecor = (pieceId, x, y) => act({ mode: 'garden_decor_move', piece_id: pieceId, x, y });
  // 좌우 반전·회전 (§17-10): 옮기기 모드에서 누른(고른) 장식에 적용한다.
  const [selectedPiece, setSelectedPiece] = useState(null);
  const poseDecor = (pieceId, flip, angle) =>
    act({ mode: 'garden_decor_pose', piece_id: pieceId, flip, angle: normAngle(angle) });

  const saveShowcase = async (settings) => {
    setShowcaseNote(null);
    const result = await act({ mode: 'garden_showcase_set', ...settings });
    if (!result) return;
    setNotice(null); // 저장 결과는 설정 상자 바로 아래에만 보여 준다
    if (result.ok) setShowcaseNote(settings.is_on ? '🌷 전시관에 내 화분을 걸었어요.' : '전시를 껐어요. 전시관에서 내 화분이 빠졌어요.');
    else setShowcaseNote(REASON_TEXT[result.reason] ?? '저장하지 못했어요.');
  };

  if (error) {
    return <p className="text-sm text-rose-600">{error}</p>;
  }
  if (!garden) {
    return <p className="text-sm text-slate-500">화분을 불러오는 중이에요…</p>;
  }

  const { pot } = garden;
  const bloomed = pot && pot.stage === 6;
  const placedPieces = (garden.decor_pieces ?? []).filter((p) => p.placed);
  const hasDecor = placedPieces.length > 0;
  const decorNames = Object.fromEntries((garden.decor ?? []).map((d) => [d.id, d.name]));
  // 고른 장식이 빠졌으면(빼기 등) 고르기를 푼다.
  const selPiece = placedPieces.find((p) => p.id === selectedPiece) ?? null;
  const selected = selPiece ? selPiece.id : null;
  // 테스트 모드(미리보기 서버 전용)에서는 서버가 하루 최대·남은 물 제한을 건너뛴다 → 화면도 막지 않는다.
  const testMode = garden.test_mode;
  const limitReached = !testMode && garden.today_waters >= garden.daily_limit;
  const empty = garden.water_left <= 0;
  const name = pot && (pot.flower_name || (pot.seed_kind === 'random' ? '무작위 씨앗 · 어떤 꽃일까요?' : ''));

  let waterLabel = testMode ? '💧 물 주기 (테스트: 제한 없음)' : `💧 물 주기 (남은 물 ${garden.water_left})`;
  if (limitReached) waterLabel = '오늘 물은 충분해요';
  else if (empty) waterLabel = '미션을 하면 물을 받을 수 있어요';

  return (
    <div data-testid={`${T}-tab`} className="space-y-6">
      <style>{GARDEN_CSS}</style>

      {/* 내 화분과 전시관 전환 (§15). 상단 탭을 6개로 늘리지 않으려고 화분 탭 안에 둔다. */}
      <div role="group" aria-label="화분 보기" className="flex gap-1 rounded-xl bg-rose-50 p-1">
        {[
          ['mine', '🪴 내 화분'],
          ['showcase', '🌷 전시관'],
        ].map(([k, label]) => (
          <button
            key={k}
            type="button"
            data-testid={`${T}-view-${k}`}
            aria-pressed={view === k}
            onClick={() => setView(k)}
            className={`flex-1 rounded-lg py-1.5 text-sm transition ${
              view === k ? 'bg-white font-semibold text-rose-700 shadow-sm' : 'text-slate-500 hover:text-rose-600'
            }`}
          >
            {label}
          </button>
        ))}
      </div>

      {view === 'showcase' ? (
        <ShowcaseGallery run={run} active={active && view === 'showcase'} catalog={garden.catalog} />
      ) : (
      <>

      {testMode && (
        <p data-testid={`${T}-test-mode`} className="rounded-xl border border-dashed border-amber-400 bg-amber-50 px-4 py-2 text-sm text-amber-800">
          🧪 테스트 모드: 물 주기 횟수 제한이 꺼져 있어요. 꽃이 자라는 모습을 확인하는 미리보기 전용이에요.
        </p>
      )}

      <p data-testid={`${T}-message`} className="rounded-xl bg-violet-50 px-4 py-3 text-sm text-violet-800">
        {garden.message}
      </p>

      {newBadges.length > 0 && (
        <div
          data-testid={`${T}-new-badges`}
          className="flex flex-wrap items-center gap-3 rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 motion-safe:[animation:dp-pop_0.5s_ease-out]"
        >
          <span className="text-sm font-semibold text-amber-800">새 뱃지를 받았어요!</span>
          {newBadges.map((b) => (
            <span key={b.id} className="flex items-center gap-1 text-sm text-amber-900">
              <BadgeArt badge={b} size={b.kind === 'grand' ? 56 : 32} /> {b.name}
            </span>
          ))}
        </div>
      )}
      {newPots.length > 0 && (
        <div
          data-testid={`${T}-new-pots`}
          className="rounded-xl border border-violet-200 bg-violet-50 px-4 py-3 text-sm text-violet-900 motion-safe:[animation:dp-pop_0.5s_ease-out]"
        >
          🪴 새 화분이 열렸어요: <span className="font-semibold">{newPots.join(', ')}</span>
          <span className="text-violet-700"> · 아래 「화분 꾸미기」에서 골라 보세요</span>
        </div>
      )}

      {pot ? (
        <div className="flex flex-col items-center gap-4 sm:flex-row sm:items-center sm:gap-8">
          <div className="flex w-full flex-col items-center gap-3 sm:w-60 sm:shrink-0">
          <div className="relative" data-testid={`${T}-pot`} data-stage={pot.stage}>
            <PotArt
              stage={pot.stage}
              flower={pot.flower}
              size={170}
              sway={pouring ? POUR_MS : 0}
              potStyle={garden.pot_style}
              decor={placedPieces}
              decorEdit={moving && hasDecor}
              decorSelected={selected}
              onDecorSelect={setSelectedPiece}
              onDecorMove={moveDecor}
              onDecorPose={poseDecor}
              decorLabels={decorNames}
            />
            {pouring && (
              // 흙 오른쪽 위에 물 주는 장면을 겹친다 (물줄기 끝이 흙 가운데쯤에 닿는 자리)
              <div data-testid={`${T}-pouring`} className="pointer-events-none absolute left-[72px] top-[-44px]">
                <PouringCan duration={POUR_MS} />
              </div>
            )}
          </div>

          {hasDecor && (
            <div className="flex w-full flex-col items-center gap-2" data-testid={`${T}-decor-move-box`}>
              {moving ? (
                <>
                  <p className="text-center text-xs text-slate-600" data-testid={`${T}-decor-move-hint`}>
                    점선 상자를 끌어 옮기고, 장식을 누르면 생기는 동그란 손잡이로 돌려 보세요. 손을 떼면 저장돼요.
                  </p>
                  {selected ? (
                    <div className="flex flex-wrap items-center justify-center gap-1.5" data-testid={`${T}-decor-pose-bar`}>
                      <span className="text-xs font-semibold text-violet-800">{decorNames[selPiece.decor_id]}</span>
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => poseDecor(selected, !selPiece.flip, selPiece.angle)}
                        aria-pressed={selPiece.flip}
                        data-testid={`${T}-decor-flip`}
                        className="rounded-full border border-violet-200 bg-white px-2.5 py-1 text-xs text-violet-700 hover:bg-violet-50 disabled:opacity-50"
                      >
                        ⇆ 좌우 반전
                      </button>
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => poseDecor(selected, selPiece.flip, selPiece.angle - 15)}
                        aria-label="왼쪽으로 15도 돌리기"
                        data-testid={`${T}-decor-turn-left`}
                        className="rounded-full border border-violet-200 bg-white px-2.5 py-1 text-xs text-violet-700 hover:bg-violet-50 disabled:opacity-50"
                      >
                        ↺ 15°
                      </button>
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => poseDecor(selected, selPiece.flip, selPiece.angle + 15)}
                        aria-label="오른쪽으로 15도 돌리기"
                        data-testid={`${T}-decor-turn-right`}
                        className="rounded-full border border-violet-200 bg-white px-2.5 py-1 text-xs text-violet-700 hover:bg-violet-50 disabled:opacity-50"
                      >
                        ↻ 15°
                      </button>
                      <span className="min-w-[2.5rem] text-center text-xs tabular-nums text-slate-500" data-testid={`${T}-decor-angle`}>
                        {selPiece.angle}°
                      </span>
                      {/* 장식이 6개까지 늘 수 있어, 제자리로·빼기는 고른 장식 하나에만 둔다 (§17-11) */}
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => moveDecor(selected, null, null)}
                        data-testid={`${T}-decor-reset`}
                        className="rounded-full border border-slate-200 bg-white px-2.5 py-1 text-xs text-slate-700 hover:bg-slate-50 disabled:opacity-50"
                      >
                        제자리로
                      </button>
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => placeDecor(selected, false)}
                        data-testid={`${T}-decor-remove`}
                        className="rounded-full border border-slate-200 bg-white px-2.5 py-1 text-xs text-slate-700 hover:bg-slate-50 disabled:opacity-50"
                      >
                        빼기
                      </button>
                    </div>
                  ) : (
                    <p className="text-center text-xs text-slate-400">장식을 누르면 뒤집기·돌리기 버튼이 나와요.</p>
                  )}
                  <div className="flex flex-wrap justify-center gap-1.5">
                    <button
                      type="button"
                      onClick={() => {
                        setMoving(false);
                        setSelectedPiece(null);
                      }}
                      data-testid={`${T}-decor-move-done`}
                      className="rounded-full bg-violet-600 px-4 py-1 text-xs font-semibold text-white hover:bg-violet-700"
                    >
                      완료
                    </button>
                  </div>
                </>
              ) : (
                <button
                  type="button"
                  onClick={() => setMoving(true)}
                  data-testid={`${T}-decor-move`}
                  className="rounded-full border border-violet-200 bg-white px-3 py-1 text-xs font-medium text-violet-700 hover:bg-violet-50"
                >
                  ✋ 장식 옮기기
                </button>
              )}
            </div>
          )}

          {/* 화분 아래: 자라는 동안엔 응원 글귀, 만개하면 마지막 선물로 꽃말 카드 (§13-5-1) */}
          {bloomed && pot.meaning ? (
            <div
              data-testid={`${T}-meaning`}
              className="w-full rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-center motion-safe:[animation:dp-pop_0.6s_ease-out]"
            >
              <p className="text-xs text-amber-700">🌼 {pot.flower_name} · 전해 오는 꽃말</p>
              <p className="mt-1 text-base font-bold text-amber-900">{pot.meaning}</p>
              <p className="mt-1 text-sm text-amber-800">{pot.meaning_line}</p>
            </div>
          ) : null}
          {(!bloomed || pot.kept) && (
            <p
              key={pot.cheer}
              data-testid={`${T}-cheer`}
              className="w-full text-center text-sm leading-relaxed text-slate-600 motion-safe:[animation:dp-pop_0.5s_ease-out]"
            >
              “{pot.cheer}”
            </p>
          )}
          </div>

          <div className="w-full flex-1 space-y-3">
            <div>
              <p className="text-xs text-slate-500">{pot.pot_no}번째 화분 · {name}</p>
              <p data-testid={`${T}-stage`} className="text-xl font-bold text-slate-900">
                {pot.stage_name}
              </p>
            </div>
            {pot.kept ? (
              <p data-testid={`${T}-kept`} className="text-sm font-medium text-violet-700">
                함께한 지 {pot.kept_days}일 · 만개 뒤 물 {pot.extra_waters}번
              </p>
            ) : (
            <div>
              <div className="h-2.5 w-full overflow-hidden rounded-full bg-slate-100" role="progressbar" aria-valuemin={0} aria-valuemax={pot.bloom_at} aria-valuenow={pot.drops}>
                <div className="h-full rounded-full bg-sky-400 transition-[width] duration-500 motion-reduce:transition-none" style={{ width: `${(pot.drops / pot.bloom_at) * 100}%` }} />
              </div>
              <p data-testid={`${T}-drops`} className="mt-1 text-xs text-slate-500">
                {pot.drops} / {pot.bloom_at}방울
                {pot.next_stage_at != null && ` · 다음 단계까지 ${pot.next_stage_at - pot.drops}방울`}
              </p>
            </div>
            )}
            <p data-testid={`${T}-today`} className="text-xs text-slate-500">
              {testMode
                ? `오늘 준 물 ${garden.today_waters}번 · 테스트 모드라 횟수 제한 없음`
                : `오늘 준 물 ${garden.today_waters}/${garden.daily_limit} · 매일 기본 물 ${garden.base_water}번, 미션마다 1번 더`}
            </p>

            {(!bloomed || pot.kept) && (
              <button
                type="button"
                data-testid={`${T}-water`}
                disabled={busy || pouring || empty || limitReached}
                onClick={water}
                className="w-full rounded-xl bg-sky-500 py-3 text-sm font-semibold text-white transition hover:bg-sky-600 disabled:opacity-50"
              >
                {waterLabel}
              </button>
            )}
            {notice && (
              <p data-testid={`${T}-notice`} role="status" className="text-sm text-slate-600">
                {notice}
              </p>
            )}
            {bloomed && (
              // key: 다른 화분으로 바뀌거나 계속 키우기를 고르면 확인 창을 닫힌 상태로 되돌린다
              <AfterBloom key={`${pot.pot_no}-${pot.kept}`} name={pot.flower_name} kept={pot.kept} busy={busy || pouring} onKeep={keep} onLeave={leave} />
            )}
          </div>
        </div>
      ) : (
        <SeedPicker catalog={garden.catalog} busy={busy} onPlant={plant} />
      )}

      <Missions missions={garden.missions} busy={busy} onClaim={claim} onGoTab={onGoTab} />

      <section className="space-y-3 border-t border-slate-100 pt-5">
        <h3 className="text-sm font-semibold text-slate-800">꽃 도감</h3>
        <Collection catalog={garden.catalog} collection={garden.collection} />
      </section>
      <section className="space-y-3 border-t border-slate-100 pt-5">
        <h3 className="text-sm font-semibold text-slate-800">뱃지</h3>
        <Badges badges={garden.badges} />
      </section>
      <section className="space-y-3 border-t border-slate-100 pt-5">
        <h3 className="text-sm font-semibold text-slate-800">화분 꾸미기</h3>
        <PotStyles styles={garden.pot_styles} current={garden.pot_style} busy={busy} onChoose={choosePot} />
      </section>
      <section className="space-y-2 border-t border-slate-100 pt-5">
        <h3 className="text-sm font-semibold text-slate-800">장식 교환소</h3>
        <DecorShop garden={garden} busy={busy} onBuy={buyDecor} onPlace={placeDecor} />
        {decorNote && (
          <p data-testid={`${T}-decor-note`} role="status" className="text-sm text-slate-600">
            {decorNote}
          </p>
        )}
      </section>
      <section className="space-y-2 border-t border-slate-100 pt-5">
        <h3 className="text-sm font-semibold text-slate-800">전시관</h3>
        <ShowcaseSettings garden={garden} busy={busy} onSave={saveShowcase} />
        {showcaseNote && (
          <p data-testid={`${T}-showcase-note`} role="status" className="text-sm text-slate-600">
            {showcaseNote}
          </p>
        )}
      </section>
      </>
      )}
    </div>
  );
}
