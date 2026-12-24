import { useCallback, useEffect, useRef, useState } from 'react';
import apiClient from '../../api/client';
import { ServiceBadgeIcon } from '../../components/ServiceIconCard';
import DigitsGame from './DigitsGame';
import HanoiGame from './HanoiGame';
import { LeaveBar, ReadyCount } from './GameStart';
import NbackGame from './NbackGame';
import { PracticeBanner, PracticeDone } from './PracticeParts';
import RotationGame, { CellShape } from './RotationGame';
import RuleGame from './RuleGame';
import ResultView from './ResultView';
import { HabitCard, TodayNote } from './HabitViews';
import { LeaderboardPanel, LeaderboardPeek } from './LeaderboardViews';
import { GrowthPanel, ReportList, SetCard, SetIntro, SetProgress, SetReport, SetResultActions } from './SetViews';
import WrongRetry from './WrongRetry';
import StroopGame, { STROOP_COLORS } from './StroopGame';
import { PendingNotice, SubmitFailed } from './ResendViews';
import { clearPending, loadPending, savePending } from './pendingSubmit';
import { GAME_INFO, NBACK_DEFAULT_LEVEL, NBACK_LEVELS, nbackTarget } from './gameInfo';
import { ShapeMark, Tile } from './Shapes';
import useLeaveGuard from './useLeaveGuard';

// 역량 게임 연습장 전용 UI. 이 폴더 밖의 다른 AI 앱, pages/, context/ 는 참조하지 않습니다.
// 화면 흐름: home(게임 고르기·기록) → intro(규칙 안내) → practice(연습, 건너뛰기 가능) → practice-done
//          → ready(3, 2, 1) → play(본 게임) → result(점수·AI 해설)
// 해 본 게임은 연습 없이 ready로 가고, 결과의 「한 판 더」는 안내도 건너뜁니다.
// 틀린 문제 다시 풀기: result ↔ wrong-retry. 기록하지 않는 연습이라 나가기 확인이 없습니다.
// 종합 세트: home → set-intro → (intro → play → result) × 6 → report(역량 리포트). 처음 하는 게임만 연습이 있습니다.

// 문항형 게임 화면. 세 게임 모두 같은 props(game, practice, onFinish)를 받습니다.
const QUESTION_GAMES = { rule: RuleGame, stroop: StroopGame, rotation: RotationGame, hanoi: HanoiGame };

// 주소에 ?speed=fast 가 있으면 도형을 빨리 넘깁니다. E2E 테스트가 한 판을 몇 초 안에 끝내려고 쓰는 장치이며,
// 개발 서버에서만 읽습니다. 배포된 화면(빌드 결과)에서는 import.meta.env.DEV가 false라 무시됩니다.
// 화면 코드는 이용자가 고칠 수 있으므로, 서버도 걸린 시간을 재서 너무 짧은 판을 비교에서 뺍니다(설계서 §18-1).
const isFast = () => import.meta.env.DEV && new URLSearchParams(window.location.search).get('speed') === 'fast';
const readShowMs = (defaultMs) => (isFast() ? 300 : defaultMs);

// 나가면 하던 판이 사라지는 화면. 나가기 확인과 「탭이 숨겨지면 멈춤」을 함께 적용합니다.
const IN_GAME = ['practice', 'ready', 'play', 'block-break'];

export default function BrainCheckApp({ service }) {
  const [view, setView] = useState('home');
  const [gameKey, setGameKey] = useState(null);
  const [level, setLevel] = useState(NBACK_DEFAULT_LEVEL); // 기억 짝 찾기 단계(N)
  // 기억 짝 찾기 자동 단계(§17): 3구간으로 나눠 구간 점수에 따라 서버가 다음 구간 단계를 정합니다.
  const [adaptive, setAdaptive] = useState(false);
  const [blockBreak, setBlockBreak] = useState(null); // 구간 사이 안내 { level, block, blocks, score }
  const [game, setGame] = useState(null); // start 응답
  const [result, setResult] = useState(null);
  const [practiceSummary, setPracticeSummary] = useState(null);
  const [history, setHistory] = useState([]);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [fatalError, setFatalError] = useState(null);
  const [setStatus, setSetStatus] = useState({ current: null, finished: [], played_games: [] }); // 서버의 set_status 응답
  const [activeSet, setActiveSet] = useState(null); // 지금 세트 안에서 게임 중이면 그 세트 상태, 아니면 null
  const [afterSet, setAfterSet] = useState(null); // 세트 게임 제출 직후 다시 읽은 진행 상황
  const [failed, setFailed] = useState(null); // 보내지 못한 답 { kind: 'submit' | 'block', payload }
  const [setNback, setSetNback] = useState(NBACK_DEFAULT_LEVEL);
  const [reportSetId, setReportSetId] = useState(null);
  // 경쟁 동기를 주려고 홈에 들어오면 리더보드가 먼저 보이게 합니다(탭도 맨 앞).
  const [homeTab, setHomeTab] = useState('leaderboard');
  const [leaving, setLeaving] = useState(false); // 「그만둘까요?」 줄을 띄웠는지
  const [wrongSet, setWrongSet] = useState(null); // 다시 풀 틀린 문제(review 응답)
  const backToReview = useRef(false); // 다시 풀기를 닫고 결과로 돌아가는 중인지
  const backToList = useRef(false); // 지난 기록을 닫고 목록으로 돌아가는 중인지
  const starting = useRef(false); // 시작 버튼을 빠르게 두 번 눌러도 판을 하나만 만들게

  if (fatalError) {
    throw fatalError; // ServiceErrorBoundary가 이 앱 안에서만 격리 처리
  }

  // 모든 기능이 같은 주소(/run)를 mode만 바꿔 부르므로 호출과 오류 처리를 한곳에 모았습니다.
  // 4xx(입력 문제)는 { error }로 돌려 화면 안에 안내하고, 5xx·연결 실패는 던져서 오류 화면으로 넘깁니다.
  const run = useCallback(
    // keepScreen: 연결이 끊겨도 오류 화면으로 넘기지 않고 { offline: true }를 돌려줍니다(답을 다시 보낼 수 있게).
    async (payload, { keepScreen = false } = {}) => {
      try {
        const res = await apiClient.post(`/api/ai-apps/${service.slug}/run`, payload);
        return { result: res.data?.result ?? null };
      } catch (err) {
        const status = err.response?.status;
        if (!status && keepScreen) return { offline: true };
        if (!status || status >= 500) {
          setFatalError(new Error('서비스 오류'));
          return { result: null };
        }
        const detail = err.response?.data?.detail;
        if (typeof detail === 'string') return { error: detail, status };
        // 입력 검사(422)는 [{ msg: 'Value error, …' }] 모양이라, 서버가 쓴 안내 문장만 꺼내 보여 줍니다.
        const msg = Array.isArray(detail) ? detail[0]?.msg?.replace(/^Value error, /, '') : null;
        return { error: msg || '요청을 처리하지 못했어요. 다시 시도해 주세요.', status };
      }
    },
    [service.slug]
  );

  const loadHistory = useCallback(async () => {
    const [{ result: r }, { result: s }] = await Promise.all([
      run({ mode: 'history', limit: 20 }),
      run({ mode: 'set_status' }),
    ]);
    if (r) setHistory(r.items);
    if (s) setSetStatus(s);
  }, [run]);

  useEffect(() => {
    if (view !== 'home') return;
    loadHistory().then(() => {
      if (!backToList.current) return;
      backToList.current = false;
      // 목록은 홈 맨 아래에 있어, 목록에서 연 기록을 닫으면 그 자리로 돌려보냅니다.
      document.querySelector('[data-testid="brain-check-home-tabs"]')?.scrollIntoView();
    });
  }, [view, loadHistory]);

  // 긴 화면(결과·홈) 아래쪽에서 버튼을 누르면 다음 화면도 중간부터 보이므로, 새로 읽을 화면은 맨 위에서 시작합니다.
  // 연습·게임 화면은 빼 둡니다. 문제를 푸는 중에 화면이 움직이면 버튼을 잘못 누르기 쉽습니다.
  useEffect(() => {
    if (view === 'result' && backToReview.current) {
      backToReview.current = false;
      // 뒤로 가기로 돌아오면 브라우저가 홈에서 기억한 스크롤 위치로 화면을 되돌립니다. 그 뒤에 자리를 맞추려고 다음 프레임까지 기다립니다.
      requestAnimationFrame(() =>
        requestAnimationFrame(() =>
          document.querySelector('[data-testid="brain-check-review"]')?.scrollIntoView({ block: 'center' })
        )
      );
      return;
    }
    if (['intro', 'ready', 'result', 'wrong-retry', 'report', 'set-intro'].includes(view)) window.scrollTo(0, 0);
  }, [view]);

  // presetLevel: 결과 화면의 「한 판 더」가 추천 단계를 넘겨줄 때 씁니다.
  // 없으면 가장 최근에 한 기억 짝 찾기 단계로 시작해, 매번 다시 고르지 않아도 되게 합니다.
  const openIntro = (key, presetLevel) => {
    setActiveSet(null); // 개별 게임은 세트와 상관없이 합니다
    if (key === 'nback') {
      const last = history.find((h) => h.game === 'nback' && h.level);
      setLevel(presetLevel ?? last?.level ?? NBACK_DEFAULT_LEVEL);
    }
    setGameKey(key);
    setError('');
    setView('intro');
  };

  // 세트의 다음 차례 게임 안내 화면으로. 어떤 게임이 다음인지는 서버가 알려 준 값(next_game)을 씁니다.
  const openSetGame = (status) => {
    setActiveSet(status);
    setGameKey(status.next_game);
    setError('');
    setView('intro');
  };

  const openSetIntro = () => {
    const last = history.find((h) => h.game === 'nback' && h.level);
    setSetNback(last?.level ?? NBACK_DEFAULT_LEVEL);
    setError('');
    setView('set-intro');
  };

  const startSet = async () => {
    setBusy(true);
    setError('');
    const { result: r, error: err } = await run({ mode: 'set_start', nback_level: setNback });
    setBusy(false);
    if (r) openSetGame(r);
    else if (err) setError(err);
  };

  const openReport = (setId) => {
    setReportSetId(setId);
    setView('report');
  };

  // 새 판을 만듭니다. 안내 화면의 시작 버튼과 결과 화면의 「한 판 더」가 함께 씁니다.
  // practice: 연습부터 할지. 세트에서는 서버가 처음 하는 게임에만 연습을 보내므로 늘 true로 부릅니다.
  const start = async ({ key = gameKey, lv = level, auto = adaptive, set = activeSet, practice }) => {
    if (starting.current) return;
    // 보관은 한 판만 합니다. 새 판을 제출하면 앞의 답이 지워지므로 시작 전에 알려 줍니다.
    if (loadPending() && !window.confirm('보내지 못한 판이 있어요. 새 판을 끝내면 그 답은 지워져요. 그래도 시작할까요?')) {
      setView('home');
      return;
    }
    starting.current = true;
    setBusy(true);
    setError('');
    // 「한 판 더」는 안내 화면을 거치지 않으므로, 실패해 안내 화면으로 갈 때도 같은 게임·단계가 보이게 맞춰 둡니다.
    setGameKey(key);
    setLevel(lv);
    setAdaptive(auto);
    setActiveSet(set);
    let payload = key === 'nback' ? { mode: 'start', game: key, level: lv, adaptive: auto } : { mode: 'start', game: key };
    // 세트 안에서는 단계를 보내지 않습니다(서버가 세트에 정한 단계를 씀).
    if (set) payload = { mode: 'start', game: key, set_id: set.set_id };
    const { result: r, error: err } = await run(payload);
    starting.current = false;
    setBusy(false);
    if (r) {
      setGame(r);
      setPracticeSummary(null);
      // 연습 문항이 있으면 연습부터 합니다. 연습 결과는 서버에 보내지 않습니다.
      setView(practice && r.practice?.length ? 'practice' : 'ready');
    } else if (err && set) {
      // 세트 안에서 시작이 거절되면(다른 탭에서 진행했거나 시간이 지나 끝남) 같은 오류를 되풀이하지 않도록
      // 세트 상태를 다시 읽어 맞는 다음 게임이나 홈으로 안내합니다.
      const { result: s } = await run({ mode: 'set_status' });
      const cur = s?.current;
      if (cur && cur.set_id === set.set_id && cur.next_game) {
        openSetGame(cur);
        setError(`세트 진행 상황이 바뀌어 다음 차례인 「${GAME_INFO[cur.next_game].title}」로 안내했어요.`);
      } else {
        setActiveSet(null);
        setView('home');
        setError('이 세트는 이미 끝났거나 시간이 지나 끝났어요. 홈에서 확인해 주세요.');
      }
    } else if (err) {
      setError(err);
      setView('intro');
    }
  };

  // 결과에서 바로 이어 하기. 기억 짝 찾기는 추천 단계로, 자동 단계 판이었으면 자동 단계로 다시 합니다.
  const retry = (from) =>
    start({
      key: from.game,
      lv: from.next_level ?? from.level ?? level,
      auto: Boolean(from.adaptive),
      set: null,
      practice: false,
    });

  // 최근 기록에서 고른 판의 결과 화면을 다시 엽니다. created_at이 있으면 「지난 기록」으로 봅니다.
  const openRecord = async (sessionId) => {
    setError('');
    const { result: r, error: err } = await run({ mode: 'result', session_id: sessionId });
    if (r) {
      setAfterSet(null); // 끝난 세트의 「다음 게임」 버튼이 지난 기록에 나오지 않게
      setResult(r);
      setView('result');
    } else if (err) setError(err);
  };

  const inGame = IN_GAME.includes(view);
  const closeWrongRetry = () => {
    backToReview.current = true;
    setView('result');
  };
  useLeaveGuard({
    view,
    inGame,
    onAsk: () => setLeaving(true),
    onHome: () => (view === 'wrong-retry' ? closeWrongRetry() : setView('home')),
  });
  useEffect(() => {
    if (!inGame) setLeaving(false); // 확인 줄을 둔 채 판이 끝나면 그대로 제출되고 줄은 사라집니다
  }, [inGame]);
  const beginPlay = useCallback(() => setView('play'), []);

  // 게임 중에 다른 탭·창으로 가서 이 화면이 숨겨지면 그 판을 멈춥니다.
  // 왜: 숨은 탭에서는 브라우저가 타이머를 늦추고, 이용자는 지나간 도형·숫자를 못 봅니다.
  // 그대로 두면 점수와 반응 시간이 실제 실력과 상관없이 망가지므로, 기록을 남기지 않고 다시 하게 합니다.
  // (서버에는 제출하지 않으므로 그 판은 기록에 남지 않습니다. 세트라면 같은 게임을 새 문제로 다시 합니다.)
  // 구간 사이 안내는 2초 뒤 저절로 다음 구간으로 넘어갑니다.
  useEffect(() => {
    if (view !== 'block-break') return undefined;
    const t = setTimeout(() => setView('play'), 2000);
    return () => clearTimeout(t);
  }, [view]);

  useEffect(() => {
    if (!inGame) return undefined;
    const onVisibility = () => {
      if (document.visibilityState === 'hidden') setView('interrupted');
    };
    document.addEventListener('visibilitychange', onVisibility);
    return () => document.removeEventListener('visibilitychange', onVisibility);
  }, [inGame]);

  const finishPractice = useCallback((_answers, summary) => {
    setPracticeSummary(summary ?? null);
    setView('practice-done');
  }, []);

  // 연습과 본 게임은 같은 화면 부품을 쓰고 문항만 바꿉니다. key를 다르게 줘서
  // 「연습 건너뛰기」로 바로 넘어갈 때도 연습 중이던 진행 상태(몇 번째 문항 등)가 본 게임으로 이어지지 않게 합니다.
  const renderGame = (practice) => {
    // 자동 단계는 구간마다 문항이 새로 오므로 구간 번호를 key에 넣어 게임 부품을 새로 그립니다(타이머를 처음부터).
    const key = practice ? 'practice' : `main-${game.config.block ?? 0}`;
    const props = {
      game: practice ? { ...game, items: game.practice } : game,
      practice,
      onFinish: practice ? finishPractice : finish,
    };
    if (game.game === 'nback') return <NbackGame key={key} {...props} showMs={readShowMs(game.config.show_ms)} />;
    if (game.game === 'digits') return <DigitsGame key={key} {...props} showMs={readShowMs(game.config.show_ms)} />;
    const Comp = QUESTION_GAMES[game.game];
    return <Comp key={key} {...props} />;
  };

  // 판 전체 제출. 게임을 막 끝냈을 때, 「다시 보내기」, 홈의 「보내기」가 모두 이 함수를 씁니다.
  // 서버는 같은 판이 두 번 와도 첫 결과를 돌려주므로, 응답만 끊긴 경우에 다시 보내도 안전합니다.
  const submitGame = useCallback(
    async (payload) => {
      savePending(payload); // 보내기 전에 보관: 5xx·로그인 만료로 화면이 바뀌어도 답이 남게
      setError('');
      setView('submitting');
      const { result: r, error: err, status, offline } = await run(
        { mode: 'submit', session_id: payload.session_id, answers: payload.answers },
        { keepScreen: true }
      );
      if (offline) {
        setFailed({ kind: 'submit', payload });
        setView('submit-failed');
        return;
      }
      if (r) {
        clearPending();
        setSetStatus((s) => ({ ...s, played_games: [...new Set([...(s.played_games ?? []), r.game])] }));
        if (r.set_id) {
          // 세트 진행 상황을 다시 읽습니다. 진행 중 세트가 더 이상 이 세트가 아니면 6개를 다 끝낸 것.
          const { result: s } = await run({ mode: 'set_status' });
          const cur = s?.current;
          const done = s?.finished.some((f) => f.set_id === r.set_id);
          if (cur && cur.set_id === r.set_id) {
            setAfterSet({ finished: false, done: cur.done, next_game: cur.next_game, status: cur });
          } else {
            // 늦게 보내 세트가 이미 만료됐으면 리포트가 없으므로 개별 게임처럼 보여 줍니다.
            setAfterSet(done ? { finished: true, set_id: r.set_id } : null);
          }
        } else {
          setAfterSet(null);
        }
        setResult(r);
        setView('result');
      } else if (err) {
        // 없는 판·끝난 판·잘못된 답은 다시 보내도 같은 답이라 지웁니다. 그 밖(401 로그인 만료 등)은 나중에 보낼 수 있게 남깁니다.
        const gone = [404, 409, 422].includes(status);
        if (gone) clearPending();
        setError(gone ? `${err} 이 판은 기록하지 못했어요.` : err);
        setView('home');
      }
    },
    [run]
  );

  // 자동 단계의 중간 구간: 서버가 이 구간을 채점하고 다음 구간 단계와 도형을 정해 줍니다.
  // block(구간 번호)을 함께 보내야, 다시 보낸 요청을 서버가 알아보고 두 번 채점하지 않습니다.
  const submitBlock = useCallback(
    async (payload) => {
      setView('submitting');
      const { result: r, error: err, offline } = await run({ mode: 'nback_block', ...payload }, { keepScreen: true });
      if (offline) {
        setFailed({ kind: 'block', payload });
        setView('submit-failed');
      } else if (r) {
        setGame((g) => ({ ...g, config: r.config, items: r.items }));
        setBlockBreak({ level: r.config.n, block: r.config.block, blocks: r.config.blocks, score: r.block_score });
        setView('block-break');
      } else if (err) {
        setError(err);
        setView('intro');
      }
    },
    [run]
  );

  const finish = useCallback(
    (answers) => {
      const cfg = game.config;
      if (cfg.adaptive && cfg.block < cfg.blocks - 1) {
        return submitBlock({ session_id: game.session_id, block: cfg.block, answers });
      }
      return submitGame({ session_id: game.session_id, game: game.game, answers });
    },
    [game, submitBlock, submitGame]
  );

  return (
    <div className="rounded-2xl bg-white border border-slate-200 shadow-sm p-6 sm:p-8">
      <div className="flex items-start gap-4 mb-6">
        <ServiceBadgeIcon iconKey={service.icon_key} badgeColor={service.badge_color} />
        <div className="flex-1">
          <h1 className="text-2xl font-bold text-slate-900">{service.name}</h1>
          <p className="text-sm text-slate-500 mt-1">{service.description}</p>
        </div>
      </div>

      {error && (
        <p data-testid="brain-check-error" className="mb-4 rounded-lg bg-rose-50 p-3 text-sm text-rose-700">
          {error}
        </p>
      )}

      {view === 'home' && (
        <>
        <PendingNotice onSend={submitGame} />
        <Home
          history={history}
          onPick={openIntro}
          setStatus={setStatus}
          onContinueSet={() => openSetGame(setStatus.current)}
          onNewSet={openSetIntro}
          tab={homeTab}
          onTab={setHomeTab}
          run={run}
          onOpenReport={openReport}
          onOpenRecord={openRecord}
        />
        </>
      )}

      {view === 'set-intro' && (
        <SetIntro
          level={setNback}
          onLevel={setSetNback}
          busy={busy}
          onStart={startSet}
          onBack={() => setView('home')}
        />
      )}

      {view === 'report' && reportSetId && (
        <SetReport setId={reportSetId} run={run} onHome={() => setView('home')} />
      )}

      {view === 'intro' && (
        <Intro
          gameKey={gameKey}
          activeSet={activeSet}
          level={level}
          onLevel={setLevel}
          adaptive={adaptive}
          onAdaptive={setAdaptive}
          busy={busy}
          played={Boolean(setStatus.played_games?.includes(gameKey))}
          onStart={(practice) => start({ practice })}
          onBack={() => setView('home')}
        />
      )}

      {inGame && game && <QuitBar onQuit={() => setLeaving(true)} />}
      {inGame && leaving && (
        // 그만두면 제출하지 않으므로 그 판은 기록에 남지 않습니다(세트 진행은 그대로).
        <LeaveBar inSet={Boolean(activeSet)} onStay={() => setLeaving(false)} onLeave={() => setView('home')} />
      )}
      {view === 'practice' && game && (
        <>
          <PracticeBanner onSkip={() => setView('ready')} />
          {renderGame(true)}
        </>
      )}
      {view === 'practice-done' && <PracticeDone summary={practiceSummary} onStart={() => setView('ready')} />}
      {view === 'ready' && game && (
        <ReadyCount gameKey={game.game} level={game.config.n} stepMs={isFast() ? 100 : 1000} onDone={beginPlay} />
      )}
      {view === 'play' && game && renderGame(false)}
      {view === 'block-break' && blockBreak && <BlockBreak info={blockBreak} />}

      {view === 'interrupted' && game && (
        <Interrupted
          gameKey={game.game}
          inSet={Boolean(activeSet)}
          onRestart={() => (activeSet ? openSetGame(activeSet) : openIntro(game.game, game.config?.n))}
          onHome={() => setView('home')}
        />
      )}

      {view === 'submit-failed' && failed && (
        <SubmitFailed
          saved={failed.kind === 'submit'}
          onRetry={() => (failed.kind === 'submit' ? submitGame(failed.payload) : submitBlock(failed.payload))}
          onHome={() => setView('home')}
        />
      )}

      {view === 'submitting' && (
        <p data-testid="brain-check-submitting" className="py-16 text-center text-slate-500">
          채점하는 중…
        </p>
      )}

      {view === 'wrong-retry' && wrongSet && (
        <WrongRetry game={wrongSet.game} items={wrongSet.items} onBack={closeWrongRetry} />
      )}

      {['result', 'wrong-retry'].includes(view) && result && (
        // 다시 푸는 동안 결과를 없애지 않고 숨겨 둡니다. 없애면 펼쳐 둔 AI 해설이 사라집니다.
        <div hidden={view !== 'result'}>
        {/* 판마다 새로 읽도록 session_id를 key로 줍니다. */}
        {!result.created_at && <TodayNote key={result.session_id} run={run} />}
        <ResultView
          key={`view-${result.session_id}`}
          result={result}
          run={run}
          busy={busy}
          onRetry={() => retry(result)}
          onWrongRetry={(review) => {
            setWrongSet(review);
            setView('wrong-retry');
          }}
          onGuide={() => {
            setAdaptive(Boolean(result.adaptive));
            openIntro(result.game, result.next_level ?? undefined);
          }}
          onHome={() => {
            if (result.created_at) {
              setHomeTab('history'); // 목록에서 열었으면 목록으로
              backToList.current = true;
            }
            setView('home');
          }}
          footer={
            result.set_id && afterSet ? (
              <SetResultActions
                status={afterSet}
                onNext={() => openSetGame(afterSet.status)}
                onRest={() => setView('home')}
                onReport={() => openReport(result.set_id)}
              />
            ) : undefined
          }
        />
        </div>
      )}
    </div>
  );
}

const HOME_TABS = [
  ['leaderboard', '리더보드'],
  ['history', '최근 기록'],
  ['growth', '성장 그래프'],
  ['reports', '세트 리포트'],
];

function Home({ history, onPick, setStatus, onContinueSet, onNewSet, tab, onTab, run, onOpenReport, onOpenRecord }) {
  return (
    <div data-testid="brain-check-home-view" className="space-y-8">
      <HabitCard run={run} onPick={onPick} />
      <LeaderboardPeek
        run={run}
        history={history}
        onOpen={() => {
          // 탭을 리더보드로 바꾸고 그 자리로 내려 줍니다(탭 묶음이 게임 카드 아래에 있어서).
          onTab('leaderboard');
          requestAnimationFrame(() =>
            document.querySelector('[data-testid="brain-check-home-tabs"]')?.scrollIntoView({ behavior: 'smooth' })
          );
        }}
      />
      <SetCard
        current={setStatus.current}
        lastExpired={setStatus.last_expired}
        onContinue={onContinueSet}
        onNew={onNewSet}
      />
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
        {Object.entries(GAME_INFO).map(([key, info]) => (
          <button
            key={key}
            type="button"
            data-testid={`brain-check-game-${key}`}
            onClick={() => onPick(key)}
            className="group flex flex-col gap-3 rounded-2xl border-2 border-slate-200 p-5 text-left transition hover:border-indigo-400 hover:shadow-md"
          >
            <div className="flex h-16 items-center gap-2">
              <GamePreview gameKey={key} />
            </div>
            <div>
              <span className="rounded-full bg-indigo-50 px-2 py-0.5 text-xs font-semibold text-indigo-600">
                {info.skill}
              </span>
              <h2 className="mt-2 text-lg font-bold text-slate-900">{info.title}</h2>
              <p className="mt-1 text-sm text-slate-500">{info.summary}</p>
            </div>
          </button>
        ))}
      </div>

      <div data-testid="brain-check-home-tabs" className="scroll-mt-4">
        <div className="mb-4 flex gap-1 border-b border-slate-200" role="tablist">
          {HOME_TABS.map(([key, label]) => (
            <button
              key={key}
              type="button"
              role="tab"
              aria-selected={tab === key}
              data-testid={`brain-check-tab-${key}`}
              onClick={() => onTab(key)}
              className={`-mb-px border-b-2 px-4 py-2 text-sm font-semibold ${
                tab === key ? 'border-indigo-600 text-indigo-700' : 'border-transparent text-slate-500 hover:text-slate-700'
              }`}
            >
              {label}
            </button>
          ))}
        </div>
        {tab === 'growth' && <GrowthPanel run={run} />}
        {tab === 'reports' && <ReportList finished={setStatus.finished} onOpen={onOpenReport} />}
        {tab === 'leaderboard' && <LeaderboardPanel run={run} />}
        {tab === 'history' && <HistoryList history={history} onOpen={onOpenRecord} />}
      </div>
    </div>
  );
}

function HistoryList({ history, onOpen }) {
  return (
      <section data-testid="brain-check-history">
        {history.length === 0 ? (
          <p className="text-sm text-slate-400">아직 기록이 없어요. 첫 판을 시작해 보세요.</p>
        ) : (
          <ul className="divide-y divide-slate-100 rounded-xl border border-slate-200">
            {history.map((h) => (
              <li key={h.session_id}>
              <button
                type="button"
                data-testid="brain-check-history-item"
                onClick={() => onOpen(h.session_id)}
                className="flex w-full items-center justify-between gap-2 px-4 py-2.5 text-left text-sm hover:bg-slate-50"
              >
                <span className="text-slate-600">
                  {GAME_INFO[h.game]?.title ?? h.game}
                  {h.adaptive_levels ? (
                    <span className="ml-1.5 text-xs text-indigo-500">자동 {h.adaptive_levels.join('→')}단계</span>
                  ) : h.level ? (
                    <span className="ml-1.5 text-xs text-indigo-500">{h.level}단계</span>
                  ) : null}
                </span>
                <span className="text-xs text-slate-400">{new Date(h.created_at).toLocaleString('ko-KR')}</span>
                <span className="w-14 text-right font-bold tabular-nums text-slate-900">{h.score}점</span>
                <span className="text-slate-300" aria-hidden="true">›</span>
              </button>
              </li>
            ))}
          </ul>
        )}
      </section>
  );
}

function GamePreview({ gameKey }) {
  if (gameKey === 'nback') return <NbackPreview />;
  if (gameKey === 'rule') return <RulePreview />;
  if (gameKey === 'stroop') {
    return (
      <span className="rounded-xl bg-slate-900 px-4 py-2 text-2xl font-black" style={{ color: STROOP_COLORS[0].hex }}>
        파랑
      </span>
    );
  }
  if (gameKey === 'hanoi') {
    return (
      <div className="flex items-end gap-1">
        {[3, 2, 1].map((s) => (
          <span key={s} className="block rounded bg-indigo-400" style={{ width: 14 + s * 12, height: 10}} />
        ))}
        <span className="ml-2 text-2xl text-slate-300">→</span>
        <span className="block h-10 w-1.5 rounded bg-slate-300" />
      </div>
    );
  }
  if (gameKey === 'digits') {
    return <span className="rounded-xl bg-slate-900 px-4 py-2 font-mono text-2xl font-black tracking-widest text-white">3 8 1</span>;
  }
  const L = [[0, 0], [0, 1], [0, 2], [1, 2], [2, 2], [1, 1]];
  return (
    <>
      <CellShape cells={L} size={56} />
      <CellShape cells={L.map(([x, y]) => [2 - x, y])} size={56} color="#4f46e5" />
    </>
  );
}

function NbackPreview() {
  return ['star', 'heart', 'star'].map((s, i) => (
    <svg key={i} viewBox="-1.1 -1.1 2.2 2.2" width="40" height="40" aria-hidden="true">
      <ShapeMark shape={s} color={i === 2 ? 'indigo' : 'slate'} />
    </svg>
  ));
}

function RulePreview() {
  return [1, 2, 3].map((n) => (
    <Tile key={n} tile={{ shape: 'circle', count: n, color: 'indigo', rotation: 0 }} size={44} label="" />
  ));
}

function QuitBar({ onQuit }) {
  return (
    <div className="-mt-2 mb-2 flex justify-end">
      <button
        type="button"
        data-testid="brain-check-quit"
        onClick={onQuit}
        className="rounded-lg px-3 py-1 text-xs font-semibold text-slate-500 hover:bg-slate-100 hover:text-slate-700"
      >
        그만두기
      </button>
    </div>
  );
}

function Interrupted({ gameKey, inSet, onRestart, onHome }) {
  return (
    <div data-testid="brain-check-interrupted" className="space-y-5 py-8 text-center">
      <p className="text-4xl" aria-hidden="true">⏸</p>
      <h2 className="text-xl font-bold text-slate-900">게임을 멈췄어요</h2>
      <p className="text-sm text-slate-600">
        게임 중에 다른 탭이나 창으로 이동했어요. 시간 기록이 정확하지 않아 이번 판은 기록하지 않아요.
        <br />
        {inSet ? '세트는 그대로예요. 같은 게임을 새 문제로 다시 할 수 있어요.' : '새 문제로 다시 해 보세요.'}
      </p>
      <div className="flex justify-center gap-3">
        <button
          type="button"
          data-testid="brain-check-interrupted-restart"
          onClick={onRestart}
          className="rounded-xl bg-indigo-600 px-6 py-3 text-sm font-semibold text-white"
        >
          {GAME_INFO[gameKey].title} 다시 하기
        </button>
        <button
          type="button"
          data-testid="brain-check-home"
          onClick={onHome}
          className="rounded-xl border border-slate-300 px-6 py-3 text-sm font-semibold text-slate-700"
        >
          처음으로
        </button>
      </div>
    </div>
  );
}

function BlockBreak({ info }) {
  return (
    <div data-testid="brain-check-block-break" className="flex flex-col items-center gap-3 py-16 text-center">
      <p className="text-sm text-slate-500">
        구간 {info.block}/{info.blocks} 점수 {info.score}점
      </p>
      <p className="text-2xl font-bold text-slate-900">
        다음 구간: <span className="text-indigo-600">{info.level}단계</span> ({nbackTarget(info.level)})
      </p>
      <p className="text-sm text-slate-500">잠시 후 시작해요</p>
    </div>
  );
}

function Intro({ gameKey, activeSet, level, onLevel, adaptive, onAdaptive, busy, played, onStart, onBack }) {
  const info = GAME_INFO[gameKey];
  const isNback = gameKey === 'nback';
  const shownLevel = activeSet ? activeSet.nback_level : level; // 세트 안에서는 세트에 정한 단계로 고정
  return (
    <div data-testid="brain-check-intro" className="space-y-5">
      {activeSet && (
        <div data-testid="brain-check-set-banner" className="rounded-xl bg-indigo-50 p-3">
          <p className="mb-2 text-xs font-semibold text-indigo-700">
            종합 모의 세트 {activeSet.done.length + 1}/6 · {played ? '연습 없이 바로 시작해요' : '처음 하는 게임이라 연습부터 해요'}
          </p>
          <SetProgress done={activeSet.done} current={gameKey} />
        </div>
      )}
      <h2 className="text-xl font-bold text-slate-900">
        {info.title}
        {isNback && <span className="ml-2 text-base font-semibold text-indigo-500">{shownLevel}단계</span>}
      </h2>
      {isNback && !activeSet && (
        <div className="space-y-2">
          <div className="inline-flex rounded-lg border border-slate-200 p-0.5 text-sm" role="radiogroup" aria-label="진행 방식">
            {[
              [false, '단계 고정', 'brain-check-mode-fixed'],
              [true, '자동 단계', 'brain-check-mode-adaptive'],
            ].map(([value, label, testid]) => (
              <button
                key={label}
                type="button"
                role="radio"
                aria-checked={adaptive === value}
                data-testid={testid}
                onClick={() => onAdaptive(value)}
                className={`rounded-md px-3 py-1 font-semibold ${
                  adaptive === value ? 'bg-slate-800 text-white' : 'text-slate-600 hover:bg-slate-100'
                }`}
              >
                {label}
              </button>
            ))}
          </div>
          {adaptive && (
            <p data-testid="brain-check-adaptive-note" className="text-xs text-slate-500">
              3구간으로 나눠, 구간 점수가 85점 이상이면 다음 구간 단계를 올리고 60점 미만이면 내려요. 이 판은
              단계가 바뀌어서 리더보드·내 위치·성장 그래프 비교에는 들어가지 않아요.
            </p>
          )}
          <p className="mb-2 text-sm font-medium text-slate-600">
            {adaptive ? '시작 단계 고르기' : '단계 고르기'} · 몇 칸 전과 비교할까요?
          </p>
          <div className="grid grid-cols-6 gap-2" role="radiogroup" aria-label="단계">
            {NBACK_LEVELS.map((n) => (
              <button
                key={n}
                type="button"
                role="radio"
                aria-checked={level === n}
                data-testid={`brain-check-level-${n}`}
                onClick={() => onLevel(n)}
                className={`rounded-xl border-2 py-2 text-center transition ${
                  level === n
                    ? 'border-indigo-500 bg-indigo-50 text-indigo-700'
                    : 'border-slate-200 text-slate-600 hover:border-indigo-300'
                }`}
              >
                <span className="block text-lg font-bold">{n}</span>
                <span className="block text-[11px]">{nbackTarget(n)}</span>
              </button>
            ))}
          </div>
        </div>
      )}
      <ul className="space-y-2 rounded-2xl bg-slate-50 p-5 text-sm text-slate-700">
        {info.rules(shownLevel).map((r) => (
          <li key={r} className="flex gap-2">
            <span className="text-indigo-500">•</span>
            <span>{r}</span>
          </li>
        ))}
        <li className="flex gap-2 text-slate-500">
          <span className="text-indigo-500">•</span>
          <span>게임 중에 다른 탭이나 창으로 이동하면 그 판은 멈추고 기록하지 않아요.</span>
        </li>
      </ul>
      {/* 휴대폰에서는 시작 버튼을 한 줄로 두어 글자가 쪼개지지 않게 합니다. */}
      <div className="flex flex-wrap gap-3">
        <button
          type="button"
          data-testid="brain-check-start"
          onClick={() => onStart(Boolean(activeSet) || !played)}
          disabled={busy}
          className="basis-full rounded-xl sm:flex-1 sm:basis-0 bg-indigo-600 py-3 font-semibold text-white disabled:opacity-50"
        >
          {busy ? '준비 중…' : played ? '바로 시작' : '연습하고 시작'}
        </button>
        {played && !activeSet && (
          <button
            type="button"
            data-testid="brain-check-start-practice"
            onClick={() => onStart(true)}
            disabled={busy}
            className="flex-1 rounded-xl border border-indigo-300 px-5 sm:flex-none py-3 text-sm font-semibold text-indigo-700 disabled:opacity-50"
          >
            연습하고 시작
          </button>
        )}
        <button
          type="button"
          onClick={onBack}
          className="rounded-xl border border-slate-300 px-5 py-3 text-sm font-semibold text-slate-600"
        >
          뒤로
        </button>
      </div>
    </div>
  );
}
