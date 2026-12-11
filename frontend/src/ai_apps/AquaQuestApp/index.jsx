import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  ArrowDown,
  ArrowLeft,
  ArrowRight,
  ArrowUp,
  Award,
  Bot,
  Bug,
  Clock,
  Compass,
  Droplets,
  Flame,
  Info,
  Loader2,
  Play,
  RotateCcw,
  ShieldAlert,
  SlidersHorizontal,
  Sparkles,
  Waves,
  X,
} from 'lucide-react';
import { callAquaQuest } from './api';
import {
  COBRA_IDLE_URL,
  COBRA_WALK_FRAMES,
  FROG_HOP_FRAMES,
  FROG_IDLE_URL,
  loadFrogSprites,
  PREY_ITEMS,
  WALL_ROCK_URLS,
} from './sprites';

// Clockwise direction vectors: 0=UP, 1=RIGHT, 2=DOWN, 3=LEFT
const DIRS = [
  [-1, 0],
  [0, 1],
  [1, 0],
  [0, -1],
];

const CANVAS_SIZE = 1200; // High-DPI internal square backing store for crisp large rendering

const DIFFICULTY_META = {
  easy: {
    label: '쉬움',
    badge: 'bg-emerald-100 text-emerald-800 border-emerald-200',
    activeTab: 'bg-emerald-600 text-white border-emerald-600',
  },
  normal: {
    label: '보통',
    badge: 'bg-sky-100 text-sky-800 border-sky-200',
    activeTab: 'bg-sky-600 text-white border-sky-600',
  },
  hard: {
    label: '어려움',
    badge: 'bg-amber-100 text-amber-800 border-amber-200',
    activeTab: 'bg-amber-600 text-white border-amber-600',
  },
  master: {
    label: '최고 난이도',
    badge: 'bg-rose-100 text-rose-800 border-rose-200',
    activeTab: 'bg-rose-600 text-white border-rose-600',
  },
};

const OUTCOME_BADGES = {
  easy_clear: {
    label: '쉽게 Clear!',
    className: 'bg-emerald-100 text-emerald-800 border-emerald-300',
  },
  clear: {
    label: 'Stage Clear!',
    className: 'bg-indigo-100 text-indigo-800 border-indigo-300',
  },
  hard_clear: {
    label: '어렵게 Clear!',
    className: 'bg-amber-100 text-amber-800 border-amber-300',
  },
  gameover: {
    label: 'Game Over',
    className: 'bg-rose-100 text-rose-800 border-rose-300',
  },
};

const DEATH_REASON_TEXT = {
  enemy_collision: '코브라에게 잡혔습니다! (코브라는 개구리보다 1.2배 빠르게 물길을 순찰합니다)',
  dry_steps: '원래 연못 물 없이 빈 땅을 10칸 초과 이동하여 게임오버되었습니다!',
  water_evaporated: '임시 물길이 3초 뒤 마르면서 발밑의 물이 사라져 게임오버되었습니다!',
  time_out: '제한 시간이 초과되어 스테이지 클리어에 실패했습니다!',
};

// Group contiguous permanent water ('W') into 3-4 tile channels & pools, and contiguous walls ('#') into unified obstacles up to 3x3!
function computeTerrainGroups(grid, rows, cols) {
  const waterUsed = Array.from({ length: rows }, () => Array(cols).fill(false));
  const wallUsed = Array.from({ length: rows }, () => Array(cols).fill(false));
  const waterGroups = [];
  const wallGroups = [];

  const fitsRect = (ch, used, r0, c0, w, h) => {
    if (r0 + h > rows || c0 + w > cols) return false;
    for (let r = r0; r < r0 + h; r += 1) {
      for (let c = c0; c < c0 + w; c += 1) {
        if (used[r][c] || grid[r][c] !== ch) return false;
      }
    }
    return true;
  };

  const markRect = (used, r0, c0, w, h) => {
    for (let r = r0; r < r0 + h; r += 1) {
      for (let c = c0; c < c0 + w; c += 1) {
        used[r][c] = true;
      }
    }
  };

  // 1) Permanent water ('W'): multi-cell ponds (2x2..3x3), then 3-4 tile H/V hand-painted channels, then remaining 1-2 tile pools
  const waterShapes = [
    { w: 3, h: 3, kind: 'pool' },
    { w: 3, h: 2, kind: 'pool' },
    { w: 2, h: 3, kind: 'pool' },
    { w: 2, h: 2, kind: 'pool' },
    { w: 4, h: 1, kind: 'channel_h' },
    { w: 3, h: 1, kind: 'channel_h' },
    { w: 1, h: 4, kind: 'channel_v' },
    { w: 1, h: 3, kind: 'channel_v' },
    { w: 2, h: 1, kind: 'pool' },
    { w: 1, h: 2, kind: 'channel_v' },
    { w: 1, h: 1, kind: 'pool' },
  ];

  for (const shape of waterShapes) {
    for (let r = 0; r < rows; r += 1) {
      for (let c = 0; c < cols; c += 1) {
        if (fitsRect('W', waterUsed, r, c, shape.w, shape.h)) {
          markRect(waterUsed, r, c, shape.w, shape.h);
          waterGroups.push({
            r,
            c,
            w: shape.w,
            h: shape.h,
            kind: shape.kind,
            variant: (r * 5 + c * 7) % 3,
          });
        }
      }
    }
  }

  // 2) Obstacles ('#'): merge contiguous rocks/logs up to 3x3 into a single large obstacle!
  const wallShapes = [
    { w: 3, h: 3 },
    { w: 3, h: 2 },
    { w: 2, h: 3 },
    { w: 2, h: 2 },
    { w: 3, h: 1 },
    { w: 1, h: 3 },
    { w: 2, h: 1 },
    { w: 1, h: 2 },
    { w: 1, h: 1 },
  ];

  for (const shape of wallShapes) {
    for (let r = 0; r < rows; r += 1) {
      for (let c = 0; c < cols; c += 1) {
        if (fitsRect('#', wallUsed, r, c, shape.w, shape.h)) {
          markRect(wallUsed, r, c, shape.w, shape.h);
          const isHorizStrip = shape.w >= 2 && shape.h === 1;
          const useLog = isHorizStrip && (r + c) % 2 === 0;
          wallGroups.push({
            r,
            c,
            w: shape.w,
            h: shape.h,
            kind: useLog ? 'log' : 'rock',
            variant: (r * 3 + c * 5) % 3,
          });
        }
      }
    }
  }

  return { waterGroups, wallGroups };
}

function classifyOutcomeLocal({ cleared, elapsedSeconds, targetSeconds, maxDrySteps, retries }) {
  if (!cleared) return 'gameover';
  const target = Math.max(15, Number(targetSeconds) || 45);
  if (retries === 0 && elapsedSeconds <= target * 0.65 && maxDrySteps <= 6) {
    return 'easy_clear';
  }
  if (retries >= 2 || elapsedSeconds >= target * 1.25 || maxDrySteps >= 9) {
    return 'hard_clear';
  }
  return 'clear';
}

function posKey(r, c) {
  return `${r},${c}`;
}

export default function AquaQuestApp({ service }) {
  const slug = service.slug;

  const canvasRef = useRef(null);
  const spritesRef = useRef({});

  const [loadingInit, setLoadingInit] = useState(true);
  const [errorMsg, setErrorMsg] = useState('');
  const [providerInfo, setProviderInfo] = useState({ provider: 'openai', model: '' });
  const [presets, setPresets] = useState([]);
  const [presetCounts, setPresetCounts] = useState({ easy: 3, normal: 3, hard: 2, master: 3 });
  const [recentRuns, setRecentRuns] = useState([]);

  // Mode: 'ai' | 'preset' (configured inside '게임정보 확인' modal)
  const [mode, setMode] = useState('ai');
  const [selectedDiffFilter, setSelectedDiffFilter] = useState('all');
  const [showGameInfo, setShowGameInfo] = useState(false);
  const [showAiConfigModal, setShowAiConfigModal] = useState(false);
  const isPausedModalRef = useRef(false);
  const pausedAtRef = useRef(null);

  // AI stage customizer state (enemies, obstacles count & size, prey count, custom comment)
  const [aiEnemyCountAdj, setAiEnemyCountAdj] = useState('normal'); // 'decrease' | 'normal' | 'increase'
  const [aiObsCountAdj, setAiObsCountAdj] = useState('normal'); // 'decrease' | 'normal' | 'increase'
  const [aiObsSizeAdj, setAiObsSizeAdj] = useState('normal'); // 'small' | 'normal' | 'large'
  const [aiPreyCountAdj, setAiPreyCountAdj] = useState('normal'); // 'decrease' | 'normal' | 'increase' | 'boost'
  const [aiCustomComment, setAiCustomComment] = useState('');
  const [aiModalOutcome, setAiModalOutcome] = useState('clear');
  const [aiModalDeathReason, setAiModalDeathReason] = useState(null);

  // Active stage definition
  const [stage, setStage] = useState(null);
  const initialStageRef = useRef(null);
  const [generatingAiStage, setGeneratingAiStage] = useState(false);
  const [pendingAiStage, setPendingAiStage] = useState(null);

  // Compact React HUD snapshot synced from 60fps simulation ref
  const [hud, setHud] = useState({
    status: 'ready',
    treasuresLeft: 0,
    treasuresTotal: 0,
    tempWaterCount: 0,
    drySteps: 0,
    maxDrySteps: 0,
    elapsedSec: 0,
    timeLimitSec: 75,
    remainingSec: 75,
    enemyCount: 0,
    currentTrailRemainSec: null,
  });

  const [deathReason, setDeathReason] = useState(null);
  const [lastOutcome, setLastOutcome] = useState(null);
  const [aiFeedbackBanner, setAiFeedbackBanner] = useState('');

  const simRef = useRef({
    status: 'ready',
    stage: null,
    terrainGroups: { waterGroups: [], wallGroups: [] },
    player: {
      r: 2,
      c: 2,
      prevR: 2,
      prevC: 2,
      dir: 1,
      facing: 1, // 1 = right, -1 = left
      hopStartMs: 0,
      hopDurMs: 180,
    },
    enemies: [],
    treasures: new Set(),
    tempWater: new Map(), // key -> { exp, createdAt, fromR, fromC }
    ripples: [], // { r, c, startMs, color }
    particles: [], // { x, y, vx, vy, life, maxLife, color, r }
    drySteps: 0,
    maxDrySteps: 0,
    stepsTaken: 0,
    startedAt: 0,
    lastPlayerMoveAt: 0,
    lastEnemyMoveAt: 0,
    heldDir: null,
    retries: 0,
  });

  // Pause & seamlessly shift 3s water timers when '게임정보 확인' or 'AI 생성 설정' modal opens/closes
  const isAnyModalOpen = showGameInfo || showAiConfigModal;
  useEffect(() => {
    const prev = isPausedModalRef.current;
    isPausedModalRef.current = isAnyModalOpen;
    const now = Date.now();
    if (isAnyModalOpen && !prev) {
      pausedAtRef.current = now;
      simRef.current.heldDir = null;
    } else if (!isAnyModalOpen && prev && pausedAtRef.current !== null) {
      const pausedDelta = Math.max(0, now - pausedAtRef.current);
      pausedAtRef.current = null;
      const s = simRef.current;
      if (s.status === 'playing' && pausedDelta > 0) {
        if (s.startedAt > 0) s.startedAt += pausedDelta;
        if (s.lastPlayerMoveAt > 0) s.lastPlayerMoveAt += pausedDelta;
        if (s.lastEnemyMoveAt > 0) s.lastEnemyMoveAt += pausedDelta;
        if (s.player.hopStartMs > 0) s.player.hopStartMs += pausedDelta;
        s.enemies.forEach((e) => {
          if (e.moveStartMs > 0) e.moveStartMs += pausedDelta;
        });
        for (const [k, info] of s.tempWater.entries()) {
          s.tempWater.set(k, {
            ...info,
            exp: info.exp + pausedDelta,
            createdAt: (info.createdAt || now) + pausedDelta,
          });
        }
      }
    }
  }, [isAnyModalOpen]);

  useEffect(() => {
    if (!isAnyModalOpen) return undefined;
    const onEsc = (e) => {
      if (e.key === 'Escape') {
        if (showAiConfigModal) setShowAiConfigModal(false);
        else if (showGameInfo) setShowGameInfo(false);
      }
    };
    window.addEventListener('keydown', onEsc);
    return () => window.removeEventListener('keydown', onEsc);
  }, [isAnyModalOpen, showAiConfigModal, showGameInfo]);

  const openAiConfigModal = useCallback((outcomeOverride = 'clear', deathOverride = null) => {
    simRef.current.heldDir = null;
    setShowGameInfo(false);
    setAiModalOutcome(outcomeOverride || 'clear');
    setAiModalDeathReason(deathOverride || null);
    setShowAiConfigModal(true);
  }, []);

  const syncHudFromSim = useCallback((now = Date.now()) => {
    const s = simRef.current;
    const st = s.stage;
    const playerTile = st?.grid?.[s.player.r]?.[s.player.c] || 'W';
    let currentTrailRemainSec = null;
    if (playerTile !== 'W') {
      const info = s.tempWater.get(posKey(s.player.r, s.player.c));
      if (info) {
        currentTrailRemainSec = Math.max(0, (info.exp - now) / 1000);
      }
    }
    const elapsedSec = s.startedAt > 0 ? Math.max(0, (now - s.startedAt) / 1000) : 0;
    const timeLimitSec = st?.time_limit_seconds || 90;
    const remainingSec = Math.max(0, timeLimitSec - elapsedSec);
    setHud({
      status: s.status,
      treasuresLeft: s.treasures.size,
      treasuresTotal: st?.treasures?.length || 0,
      tempWaterCount: s.tempWater.size,
      drySteps: s.drySteps,
      maxDrySteps: s.maxDrySteps,
      elapsedSec,
      timeLimitSec,
      remainingSec,
      enemyCount: s.enemies.length,
      currentTrailRemainSec,
    });
  }, []);

  const loadStageIntoSim = useCallback(
    (nextStage, { resetRetries = true, autoPlay = true } = {}) => {
      if (!nextStage) return;
      const now = Date.now();
      const nextRetries = resetRetries ? 0 : simRef.current.retries + 1;
      const tSet = new Set((nextStage.treasures || []).map((t) => posKey(t.r, t.c)));
      const sr = nextStage.player_start?.r ?? 2;
      const sc = nextStage.player_start?.c ?? 2;
      const eList = (nextStage.enemies || []).map((e, idx) => {
        const d = Number(e.dir ?? idx) % 4;
        return {
          id: e.id || `e${idx + 1}`,
          r: e.r,
          c: e.c,
          prevR: e.r,
          prevC: e.c,
          dir: d,
          facing: d === 3 ? -1 : 1,
          moveStartMs: now,
          animOffset: idx * 0.85,
        };
      });

      const terrainGroups = computeTerrainGroups(
        nextStage.grid || [],
        nextStage.rows || 20,
        nextStage.cols || 20
      );

      simRef.current = {
        status: autoPlay ? 'playing' : 'ready',
        stage: nextStage,
        terrainGroups,
        player: {
          r: sr,
          c: sc,
          prevR: sr,
          prevC: sc,
          dir: 1,
          facing: 1,
          hopStartMs: 0,
          hopDurMs: Math.max(150, Math.min(220, (nextStage.player_step_ms || 216) * 0.9)),
        },
        enemies: eList,
        treasures: tSet,
        tempWater: new Map(),
        ripples: [],
        particles: [],
        drySteps: 0,
        maxDrySteps: 0,
        stepsTaken: 0,
        startedAt: autoPlay ? now : 0,
        lastPlayerMoveAt: 0,
        lastEnemyMoveAt: now,
        heldDir: null,
        retries: nextRetries,
      };
      setStage(nextStage);
      setDeathReason(null);
      setLastOutcome(null);
      setPendingAiStage(null);
      if (nextStage.ai_note) {
        setAiFeedbackBanner(nextStage.ai_note);
      } else if (resetRetries) {
        setAiFeedbackBanner('');
      }
      syncHudFromSim(now);
    },
    [syncHudFromSim]
  );

  const handleStartGame = useCallback(() => {
    const s = simRef.current;
    if (!s.stage) return;
    const now = Date.now();
    s.status = 'playing';
    s.startedAt = now;
    s.lastEnemyMoveAt = now;
    s.heldDir = null;
    syncHudFromSim(now);
  }, [syncHudFromSim]);

  const handleReturnToStart = useCallback(() => {
    const baseStage = initialStageRef.current || stage;
    if (!baseStage) return;
    loadStageIntoSim(baseStage, { resetRetries: true, autoPlay: false });
  }, [stage, loadStageIntoSim]);

  // Preload sprites + fetch initial Stage 1 & catalog
  useEffect(() => {
    spritesRef.current = loadFrogSprites();
    let active = true;
    setLoadingInit(true);
    setErrorMsg('');
    callAquaQuest(slug, 'init', { stage_number: 1 })
      .then((res) => {
        if (!active) return;
        setProviderInfo({
          provider: res?.provider || 'openai',
          model: res?.model || '',
        });
        setPresets(res?.presets || []);
        if (res?.preset_counts) setPresetCounts(res.preset_counts);
        setRecentRuns(res?.recent_runs || []);
        if (res?.initial_stage) {
          initialStageRef.current = res.initial_stage;
          loadStageIntoSim(res.initial_stage, { resetRetries: true, autoPlay: false });
        }
      })
      .catch((err) => {
        if (active) {
          setErrorMsg(err.response?.data?.detail || '게임 데이터를 불러오지 못했습니다.');
        }
      })
      .finally(() => {
        if (active) setLoadingInit(false);
      });
    return () => {
      active = false;
    };
  }, [slug, loadStageIntoSim]);

  // Refresh active AI model badge when Header Model 설정 changes
  useEffect(() => {
    const onSettingsUpdated = () => {
      callAquaQuest(slug, 'init', { stage_number: simRef.current.stage?.stage_number || 1 })
        .then((res) => {
          setProviderInfo({
            provider: res?.provider || 'openai',
            model: res?.model || '',
          });
        })
        .catch(() => {});
    };
    window.addEventListener('ai-settings-updated', onSettingsUpdated);
    return () => window.removeEventListener('ai-settings-updated', onSettingsUpdated);
  }, [slug]);

  const handleGenerateAiStage = useCallback(
    async ({
      outcome,
      deathReasonOverride = null,
      stageOverride = null,
      loadImmediately = true,
      enemyCountAdj = 'normal',
      obstacleCountAdj = 'normal',
      obstacleSizeAdj = 'normal',
      preyCountAdj = 'normal',
      customComment = '',
    } = {}) => {
      const st = stageOverride || simRef.current.stage;
      if (!st) return false;
      setGeneratingAiStage(true);
      setErrorMsg('');
      try {
        const s = simRef.current;
        const elapsed =
          s.startedAt > 0 ? Math.max(0.5, (Date.now() - s.startedAt) / 1000) : hud.elapsedSec;
        const res = await callAquaQuest(slug, 'generate_next_stage', {
          current_stage_number: st.stage_number,
          stage_title: st.title,
          current_difficulty: st.difficulty,
          source: st.source || 'preset',
          cleared: outcome !== 'gameover',
          outcome,
          death_reason: deathReasonOverride,
          elapsed_seconds: elapsed,
          target_clear_seconds: st.target_clear_seconds || 45,
          steps_taken: s.stepsTaken,
          max_dry_steps: s.maxDrySteps,
          retries: s.retries,
          treasures_collected: (st.treasures?.length || 0) - s.treasures.size,
          treasures_total: st.treasures?.length || 0,
          enemy_count_adj: enemyCountAdj,
          obstacle_count_adj: obstacleCountAdj,
          obstacle_size_adj: obstacleSizeAdj,
          prey_count_adj: preyCountAdj,
          custom_comment: (customComment || '').trim(),
        });
        if (res?.provider || res?.model) {
          setProviderInfo({
            provider: res.provider || providerInfo.provider,
            model: res.model || providerInfo.model,
          });
        }
        if (Array.isArray(res?.recent_runs)) {
          setRecentRuns(res.recent_runs);
        }
        if (res?.stage) {
          if (loadImmediately) {
            loadStageIntoSim(res.stage, { resetRetries: true, autoPlay: true });
            setShowGameInfo(false);
          } else {
            setPendingAiStage(res.stage);
            if (res.stage.ai_note) {
              setAiFeedbackBanner(res.stage.ai_note);
            }
          }
          return true;
        }
        return false;
      } catch (err) {
        setErrorMsg(err.response?.data?.detail || 'AI 다음 스테이지 생성에 실패했습니다.');
        return false;
      } finally {
        setGeneratingAiStage(false);
      }
    },
    [slug, hud.elapsedSec, providerInfo, loadStageIntoSim]
  );

  const handleConfirmAiGenerate = useCallback(async () => {
    const ok = await handleGenerateAiStage({
      outcome: aiModalOutcome,
      deathReasonOverride: aiModalDeathReason,
      loadImmediately: true,
      enemyCountAdj: aiEnemyCountAdj,
      obstacleCountAdj: aiObsCountAdj,
      obstacleSizeAdj: aiObsSizeAdj,
      preyCountAdj: aiPreyCountAdj,
      customComment: aiCustomComment,
    });
    if (ok) {
      setShowAiConfigModal(false);
    }
  }, [
    handleGenerateAiStage,
    aiModalOutcome,
    aiModalDeathReason,
    aiEnemyCountAdj,
    aiObsCountAdj,
    aiObsSizeAdj,
    aiPreyCountAdj,
    aiCustomComment,
  ]);

  const finalizeRun = useCallback(
    (cleared, reason = null) => {
      const s = simRef.current;
      if (s.status !== 'playing' || !s.stage) return;
      const now = Date.now();
      const elapsed = s.startedAt > 0 ? (now - s.startedAt) / 1000 : 0;
      const outcome = classifyOutcomeLocal({
        cleared,
        elapsedSeconds: elapsed,
        targetSeconds: s.stage.target_clear_seconds || 45,
        maxDrySteps: s.maxDrySteps,
        retries: s.retries,
      });

      s.status = cleared ? 'cleared' : 'gameover';
      s.heldDir = null;
      setDeathReason(reason);
      setLastOutcome(outcome);
      syncHudFromSim(now);

      if (mode === 'ai') {
        handleGenerateAiStage({
          outcome,
          deathReasonOverride: reason,
          stageOverride: s.stage,
          loadImmediately: false,
        });
      } else {
        callAquaQuest(slug, 'record_result', {
          stage_number: s.stage.stage_number,
          stage_title: s.stage.title,
          difficulty: s.stage.difficulty,
          source: s.stage.source || 'preset',
          cleared,
          outcome,
          death_reason: reason,
          elapsed_seconds: elapsed,
          target_clear_seconds: s.stage.target_clear_seconds || 45,
          steps_taken: s.stepsTaken,
          max_dry_steps: s.maxDrySteps,
          retries: s.retries,
          treasures_collected: (s.stage.treasures?.length || 0) - s.treasures.size,
          treasures_total: s.stage.treasures?.length || 0,
        })
          .then((res) => {
            if (Array.isArray(res?.recent_runs)) {
              setRecentRuns(res.recent_runs);
            }
          })
          .catch(() => {});
      }
    },
    [mode, slug, syncHudFromSim, handleGenerateAiStage]
  );

  // Move frog 1 tile in direction dir (0=UP, 1=RIGHT, 2=DOWN, 3=LEFT) with smooth hop animation
  const attemptPlayerMove = useCallback(
    (dir, { bypassCooldown = false } = {}) => {
      const s = simRef.current;
      if (!s.stage || isPausedModalRef.current) return;
      if (s.status !== 'playing') return;

      const now = Date.now();
      const stepMs = s.stage.player_step_ms || 216;
      if (!bypassCooldown && now - s.lastPlayerMoveAt < stepMs) {
        return;
      }

      const [dr, dc] = DIRS[dir];
      const nr = s.player.r + dr;
      const nc = s.player.c + dc;
      const nextFacing = dir === 3 ? -1 : dir === 1 ? 1 : s.player.facing;
      s.player.dir = dir;
      s.player.facing = nextFacing;

      if (nr < 0 || nr >= s.stage.rows || nc < 0 || nc >= s.stage.cols) {
        return;
      }

      const targetTile = s.stage.grid[nr][nc];
      if (targetTile === '#') {
        return;
      }

      const prevR = s.player.r;
      const prevC = s.player.c;
      s.lastPlayerMoveAt = now;
      s.player = {
        r: nr,
        c: nc,
        prevR,
        prevC,
        dir,
        facing: nextFacing,
        hopStartMs: now,
        hopDurMs: Math.max(145, Math.min(205, stepMs * 0.88)),
      };
      s.stepsTaken += 1;

      // Splash ripple effect on landing tile
      s.ripples.push({
        r: nr,
        c: nc,
        startMs: now,
        color: targetTile === 'W' ? 'rgba(186, 230, 253, 0.85)' : 'rgba(103, 232, 249, 0.95)',
      });
      if (s.ripples.length > 18) s.ripples.shift();

      // 1) Cobra collision check
      if (s.enemies.some((e) => e.r === nr && e.c === nc)) {
        finalizeRun(false, 'enemy_collision');
        return;
      }

      // 2) Prey collection check (prey disappears -> leaves empty land)
      const k = posKey(nr, nc);
      if (s.treasures.has(k)) {
        s.treasures.delete(k);
        const cellW = CANVAS_SIZE / s.stage.cols;
        const cellH = CANVAS_SIZE / s.stage.rows;
        const cx = (nc + 0.5) * cellW;
        const cy = (nr + 0.5) * cellH;
        for (let i = 0; i < 12; i += 1) {
          const ang = (Math.PI * 2 * i) / 12 + Math.random() * 0.3;
          const spd = 75 + Math.random() * 110;
          s.particles.push({
            x: cx,
            y: cy,
            vx: Math.cos(ang) * spd,
            vy: Math.sin(ang) * spd - 35,
            r: 4 + Math.random() * 4,
            color: i % 2 === 0 ? '#bef264' : '#fde047',
            life: 0.48,
            maxLife: 0.48,
          });
        }
        if (s.treasures.size === 0) {
          finalizeRun(true, null);
          return;
        }
      }

      // 3) Original pond water vs dry land (3s temporary trail water + max 10 dry steps)
      if (targetTile === 'W') {
        s.drySteps = 0;
      } else {
        s.drySteps += 1;
        if (s.drySteps > s.maxDrySteps) {
          s.maxDrySteps = s.drySteps;
        }
        const trailMs = s.stage.trail_duration_ms || 3000;
        s.tempWater.set(k, {
          exp: now + trailMs,
          createdAt: now,
          fromR: prevR,
          fromC: prevC,
        });

        if (s.drySteps > (s.stage.max_dry_steps || 10)) {
          finalizeRun(false, 'dry_steps');
          return;
        }
      }

      syncHudFromSim(now);
    },
    [finalizeRun, syncHudFromSim]
  );

  // Main 60fps simulation + lush animated canvas render loop
  useEffect(() => {
    let rafId = 0;
    let lastTs = performance.now();
    let hudSyncAccum = 0;

    const stepSimulation = (dt, now) => {
      const s = simRef.current;
      // Update celebratory particles even briefly after clear
      for (let i = s.particles.length - 1; i >= 0; i -= 1) {
        const p = s.particles[i];
        p.x += p.vx * dt;
        p.y += p.vy * dt;
        p.vy += 180 * dt;
        p.life -= dt;
        if (p.life <= 0) s.particles.splice(i, 1);
      }

      if (s.status !== 'playing' || !s.stage || isPausedModalRef.current) return;

      // 0) Stage time limit check -> fail if time runs out before clearing
      const timeLimitSec = s.stage.time_limit_seconds || 90;
      if (s.startedAt > 0 && (now - s.startedAt) / 1000 >= timeLimitSec) {
        finalizeRun(false, 'time_out');
        return;
      }

      // 1) Expire temporary trail water older than 3s
      let evaporatedUnderPlayer = false;
      const playerKey = posKey(s.player.r, s.player.c);
      for (const [k, info] of s.tempWater.entries()) {
        if (now >= info.exp) {
          s.tempWater.delete(k);
          if (k === playerKey && s.stage.grid[s.player.r][s.player.c] !== 'W') {
            evaporatedUnderPlayer = true;
          }
        }
      }

      if (evaporatedUnderPlayer) {
        finalizeRun(false, 'water_evaporated');
        return;
      }

      // 2) Continuous frog movement while key is held
      if (s.heldDir !== null && now - s.lastPlayerMoveAt >= (s.stage.player_step_ms || 216)) {
        attemptPlayerMove(s.heldDir);
        if (simRef.current.status !== 'playing') return;
      }

      // 3) Cobra movement at 1.2x player speed across original + temporary water, clockwise on block
      const enemyStepMs = s.stage.enemy_step_ms || 180;
      if (now - s.lastEnemyMoveAt >= enemyStepMs) {
        s.lastEnemyMoveAt = now;
        const grid = s.stage.grid;
        const rows = s.stage.rows;
        const cols = s.stage.cols;

        const isPassableWater = (r, c) => {
          if (r < 0 || r >= rows || c < 0 || c >= cols) return false;
          if (grid[r][c] === '#') return false;
          if (grid[r][c] === 'W') return true;
          const info = s.tempWater.get(posKey(r, c));
          return Boolean(info && info.exp > now);
        };

        let collided = false;
        const nextEnemies = s.enemies.map((enemy) => {
          for (let offset = 0; offset < 4; offset += 1) {
            const tryDir = (enemy.dir + offset) % 4;
            const [dr, dc] = DIRS[tryDir];
            const nr = enemy.r + dr;
            const nc = enemy.c + dc;
            if (isPassableWater(nr, nc)) {
              if (nr === s.player.r && nc === s.player.c) {
                collided = true;
              }
              return {
                ...enemy,
                prevR: enemy.r,
                prevC: enemy.c,
                r: nr,
                c: nc,
                dir: tryDir,
                facing: tryDir === 3 ? -1 : tryDir === 1 ? 1 : enemy.facing,
                moveStartMs: now,
              };
            }
          }
          return {
            ...enemy,
            prevR: enemy.r,
            prevC: enemy.c,
            dir: (enemy.dir + 1) % 4,
            moveStartMs: now,
          };
        });

        s.enemies = nextEnemies;
        if (collided) {
          finalizeRun(false, 'enemy_collision');
          return;
        }
      }
    };

    const renderFrame = (now) => {
      const canvas = canvasRef.current;
      const s = simRef.current;
      if (!canvas || !s.stage) return;
      const ctx = canvas.getContext('2d');
      if (!ctx) return;

      const st = s.stage;
      const rows = st.rows;
      const cols = st.cols;
      const cellW = CANVAS_SIZE / cols;
      const cellH = CANVAS_SIZE / rows;
      const sprites = spritesRef.current;
      const tSec = now / 1000;

      // Hand-painted grassy meadow & dirt trail backdrop
      const meadowBg = sprites.meadow_bg;
      if (meadowBg && meadowBg.complete && meadowBg.naturalWidth > 0) {
        ctx.drawImage(meadowBg, 0, 0, CANVAS_SIZE, CANVAS_SIZE);
      } else {
        ctx.fillStyle = '#c8b88a';
        ctx.fillRect(0, 0, CANVAS_SIZE, CANVAS_SIZE);
      }

      // 1A) Subtle walkable grid seam on meadow + seamless translucent base under permanent water channels
      for (let r = 0; r < rows; r += 1) {
        const rowStr = st.grid[r];
        for (let c = 0; c < cols; c += 1) {
          const ch = rowStr[c];
          const x = c * cellW;
          const y = r * cellH;
          if (ch === 'W') {
            // Soft continuous pond water connector underneath merged water sprites so junctions never show dry seams
            ctx.fillStyle = 'rgba(56, 126, 158, 0.44)';
            ctx.fillRect(x - 1, y - 1, cellW + 2, cellH + 2);
          } else if (ch !== '#') {
            ctx.strokeStyle = 'rgba(45, 36, 20, 0.13)';
            ctx.lineWidth = 1;
            ctx.strokeRect(x + 0.5, y + 0.5, cellW - 1, cellH - 1);
          }
        }
      }

      // 1B) Merged hand-painted permanent water sprites (3-4 tile H/V channels & multi-cell ponds)
      const { waterGroups = [], wallGroups = [] } = s.terrainGroups || {};
      waterGroups.forEach((wg) => {
        const gx = wg.c * cellW;
        const gy = wg.r * cellH;
        const gw = wg.w * cellW;
        const gh = wg.h * cellH;

        let img = null;
        let padX = cellW * 0.22;
        let padY = cellH * 0.22;
        if (wg.kind === 'channel_h') {
          img = sprites.water_channel_h;
          padX = cellW * 0.18;
          padY = cellH * 0.34;
        } else if (wg.kind === 'channel_v') {
          img = sprites.water_channel_v;
          padX = cellW * 0.34;
          padY = cellH * 0.18;
        } else {
          img = sprites[`water_pool_${wg.variant % 3}`];
          padX = cellW * 0.24;
          padY = cellH * 0.24;
        }

        if (img && img.complete && img.naturalWidth > 0) {
          ctx.drawImage(img, gx - padX, gy - padY, gw + padX * 2, gh + padY * 2);
        } else {
          ctx.fillStyle = 'rgba(14, 116, 144, 0.78)';
          ctx.beginPath();
          ctx.roundRect(gx + 2, gy + 2, gw - 4, gh - 4, 12);
          ctx.fill();
        }

        // Subtle live shimmering water ripple across each merged pond/channel
        const wave = Math.sin(tSec * 2.3 + wg.r * 0.7 + wg.c * 0.5) * 0.5 + 0.5;
        ctx.save();
        ctx.strokeStyle = `rgba(224, 242, 254, ${0.2 + wave * 0.22})`;
        ctx.lineWidth = 1.6;
        ctx.beginPath();
        ctx.ellipse(
          gx + gw * 0.5,
          gy + gh * 0.5,
          Math.min(gw * 0.32, cellW * (0.28 + wave * 0.12)),
          Math.min(gh * 0.26, cellH * (0.14 + wave * 0.06)),
          0,
          0,
          Math.PI * 2
        );
        ctx.stroke();
        ctx.restore();
      });

      // 1C) Frog's temporary water trail: natural wet puddle & damp earth trace blended into the existing meadow background!
      for (const [k, info] of s.tempWater.entries()) {
        const remain = Math.max(0, info.exp - now);
        if (remain <= 0) continue;
        const [r, c] = k.split(',').map(Number);
        if (st.grid[r]?.[c] === 'W' || st.grid[r]?.[c] === '#') continue;

        const ratio = Math.min(1, remain / (st.trail_duration_ms || 3000));
        const danger = remain <= 1050;
        const cx = (c + 0.5) * cellW;
        const cy = (r + 0.5) * cellH;
        const fadeAlpha = 0.32 + ratio * 0.68;
        const scale = 0.68 + ratio * 0.32;

        ctx.save();
        // Wet directional connector trace from the previous hop cell so the meadow visibly shows a wet frog trail
        if (
          typeof info.fromR === 'number' &&
          typeof info.fromC === 'number' &&
          Math.abs(info.fromR - r) + Math.abs(info.fromC - c) === 1
        ) {
          const fx = (info.fromC + 0.5) * cellW;
          const fy = (info.fromR + 0.5) * cellH;
          const mx = (cx + fx) / 2;
          const my = (cy + fy) / 2;
          ctx.strokeStyle = `rgba(74, 58, 34, ${0.28 * fadeAlpha})`;
          ctx.lineWidth = cellW * 0.36 * scale;
          ctx.lineCap = 'round';
          ctx.beginPath();
          ctx.moveTo(mx, my);
          ctx.lineTo(cx, cy);
          ctx.stroke();

          ctx.strokeStyle = `rgba(125, 200, 232, ${0.42 * fadeAlpha})`;
          ctx.lineWidth = cellW * 0.22 * scale;
          ctx.beginPath();
          ctx.moveTo(mx, my);
          ctx.lineTo(cx, cy);
          ctx.stroke();
        }

        // 1) Damp darkened meadow soil rim (blends naturally into existing meadow background)
        const dampGrad = ctx.createRadialGradient(cx, cy + cellH * 0.04, cellW * 0.14 * scale, cx, cy + cellH * 0.04, cellW * 0.52 * scale);
        dampGrad.addColorStop(0, `rgba(62, 48, 28, ${0.42 * fadeAlpha})`);
        dampGrad.addColorStop(0.7, `rgba(78, 62, 36, ${0.26 * fadeAlpha})`);
        dampGrad.addColorStop(1, 'rgba(78, 62, 36, 0)');
        ctx.fillStyle = dampGrad;
        ctx.beginPath();
        ctx.ellipse(cx, cy + cellH * 0.04, cellW * 0.52 * scale, cellH * 0.44 * scale, 0, 0, Math.PI * 2);
        ctx.fill();

        // 2) Translucent wet sky-reflecting water puddle soaking over the meadow ground
        const puddleGrad = ctx.createRadialGradient(cx - cellW * 0.08, cy - cellH * 0.06, cellW * 0.05, cx, cy, cellW * 0.42 * scale);
        if (danger) {
          puddleGrad.addColorStop(0, `rgba(224, 242, 254, ${0.72 * fadeAlpha})`);
          puddleGrad.addColorStop(0.55, `rgba(125, 195, 224, ${0.58 * fadeAlpha})`);
          puddleGrad.addColorStop(1, `rgba(244, 63, 94, ${0.38 * fadeAlpha})`);
        } else {
          puddleGrad.addColorStop(0, `rgba(224, 247, 255, ${0.78 * fadeAlpha})`);
          puddleGrad.addColorStop(0.55, `rgba(104, 185, 222, ${0.64 * fadeAlpha})`);
          puddleGrad.addColorStop(1, `rgba(42, 134, 174, ${0.24 * fadeAlpha})`);
        }
        ctx.fillStyle = puddleGrad;
        ctx.beginPath();
        ctx.ellipse(cx, cy + cellH * 0.02, cellW * 0.42 * scale, cellH * 0.34 * scale, 0, 0, Math.PI * 2);
        ctx.fill();

        // 3) Subtle sky-white specular reflection & glistening wet droplets
        ctx.fillStyle = `rgba(240, 249, 255, ${0.6 * fadeAlpha})`;
        ctx.beginPath();
        ctx.ellipse(cx - cellW * 0.12 * scale, cy - cellH * 0.08 * scale, cellW * 0.14 * scale, cellH * 0.06 * scale, -0.25, 0, Math.PI * 2);
        ctx.fill();

        // 4) Delicate concentric drying countdown arc (amber-rose pulse in final 1s)
        ctx.strokeStyle = danger
          ? `rgba(251, 113, 133, ${0.7 + Math.sin(tSec * 16) * 0.25})`
          : `rgba(224, 247, 255, ${0.55 * fadeAlpha})`;
        ctx.lineWidth = danger ? 2.4 : 1.7;
        ctx.beginPath();
        ctx.arc(
          cx,
          cy + cellH * 0.02,
          Math.max(4, cellW * 0.33 * scale),
          -Math.PI / 2,
          -Math.PI / 2 + Math.PI * 2 * ratio
        );
        ctx.stroke();
        ctx.restore();
      }

      // 1D) Merged hand-painted obstacles (contiguous rocks/logs drawn as ONE large obstacle up to 3x3!)
      wallGroups.forEach((og) => {
        const gx = og.c * cellW;
        const gy = og.r * cellH;
        const gw = og.w * cellW;
        const gh = og.h * cellH;

        ctx.save();
        // Grounded mossy shadow beneath the merged obstacle
        ctx.fillStyle = 'rgba(24, 34, 18, 0.34)';
        ctx.beginPath();
        ctx.ellipse(
          gx + gw * 0.5,
          gy + gh * 0.84,
          gw * 0.48,
          Math.min(gh * 0.24, cellH * 0.36),
          0,
          0,
          Math.PI * 2
        );
        ctx.fill();

        const img =
          og.kind === 'log'
            ? sprites[`log_${og.variant % 3}`]
            : sprites[`rock_${og.variant % 3}`];
        if (img && img.complete && img.naturalWidth > 0) {
          const padX = cellW * 0.08;
          const padY = cellH * 0.08;
          ctx.drawImage(img, gx - padX, gy - padY, gw + padX * 2, gh + padY * 2);
        } else {
          ctx.fillStyle = '#475569';
          ctx.beginPath();
          ctx.roundRect(gx + 2, gy + 2, gw - 4, gh - 4, 8);
          ctx.fill();
        }
        ctx.restore();
      });

      // 2) Expanding splash ripples when frog hops
      for (let i = s.ripples.length - 1; i >= 0; i -= 1) {
        const rp = s.ripples[i];
        const age = (now - rp.startMs) / 420;
        if (age >= 1) {
          s.ripples.splice(i, 1);
          continue;
        }
        const rx = (rp.c + 0.5) * cellW;
        const ry = (rp.r + 0.5) * cellH;
        ctx.save();
        ctx.globalAlpha = 1 - age;
        ctx.strokeStyle = rp.color;
        ctx.lineWidth = 3 * (1 - age * 0.5);
        ctx.beginPath();
        ctx.ellipse(rx, ry + cellH * 0.14, cellW * (0.18 + age * 0.42), cellH * (0.1 + age * 0.24), 0, 0, Math.PI * 2);
        ctx.stroke();
        ctx.restore();
      }

      // 3) Prey / Bugs (8 real uploaded insect sprites with lively bobbing & glow!)
      for (const k of s.treasures) {
        const [rr, cc] = k.split(',').map(Number);
        const cx = (cc + 0.5) * cellW;
        const cy = (rr + 0.5) * cellH;
        const preyIdx = (rr * 7 + cc * 13) % PREY_ITEMS.length;
        const preyImg = sprites[`prey_${preyIdx}`];
        const bob = Math.sin(tSec * 5.2 + rr * 1.1 + cc * 0.9) * (cellH * 0.08);
        const pulse = 0.85 + Math.sin(tSec * 4 + rr + cc) * 0.15;

        // Warm appetizing spotlight halo under prey so it pops cleanly on any tile
        ctx.save();
        const halo = ctx.createRadialGradient(cx, cy, cellW * 0.06, cx, cy, cellW * 0.52);
        halo.addColorStop(0, `rgba(254, 240, 138, ${0.65 * pulse})`);
        halo.addColorStop(0.6, `rgba(163, 230, 53, ${0.28 * pulse})`);
        halo.addColorStop(1, 'rgba(163, 230, 53, 0)');
        ctx.fillStyle = halo;
        ctx.beginPath();
        ctx.arc(cx, cy, cellW * 0.52, 0, Math.PI * 2);
        ctx.fill();

        if (preyImg && preyImg.complete && preyImg.naturalWidth > 0) {
          const size = Math.min(cellW, cellH) * 0.94;
          ctx.drawImage(preyImg, cx - size / 2, cy - size / 2 + bob, size, size);
        } else {
          ctx.fillStyle = '#facc15';
          ctx.beginPath();
          ctx.arc(cx, cy + bob, cellW * 0.28, 0, Math.PI * 2);
          ctx.fill();
        }
        ctx.restore();
      }

      // 4) Cobras (적 코브라 — smooth cell interpolation + 6-frame slithering sprite animation!)
      const cobraSheet = sprites.cobra_walk;
      const enemyStepMs = st.enemy_step_ms || 180;
      s.enemies.forEach((enemy) => {
        const prog = Math.min(1, Math.max(0, (now - (enemy.moveStartMs || 0)) / enemyStepMs));
        const drawR = enemy.prevR + (enemy.r - enemy.prevR) * prog;
        const drawC = enemy.prevC + (enemy.c - enemy.prevC) * prog;
        const cx = (drawC + 0.5) * cellW;
        const cy = (drawR + 0.5) * cellH;

        ctx.save();
        // Danger red ripple shadow under patrolling cobra
        ctx.fillStyle = 'rgba(220, 38, 38, 0.28)';
        ctx.beginPath();
        ctx.ellipse(cx, cy + cellH * 0.28, cellW * 0.42, cellH * 0.18, 0, 0, Math.PI * 2);
        ctx.fill();

        if (cobraSheet && cobraSheet.complete && cobraSheet.naturalWidth > 0) {
          const frameIdx = Math.floor(tSec * 10 + (enemy.animOffset || 0)) % COBRA_WALK_FRAMES;
          const fw = cobraSheet.naturalWidth / COBRA_WALK_FRAMES;
          const fh = cobraSheet.naturalHeight;
          const drawH = cellH * 1.18;
          const drawW = drawH * (fw / fh);

          ctx.translate(cx, cy + cellH * 0.04);
          // Cobra sprite faces right in frames 2..5; flip when heading left
          if (enemy.facing < 0) {
            ctx.scale(-1, 1);
          }
          ctx.drawImage(
            cobraSheet,
            frameIdx * fw,
            0,
            fw,
            fh,
            -drawW / 2,
            -drawH * 0.56,
            drawW,
            drawH
          );
        } else {
          ctx.fillStyle = '#dc2626';
          ctx.beginPath();
          ctx.arc(cx, cy, cellW * 0.38, 0, Math.PI * 2);
          ctx.fill();
        }
        ctx.restore();
      });

      // 5) Hero Frog (아군 개구리 — smooth hop interpolation + 6-frame leap animation!)
      const p = s.player;
      const hopDur = p.hopDurMs || 180;
      const hopElapsed = now - (p.hopStartMs || 0);
      const isHopping = p.hopStartMs > 0 && hopElapsed >= 0 && hopElapsed < hopDur;
      const hopT = isHopping ? hopElapsed / hopDur : 1;
      // Smooth ease-out position interpolation
      const easeT = 1 - Math.pow(1 - hopT, 2);
      const drawR = isHopping ? p.prevR + (p.r - p.prevR) * easeT : p.r;
      const drawC = isHopping ? p.prevC + (p.c - p.prevC) * easeT : p.c;
      const pcx = (drawC + 0.5) * cellW;
      const pcy = (drawR + 0.5) * cellH;
      const hopArcLift = isHopping ? Math.sin(hopT * Math.PI) * (cellH * 0.28) : 0;

      // Danger glow if frog is near 10-step dry limit or <1s temp water
      const pTile = st.grid[p.r]?.[p.c] || 'W';
      const pInfo = pTile !== 'W' ? s.tempWater.get(posKey(p.r, p.c)) : null;
      const pDanger =
        s.drySteps >= 8 || (pInfo && pInfo.exp - now <= 1050);

      ctx.save();
      // Ground shadow shrinks slightly while frog leaps mid-air
      const shadowScale = isHopping ? 1 - Math.sin(hopT * Math.PI) * 0.28 : 1;
      ctx.fillStyle = pDanger ? 'rgba(244, 63, 94, 0.45)' : 'rgba(15, 23, 42, 0.34)';
      ctx.beginPath();
      ctx.ellipse(
        pcx,
        pcy + cellH * 0.28,
        cellW * 0.42 * shadowScale,
        cellH * 0.18 * shadowScale,
        0,
        0,
        Math.PI * 2
      );
      ctx.fill();

      // Subtle emerald player beacon ring so frog is always instantly readable
      ctx.strokeStyle = pDanger
        ? `rgba(244, 63, 94, ${0.65 + Math.sin(tSec * 16) * 0.35})`
        : 'rgba(134, 239, 172, 0.85)';
      ctx.lineWidth = 2.6;
      ctx.beginPath();
      ctx.ellipse(pcx, pcy + cellH * 0.24, cellW * 0.44, cellH * 0.2, 0, 0, Math.PI * 2);
      ctx.stroke();

      const frogSheet = sprites.frog_hop;
      if (frogSheet && frogSheet.complete && frogSheet.naturalWidth > 0) {
        let frameIdx = 0;
        if (isHopping) {
          // Cycle frames 1 -> 2 -> 3 -> 4 -> 5 across the hop arc!
          frameIdx = Math.min(FROG_HOP_FRAMES - 1, 1 + Math.floor(hopT * (FROG_HOP_FRAMES - 1)));
        } else {
          // Subtle idle breathing between frames 0 and 5
          frameIdx = Math.floor(tSec * 2.2) % 2 === 0 ? 0 : 5;
        }
        const fw = frogSheet.naturalWidth / FROG_HOP_FRAMES;
        const fh = frogSheet.naturalHeight;
        const drawH = cellH * 1.24;
        const drawW = drawH * (fw / fh);

        ctx.translate(pcx, pcy - hopArcLift);
        if (p.facing < 0) {
          ctx.scale(-1, 1);
        }
        ctx.drawImage(
          frogSheet,
          frameIdx * fw,
          0,
          fw,
          fh,
          -drawW / 2,
          -drawH * 0.56,
          drawW,
          drawH
        );
      } else {
        ctx.fillStyle = '#22c55e';
        ctx.beginPath();
        ctx.arc(pcx, pcy - hopArcLift, cellW * 0.4, 0, Math.PI * 2);
        ctx.fill();
      }
      ctx.restore();

      // 6) Prey collection burst particles
      s.particles.forEach((pt) => {
        ctx.save();
        ctx.globalAlpha = Math.max(0, pt.life / pt.maxLife);
        ctx.fillStyle = pt.color;
        ctx.beginPath();
        ctx.arc(pt.x, pt.y, pt.r, 0, Math.PI * 2);
        ctx.fill();
        ctx.restore();
      });
    };

    const tick = (perfNow) => {
      const dt = Math.min(0.05, Math.max(0.001, (perfNow - lastTs) / 1000));
      lastTs = perfNow;
      const now = Date.now();
      stepSimulation(dt, now);
      renderFrame(now);
      hudSyncAccum += dt;
      if (hudSyncAccum >= 0.08) {
        hudSyncAccum = 0;
        syncHudFromSim(now);
      }
      rafId = window.requestAnimationFrame(tick);
    };

    rafId = window.requestAnimationFrame(tick);
    return () => window.cancelAnimationFrame(rafId);
  }, [attemptPlayerMove, finalizeRun, syncHudFromSim]);

  // Keyboard controls (Arrow keys & WASD)
  useEffect(() => {
    const keyToDir = (key) => {
      if (key === 'ArrowUp' || key === 'w' || key === 'W') return 0;
      if (key === 'ArrowRight' || key === 'd' || key === 'D') return 1;
      if (key === 'ArrowDown' || key === 's' || key === 'S') return 2;
      if (key === 'ArrowLeft' || key === 'a' || key === 'A') return 3;
      return null;
    };

    const onKeyDown = (e) => {
      if (isPausedModalRef.current) return;
      const tag = (e.target?.tagName || '').toLowerCase();
      if (tag === 'input' || tag === 'textarea' || tag === 'select') return;
      const dir = keyToDir(e.key);
      if (dir === null) return;
      e.preventDefault();
      simRef.current.heldDir = dir;
      attemptPlayerMove(dir, { bypassCooldown: !e.repeat });
    };

    const onKeyUp = (e) => {
      const dir = keyToDir(e.key);
      if (dir !== null && simRef.current.heldDir === dir) {
        simRef.current.heldDir = null;
      }
    };

    window.addEventListener('keydown', onKeyDown);
    window.addEventListener('keyup', onKeyUp);
    return () => {
      window.removeEventListener('keydown', onKeyDown);
      window.removeEventListener('keyup', onKeyUp);
    };
  }, [attemptPlayerMove]);

  const handleSelectPresetStage = async (stageNumber) => {
    setErrorMsg('');
    try {
      const res = await callAquaQuest(slug, 'get_preset_stage', { stage_number: stageNumber });
      if (res?.stage) {
        loadStageIntoSim(res.stage, { resetRetries: true, autoPlay: true });
        setShowGameInfo(false);
      }
    } catch (err) {
      setErrorMsg(err.response?.data?.detail || '스테이지를 불러오지 못했습니다.');
    }
  };

  const handleRestartCurrentStage = () => {
    if (!stage) return;
    loadStageIntoSim(stage, { resetRetries: false, autoPlay: true });
  };

  const handleNextPresetStage = () => {
    if (!stage) return;
    const total = presets.length || 11;
    const nextNum = stage.stage_number >= total ? 1 : stage.stage_number + 1;
    handleSelectPresetStage(nextNum);
  };

  // Click/tap directly on canvas to hop 1 step toward the tapped direction relative to the frog
  const handleCanvasPointerDown = (e) => {
    const canvas = canvasRef.current;
    const s = simRef.current;
    if (!canvas || !s.stage || s.status !== 'playing' || isPausedModalRef.current) return;
    const rect = canvas.getBoundingClientRect();
    const clickCol = ((e.clientX - rect.left) / Math.max(1, rect.width)) * s.stage.cols;
    const clickRow = ((e.clientY - rect.top) / Math.max(1, rect.height)) * s.stage.rows;
    const dRow = clickRow - (s.player.r + 0.5);
    const dCol = clickCol - (s.player.c + 0.5);
    if (Math.abs(dRow) < 0.35 && Math.abs(dCol) < 0.35) return;
    const dir =
      Math.abs(dRow) >= Math.abs(dCol) ? (dRow < 0 ? 0 : 2) : dCol < 0 ? 3 : 1;
    attemptPlayerMove(dir, { bypassCooldown: true });
  };

  const filteredPresets = useMemo(() => {
    if (selectedDiffFilter === 'all') return presets;
    return presets.filter((p) => p.difficulty === selectedDiffFilter);
  }, [presets, selectedDiffFilter]);

  const treasuresCollected = Math.max(0, hud.treasuresTotal - hud.treasuresLeft);
  const diffMeta = DIFFICULTY_META[stage?.difficulty || 'easy'] || DIFFICULTY_META.easy;
  const outcomeMeta = lastOutcome ? OUTCOME_BADGES[lastOutcome] : null;

  return (
    <div className="space-y-3" data-testid="aqua-quest-app">
      {/* 1. 컴팩트 상단 바 + 핵심 실시간 HUD (모든 설정·스테이지 선택·설명은 '게임정보 확인' 클릭 시 모달 표시) */}
      <div className="rounded-2xl bg-white border border-slate-200 shadow-sm px-4 py-3 space-y-2.5">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex flex-wrap items-center gap-2.5">
            <img
              src="/service-icons/app-08.png"
              alt="초원의 개구리"
              className="w-11 h-11 rounded-xl object-cover ring-1 ring-slate-200 shadow-xs shrink-0"
            />
            <h1
              data-testid="aqua-quest-title"
              className="text-lg font-bold text-slate-900"
            >
              초원의 개구리
            </h1>
            {stage && (
              <>
                <span
                  data-testid="aqua-stage-badge"
                  className="rounded-full bg-slate-900 text-white px-2.5 py-0.5 text-xs font-bold"
                >
                  Stage {stage.stage_number}
                </span>
                <span
                  data-testid="aqua-difficulty-badge"
                  className={`rounded-full border px-2.5 py-0.5 text-xs font-bold ${diffMeta.badge}`}
                >
                  {diffMeta.label}
                </span>
                {stage.source === 'ai' && (
                  <span
                    data-testid="aqua-ai-generated-tag"
                    className="rounded-full bg-indigo-100 text-indigo-800 border border-indigo-200 px-2.5 py-0.5 text-xs font-bold"
                  >
                    AI 생성
                  </span>
                )}
              </>
            )}
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={() => setShowGameInfo((v) => !v)}
              data-testid="aqua-info-toggle-btn"
              className="inline-flex items-center gap-1.5 rounded-lg border border-emerald-300 bg-emerald-50 px-3 py-1.5 text-xs font-bold text-emerald-800 hover:bg-emerald-100 transition-colors"
            >
              <Info className="w-3.5 h-3.5" aria-hidden="true" />
              <span>게임정보 확인</span>
            </button>

            <button
              type="button"
              disabled={!stage || generatingAiStage}
              onClick={() => openAiConfigModal(lastOutcome || 'clear', deathReason)}
              data-testid="aqua-top-ai-gen-btn"
              className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-bold text-white hover:bg-indigo-700 disabled:opacity-60 transition-colors"
            >
              {generatingAiStage ? (
                <Loader2 className="w-3.5 h-3.5 animate-spin" aria-hidden="true" />
              ) : (
                <Sparkles className="w-3.5 h-3.5" aria-hidden="true" />
              )}
              <span>{generatingAiStage ? 'AI 생성 중...' : 'AI 다음 스테이지'}</span>
            </button>

            <button
              type="button"
              disabled={!stage}
              onClick={handleRestartCurrentStage}
              data-testid="aqua-restart-btn"
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50"
            >
              <RotateCcw className="w-3.5 h-3.5" aria-hidden="true" />
              <span>재시작</span>
            </button>
          </div>
        </div>

        {stage && (
          <div className="flex flex-wrap items-center justify-between gap-2 pt-2 border-t border-slate-100 text-xs">
            <div className="flex flex-wrap items-center gap-2">
              <span className="inline-flex items-center gap-1 rounded-lg bg-lime-50 border border-lime-300 px-2.5 py-1 font-mono font-bold text-lime-950">
                <Bug className="w-3.5 h-3.5 text-lime-700" aria-hidden="true" />
                <span data-testid="aqua-hud-treasures">
                  먹이 {treasuresCollected} / {hud.treasuresTotal}
                </span>
              </span>

              <span
                className={`inline-flex items-center gap-1 rounded-lg border px-2.5 py-1 font-mono font-bold ${
                  hud.drySteps >= 8
                    ? 'bg-rose-50 border-rose-300 text-rose-800'
                    : 'bg-cyan-50 border-cyan-200 text-cyan-950'
                }`}
              >
                <Droplets className="w-3.5 h-3.5 text-cyan-600" aria-hidden="true" />
                <span data-testid="aqua-hud-dry-steps">
                  {hud.drySteps} / {stage.max_dry_steps || 10}칸
                </span>
              </span>

              <span
                className={`inline-flex items-center gap-1 rounded-lg border px-2.5 py-1 font-mono font-bold ${
                  hud.currentTrailRemainSec !== null && hud.currentTrailRemainSec <= 1.1
                    ? 'bg-rose-50 border-rose-300 text-rose-800'
                    : 'bg-sky-50 border-sky-200 text-sky-950'
                }`}
              >
                <Flame className="w-3.5 h-3.5 text-sky-600" aria-hidden="true" />
                <span data-testid="aqua-hud-water-timer">
                  {hud.currentTrailRemainSec === null
                    ? '원래 연못 (안전)'
                    : `${hud.currentTrailRemainSec.toFixed(1)}초 남음`}
                </span>
              </span>

              <span
                className={`inline-flex items-center gap-1 rounded-lg border px-2.5 py-1 font-mono font-bold ${
                  hud.remainingSec <= 10
                    ? 'bg-rose-50 border-rose-300 text-rose-800'
                    : hud.remainingSec <= 20
                    ? 'bg-amber-50 border-amber-300 text-amber-900'
                    : 'bg-indigo-50 border-indigo-200 text-indigo-950'
                }`}
              >
                <Clock className="w-3.5 h-3.5 text-indigo-600" aria-hidden="true" />
                <span data-testid="aqua-hud-time-limit">
                  남은 시간 {hud.remainingSec.toFixed(1)}s
                </span>
              </span>

              <span className="inline-flex items-center gap-1 rounded-lg bg-slate-100 border border-slate-200 px-2.5 py-1 font-mono font-semibold text-slate-700">
                <span>코브라 {hud.enemyCount}마리</span>
              </span>
            </div>

            <span className="text-[11px] font-mono text-slate-500">
              {stage.rows}×{stage.cols} · {mode === 'ai' ? 'AI 모드' : '기본 11스테이지'}
            </span>
          </div>
        )}

        {errorMsg && (
          <div
            role="alert"
            className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-2 text-xs text-rose-700"
          >
            {errorMsg}
          </div>
        )}
      </div>

      {loadingInit || !stage ? (
        <div className="rounded-2xl bg-white border border-slate-200 p-12 text-center text-sm text-slate-500 flex items-center justify-center gap-2">
          <Loader2 className="w-4 h-4 animate-spin" aria-hidden="true" />
          <span>초원의 개구리 스테이지를 불러오는 중...</span>
        </div>
      ) : (
        <div className="mx-auto w-full max-w-[920px] space-y-3">
          {/* 2. 초대형 60fps 고해상도 연못 게임 캔버스 */}
          <div
            data-testid="aqua-game-board"
            data-rows={stage.rows}
            data-cols={stage.cols}
            data-temp-water-count={hud.tempWaterCount}
            className="relative rounded-2xl bg-emerald-950 p-2.5 shadow-xl border border-emerald-900"
          >
            <canvas
              ref={canvasRef}
              width={CANVAS_SIZE}
              height={CANVAS_SIZE}
              data-testid="aqua-game-canvas"
              onPointerDown={handleCanvasPointerDown}
              className="mx-auto block w-full max-w-[900px] aspect-square rounded-xl cursor-pointer touch-none select-none"
            />

            {/* 게임 시작 대기 오버레이 (GAME START 클릭 시 시작) */}
            {hud.status === 'ready' && (
              <div
                data-testid="aqua-start-overlay"
                className="absolute inset-0 z-20 flex items-center justify-center rounded-2xl bg-slate-950/70 backdrop-blur-xs p-4"
              >
                <div className="w-full max-w-md rounded-2xl bg-white border border-slate-200 shadow-2xl p-6 text-center space-y-5">
                  <div className="flex justify-center">
                    <span className="inline-flex items-center justify-center w-16 h-16 rounded-2xl bg-emerald-100 text-emerald-700 shadow-inner">
                      <Waves className="w-9 h-9" aria-hidden="true" />
                    </span>
                  </div>
                  <div className="space-y-1.5">
                    <span className="inline-block rounded-full bg-emerald-50 border border-emerald-200 px-3 py-0.5 text-xs font-bold text-emerald-700">
                      Stage {stage.stage_number} · {stage.title}
                    </span>
                    <h3 className="text-2xl font-extrabold text-slate-900">초원의 개구리</h3>
                    <p className="text-xs sm:text-sm text-slate-600 leading-relaxed">
                      코브라를 피해 제한 시간 안에 모든 먹이를 사냥하세요!
                      물 밖에서는 최대 10칸 이동·임시 물길은 3초 뒤 사라집니다.
                    </p>
                  </div>
                  <div className="flex flex-col gap-2">
                    <button
                      type="button"
                      onClick={handleStartGame}
                      data-testid="aqua-start-btn"
                      className="w-full inline-flex items-center justify-center gap-2 rounded-xl bg-emerald-600 px-5 py-3.5 text-base font-extrabold text-white hover:bg-emerald-700 transition-colors shadow-md"
                    >
                      <Play className="w-5 h-5 fill-current" aria-hidden="true" />
                      <span>GAME START</span>
                    </button>
                    <button
                      type="button"
                      onClick={() => setShowGameInfo(true)}
                      className="w-full inline-flex items-center justify-center gap-1.5 rounded-xl border border-slate-300 bg-white px-4 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50"
                    >
                      <Info className="w-3.5 h-3.5" aria-hidden="true" />
                      <span>게임정보 · 스테이지 설정 먼저 확인</span>
                    </button>
                  </div>
                </div>
              </div>
            )}

            {/* 스테이지 클리어 / 게임오버 결과 오버레이 */}
            {(hud.status === 'cleared' || hud.status === 'gameover') && (
              <div
                data-testid="aqua-result-overlay"
                className="absolute inset-0 z-20 flex items-center justify-center rounded-2xl bg-slate-950/75 backdrop-blur-xs p-4"
              >
                <div className="w-full max-w-md rounded-2xl bg-white border border-slate-200 shadow-2xl p-6 text-center space-y-4">
                  <div className="flex justify-center">
                    {hud.status === 'cleared' ? (
                      <span className="inline-flex items-center justify-center w-14 h-14 rounded-2xl bg-emerald-100 text-emerald-700">
                        <Award className="w-8 h-8" aria-hidden="true" />
                      </span>
                    ) : (
                      <span className="inline-flex items-center justify-center w-14 h-14 rounded-2xl bg-rose-100 text-rose-700">
                        <ShieldAlert className="w-8 h-8" aria-hidden="true" />
                      </span>
                    )}
                  </div>

                  <div className="space-y-1.5">
                    {outcomeMeta && (
                      <span
                        data-testid="aqua-result-outcome"
                        className={`inline-block rounded-full border px-3 py-1 text-xs font-bold ${outcomeMeta.className}`}
                      >
                        {outcomeMeta.label}
                      </span>
                    )}
                    <h3 className="text-lg font-bold text-slate-900">
                      Stage {stage.stage_number} · {stage.title}
                    </h3>
                    <p className="text-xs text-slate-600 leading-relaxed">
                      {hud.status === 'cleared'
                        ? `${hud.elapsedSec.toFixed(1)}초 만에 모든 먹이(${hud.treasuresTotal}마리)를 사냥했습니다! (최대 물 밖 이동 ${hud.maxDrySteps}/10칸)`
                        : DEATH_REASON_TEXT[deathReason] || '스테이지 도전에 실패했습니다.'}
                    </p>
                  </div>

                  {pendingAiStage?.ai_note && (
                    <div
                      data-testid="aqua-overlay-ai-ready-note"
                      className="rounded-xl border border-indigo-200 bg-indigo-50 px-3 py-2 text-left text-xs text-indigo-900"
                    >
                      <div className="font-bold text-indigo-800 mb-0.5">
                        AI 자동 생성 완료 · {pendingAiStage.title} ({pendingAiStage.rows}×{pendingAiStage.cols})
                      </div>
                      <div>{pendingAiStage.ai_note}</div>
                    </div>
                  )}

                  <div className="flex flex-col gap-2 pt-1">
                    <button
                      type="button"
                      disabled={generatingAiStage}
                      onClick={() => {
                        if (pendingAiStage) {
                          loadStageIntoSim(pendingAiStage, { resetRetries: true, autoPlay: true });
                        } else {
                          handleGenerateAiStage({
                            outcome: lastOutcome || (hud.status === 'cleared' ? 'clear' : 'gameover'),
                            deathReasonOverride: deathReason,
                            loadImmediately: true,
                          });
                        }
                      }}
                      data-testid="aqua-ai-next-stage-btn"
                      className="w-full inline-flex items-center justify-center gap-2 rounded-xl bg-indigo-600 px-4 py-2.5 text-sm font-bold text-white hover:bg-indigo-700 disabled:opacity-60 transition-colors shadow-sm"
                    >
                      {generatingAiStage ? (
                        <Loader2 className="w-4 h-4 animate-spin" aria-hidden="true" />
                      ) : (
                        <Bot className="w-4 h-4" aria-hidden="true" />
                      )}
                      <span>
                        {generatingAiStage
                          ? 'AI가 결과에 맞춰 다음 연못을 자동 생성 중...'
                          : pendingAiStage
                          ? `AI 생성 스테이지 시작 (Stage ${pendingAiStage.stage_number})`
                          : hud.status === 'cleared'
                          ? 'AI로 맞춤 다음 스테이지 생성'
                          : 'AI로 보정된 재도전 스테이지 생성'}
                      </span>
                    </button>

                    <button
                      type="button"
                      disabled={generatingAiStage}
                      onClick={() =>
                        openAiConfigModal(
                          lastOutcome || (hud.status === 'cleared' ? 'clear' : 'gameover'),
                          deathReason
                        )
                      }
                      data-testid="aqua-overlay-ai-config-btn"
                      className="w-full inline-flex items-center justify-center gap-1.5 rounded-xl border border-indigo-300 bg-indigo-50 px-4 py-2 text-xs font-bold text-indigo-800 hover:bg-indigo-100 disabled:opacity-60 transition-colors"
                    >
                      <SlidersHorizontal className="w-3.5 h-3.5" aria-hidden="true" />
                      <span>생성 조건 · Comment 변경 후 재구성</span>
                    </button>

                    <div className="grid grid-cols-2 gap-2">
                      <button
                        type="button"
                        onClick={handleRestartCurrentStage}
                        data-testid="aqua-overlay-retry-btn"
                        className="inline-flex items-center justify-center gap-1.5 rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50"
                      >
                        <RotateCcw className="w-3.5 h-3.5" aria-hidden="true" />
                        <span>현재 스테이지 재도전</span>
                      </button>
                      <button
                        type="button"
                        onClick={handleNextPresetStage}
                        data-testid="aqua-next-preset-btn"
                        className="inline-flex items-center justify-center gap-1.5 rounded-xl border border-emerald-300 bg-emerald-50 px-3 py-2 text-xs font-semibold text-emerald-800 hover:bg-emerald-100"
                      >
                        <Play className="w-3.5 h-3.5" aria-hidden="true" />
                        <span>다음 기본 스테이지</span>
                      </button>
                    </div>

                    <button
                      type="button"
                      onClick={handleReturnToStart}
                      data-testid="aqua-return-start-btn"
                      className="w-full inline-flex items-center justify-center gap-1.5 rounded-xl border border-rose-200 bg-rose-50 px-4 py-2 text-xs font-bold text-rose-700 hover:bg-rose-100 transition-colors"
                    >
                      <Play className="w-3.5 h-3.5" aria-hidden="true" />
                      <span>첫 화면으로 돌아가기 (GAME START)</span>
                    </button>
                  </div>
                </div>
              </div>
            )}
          </div>

          {/* 3. 슬림 이동 방향 컨트롤 (키보드 ↑↓←→ / WASD / 캔버스 탭 모두 지원) */}
          <div className="grid grid-cols-4 gap-2 max-w-md mx-auto">
            <button
              type="button"
              onClick={() => attemptPlayerMove(3, { bypassCooldown: true })}
              data-testid="aqua-dpad-left"
              aria-label="왼쪽으로 이동"
              className="h-11 rounded-xl border border-slate-300 bg-white hover:bg-emerald-50 hover:border-emerald-300 flex items-center justify-center gap-1 text-xs font-bold text-slate-700 shadow-xs"
            >
              <ArrowLeft className="w-4 h-4" />
              <span>좌</span>
            </button>
            <button
              type="button"
              onClick={() => attemptPlayerMove(0, { bypassCooldown: true })}
              data-testid="aqua-dpad-up"
              aria-label="위로 이동"
              className="h-11 rounded-xl border border-slate-300 bg-white hover:bg-emerald-50 hover:border-emerald-300 flex items-center justify-center gap-1 text-xs font-bold text-slate-700 shadow-xs"
            >
              <ArrowUp className="w-4 h-4" />
              <span>상</span>
            </button>
            <button
              type="button"
              onClick={() => attemptPlayerMove(2, { bypassCooldown: true })}
              data-testid="aqua-dpad-down"
              aria-label="아래로 이동"
              className="h-11 rounded-xl border border-slate-300 bg-white hover:bg-emerald-50 hover:border-emerald-300 flex items-center justify-center gap-1 text-xs font-bold text-slate-700 shadow-xs"
            >
              <ArrowDown className="w-4 h-4" />
              <span>하</span>
            </button>
            <button
              type="button"
              onClick={() => attemptPlayerMove(1, { bypassCooldown: true })}
              data-testid="aqua-dpad-right"
              aria-label="오른쪽으로 이동"
              className="h-11 rounded-xl border border-slate-300 bg-white hover:bg-emerald-50 hover:border-emerald-300 flex items-center justify-center gap-1 text-xs font-bold text-slate-700 shadow-xs"
            >
              <span>우</span>
              <ArrowRight className="w-4 h-4" />
            </button>
          </div>
        </div>
      )}

      {/* 4. '게임정보 확인' 버튼 클릭 시에만 표시되는 설정·스테이지 선택·캐릭터/먹이 도감·규칙 모달 (자동 일시정지) */}
      {showGameInfo && (
        <div
          data-testid="aqua-info-modal"
          className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/65 backdrop-blur-xs p-4"
          onClick={(e) => {
            if (e.target === e.currentTarget) setShowGameInfo(false);
          }}
        >
          <div className="relative w-full max-w-3xl max-h-[88vh] overflow-y-auto rounded-2xl bg-slate-50 border border-slate-200 shadow-2xl p-5 space-y-4">
            <div className="flex items-center justify-between gap-3 pb-3 border-b border-slate-200">
              <div>
                <div className="inline-flex items-center gap-1.5 rounded-full bg-emerald-50 px-2.5 py-0.5 text-xs font-semibold text-emerald-700 mb-1">
                  <Waves className="w-3.5 h-3.5" aria-hidden="true" />
                  <span>Frog Meadow Hunter · 게임 설정 및 안내 (일시정지됨)</span>
                </div>
                <h2 className="text-lg font-bold text-slate-900">
                  초원의 개구리 정보 · 설정 {stage ? `· Stage ${stage.stage_number} (${stage.title})` : ''}
                </h2>
              </div>
              <button
                type="button"
                onClick={() => setShowGameInfo(false)}
                data-testid="aqua-info-close-btn"
                className="inline-flex items-center gap-1 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-bold text-slate-700 hover:bg-slate-100"
              >
                <X className="w-4 h-4" aria-hidden="true" />
                <span>닫기</span>
              </button>
            </div>

            {/* 모드 선택 + 활성 AI 모델 + AI 즉시 생성 */}
            <div className="rounded-2xl bg-white border border-slate-200 p-4 space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="inline-flex rounded-xl border border-slate-200 bg-slate-100 p-1">
                  <button
                    type="button"
                    onClick={() => setMode('ai')}
                    data-testid="aqua-mode-ai"
                    className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold transition-colors ${
                      mode === 'ai'
                        ? 'bg-indigo-600 text-white shadow-xs'
                        : 'text-slate-600 hover:text-slate-900'
                    }`}
                  >
                    <Bot className="w-3.5 h-3.5" aria-hidden="true" />
                    <span>AI 적응형 스테이지</span>
                  </button>
                  <button
                    type="button"
                    onClick={() => setMode('preset')}
                    data-testid="aqua-mode-preset"
                    className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold transition-colors ${
                      mode === 'preset'
                        ? 'bg-emerald-600 text-white shadow-xs'
                        : 'text-slate-600 hover:text-slate-900'
                    }`}
                  >
                    <Compass className="w-3.5 h-3.5" aria-hidden="true" />
                    <span>기본 11스테이지 (AI 미사용)</span>
                  </button>
                </div>

                {providerInfo.model && (
                  <span
                    data-testid="aqua-active-ai-badge"
                    className="inline-flex items-center gap-1.5 rounded-full bg-slate-100 border border-slate-200 px-3 py-1 text-xs font-mono text-slate-700"
                  >
                    <Sparkles className="w-3.5 h-3.5 text-indigo-600" aria-hidden="true" />
                    <span>
                      {(providerInfo.provider || 'openai').toUpperCase()} · {providerInfo.model}
                    </span>
                  </span>
                )}
              </div>

              {aiFeedbackBanner && (
                <div
                  data-testid="aqua-ai-note-banner"
                  className="rounded-xl border border-indigo-200 bg-indigo-50/80 px-3.5 py-2.5 text-xs text-indigo-900 flex items-start gap-2"
                >
                  <Bot className="w-4 h-4 text-indigo-600 shrink-0 mt-0.5" aria-hidden="true" />
                  <span>
                    <strong>AI 스테이지 설계 메모:</strong> {aiFeedbackBanner}
                  </span>
                </div>
              )}

              <button
                type="button"
                disabled={generatingAiStage}
                onClick={() => openAiConfigModal(lastOutcome || 'clear', deathReason)}
                data-testid="aqua-sidebar-ai-gen-btn"
                className="w-full inline-flex items-center justify-center gap-1.5 rounded-xl bg-indigo-600 px-3.5 py-2 text-xs font-bold text-white hover:bg-indigo-700 disabled:opacity-60 transition-colors"
              >
                {generatingAiStage ? (
                  <Loader2 className="w-3.5 h-3.5 animate-spin" aria-hidden="true" />
                ) : (
                  <Sparkles className="w-3.5 h-3.5" aria-hidden="true" />
                )}
                <span>
                  {generatingAiStage ? 'AI 스테이지 생성 중...' : 'AI 생성 조건 · Comment 설정 후 생성'}
                </span>
              </button>
            </div>

            {/* 기본 스테이지 11종 선택기 (쉬움 3 · 보통 3 · 어려움 2 · 최고 3) */}
            <div
              data-testid="aqua-preset-panel"
              className="rounded-2xl bg-white border border-slate-200 p-4 space-y-3"
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h3 className="text-xs font-bold text-slate-900">
                  기본 스테이지 선택 (AI 미사용 · {presets.length}종)
                </h3>
                <span className="text-[11px] text-slate-500">
                  쉬움 {presetCounts.easy} · 보통 {presetCounts.normal} · 어려움 {presetCounts.hard} · 최고 {presetCounts.master}
                </span>
              </div>

              <div className="flex flex-wrap gap-1.5">
                {[
                  { id: 'all', label: `전체 (${presets.length})` },
                  { id: 'easy', label: `쉬움 (${presetCounts.easy})` },
                  { id: 'normal', label: `보통 (${presetCounts.normal})` },
                  { id: 'hard', label: `어려움 (${presetCounts.hard})` },
                  { id: 'master', label: `최고 (${presetCounts.master})` },
                ].map((tab) => (
                  <button
                    key={tab.id}
                    type="button"
                    onClick={() => setSelectedDiffFilter(tab.id)}
                    data-testid={`aqua-diff-filter-${tab.id}`}
                    className={`rounded-lg border px-2.5 py-1 text-[11px] font-semibold transition-colors ${
                      selectedDiffFilter === tab.id
                        ? tab.id === 'all'
                          ? 'bg-slate-900 text-white border-slate-900'
                          : DIFFICULTY_META[tab.id].activeTab
                        : 'bg-white text-slate-600 border-slate-200 hover:bg-slate-50'
                    }`}
                  >
                    {tab.label}
                  </button>
                ))}
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-2 max-h-56 overflow-y-auto pr-1">
                {filteredPresets.map((item) => {
                  const isActive =
                    stage?.source === 'preset' && stage?.stage_number === item.stage_number;
                  const meta = DIFFICULTY_META[item.difficulty] || DIFFICULTY_META.easy;
                  return (
                    <button
                      key={item.preset_id}
                      type="button"
                      onClick={() => handleSelectPresetStage(item.stage_number)}
                      data-testid={`aqua-preset-btn-${item.stage_number}`}
                      className={`w-full text-left rounded-xl border px-3 py-2 transition-colors ${
                        isActive
                          ? 'border-emerald-500 bg-emerald-50/70 ring-1 ring-emerald-300'
                          : 'border-slate-200 bg-slate-50/50 hover:bg-slate-100/80'
                      }`}
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="text-xs font-bold text-slate-900 truncate">
                          Stage {item.stage_number} · {item.title}
                        </span>
                        <span
                          className={`rounded-full border px-2 py-0.5 text-[10px] font-bold shrink-0 ${meta.badge}`}
                        >
                          {meta.label}
                        </span>
                      </div>
                      <div className="text-[11px] text-slate-500 mt-0.5">
                        {item.rows}×{item.cols} · 먹이 {item.treasure_count} · 코브라 {item.enemy_count}마리
                      </div>
                    </button>
                  );
                })}
              </div>
            </div>

            {/* 캐릭터 · 먹이 · 지형 도감 및 규칙 */}
            <div className="rounded-2xl bg-white border border-slate-200 p-4 space-y-3">
              <h3 className="text-xs font-bold text-slate-900">등장 캐릭터 및 규칙 안내</h3>

              <div className="grid grid-cols-3 gap-2.5 text-center">
                <div className="rounded-xl border border-emerald-200 bg-emerald-50/50 p-2.5 flex flex-col items-center gap-1">
                  <img
                    src={FROG_IDLE_URL}
                    alt="아군 개구리"
                    className="w-16 h-16 object-contain"
                  />
                  <span className="text-xs font-bold text-emerald-950">아군 · 개구리</span>
                  <span className="text-[10px] text-slate-600">점프 애니메이션 이동</span>
                </div>
                <div className="rounded-xl border border-rose-200 bg-rose-50/50 p-2.5 flex flex-col items-center gap-1">
                  <img
                    src={COBRA_IDLE_URL}
                    alt="적 코브라"
                    className="w-16 h-16 object-contain"
                  />
                  <span className="text-xs font-bold text-rose-950">적 · 코브라 (1.2×)</span>
                  <span className="text-[10px] text-slate-600">물길 순찰 · 막히면 시계회전</span>
                </div>
                <div className="rounded-xl border border-slate-200 bg-slate-50 p-2.5 flex flex-col items-center gap-1">
                  <img
                    src={WALL_ROCK_URLS[0]}
                    alt="이끼 바위 벽"
                    className="w-16 h-16 object-contain"
                  />
                  <span className="text-xs font-bold text-slate-900">바위 벽</span>
                  <span className="text-[10px] text-slate-600">이동 불가 장애물</span>
                </div>
              </div>

              <div className="pt-2 border-t border-slate-100">
                <div className="text-xs font-bold text-slate-800 mb-2">
                  사냥 대상 먹이 8종 (모두 먹으면 스테이지 Clear!)
                </div>
                <div className="grid grid-cols-4 sm:grid-cols-8 gap-1.5 text-center">
                  {PREY_ITEMS.map((item) => (
                    <div
                      key={item.id}
                      className="rounded-xl border border-lime-200/80 bg-lime-50/40 p-1.5 flex flex-col items-center gap-1"
                    >
                      <img
                        src={item.url}
                        alt={item.name}
                        className="w-10 h-10 object-contain"
                      />
                      <span className="text-[10px] font-semibold text-slate-700">{item.name}</span>
                    </div>
                  ))}
                </div>
              </div>

              <div className="flex flex-wrap gap-2 text-[11px] text-slate-700 pt-1">
                <span className="inline-flex items-center gap-1.5 rounded-lg bg-slate-50 border border-slate-200 px-2 py-1">
                  <span className="w-3.5 h-3.5 rounded-xs bg-sky-700 inline-block" />
                  원래 연못 물 (안전 · 코브라 이동)
                </span>
                <span className="inline-flex items-center gap-1.5 rounded-lg bg-slate-50 border border-slate-200 px-2 py-1">
                  <span className="w-3.5 h-3.5 rounded-xs bg-teal-300 ring-1 ring-cyan-500 inline-block" />
                  임시 물길 (3초 소멸 · 코브라 진입 가능)
                </span>
                <span className="inline-flex items-center gap-1.5 rounded-lg bg-slate-50 border border-slate-200 px-2 py-1">
                  <span className="w-3.5 h-3.5 rounded-xs bg-[#d7c89e] border border-amber-700/30 inline-block" />
                  빈 땅 (연못 사이 최대 10칸 이동)
                </span>
              </div>

              <ul className="text-xs text-slate-600 space-y-1 list-disc list-inside leading-relaxed">
                <li>
                  <strong>조작:</strong> 키보드 <code className="font-mono">↑↓←→ (WASD)</code>, 캔버스 방향 탭, 또는 하단 방향 버튼으로 개구리를 1칸씩 점프 이동합니다.
                </li>
                <li>
                  <strong>생존 · 제한 시간 규칙:</strong> 스테이지별 <strong>제한 시간</strong> 내에 모든 먹이를 먹지 못하면 실패합니다. 원래 연못 밖으로 나가면 초원 배경에 젖은 <strong>물 흔적</strong>이 <strong>3초간 유지</strong>되며, 같은 흔적에 3초 이상 머물거나 원래 물에 닿지 않고 <strong>10칸 초과 이동</strong>하거나 <strong>코브라</strong>와 부딪히면 Game Over입니다.
                </li>
              </ul>
            </div>

            {/* 최근 플레이 기록 */}
            {recentRuns.length > 0 && (
              <div className="rounded-2xl bg-white border border-slate-200 p-4 space-y-2">
                <h3 className="text-xs font-bold text-slate-900">최근 플레이 기록</h3>
                <div className="space-y-1.5 max-h-40 overflow-y-auto pr-1">
                  {recentRuns.slice(0, 6).map((run) => {
                    const ob = OUTCOME_BADGES[run.outcome] || OUTCOME_BADGES.clear;
                    return (
                      <div
                        key={run.id}
                        className="rounded-lg border border-slate-100 bg-slate-50 px-2.5 py-1.5 flex items-center justify-between gap-2 text-[11px]"
                      >
                        <div className="min-w-0">
                          <div className="font-semibold text-slate-800 truncate">
                            S{run.stage_number} · {run.stage_title || run.difficulty_label}
                          </div>
                          <div className="text-[10px] text-slate-500">
                            {run.elapsed_seconds}s · 먹이 {run.treasures_collected}/{run.treasures_total}
                          </div>
                        </div>
                        <span
                          className={`rounded-full border px-2 py-0.5 text-[10px] font-bold shrink-0 ${ob.className}`}
                        >
                          {ob.label}
                        </span>
                      </div>
                    );
                  })}
                </div>
              </div>
            )}
          </div>
        </div>
      )}
      {/* 5. AI 스테이지 생성 조건 · Comment 설정 모달 (열려 있는 동안 게임 및 3초 물길 자동 일시정지) */}
      {showAiConfigModal && (
        <div
          data-testid="aqua-ai-config-modal"
          className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/65 backdrop-blur-xs p-4"
          onClick={(e) => {
            if (e.target === e.currentTarget && !generatingAiStage) {
              setShowAiConfigModal(false);
            }
          }}
        >
          <div className="relative w-full max-w-lg max-h-[90vh] overflow-y-auto rounded-2xl bg-white border border-slate-200 shadow-2xl p-5 space-y-4">
            <div className="flex items-start justify-between gap-3 pb-3 border-b border-slate-200">
              <div>
                <div className="inline-flex items-center gap-1.5 rounded-full bg-indigo-50 px-2.5 py-0.5 text-xs font-semibold text-indigo-700 mb-1">
                  <Bot className="w-3.5 h-3.5" aria-hidden="true" />
                  <span>AI 스테이지 맞춤 생성 (일시정지됨)</span>
                </div>
                <h2 className="text-base font-bold text-slate-900">
                  다음 스테이지 생성 조건 및 Comment 설정
                </h2>
                {providerInfo.model && (
                  <p className="text-[11px] font-mono text-slate-500 mt-0.5">
                    {(providerInfo.provider || 'openai').toUpperCase()} · {providerInfo.model}
                  </p>
                )}
              </div>
              <button
                type="button"
                disabled={generatingAiStage}
                onClick={() => setShowAiConfigModal(false)}
                data-testid="aqua-ai-config-close-btn"
                className="inline-flex items-center justify-center rounded-lg border border-slate-300 bg-white p-1.5 text-slate-600 hover:bg-slate-100 disabled:opacity-50"
                aria-label="닫기"
              >
                <X className="w-4 h-4" aria-hidden="true" />
              </button>
            </div>

            <div className="space-y-3.5">
              {/* 1) 적(코브라) 수 조절 */}
              <div className="space-y-1.5">
                <div className="flex items-center justify-between text-xs">
                  <span className="font-bold text-slate-800">적 (코브라) 수</span>
                  <span className="text-[11px] text-slate-500">물길을 순찰하는 코브라 마릿수</span>
                </div>
                <div className="grid grid-cols-3 gap-2">
                  {[
                    { value: 'decrease', label: '적 수 감소', activeCls: 'border-emerald-500 bg-emerald-50 text-emerald-900 ring-1 ring-emerald-300' },
                    { value: 'normal', label: '보통 (기본)', activeCls: 'border-indigo-500 bg-indigo-50 text-indigo-900 ring-1 ring-indigo-300' },
                    { value: 'increase', label: '적 수 증가', activeCls: 'border-rose-500 bg-rose-50 text-rose-900 ring-1 ring-rose-300' },
                  ].map((opt) => (
                    <button
                      key={opt.value}
                      type="button"
                      data-testid={`aqua-ai-opt-enemy-${opt.value}`}
                      onClick={() => setAiEnemyCountAdj(opt.value)}
                      className={`rounded-xl border px-3 py-2 text-xs font-bold transition-colors ${
                        aiEnemyCountAdj === opt.value
                          ? opt.activeCls
                          : 'border-slate-200 bg-slate-50 text-slate-600 hover:bg-slate-100'
                      }`}
                    >
                      {opt.label}
                    </button>
                  ))}
                </div>
              </div>

              {/* 2) 방해물(바위) 수 조절 */}
              <div className="space-y-1.5">
                <div className="flex items-center justify-between text-xs">
                  <span className="font-bold text-slate-800">방해물 (바위 벽) 수</span>
                  <span className="text-[11px] text-slate-500">초원에 배치되는 바위 군집 개수</span>
                </div>
                <div className="grid grid-cols-3 gap-2">
                  {[
                    { value: 'decrease', label: '방해물 감소', activeCls: 'border-emerald-500 bg-emerald-50 text-emerald-900 ring-1 ring-emerald-300' },
                    { value: 'normal', label: '보통 (기본)', activeCls: 'border-indigo-500 bg-indigo-50 text-indigo-900 ring-1 ring-indigo-300' },
                    { value: 'increase', label: '방해물 증가', activeCls: 'border-amber-500 bg-amber-50 text-amber-900 ring-1 ring-amber-300' },
                  ].map((opt) => (
                    <button
                      key={opt.value}
                      type="button"
                      data-testid={`aqua-ai-opt-obs-count-${opt.value}`}
                      onClick={() => setAiObsCountAdj(opt.value)}
                      className={`rounded-xl border px-3 py-2 text-xs font-bold transition-colors ${
                        aiObsCountAdj === opt.value
                          ? opt.activeCls
                          : 'border-slate-200 bg-slate-50 text-slate-600 hover:bg-slate-100'
                      }`}
                    >
                      {opt.label}
                    </button>
                  ))}
                </div>
              </div>

              {/* 3) 방해물(바위) 크기 조절 */}
              <div className="space-y-1.5">
                <div className="flex items-center justify-between text-xs">
                  <span className="font-bold text-slate-800">방해물 (바위 벽) 크기</span>
                  <span className="text-[11px] text-slate-500">바위 군집의 길이·두께</span>
                </div>
                <div className="grid grid-cols-3 gap-2">
                  {[
                    { value: 'small', label: '작게 (1~2칸)', activeCls: 'border-emerald-500 bg-emerald-50 text-emerald-900 ring-1 ring-emerald-300' },
                    { value: 'normal', label: '보통 (2~4칸)', activeCls: 'border-indigo-500 bg-indigo-50 text-indigo-900 ring-1 ring-indigo-300' },
                    { value: 'large', label: '크게 (대형 군집)', activeCls: 'border-orange-500 bg-orange-50 text-orange-900 ring-1 ring-orange-300' },
                  ].map((opt) => (
                    <button
                      key={opt.value}
                      type="button"
                      data-testid={`aqua-ai-opt-obs-size-${opt.value}`}
                      onClick={() => setAiObsSizeAdj(opt.value)}
                      className={`rounded-xl border px-3 py-2 text-xs font-bold transition-colors ${
                        aiObsSizeAdj === opt.value
                          ? opt.activeCls
                          : 'border-slate-200 bg-slate-50 text-slate-600 hover:bg-slate-100'
                      }`}
                    >
                      {opt.label}
                    </button>
                  ))}
                </div>
              </div>

              {/* 4) 먹이 수 조절 */}
              <div className="space-y-1.5">
                <div className="flex items-center justify-between text-xs">
                  <span className="font-bold text-slate-800">먹이 수</span>
                  <span className="text-[11px] text-slate-500">사냥해야 할 곤충·먹이 마릿수</span>
                </div>
                <div className="grid grid-cols-4 gap-1.5">
                  {[
                    { value: 'decrease', label: '감소', activeCls: 'border-slate-500 bg-slate-100 text-slate-900 ring-1 ring-slate-300' },
                    { value: 'normal', label: '보통', activeCls: 'border-indigo-500 bg-indigo-50 text-indigo-900 ring-1 ring-indigo-300' },
                    { value: 'increase', label: '증가', activeCls: 'border-lime-500 bg-lime-50 text-lime-900 ring-1 ring-lime-300' },
                    { value: 'boost', label: '대폭 증가', activeCls: 'border-emerald-600 bg-emerald-50 text-emerald-950 ring-1 ring-emerald-300' },
                  ].map((opt) => (
                    <button
                      key={opt.value}
                      type="button"
                      data-testid={`aqua-ai-opt-prey-${opt.value}`}
                      onClick={() => setAiPreyCountAdj(opt.value)}
                      className={`rounded-xl border px-2 py-2 text-xs font-bold transition-colors ${
                        aiPreyCountAdj === opt.value
                          ? opt.activeCls
                          : 'border-slate-200 bg-slate-50 text-slate-600 hover:bg-slate-100'
                      }`}
                    >
                      {opt.label}
                    </button>
                  ))}
                </div>
              </div>

              {/* 5) AI 생성 Comment 입력 */}
              <div className="space-y-1.5">
                <div className="flex items-center justify-between text-xs">
                  <label htmlFor="aqua-ai-comment-input" className="font-bold text-slate-800">
                    AI 생성 Comment (요청 사항)
                  </label>
                  <span className="text-[11px] font-mono text-slate-400">
                    {aiCustomComment.length} / 240
                  </span>
                </div>
                <textarea
                  id="aqua-ai-comment-input"
                  data-testid="aqua-ai-comment-input"
                  rows={3}
                  maxLength={240}
                  value={aiCustomComment}
                  onChange={(e) => setAiCustomComment(e.target.value)}
                  placeholder="예: 큰 바위 방해물로 미로를 만들고, 먹이를 많이 배치해 코브라를 피해 사냥하는 느낌으로 만들어 주세요."
                  className="w-full rounded-xl border border-slate-300 bg-slate-50 px-3 py-2 text-xs text-slate-800 placeholder:text-slate-400 focus:border-indigo-500 focus:bg-white focus:outline-none focus:ring-2 focus:ring-indigo-200 resize-none"
                />
                <div className="flex flex-wrap items-center gap-1.5">
                  {[
                    '먹이를 많이 배치하고 큰 바위 미로로 구성해 주세요',
                    '코브라를 늘려 긴장감 있게 만들어 주세요',
                    '방해물을 줄이고 넓은 초원으로 가볍게 구성해 주세요',
                  ].map((preset) => (
                    <button
                      key={preset}
                      type="button"
                      onClick={() => setAiCustomComment(preset)}
                      className="rounded-full border border-slate-200 bg-slate-100 px-2.5 py-0.5 text-[10px] font-semibold text-slate-600 hover:bg-indigo-50 hover:border-indigo-200 hover:text-indigo-700 transition-colors"
                    >
                      + {preset}
                    </button>
                  ))}
                </div>
              </div>
            </div>

            <div className="flex items-center justify-between gap-2 pt-3 border-t border-slate-200">
              <button
                type="button"
                disabled={generatingAiStage}
                onClick={() => {
                  setAiEnemyCountAdj('normal');
                  setAiObsCountAdj('normal');
                  setAiObsSizeAdj('normal');
                  setAiPreyCountAdj('normal');
                  setAiCustomComment('');
                }}
                className="rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs font-semibold text-slate-600 hover:bg-slate-50 disabled:opacity-50"
              >
                기본값 초기화
              </button>

              <div className="flex items-center gap-2">
                <button
                  type="button"
                  disabled={generatingAiStage}
                  onClick={() => setShowAiConfigModal(false)}
                  data-testid="aqua-ai-cancel-btn"
                  className="rounded-xl border border-slate-300 bg-white px-4 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50"
                >
                  취소
                </button>
                <button
                  type="button"
                  disabled={generatingAiStage}
                  onClick={handleConfirmAiGenerate}
                  data-testid="aqua-ai-confirm-gen-btn"
                  className="inline-flex items-center gap-1.5 rounded-xl bg-indigo-600 px-4 py-2 text-xs font-bold text-white hover:bg-indigo-700 disabled:opacity-60 shadow-xs transition-colors"
                >
                  {generatingAiStage ? (
                    <Loader2 className="w-3.5 h-3.5 animate-spin" aria-hidden="true" />
                  ) : (
                    <Sparkles className="w-3.5 h-3.5" aria-hidden="true" />
                  )}
                  <span>{generatingAiStage ? 'AI 스테이지 생성 중...' : 'AI 스테이지 생성 · 시작'}</span>
                </button>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
