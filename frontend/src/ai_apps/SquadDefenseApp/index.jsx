import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  ArrowLeft,
  ArrowRight,
  Award,
  Bot,
  Crosshair,
  Flame,
  Info,
  Loader2,
  Play,
  RotateCcw,
  Shield,
  ShieldAlert,
  SlidersHorizontal,
  Sparkles,
  Users,
  X,
  Zap,
} from 'lucide-react';
import { callSquadDefense } from './api';
import {
  ALLY_SPRITE_URLS,
  ALLY_WALK_SHEETS,
  getMonsterSpriteUrl,
  loadSpriteImages,
  MONSTER_VARIANT_COUNTS,
  MONSTER_WALK_SHEETS,
  SPRITE_SVGS,
  TREASURE_CHEST_URL,
} from './sprites';

const ARENA_W = 640;
const ARENA_H = 760;
const CANVAS_DPR = 2; // 2x high-DPI internal backing store for razor-sharp rendering at 2x display scale
const HOMING_Y = ARENA_H * 0.9; // 90% down the arena: enemies gently curve toward allies
const ALLY_BASE_Y = ARENA_H * 0.935; // Bottom squad formation line
const BASE_FIRE_RATE = 4.8; // 2x faster base fire rate (4.8 shots/sec at 1.0x, up to 14.4 shots/sec at 3.0x)
const BASE_MONSTER_RADIUS = 20; // Base radius at defense=1; scales linearly up to 5x (100px) at defense>=100
const MAX_MONSTER_SCALE = 5.0;
const ALLY_SPRITE_H = 172; // Tall cell includes blazing upward muzzle flash & gunsmoke above large ~106px soldier body
const ALLY_SPRITE_W = 72;
const MAX_ALLIES = 20;
const MAX_FIRE_RATE_MULT = 3.0;
const MAX_DAMAGE_MULT = 10.0;
const BULLET_SPEED = 720;
const PLAYER_MOVE_SPEED = 155; // Smooth, precise movement so quick button clicks make fine aiming adjustments

function computeMonsterRadius(defense) {
  const d = Math.max(1, Number(defense) || 1);
  const scale = 1.0 + ((MAX_MONSTER_SCALE - 1.0) * Math.min(99, d - 1)) / 99.0;
  return Math.round(BASE_MONSTER_RADIUS * scale);
}

// Build compact triangular wedge rows (1, 2, 3, 4, 5, 6) so 1..20 allies pack tightly into a spearhead triangle
function buildTriangleRows(count) {
  const n = Math.max(0, Math.min(MAX_ALLIES, count));
  if (n === 0) return [];
  if (n === 1) return [1];
  if (n === 2) return [2];
  const rowCounts = [];
  let remaining = n;
  let cap = 1;
  while (remaining > 0) {
    const take = Math.min(cap, remaining);
    rowCounts.push(take);
    remaining -= take;
    cap += 1;
  }
  return rowCounts;
}

function getTriangleSpacing(count) {
  const n = Math.max(1, Math.min(MAX_ALLIES, count));
  const dx = n <= 6 ? 40 : n <= 12 ? 36 : 32;
  const dy = n <= 6 ? 30 : n <= 12 ? 27 : 24;
  return { dx, dy };
}

function computeAllyHalfSpan(count) {
  const rows = buildTriangleRows(count);
  if (rows.length === 0) return 18;
  const maxCols = Math.max(...rows);
  const { dx } = getTriangleSpacing(count);
  // Keep tight edge clearance so soldiers can easily line up & shoot monsters near the far left/right edges
  return Math.max(18, ((maxCols - 1) * dx) / 2 + 12);
}

// Arrange 1..20 allied soldiers tightly in a forward-pointing triangular formation (삼각대형)
function computeAllyPositions(centerX, count) {
  const rowCounts = buildTriangleRows(count);
  if (rowCounts.length === 0) return [];
  const { dx, dy } = getTriangleSpacing(count);
  const rows = rowCounts.length;
  const positions = [];

  let idx = 0;
  for (let row = 0; row < rows; row += 1) {
    const colsInRow = rowCounts[row];
    const rowWidth = (colsInRow - 1) * dx;
    // Row 0 is the spearhead tip (highest Y), final row anchors at ALLY_BASE_Y (2.5D painter's order!)
    const y = ALLY_BASE_Y - (rows - 1 - row) * dy;
    for (let col = 0; col < colsInRow; col += 1) {
      const x = centerX - rowWidth / 2 + col * dx;
      positions.push({ x, y, index: idx });
      idx += 1;
    }
  }
  return positions;
}

export default function SquadDefenseApp({ service }) {
  const slug = service.slug;
  const canvasRef = useRef(null);
  const spritesRef = useRef(null);
  const bgLoopCanvasRef = useRef(null);

  const [loadingInit, setLoadingInit] = useState(true);
  const [errorMsg, setErrorMsg] = useState('');
  const [providerInfo, setProviderInfo] = useState({ provider: 'openai', model: '' });
  const [weaponsCatalog, setWeaponsCatalog] = useState({});
  const [monsterTiers, setMonsterTiers] = useState([]);
  const [recentRuns, setRecentRuns] = useState([]);

  const [stage, setStage] = useState(null);
  const initialStageRef = useRef(null);
  const [generatingAiStage, setGeneratingAiStage] = useState(false);
  const [pendingAiStage, setPendingAiStage] = useState(null);
  const [aiNoteBanner, setAiNoteBanner] = useState('');
  const [showGameInfo, setShowGameInfo] = useState(false);
  const showGameInfoRef = useRef(false);

  const [showAiConfigModal, setShowAiConfigModal] = useState(false);
  const showAiConfigModalRef = useRef(false);
  const [aiModalClearedFlag, setAiModalClearedFlag] = useState(true);
  const [aiEnemyCountAdj, setAiEnemyCountAdj] = useState('normal'); // 'decrease' | 'normal' | 'increase'
  const [aiEnemyLevelAdj, setAiEnemyLevelAdj] = useState('normal'); // 'decrease' | 'normal' | 'increase'
  const [aiItemAdj, setAiItemAdj] = useState('normal'); // 'normal' | 'increase' | 'boost'
  const [aiCustomComment, setAiCustomComment] = useState('');

  useEffect(() => {
    showGameInfoRef.current = showGameInfo;
  }, [showGameInfo]);

  useEffect(() => {
    showAiConfigModalRef.current = showAiConfigModal;
  }, [showAiConfigModal]);

  useEffect(() => {
    if (!showGameInfo && !showAiConfigModal) return undefined;
    const onEsc = (e) => {
      if (e.key === 'Escape') {
        if (showAiConfigModal) setShowAiConfigModal(false);
        else if (showGameInfo) setShowGameInfo(false);
      }
    };
    window.addEventListener('keydown', onEsc);
    return () => window.removeEventListener('keydown', onEsc);
  }, [showGameInfo, showAiConfigModal]);

  const openAiConfigModal = useCallback((clearedFlag = true) => {
    simRef.current.moveDir = 0;
    simRef.current.pointerTargetX = null;
    setAiModalClearedFlag(Boolean(clearedFlag));
    setShowAiConfigModal(true);
  }, []);

  // React HUD snapshot synced from 60fps simulation ref
  const [hud, setHud] = useState({
    status: 'ready', // 'ready' | 'playing' | 'cleared' | 'gameover'
    squadCount: 1,
    weaponId: 'rifleman',
    weaponName: '총병 (소총)',
    fireRateMult: 1.0,
    damageMult: 1.0,
    killed: 0,
    escaped: 0,
    totalEnemies: 18,
    activeMonsters: 0,
    survivedRatio: 0,
    lastEventText: '',
  });

  const simRef = useRef({
    status: 'idle',
    stage: null,
    weaponsById: {},
    elapsed: 0,
    bgScrollY: 0,
    squadX: ARENA_W / 2,
    squadCount: 1,
    weaponId: 'rifleman',
    bonusFireRate: 0,
    bonusDamage: 0,
    fireCooldown: 0,
    moveDir: 0, // -1 left, 0 none, +1 right
    moveHoldTime: 0,
    pointerTargetX: null,
    allyWalkClock: 0,
    allyMoving: false,
    allyFacing: 1,
    allyRecoil: 0,
    spawnedEnemyIdx: 0,
    spawnedObsIdx: 0,
    spawnedItemIdx: 0,
    monsters: [],
    obstacles: [],
    items: [],
    bullets: [],
    impacts: [],
    particles: [],
    floatTexts: [],
    killed: 0,
    escaped: 0,
    lastEventText: '',
  });

  const getEffectiveStats = (s) => {
    const w = s.weaponsById[s.weaponId] || {
      id: 'rifleman',
      name: '총병 (소총)',
      unit_class: '총병',
      ally_sprite: 'ally_rifleman',
      projectile: 'bullet',
      fire_rate_mult: 1.0,
      damage_mult: 1.0,
      bullet_color: '#fde047',
      bullet_radius: 3.8,
    };
    const fireRateMult = Math.min(
      MAX_FIRE_RATE_MULT,
      Math.max(1.0, Number(w.fire_rate_mult || 1.0) + s.bonusFireRate)
    );
    const damageMult = Math.min(
      MAX_DAMAGE_MULT,
      Math.max(1.0, Number(w.damage_mult || 1.0) + s.bonusDamage)
    );
    return { weapon: w, fireRateMult, damageMult };
  };

  const syncHudFromSim = useCallback(() => {
    const s = simRef.current;
    const { weapon, fireRateMult, damageMult } = getEffectiveStats(s);
    const total = s.stage?.total_enemies || s.stage?.enemies?.length || 1;
    setHud({
      status: s.status,
      squadCount: s.squadCount,
      weaponId: weapon.id,
      weaponName: weapon.name,
      fireRateMult: Number(fireRateMult.toFixed(2)),
      damageMult: Number(damageMult.toFixed(2)),
      killed: s.killed,
      escaped: s.escaped,
      totalEnemies: total,
      activeMonsters: s.monsters.length,
      survivedRatio: s.escaped / total,
      lastEventText: s.lastEventText,
    });
  }, []);

  const loadStageIntoSim = useCallback(
    (nextStage, { weaponsMapOverride = null, autoPlay = true } = {}) => {
      if (!nextStage) return;
      const prev = simRef.current;
      const weaponsById = weaponsMapOverride || prev.weaponsById;
      // Every new/restarted Stage always resets squad count (1) and gun/weapon stats to baseline (총병)
      simRef.current = {
        status: autoPlay ? 'playing' : 'ready',
        stage: nextStage,
        weaponsById,
        elapsed: 0,
        bgScrollY: 0,
        squadX: ARENA_W / 2,
        squadCount: 1,
        weaponId: 'rifleman',
        bonusFireRate: 0,
        bonusDamage: 0,
        fireCooldown: 0.1,
        moveDir: 0,
        moveHoldTime: 0,
        pointerTargetX: null,
        allyWalkClock: 0,
        allyMoving: false,
        allyFacing: 1,
        allyRecoil: 0,
        spawnedEnemyIdx: 0,
        spawnedObsIdx: 0,
        spawnedItemIdx: 0,
        monsters: [],
        obstacles: [],
        items: [],
        bullets: [],
        impacts: [],
        particles: [],
        floatTexts: [],
        killed: 0,
        escaped: 0,
        lastEventText: '',
      };
      setStage(nextStage);
      setPendingAiStage(null);
      if (nextStage.ai_note) {
        setAiNoteBanner(nextStage.ai_note);
      }
      syncHudFromSim();
    },
    [syncHudFromSim]
  );

  const handleStartGame = useCallback(() => {
    const s = simRef.current;
    if (!s.stage) return;
    s.status = 'playing';
    s.moveDir = 0;
    s.pointerTargetX = null;
    syncHudFromSim();
  }, [syncHudFromSim]);

  const handleReturnToStart = useCallback(() => {
    const baseStage = initialStageRef.current || stage;
    if (!baseStage) return;
    loadStageIntoSim(baseStage, { autoPlay: false });
  }, [stage, loadStageIntoSim]);

  const handleRequestAiNextStage = useCallback(
    async ({
      cleared,
      loadImmediately = false,
      enemyCountAdj = 'normal',
      enemyLevelAdj = 'normal',
      itemAdj = 'normal',
      customComment = '',
    } = {}) => {
      const s = simRef.current;
      if (!s.stage) return false;
      const { weapon, fireRateMult, damageMult } = getEffectiveStats(s);
      setGeneratingAiStage(true);
      setErrorMsg('');
      try {
        const res = await callSquadDefense(slug, 'generate_next_stage', {
          current_stage_number: s.stage.stage_number,
          stage_title: s.stage.title,
          source: s.stage.source || 'preset',
          cleared,
          total_enemies: s.stage.total_enemies || s.stage.enemies?.length || 1,
          killed_enemies: s.killed,
          escaped_enemies: s.escaped,
          squad_remaining: s.squadCount,
          weapon_id: weapon.id,
          fire_rate_mult: fireRateMult,
          damage_mult: damageMult,
          enemy_count_adj: enemyCountAdj,
          enemy_level_adj: enemyLevelAdj,
          item_adj: itemAdj,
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
            loadStageIntoSim(res.stage);
          } else {
            setPendingAiStage(res.stage);
            if (res.stage.ai_note) {
              setAiNoteBanner(res.stage.ai_note);
            }
          }
          return true;
        }
        return false;
      } catch (err) {
        setErrorMsg(err.response?.data?.detail || 'AI 다음 스테이지 구성 중 오류가 발생했습니다.');
        return false;
      } finally {
        setGeneratingAiStage(false);
      }
    },
    [slug, providerInfo, loadStageIntoSim]
  );

  const handleConfirmAiGenerate = useCallback(async () => {
    const ok = await handleRequestAiNextStage({
      cleared: aiModalClearedFlag,
      loadImmediately: true,
      enemyCountAdj: aiEnemyCountAdj,
      enemyLevelAdj: aiEnemyLevelAdj,
      itemAdj: aiItemAdj,
      customComment: aiCustomComment,
    });
    if (ok) {
      setShowAiConfigModal(false);
    }
  }, [
    handleRequestAiNextStage,
    aiModalClearedFlag,
    aiEnemyCountAdj,
    aiEnemyLevelAdj,
    aiItemAdj,
    aiCustomComment,
  ]);

  // Initialize sprites + fetch Stage 1 & catalog
  useEffect(() => {
    spritesRef.current = loadSpriteImages();
    let active = true;
    setLoadingInit(true);
    callSquadDefense(slug, 'init')
      .then((res) => {
        if (!active) return;
        const wMap = {};
        (res?.weapons || []).forEach((w) => {
          wMap[w.id] = w;
        });
        setWeaponsCatalog(wMap);
        setMonsterTiers(res?.monster_tiers || []);
        setRecentRuns(res?.recent_runs || []);
        setProviderInfo({
          provider: res?.provider || 'openai',
          model: res?.model || '',
        });
        if (res?.initial_stage) {
          initialStageRef.current = res.initial_stage;
          loadStageIntoSim(res.initial_stage, {
            weaponsMapOverride: wMap,
            autoPlay: false,
          });
        }
      })
      .catch((err) => {
        if (active) {
          setErrorMsg(err.response?.data?.detail || '전투 게임 데이터를 불러오지 못했습니다.');
        }
      })
      .finally(() => {
        if (active) setLoadingInit(false);
      });

    return () => {
      active = false;
    };
  }, [slug, loadStageIntoSim]);

  // Listen for Header Model 설정 updates
  useEffect(() => {
    const onSettingsUpdated = () => {
      callSquadDefense(slug, 'init')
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

  // Keyboard controls (Left/Right & A/D only!)
  useEffect(() => {
    const onKeyDown = (e) => {
      const tag = (e.target?.tagName || '').toLowerCase();
      if (tag === 'input' || tag === 'textarea' || tag === 'select') return;
      if (simRef.current.status !== 'playing') return;
      if (e.key === 'ArrowLeft' || e.key === 'a' || e.key === 'A') {
        e.preventDefault();
        simRef.current.pointerTargetX = null;
        simRef.current.moveDir = -1;
      } else if (e.key === 'ArrowRight' || e.key === 'd' || e.key === 'D') {
        e.preventDefault();
        simRef.current.pointerTargetX = null;
        simRef.current.moveDir = 1;
      }
    };
    const onKeyUp = (e) => {
      if (
        (e.key === 'ArrowLeft' || e.key === 'a' || e.key === 'A') &&
        simRef.current.moveDir === -1
      ) {
        simRef.current.moveDir = 0;
      } else if (
        (e.key === 'ArrowRight' || e.key === 'd' || e.key === 'D') &&
        simRef.current.moveDir === 1
      ) {
        simRef.current.moveDir = 0;
      }
    };
    window.addEventListener('keydown', onKeyDown);
    window.addEventListener('keyup', onKeyUp);
    return () => {
      window.removeEventListener('keydown', onKeyDown);
      window.removeEventListener('keyup', onKeyUp);
    };
  }, []);

  // 60 FPS Battle Simulation & Canvas Renderer
  useEffect(() => {
    let rafId = 0;
    let lastTs = performance.now();
    let hudSyncAccum = 0;

    const addParticles = (s, x, y, color, count = 8) => {
      for (let i = 0; i < count; i += 1) {
        const ang = (Math.PI * 2 * i) / count + Math.random() * 0.5;
        const spd = 45 + Math.random() * 95;
        s.particles.push({
          x,
          y,
          vx: Math.cos(ang) * spd,
          vy: Math.sin(ang) * spd,
          life: 0.35 + Math.random() * 0.25,
          maxLife: 0.6,
          color,
          r: 2.5 + Math.random() * 2.5,
        });
      }
    };

    const addImpact = (s, x, y, kind = 'bullet', scale = 1.0) => {
      if (s.impacts.length >= 48) s.impacts.shift();
      const maxLife =
        kind === 'cannonball' || kind === 'kill'
          ? 0.42
          : kind === 'plasma' || kind === 'heavy_shell'
          ? 0.34
          : 0.24;
      s.impacts.push({
        x,
        y,
        kind,
        scale,
        rotation: Math.random() * Math.PI * 2,
        life: maxLife,
        maxLife,
      });
    };

    const addFloatText = (s, x, y, text, color = '#fef08a', opts = {}) => {
      if (s.floatTexts.length >= 36) s.floatTexts.shift();
      s.floatTexts.push({
        x: x + (Math.random() - 0.5) * 14,
        y,
        text,
        color,
        isCrit: Boolean(opts.isCrit),
        fontSize: opts.fontSize || 14,
        life: opts.life || 0.75,
        maxLife: opts.life || 0.75,
      });
    };

    const finishStage = (s, cleared) => {
      s.status = cleared ? 'cleared' : 'gameover';
      s.moveDir = 0;
      s.pointerTargetX = null;
      syncHudFromSim();
      handleRequestAiNextStage({ cleared, loadImmediately: false });
    };

    const stepSimulation = (dt) => {
      const s = simRef.current;
      if (
        s.status !== 'playing' ||
        !s.stage ||
        showGameInfoRef.current ||
        showAiConfigModalRef.current
      ) {
        return;
      }

      // Immediate Stage End guard if all allies are dead
      if (s.squadCount <= 0) {
        finishStage(s, false);
        return;
      }

      const st = s.stage;
      const scrollSpeed = st.scroll_speed || 42;
      const { weapon, fireRateMult, damageMult } = getEffectiveStats(s);

      s.elapsed += dt;
      s.bgScrollY = (s.bgScrollY || 0) + scrollSpeed * dt;

      // 1) Horizontal-only allied squad movement with fine-aim ramp on button/key taps & full edge reachability
      const prevSquadX = s.squadX;
      const halfSpan = computeAllyHalfSpan(s.squadCount);
      if (s.pointerTargetX !== null) {
        s.moveHoldTime = 0;
        const diff = s.pointerTargetX - s.squadX;
        const maxStep = PLAYER_MOVE_SPEED * 1.65 * dt;
        if (Math.abs(diff) <= maxStep) {
          s.squadX = s.pointerTargetX;
        } else {
          s.squadX += Math.sign(diff) * maxStep;
        }
      } else if (s.moveDir !== 0) {
        s.moveHoldTime = Math.min(0.22, (s.moveHoldTime || 0) + dt);
        // Quick click/tap starts at 45% speed (~70px/s -> fine ~10px nudge), ramping smoothly to 100% when held
        const ramp = 0.45 + 0.55 * (s.moveHoldTime / 0.22);
        s.squadX += s.moveDir * PLAYER_MOVE_SPEED * ramp * dt;
      } else {
        s.moveHoldTime = 0;
      }
      s.squadX = Math.max(halfSpan + 4, Math.min(ARENA_W - halfSpan - 4, s.squadX));

      // Advance ally walk-cycle animation & facing direction whenever squad moves horizontally!
      const moveDx = s.squadX - prevSquadX;
      if (Math.abs(moveDx) > 0.12) {
        s.allyMoving = true;
        s.allyFacing = moveDx < 0 ? -1 : 1;
        const speedNorm = Math.max(0.85, Math.abs(moveDx) / Math.max(0.001, dt) / 260);
        s.allyWalkClock = (s.allyWalkClock || 0) + dt * speedNorm;
      } else {
        s.allyMoving = false;
      }
      s.allyRecoil = Math.max(0, (s.allyRecoil || 0) - dt * 8.5);

      const allyPositions = computeAllyPositions(s.squadX, s.squadCount);

      // 2) Spawn scheduled monsters, obstacles, and items
      const enemyList = st.enemies || [];
      while (
        s.spawnedEnemyIdx < enemyList.length &&
        enemyList[s.spawnedEnemyIdx].spawn_time <= s.elapsed
      ) {
        const def = enemyList[s.spawnedEnemyIdx];
        const radius = def.radius || computeMonsterRadius(def.max_defense || def.defense);
        const clampedX = Math.max(radius + 6, Math.min(ARENA_W - radius - 6, def.x_ratio * ARENA_W));
        const variantCount = MONSTER_VARIANT_COUNTS[def.tier] || 1;
        const variant = (s.spawnedEnemyIdx % variantCount) + 1;
        s.monsters.push({
          ...def,
          radius,
          variant,
          animPhase: (s.spawnedEnemyIdx * 0.67) % 10,
          walkClock: 0,
          facing: 1,
          x: clampedX,
          y: -radius,
          hitFlash: 0,
          contactCooldown: 0,
        });
        s.spawnedEnemyIdx += 1;
      }

      const obsList = st.obstacles || [];
      while (
        s.spawnedObsIdx < obsList.length &&
        obsList[s.spawnedObsIdx].spawn_time <= s.elapsed
      ) {
        const def = obsList[s.spawnedObsIdx];
        const w = def.width || (def.radius || 20) * 2;
        const h = def.height || (def.radius || 20) * 2;
        const clampedX = Math.max(w / 2 + 6, Math.min(ARENA_W - w / 2 - 6, def.x_ratio * ARENA_W));
        const destructible = def.destructible !== undefined ? Boolean(def.destructible) : def.type !== 'puddle';
        const maxHp = destructible ? Math.max(4, Number(def.max_hp || def.hp || 12)) : 0;
        const obsVariant =
          def.type === 'rock'
            ? Math.min(3, Math.max(1, def.span || (s.spawnedObsIdx % 3) + 1))
            : (s.spawnedObsIdx % 3) + 1;
        s.obstacles.push({
          ...def,
          width: w,
          height: h,
          span: def.span || 1,
          variant: obsVariant,
          destructible,
          hp: maxHp,
          max_hp: maxHp,
          hitFlash: 0,
          x: clampedX,
          y: -(h / 2 + 4),
          triggered: false,
          contactCooldown: 0,
        });
        s.spawnedObsIdx += 1;
      }

      const itemList = st.items || [];
      while (
        s.spawnedItemIdx < itemList.length &&
        itemList[s.spawnedItemIdx].spawn_time <= s.elapsed
      ) {
        const def = itemList[s.spawnedItemIdx];
        const isAllySub = def.type === 'ally_sub';
        const isAllyAdd = def.type === 'ally_add';
        const initDelta = isAllySub
          ? -Math.abs(def.value || 1)
          : isAllyAdd
          ? Math.abs(def.value || 1)
          : 0;
        const defaultChestDef =
          def.type === 'weapon'
            ? def.weapon_id === 'artillery'
              ? 26
              : def.weapon_id === 'heavy'
              ? 18
              : 10
            : def.type === 'damage_up'
            ? 8
            : def.type === 'fire_rate_up'
            ? 6
            : 0;
        const maxDef =
          isAllySub || isAllyAdd
            ? 0
            : Math.max(1, Number(def.max_defense ?? def.defense ?? defaultChestDef));
        s.items.push({
          ...def,
          x: def.x_ratio * ARENA_W,
          y: -20,
          radius: 16,
          defense: maxDef,
          max_defense: maxDef,
          allyDelta: initDelta,
          hitFlash: 0,
          collected: false,
        });
        s.spawnedItemIdx += 1;
      }

      // 3) Auto-fire bullets from EVERY living ally in the squad!
      s.fireCooldown -= dt;
      if (s.fireCooldown <= 0 && allyPositions.length > 0) {
        s.fireCooldown = 1 / (BASE_FIRE_RATE * fireRateMult);
        s.allyRecoil = 1.0;
        for (let i = 0; i < allyPositions.length; i += 1) {
          const ap = allyPositions[i];
          const proj = weapon.projectile || 'bullet';
          const facingSign = s.allyFacing === -1 ? -1 : 1;
          const muzzleX = ap.x + facingSign * 5;
          s.bullets.push({
            x: muzzleX,
            y: ap.y - 54,
            vy: -BULLET_SPEED,
            damage: damageMult,
            projectile: proj,
            color: weapon.bullet_color || '#fde047',
            radius: weapon.bullet_radius || 3.8,
          });
        }
      }

      // 4) Move bullets & resolve hits on rock obstacles and monsters
      const aliveBullets = [];
      for (let i = 0; i < s.bullets.length; i += 1) {
        const b = s.bullets[i];
        b.y += b.vy * dt;
        if (b.y < -12) continue;

        let consumed = false;

        // Destructible obstacles (rocks, logs, traps — everything except water puddles!) take bullet damage & shatter!
        for (let oi = 0; oi < s.obstacles.length; oi += 1) {
          const o = s.obstacles[oi];
          if (!o.destructible || o.triggered || o.hp <= 0) continue;
          const halfW = (o.width || o.radius * 2) / 2;
          const halfH = (o.height || o.radius * 2) / 2;
          if (Math.abs(b.x - o.x) <= halfW + b.radius && Math.abs(b.y - o.y) <= halfH + b.radius) {
            const dmgVal = Math.max(1, Math.round(b.damage));
            o.hp = Math.max(0, o.hp - b.damage);
            o.hitFlash = 0.08;
            const proj = b.projectile || 'bullet';
            const impactKind =
              proj === 'heavy_gatling' || proj === 'cannonball'
                ? 'cannonball'
                : proj === 'rapid_bullet'
                ? 'plasma'
                : 'bullet';
            const debrisColor =
              o.type === 'log' ? '#d97706' : o.type === 'trap' ? '#fb7185' : '#cbd5e1';
            addImpact(s, b.x, b.y, impactKind, 0.85);
            if (o.hp <= 0) {
              o.triggered = true;
              addImpact(s, o.x, o.y, 'kill', Math.min(1.5, Math.max(0.85, Math.max(halfW, halfH) / 34)));
              addParticles(s, o.x, o.y, debrisColor, 14);
              addFloatText(s, o.x, o.y - halfH * 0.4, `${o.name} 파괴!`, '#fef08a', {
                isCrit: true,
                fontSize: 13,
                life: 0.72,
              });
            } else {
              addParticles(s, b.x, b.y, debrisColor, 5);
              if (s.floatTexts.length < 18) {
                addFloatText(s, b.x, b.y - 6, `-${dmgVal}`, '#e2e8f0', {
                  fontSize: 11,
                  life: 0.48,
                });
              }
            }
            consumed = true;
            break;
          }
        }
        if (consumed) continue;

        // Shootable Treasure Chests:
        // - weapon / fire_rate_up / damage_up: reduce chest defense; when defense reaches 0 -> immediately auto-apply!
        // - ally_sub (originally negative): each hit increases allyDelta by +1 (-10 -> -9 -> ... -> 0 -> +1 -> +2 ...), applied ONLY on direct contact!
        // - ally_add (originally positive): shooting has NO effect (bullets pass cleanly through)!
        for (let ii = 0; ii < s.items.length; ii += 1) {
          const it = s.items[ii];
          if (it.collected || it.type === 'ally_add') continue;
          const dx = b.x - it.x;
          const dy = b.y - it.y;
          if (dx * dx + dy * dy <= (it.radius + b.radius + 3) ** 2) {
            it.hitFlash = 0.08;
            consumed = true;
            if (it.type === 'ally_sub') {
              it.allyDelta = Math.min(10, (it.allyDelta ?? -1) + 1);
              it.label =
                it.allyDelta > 0
                  ? `+${it.allyDelta} 아군`
                  : it.allyDelta === 0
                  ? '0 아군'
                  : `${it.allyDelta} 아군`;
              addImpact(s, b.x, b.y, 'bullet', 0.72);
              addParticles(s, b.x, b.y, it.allyDelta >= 0 ? '#6ee7b7' : '#fde047', 4);
              addFloatText(s, it.x, it.y - 16, it.label, it.allyDelta > 0 ? '#6ee7b7' : '#fef08a', {
                fontSize: 11,
                life: 0.45,
              });
            } else if (it.defense > 0) {
              const dmgVal = Math.max(1, Math.round(b.damage));
              it.defense = Math.max(0, it.defense - b.damage);
              addImpact(s, b.x, b.y, 'bullet', 0.75);
              addParticles(s, b.x, b.y, '#fde047', 4);
              if (it.defense <= 0) {
                it.collected = true;
                addImpact(s, it.x, it.y, 'kill', 1.0);
                if (it.type === 'weapon') {
                  s.weaponId = it.weapon_id || 'light';
                  const wName = s.weaponsById[s.weaponId]?.name || it.label;
                  s.lastEventText = `보물 상자 개봉! 병종 진화: ${wName}`;
                  addFloatText(s, it.x, it.y - 14, `${wName}!`, '#fde047', {
                    isCrit: true,
                    fontSize: 15,
                    life: 0.85,
                  });
                  addParticles(s, it.x, it.y, '#c084fc', 14);
                } else if (it.type === 'fire_rate_up') {
                  s.bonusFireRate = Math.min(MAX_FIRE_RATE_MULT, s.bonusFireRate + (it.value || 0.35));
                  s.lastEventText = `보물 상자 개봉! 발사 속도 강화 (${getEffectiveStats(s).fireRateMult.toFixed(2)}× / 3.0×)`;
                  addFloatText(s, it.x, it.y - 14, it.label, '#7dd3fc', {
                    isCrit: true,
                    fontSize: 14,
                    life: 0.8,
                  });
                  addParticles(s, it.x, it.y, '#38bdf8', 12);
                } else if (it.type === 'damage_up') {
                  s.bonusDamage = Math.min(MAX_DAMAGE_MULT, s.bonusDamage + (it.value || 1.0));
                  s.lastEventText = `보물 상자 개봉! 화력 강화 (${getEffectiveStats(s).damageMult.toFixed(2)}× / 10.0×)`;
                  addFloatText(s, it.x, it.y - 14, it.label, '#fdba74', {
                    isCrit: true,
                    fontSize: 14,
                    life: 0.8,
                  });
                  addParticles(s, it.x, it.y, '#fb923c', 12);
                }
                syncHudFromSim();
              } else if (s.floatTexts.length < 18) {
                addFloatText(s, b.x, b.y - 6, `-${dmgVal}`, '#fef08a', {
                  fontSize: 10,
                  life: 0.42,
                });
              }
            }
            break;
          }
        }
        if (consumed) continue;

        // Hit monsters -> reduce defense + show weapon-matched impact starburst & damage popup!
        for (let mi = 0; mi < s.monsters.length; mi += 1) {
          const m = s.monsters[mi];
          if (m.defense <= 0) continue;
          const dx = b.x - m.x;
          const dy = b.y - m.y;
          if (dx * dx + dy * dy <= (m.radius + b.radius) ** 2) {
            const dmgVal = Math.max(1, Math.round(b.damage));
            m.defense = Math.max(0, m.defense - b.damage);
            m.hitFlash = 0.09;
            consumed = true;
            const proj = b.projectile || 'bullet';
            const impactKind =
              proj === 'heavy_gatling'
                ? 'cannonball'
                : proj === 'rapid_bullet'
                ? 'plasma'
                : proj;
            const isBigHit = proj === 'heavy_gatling' || proj === 'cannonball' || proj === 'plasma' || dmgVal >= 5;
            addImpact(s, b.x, b.y, impactKind, isBigHit ? 1.15 : 0.95);
            if (m.defense <= 0) {
              s.killed += 1;
              addImpact(s, m.x, m.y, 'kill', Math.min(2.0, Math.max(1.0, m.radius / 26)));
              addParticles(s, m.x, m.y, '#fb923c', 16);
              addFloatText(
                s,
                m.x,
                m.y - m.radius * 0.4,
                `-${dmgVal} CRIT!`,
                '#fde047',
                { isCrit: true, fontSize: 16, life: 0.85 }
              );
            } else {
              addParticles(
                s,
                b.x,
                b.y,
                proj === 'plasma' ? '#a855f7' : proj === 'cannonball' ? '#f97316' : b.color,
                isBigHit ? 7 : 4
              );
              // Show crisp floating damage numbers (always for big weapons, throttled slightly for rapid swarms)
              if (isBigHit || s.floatTexts.length < 18) {
                addFloatText(
                  s,
                  b.x,
                  b.y - 8,
                  isBigHit ? `-${dmgVal}!` : `-${dmgVal}`,
                  isBigHit ? '#fb923c' : '#fef08a',
                  { isCrit: isBigHit, fontSize: isBigHit ? 15 : 12, life: 0.58 }
                );
              }
            }
            break;
          }
        }
        if (!consumed) aliveBullets.push(b);
      }
      s.bullets = aliveBullets;

      // 5) Move monsters: uniform descent; past 90% Y smoothly steer toward allies at similar speed!
      const survivingMonsters = [];
      for (let i = 0; i < s.monsters.length; i += 1) {
        const m = s.monsters[i];
        if (m.defense <= 0) continue;
        m.hitFlash = Math.max(0, m.hitFlash - dt);
        m.contactCooldown = Math.max(0, m.contactCooldown - dt);

        if (m.y >= HOMING_Y) {
          // Gently & slowly curve toward allied squad (slower than descent speed, no sudden dash)
          const homingSpeed = scrollSpeed * 0.58;
          const dx = s.squadX - m.x;
          const dy = Math.max(24, ALLY_BASE_Y + 30 - m.y);
          const dist = Math.hypot(dx, dy) || 1;
          const targetVx = Math.max(
            -scrollSpeed * 0.42,
            Math.min(scrollSpeed * 0.42, (dx / dist) * homingSpeed)
          );
          // Smoothly ease horizontal velocity so the turn feels natural and gradual
          const curVx = m.vx || 0;
          const nextVx = curVx + (targetVx - curVx) * Math.min(1, dt * 3.5);
          m.vx = nextVx;
          const vy = Math.max(scrollSpeed * 0.38, Math.min(scrollSpeed * 0.55, (dy / dist) * homingSpeed));
          m.x = Math.max(m.radius + 4, Math.min(ARENA_W - m.radius - 4, m.x + nextVx * dt));
          m.y += vy * dt;
          m.homing = true;
          if (Math.abs(nextVx) > 6) m.facing = nextVx < 0 ? -1 : 1;
          const stepSpeed = Math.hypot(nextVx, vy);
          m.walkClock = (m.walkClock || 0) + dt * Math.max(0.65, stepSpeed / 44);
        } else {
          m.vx = 0;
          m.y += scrollSpeed * dt;
          m.homing = false;
          m.walkClock = (m.walkClock || 0) + dt * Math.max(0.75, scrollSpeed / 44);
        }

        // Check collision with any individual ally soldier: enemy defense -1, ally dies!
        if (m.contactCooldown <= 0 && allyPositions.length > 0) {
          let hitAlly = null;
          for (let ai = 0; ai < allyPositions.length; ai += 1) {
            const ap = allyPositions[ai];
            const distSq = (m.x - ap.x) ** 2 + (m.y - ap.y) ** 2;
            if (distSq <= (m.radius * 0.85 + 16) ** 2) {
              hitAlly = ap;
              break;
            }
          }
          if (hitAlly) {
            m.defense = Math.max(0, m.defense - 1);
            m.contactCooldown = 0.14;
            m.hitFlash = 0.12;
            s.squadCount = Math.max(0, s.squadCount - 1);
            s.lastEventText = `${m.name}과 충돌! 아군 -1 · 적 방어력 -1`;
            addParticles(s, hitAlly.x, hitAlly.y, '#ef4444', 10);
            addFloatText(s, hitAlly.x, hitAlly.y - 16, '아군 -1', '#fca5a5');
            if (m.defense <= 0) {
              s.killed += 1;
              addParticles(s, m.x, m.y, '#fb7185', 12);
              if (s.squadCount <= 0) {
                s.monsters = survivingMonsters.concat(s.monsters.slice(i + 1));
                finishStage(s, false);
                return;
              }
              continue;
            }
            if (s.squadCount <= 0) {
              survivingMonsters.push(m);
              s.monsters = survivingMonsters.concat(s.monsters.slice(i + 1));
              finishStage(s, false);
              return;
            }
          }
        }

        if (m.y - m.radius > ARENA_H + 12) {
          s.escaped += 1;
        } else {
          survivingMonsters.push(m);
        }
      }
      s.monsters = survivingMonsters;

      // 6) Move obstacles: SAME vertical speed, NEVER change X even past 90%!
      const survivingObstacles = [];
      for (let i = 0; i < s.obstacles.length; i += 1) {
        const o = s.obstacles[i];
        if (o.triggered) continue;
        o.y += scrollSpeed * dt;
        o.hitFlash = Math.max(0, (o.hitFlash || 0) - dt);
        o.contactCooldown = Math.max(0, (o.contactCooldown || 0) - dt);

        // Check collision with any ally using obstacle width x height footprint (wide logs & puddles!)
        if (o.contactCooldown <= 0 && allyPositions.length > 0) {
          const halfW = (o.width || o.radius * 2) / 2;
          const halfH = (o.height || o.radius * 2) / 2;
          let hitAlly = null;
          for (let ai = 0; ai < allyPositions.length; ai += 1) {
            const ap = allyPositions[ai];
            if (Math.abs(o.x - ap.x) <= halfW + 8 && Math.abs(o.y - ap.y) <= halfH + 10) {
              hitAlly = ap;
              break;
            }
          }
          if (hitAlly) {
            // Wide continuous logs & puddles persist with cooldown so players must steer around them
            if ((o.span || 1) >= 2 && (o.type === 'log' || o.type === 'puddle')) {
              o.contactCooldown = 0.24;
            } else {
              o.triggered = true;
            }
            s.squadCount = Math.max(0, s.squadCount - 1);
            s.lastEventText = `${o.name} 장애물 충돌! 아군 -1`;
            const burstColor = o.type === 'puddle' ? '#38bdf8' : '#fbbf24';
            addParticles(s, hitAlly.x, hitAlly.y, burstColor, 10);
            addFloatText(s, hitAlly.x, hitAlly.y - 16, `${o.name} -1`, burstColor);
            if (s.squadCount <= 0) {
              finishStage(s, false);
              return;
            }
            if (o.triggered) continue;
          }
        }

        const halfH = (o.height || o.radius * 2) / 2;
        if (o.y - halfH <= ARENA_H + 24) {
          survivingObstacles.push(o);
        }
      }
      s.obstacles = survivingObstacles;

      // 7) Move treasure chest items: ally_add & ally_sub apply ONLY on direct ally contact!
      // (weapon / fire_rate_up / damage_up auto-apply immediately when their chest defense is shot down to 0)
      const survivingItems = [];
      for (let i = 0; i < s.items.length; i += 1) {
        const it = s.items[i];
        if (it.collected) continue;
        it.y += scrollSpeed * dt;
        it.hitFlash = Math.max(0, (it.hitFlash || 0) - dt);

        if (it.type === 'ally_add' || it.type === 'ally_sub') {
          let touched = false;
          for (let ai = 0; ai < allyPositions.length; ai += 1) {
            const ap = allyPositions[ai];
            const distSq = (it.x - ap.x) ** 2 + (it.y - ap.y) ** 2;
            if (distSq <= (it.radius + 14) ** 2) {
              touched = true;
              break;
            }
          }

          if (touched) {
            it.collected = true;
            const delta =
              it.type === 'ally_sub'
                ? Number(it.allyDelta ?? -(it.value || 1))
                : Math.abs(Number(it.value || 1));

            if (delta > 0) {
              const before = s.squadCount;
              s.squadCount = Math.min(MAX_ALLIES, s.squadCount + delta);
              const gained = s.squadCount - before;
              s.lastEventText = `아군 +${gained} 합류! (현재 ${s.squadCount}/${MAX_ALLIES}명)`;
              addFloatText(s, it.x, it.y - 14, `+${delta} 아군!`, '#6ee7b7', { isCrit: true });
              addParticles(s, it.x, it.y, '#34d399', 12);
            } else if (delta === 0) {
              s.lastEventText = '함정 상자 중화! 아군 변동 없음';
              addFloatText(s, it.x, it.y - 14, '0 아군', '#e2e8f0');
              addParticles(s, it.x, it.y, '#cbd5e1', 8);
            } else {
              const loss = Math.abs(delta);
              s.squadCount = Math.max(0, s.squadCount - loss);
              s.lastEventText = `함정 상자 충돌! 아군 -${loss} (현재 ${s.squadCount}명)`;
              addFloatText(s, it.x, it.y - 14, `-${loss} 아군`, '#fda4af', { isCrit: true });
              addParticles(s, it.x, it.y, '#f43f5e', 12);
              if (s.squadCount <= 0) {
                finishStage(s, false);
                return;
              }
            }
            syncHudFromSim();
            continue;
          }
        }

        if (it.y - it.radius <= ARENA_H + 20) {
          survivingItems.push(it);
        }
      }
      s.items = survivingItems;

      // 8) Update impact starbursts, visual particles & floating feedback texts
      s.impacts = s.impacts
        .map((imp) => ({ ...imp, life: imp.life - dt }))
        .filter((imp) => imp.life > 0);
      s.particles = s.particles
        .map((p) => ({ ...p, x: p.x + p.vx * dt, y: p.y + p.vy * dt, life: p.life - dt }))
        .filter((p) => p.life > 0);
      s.floatTexts = s.floatTexts
        .map((ft) => ({ ...ft, y: ft.y - 42 * dt, life: ft.life - dt }))
        .filter((ft) => ft.life > 0);

      // 9) Stage End check: all allies dead OR all enemies spawned & none remaining on screen
      if (s.squadCount <= 0) {
        finishStage(s, false);
        return;
      }
      const totalEnemies = enemyList.length || 1;
      if (s.spawnedEnemyIdx >= totalEnemies && s.monsters.length === 0) {
        const survivedRatio = s.escaped / totalEnemies;
        const cleared = s.squadCount > 0 && (s.escaped === 0 || survivedRatio < 0.05);
        finishStage(s, cleared);
      }
    };

    const renderFrame = () => {
      const canvas = canvasRef.current;
      if (!canvas) return;
      const ctx = canvas.getContext('2d');
      if (!ctx) return;
      ctx.setTransform(CANVAS_DPR, 0, 0, CANVAS_DPR, 0, 0);
      const s = simRef.current;
      const sprites = spritesRef.current || {};

      // Seamlessly scrolling downward fantasy dirt road background (matched 1:1 to obstacle scrollSpeed!)
      const bgImg = sprites.battlefield_bg;
      if (bgImg && bgImg.complete && bgImg.naturalWidth > 0) {
        if (!bgLoopCanvasRef.current) {
          const loopCanvas = document.createElement('canvas');
          loopCanvas.width = ARENA_W * CANVAS_DPR;
          loopCanvas.height = ARENA_H * 2 * CANVAS_DPR;
          const lctx = loopCanvas.getContext('2d');
          if (lctx) {
            lctx.setTransform(CANVAS_DPR, 0, 0, CANVAS_DPR, 0, 0);
            // Top half: normal winding road (0 -> ARENA_H)
            lctx.drawImage(bgImg, 0, 0, ARENA_W, ARENA_H);
            // Bottom half: vertically mirrored road (ARENA_H -> ARENA_H*2) for 100% continuous seamless S-curve loop
            lctx.save();
            lctx.translate(0, ARENA_H * 2);
            lctx.scale(1, -1);
            lctx.drawImage(bgImg, 0, 0, ARENA_W, ARENA_H);
            lctx.restore();
            bgLoopCanvasRef.current = loopCanvas;
          }
        }
        const bgLoop = bgLoopCanvasRef.current;
        if (bgLoop) {
          const loopH = ARENA_H * 2;
          const offset = ((s.bgScrollY || 0) % loopH + loopH) % loopH;
          ctx.drawImage(bgLoop, 0, offset, ARENA_W, loopH);
          ctx.drawImage(bgLoop, 0, offset - loopH, ARENA_W, loopH);
        } else {
          ctx.drawImage(bgImg, 0, 0, ARENA_W, ARENA_H);
        }
      } else {
        const bgGrad = ctx.createLinearGradient(0, 0, 0, ARENA_H);
        bgGrad.addColorStop(0, '#5a6b38');
        bgGrad.addColorStop(0.22, '#8b7752');
        bgGrad.addColorStop(0.75, '#a88d61');
        bgGrad.addColorStop(1, '#6d5c40');
        ctx.fillStyle = bgGrad;
        ctx.fillRect(0, 0, ARENA_W, ARENA_H);
      }

      // Subtle Top Glowing Purple Monster Spawn Portal
      ctx.save();
      const portalGrad = ctx.createRadialGradient(ARENA_W * 0.34, 14, 4, ARENA_W * 0.34, 14, 52);
      portalGrad.addColorStop(0, 'rgba(245, 208, 254, 0.72)');
      portalGrad.addColorStop(0.45, 'rgba(147, 51, 234, 0.42)');
      portalGrad.addColorStop(1, 'rgba(59, 7, 100, 0)');
      ctx.fillStyle = portalGrad;
      ctx.beginPath();
      ctx.ellipse(ARENA_W * 0.34, 16, 56, 20, 0, 0, Math.PI * 2);
      ctx.fill();
      ctx.restore();

      const drawSprite = (key, x, y, size, fallbackColor) => {
        const img = sprites[key];
        if (img && img.complete && img.naturalWidth > 0) {
          ctx.drawImage(img, x - size / 2, y - size / 2, size, size);
        } else {
          ctx.fillStyle = fallbackColor;
          ctx.beginPath();
          ctx.arc(x, y, size / 2, 0, Math.PI * 2);
          ctx.fill();
        }
      };

      // Draw Obstacles (hand-painted PNG sprites for puddles, rocks, and logs + SVG trap, preserving aspect ratio!)
      s.obstacles.forEach((o) => {
        const w = o.width || o.radius * 2;
        const h = o.height || o.radius * 2;
        const obsImg = sprites[`obs_${o.type}_${o.variant || 1}`] || sprites[`obs_${o.type}`];
        let drawW = w * 1.12;
        let drawH = h * 1.12;

        if (obsImg && obsImg.complete && obsImg.naturalWidth > 0 && obsImg.naturalHeight > 0) {
          const natAspect = obsImg.naturalWidth / obsImg.naturalHeight;
          // Fit nicely around hitbox width while preserving natural hand-painted artwork aspect ratio
          drawW = Math.max(w * 1.1, h * natAspect * 1.05);
          drawH = drawW / natAspect;
          const maxH = Math.max(h * 1.65, 115);
          if (drawH > maxH) {
            drawH = maxH;
            drawW = drawH * natAspect;
          }
          ctx.save();
          if (o.hitFlash > 0) ctx.filter = 'brightness(1.75)';
          ctx.drawImage(obsImg, o.x - drawW / 2, o.y - drawH / 2, drawW, drawH);
          ctx.restore();
        } else {
          drawSprite(`obs_${o.type}`, o.x, o.y, Math.max(w, h) * 1.05, '#64748b');
        }

        // Compact slim HP bar for destructible obstacles (rocks, logs, traps — NOT puddles!)
        if (o.destructible && o.max_hp > 0) {
          const oBarW = Math.max(18, Math.min(64, drawW * 0.4));
          const oHpRatio = Math.max(0, Math.min(1, o.hp / o.max_hp));
          const oBarY = o.y - drawH / 2 - 4;
          ctx.fillStyle = 'rgba(15, 23, 42, 0.78)';
          ctx.fillRect(o.x - oBarW / 2, oBarY, oBarW, 3);
          ctx.fillStyle = oHpRatio > 0.5 ? '#fbbf24' : '#f97316';
          ctx.fillRect(o.x - oBarW / 2, oBarY, oBarW * oHpRatio, 3);
        }
      });

      // Draw Half-Size Glowing Treasure Chests (with live defense bar for weapons/boosts & live value flip for ally_sub!)
      s.items.forEach((it) => {
        const bobY = Math.sin(s.elapsed * 4.5 + it.x * 0.05) * 1.8;
        const isNegativeChest = it.type === 'ally_sub' && (it.allyDelta ?? -1) < 0;
        const isConvertedPositive = it.type === 'ally_sub' && (it.allyDelta ?? -1) > 0;
        const isNeutralized = it.type === 'ally_sub' && (it.allyDelta ?? -1) === 0;

        const auraColor = isNegativeChest
          ? 'rgba(244, 63, 94, 0.44)'
          : isConvertedPositive
          ? 'rgba(52, 211, 153, 0.48)'
          : isNeutralized
          ? 'rgba(148, 163, 184, 0.4)'
          : it.type === 'weapon'
          ? 'rgba(192, 132, 252, 0.46)'
          : it.type === 'fire_rate_up'
          ? 'rgba(56, 189, 248, 0.42)'
          : it.type === 'damage_up'
          ? 'rgba(251, 146, 60, 0.45)'
          : 'rgba(250, 204, 21, 0.42)';
        const borderColor = isNegativeChest
          ? '#fb7185'
          : isConvertedPositive
          ? '#34d399'
          : isNeutralized
          ? '#cbd5e1'
          : it.type === 'weapon'
          ? '#fde047'
          : it.type === 'fire_rate_up'
          ? '#7dd3fc'
          : it.type === 'damage_up'
          ? '#fdba74'
          : '#6ee7b7';

        // Compact radiant glow behind half-size treasure chest
        ctx.save();
        const glowGrad = ctx.createRadialGradient(it.x, it.y + bobY, 3, it.x, it.y + bobY, 22);
        glowGrad.addColorStop(0, auraColor);
        glowGrad.addColorStop(1, 'rgba(0, 0, 0, 0)');
        ctx.fillStyle = glowGrad;
        ctx.beginPath();
        ctx.arc(it.x, it.y + bobY, 22, 0, Math.PI * 2);
        ctx.fill();
        ctx.restore();

        // Half-size Treasure Chest PNG (30px wide, preserving aspect ratio)
        const chestImg = sprites.treasure_chest;
        const chestW = 30;
        let chestH = 28;
        if (chestImg && chestImg.complete && chestImg.naturalWidth > 0) {
          chestH = chestW * (chestImg.naturalHeight / chestImg.naturalWidth);
          ctx.save();
          if (it.hitFlash > 0) ctx.filter = 'brightness(1.85)';
          ctx.drawImage(
            chestImg,
            it.x - chestW / 2,
            it.y - chestH / 2 + bobY,
            chestW,
            chestH
          );
          ctx.restore();
        } else {
          drawSprite(`item_${it.type}`, it.x, it.y + bobY, 24, '#f59e0b');
        }

        // Compact floating item emblem emerging above the open lid
        const emblemY = it.y - chestH * 0.46 + bobY * 1.3;
        ctx.save();
        ctx.fillStyle = isNegativeChest
          ? 'rgba(136, 19, 55, 0.94)'
          : isConvertedPositive
          ? 'rgba(6, 95, 70, 0.94)'
          : 'rgba(15, 23, 42, 0.9)';
        ctx.strokeStyle = borderColor;
        ctx.lineWidth = 1.5;
        ctx.beginPath();
        ctx.arc(it.x, emblemY, 9.5, 0, Math.PI * 2);
        ctx.fill();
        ctx.stroke();
        ctx.restore();

        const weaponAllyKey =
          it.type === 'weapon'
            ? s.weaponsById[it.weapon_id]?.ally_sprite || 'ally_light'
            : null;
        if (weaponAllyKey && sprites[weaponAllyKey]?.complete && sprites[weaponAllyKey].naturalWidth > 0) {
          const wImg = sprites[weaponAllyKey];
          const aspect = wImg.naturalWidth / wImg.naturalHeight;
          const bh = 15;
          const bw = bh * aspect;
          ctx.drawImage(wImg, it.x - bw / 2, emblemY - bh / 2, bw, bh);
        } else {
          const iconKey = isConvertedPositive ? 'item_ally_add' : `item_${it.type}`;
          drawSprite(iconKey, it.x, emblemY, 13, '#fde047');
        }

        // Mini Defense HP Bar + remaining defense number for shoot-to-unlock chests (weapon / fire_rate / damage)
        if (it.max_defense > 0 && it.defense > 0) {
          const barW = 28;
          const ratio = Math.max(0, Math.min(1, it.defense / it.max_defense));
          const barY = emblemY - 16;
          ctx.fillStyle = 'rgba(15, 23, 42, 0.85)';
          ctx.fillRect(it.x - barW / 2, barY, barW, 3);
          ctx.fillStyle = '#fde047';
          ctx.fillRect(it.x - barW / 2, barY, barW * ratio, 3);
          ctx.save();
          ctx.font = 'bold 8.5px monospace';
          ctx.textAlign = 'center';
          ctx.fillStyle = '#fef08a';
          ctx.strokeStyle = '#0f172a';
          ctx.lineWidth = 2.5;
          const defLabel = `${Math.ceil(it.defense)}`;
          ctx.strokeText(defLabel, it.x, barY - 2);
          ctx.fillText(defLabel, it.x, barY - 2);
          ctx.restore();
        }

        // Compact pill label directly beneath the half-size treasure chest
        ctx.save();
        ctx.font = 'bold 9.5px sans-serif';
        ctx.textAlign = 'center';
        const pillW = Math.max(42, ctx.measureText(it.label).width + 10);
        const pillY = it.y + chestH * 0.48 + bobY;
        ctx.fillStyle = isNegativeChest
          ? 'rgba(190,18,60,0.94)'
          : isConvertedPositive
          ? 'rgba(5,150,105,0.94)'
          : 'rgba(15,23,42,0.9)';
        ctx.strokeStyle = borderColor;
        ctx.lineWidth = 1;
        ctx.beginPath();
        ctx.roundRect(it.x - pillW / 2, pillY, pillW, 14, 5);
        ctx.fill();
        ctx.stroke();
        ctx.fillStyle = '#ffffff';
        ctx.fillText(it.label, it.x, pillY + 10.5);
        ctx.restore();
      });

      // Draw Projectiles (Arrows for Archer, Tracers for Gunners, Lightning Orbs for Mage, Fiery Cannonballs for Cannon!)
      s.bullets.forEach((b) => {
        ctx.save();
        if (b.projectile === 'arrow') {
          ctx.strokeStyle = '#78350f';
          ctx.lineWidth = 2.6;
          ctx.beginPath();
          ctx.moveTo(b.x, b.y + 10);
          ctx.lineTo(b.x, b.y - 8);
          ctx.stroke();
          ctx.fillStyle = '#e2e8f0';
          ctx.beginPath();
          ctx.moveTo(b.x, b.y - 13);
          ctx.lineTo(b.x - 4, b.y - 5);
          ctx.lineTo(b.x + 4, b.y - 5);
          ctx.closePath();
          ctx.fill();
          ctx.strokeStyle = '#fef3c7';
          ctx.lineWidth = 1.6;
          ctx.beginPath();
          ctx.moveTo(b.x - 3, b.y + 11);
          ctx.lineTo(b.x, b.y + 6);
          ctx.lineTo(b.x + 3, b.y + 11);
          ctx.stroke();
        } else if (b.projectile === 'heavy_gatling' || b.projectile === 'cannonball') {
          const cGrad = ctx.createRadialGradient(b.x, b.y, 1, b.x, b.y, b.radius * 1.9);
          cGrad.addColorStop(0, '#fef9c3');
          cGrad.addColorStop(0.5, '#f97316');
          cGrad.addColorStop(1, 'rgba(220, 38, 38, 0)');
          ctx.fillStyle = cGrad;
          ctx.beginPath();
          ctx.arc(b.x, b.y + 5, b.radius * 1.9, 0, Math.PI * 2);
          ctx.fill();
          ctx.fillStyle = '#1e293b';
          ctx.strokeStyle = '#fde047';
          ctx.lineWidth = 1.8;
          ctx.beginPath();
          ctx.arc(b.x, b.y, b.radius, 0, Math.PI * 2);
          ctx.fill();
          ctx.stroke();
        } else if (b.projectile === 'rapid_bullet' || b.projectile === 'plasma') {
          ctx.fillStyle = '#e0f2fe';
          ctx.shadowColor = '#38bdf8';
          ctx.shadowBlur = 10;
          ctx.beginPath();
          ctx.ellipse(b.x, b.y, b.radius * 0.85, b.radius * 2.2, 0, 0, Math.PI * 2);
          ctx.fill();
        } else {
          ctx.fillStyle = b.color;
          ctx.beginPath();
          ctx.ellipse(b.x, b.y, b.radius * 0.75, b.radius * 1.9, 0, 0, Math.PI * 2);
          ctx.fill();
        }
        ctx.restore();
      });

      // Draw Monsters (multi-frame walk-cycle sprite strips for Tier 1 + lively stride/gallop animation for Tiers 2~5!)
      s.monsters.forEach((m) => {
        const spriteKey = `monster_${m.tier}_${m.variant || 1}`;
        const walkMeta = MONSTER_WALK_SHEETS[spriteKey];
        const walkImg = walkMeta ? sprites[`${spriteKey}_walk`] : null;
        const staticImg = sprites[spriteKey] || sprites[`monster_${m.tier}`];
        const useWalkSheet = Boolean(
          walkMeta && walkImg && walkImg.complete && walkImg.naturalWidth > 0 && walkImg.naturalHeight > 0
        );

        const baseSize = m.radius * 2.25;
        let drawW = baseSize;
        let drawH = baseSize;
        let srcCellW = 0;
        let srcCellH = 0;
        let frameIdx = 0;
        const walkTime = (m.walkClock || 0) + (m.animPhase || 0);

        if (useWalkSheet) {
          srcCellW = walkImg.naturalWidth / walkMeta.frames;
          srcCellH = walkImg.naturalHeight;
          frameIdx = Math.floor(walkTime * walkMeta.fps) % walkMeta.frames;
          const aspect = srcCellW / srcCellH;
          const rootAspect = Math.sqrt(Math.max(0.45, Math.min(2.2, aspect)));
          drawW = baseSize * rootAspect;
          drawH = baseSize / rootAspect;
        } else if (staticImg && staticImg.complete && staticImg.naturalWidth > 0 && staticImg.naturalHeight > 0) {
          const aspect = staticImg.naturalWidth / staticImg.naturalHeight;
          const rootAspect = Math.sqrt(Math.max(0.45, Math.min(2.2, aspect)));
          drawW = baseSize * rootAspect;
          drawH = baseSize / rootAspect;
        }

        // Procedural fallback stride motion if walk sheet is still loading + natural facing & shadow pulse
        let offsetY = 0;
        let tiltRad = 0;
        const defaultFacing = walkMeta?.defaultFacing || 1;
        const shouldFlipX = Boolean(m.homing && m.facing && m.facing !== defaultFacing);
        let scaleX = shouldFlipX ? -1 : 1;
        let scaleY = 1;
        let shadowPulse = 1;

        if (useWalkSheet) {
          const stepWave = Math.sin(walkTime * walkMeta.fps * 0.8);
          shadowPulse = 1 + stepWave * 0.05;
        } else {
          const isQuadruped = m.tier === 2 || (m.tier === 4 && (m.variant || 1) <= 2);
          const strideRate = isQuadruped ? 7.8 : m.tier === 5 ? 3.8 : 5.6;
          const phase = walkTime * strideRate;
          const sWave = Math.sin(phase);
          const cWave = Math.cos(phase * 2);
          if (isQuadruped) {
            // Galloping pounce arc + rhythmic stretch
            offsetY = -Math.abs(sWave) * Math.min(9, m.radius * 0.16);
            tiltRad = sWave * 0.07;
            scaleX *= 1 + cWave * 0.045;
            scaleY = 1 - cWave * 0.045;
            shadowPulse = 1 - Math.abs(sWave) * 0.1;
          } else {
            // Heavy bipedal stomp + left-right shoulder sway
            const maxBob = m.tier === 5 ? 10 : Math.min(8, m.radius * 0.11);
            offsetY = -Math.abs(sWave) * maxBob;
            tiltRad = sWave * (m.tier === 5 ? 0.035 : 0.075);
            scaleX *= 1 + cWave * 0.025;
            scaleY = 1 - cWave * 0.03;
            shadowPulse = 1 - Math.abs(sWave) * 0.07;
          }
        }

        // Subtle battlefield ground shadow beneath monster (pulses subtly with each step!)
        ctx.save();
        ctx.fillStyle = 'rgba(15, 23, 42, 0.34)';
        ctx.beginPath();
        ctx.ellipse(
          m.x,
          m.y + drawH * 0.43,
          Math.max(12, drawW * 0.34 * shadowPulse),
          Math.max(4, drawH * 0.085 * shadowPulse),
          0,
          0,
          Math.PI * 2
        );
        ctx.fill();
        ctx.restore();

        if (useWalkSheet) {
          ctx.save();
          ctx.translate(m.x, m.y + offsetY);
          if (scaleX < 0) ctx.scale(-1, 1);
          if (m.hitFlash > 0) {
            ctx.filter = 'brightness(1.85) saturate(1.25)';
          }
          ctx.drawImage(
            walkImg,
            frameIdx * srcCellW,
            0,
            srcCellW,
            srcCellH,
            -drawW / 2,
            -drawH / 2,
            drawW,
            drawH
          );
          ctx.restore();
        } else if (staticImg && staticImg.complete && staticImg.naturalWidth > 0) {
          ctx.save();
          ctx.translate(m.x, m.y + offsetY);
          if (tiltRad !== 0) ctx.rotate(tiltRad);
          ctx.scale(scaleX, scaleY);
          if (m.hitFlash > 0) {
            ctx.filter = 'brightness(1.85) saturate(1.25)';
          }
          ctx.drawImage(staticImg, -drawW / 2, -drawH / 2, drawW, drawH);
          ctx.restore();
        } else {
          drawSprite(`monster_${m.tier}`, m.x, m.y, baseSize, '#ef4444');
        }

        // Compact 1/2-size Defense HP Bar + Mini Numeric Defense Badge
        const halfH = drawH / 2;
        const barW = Math.max(16, Math.min(90, drawW * 0.4));
        const hpRatio = Math.max(0, Math.min(1, m.defense / Math.max(1, m.max_defense)));
        const barY = m.y - halfH - 6;
        ctx.fillStyle = 'rgba(15,23,42,0.82)';
        ctx.fillRect(m.x - barW / 2, barY, barW, 3);
        ctx.fillStyle = hpRatio > 0.45 ? '#22c55e' : hpRatio > 0.2 ? '#f59e0b' : '#ef4444';
        ctx.fillRect(m.x - barW / 2, barY, barW * hpRatio, 3);

        ctx.save();
        ctx.font = 'bold 9px monospace';
        ctx.textAlign = 'center';
        const defText = `${Math.ceil(m.defense)}`;
        const badgeW = Math.max(18, defText.length * 5.5 + 8);
        const badgeY = m.y + halfH - 3;
        ctx.fillStyle = 'rgba(15,23,42,0.84)';
        ctx.beginPath();
        ctx.roundRect(m.x - badgeW / 2, badgeY, badgeW, 11, 4);
        ctx.fill();
        ctx.fillStyle = '#fef08a';
        ctx.fillText(defText, m.x, badgeY + 8.5);
        ctx.restore();
      });

      // Draw EVERY Living Allied Defender using transparent 6-frame upward-firing sprite strips (총병 / 경화병 / 중화병 / 포병!)
      const allyPositions = computeAllyPositions(s.squadX, s.squadCount);
      const { weapon: activeWeapon, fireRateMult: activeFireRate } = getEffectiveStats(s);
      const allySpriteKey = activeWeapon.ally_sprite || 'ally_rifleman';
      const allyWalkMeta = ALLY_WALK_SHEETS[allySpriteKey] || ALLY_WALK_SHEETS.ally_rifleman;
      const allyWalkImg = sprites[`${allySpriteKey}_walk`] || sprites.ally_rifleman_walk;
      const allyStaticImg = sprites[allySpriteKey] || sprites.ally_rifleman;
      const useAllyWalk = Boolean(
        allyWalkMeta &&
          allyWalkImg &&
          allyWalkImg.complete &&
          allyWalkImg.naturalWidth > 0 &&
          allyWalkImg.naturalHeight > 0
      );

      let drawAllyH = ALLY_SPRITE_H;
      let drawAllyW = ALLY_SPRITE_W;
      let cellW = 0;
      let cellH = 0;
      if (useAllyWalk) {
        cellW = allyWalkImg.naturalWidth / allyWalkMeta.frames;
        cellH = allyWalkImg.naturalHeight;
        drawAllyW = drawAllyH * (cellW / cellH);
      } else if (allyStaticImg && allyStaticImg.complete && allyStaticImg.naturalWidth > 0) {
        drawAllyW = drawAllyH * (allyStaticImg.naturalWidth / allyStaticImg.naturalHeight);
      }

      const facingSign = s.allyFacing === -1 ? -1 : 1;
      const animFps = allyWalkMeta.fps * Math.max(0.9, Math.min(1.8, activeFireRate * 0.85));

      allyPositions.forEach((ap) => {
        const strideBob = s.allyMoving
          ? -Math.abs(Math.sin((s.allyWalkClock || 0) * 14 + ap.index * 0.8)) * 4.5
          : 0;
        const strafeTilt = s.allyMoving ? facingSign * 0.045 : 0;

        if (useAllyWalk) {
          const frameIdx =
            Math.floor((s.elapsed + ap.index * 0.13) * animFps) % allyWalkMeta.frames;
          ctx.save();
          ctx.translate(ap.x, ap.y - drawAllyH * 0.36 + strideBob);
          if (strafeTilt !== 0) ctx.rotate(strafeTilt);
          if (facingSign < 0) ctx.scale(-1, 1);
          ctx.drawImage(
            allyWalkImg,
            frameIdx * cellW,
            0,
            cellW,
            cellH,
            -drawAllyW / 2,
            -drawAllyH / 2,
            drawAllyW,
            drawAllyH
          );
          ctx.restore();
        } else if (allyStaticImg && allyStaticImg.complete && allyStaticImg.naturalWidth > 0) {
          ctx.save();
          ctx.translate(ap.x, ap.y - drawAllyH * 0.36 + strideBob);
          if (facingSign < 0) ctx.scale(-1, 1);
          ctx.drawImage(allyStaticImg, -drawAllyW / 2, -drawAllyH / 2, drawAllyW, drawAllyH);
          ctx.restore();
        } else {
          drawSprite(allySpriteKey, ap.x, ap.y, ALLY_SPRITE_W, '#3b82f6');
        }
      });

      // Squad count badge under formation
      if (s.squadCount > 0) {
        ctx.save();
        ctx.font = 'bold 12px sans-serif';
        ctx.textAlign = 'center';
        ctx.fillStyle = 'rgba(37,99,235,0.92)';
        ctx.beginPath();
        ctx.roundRect(s.squadX - 34, ALLY_BASE_Y + 28, 68, 18, 9);
        ctx.fill();
        ctx.fillStyle = '#ffffff';
        ctx.fillText(`아군 ${s.squadCount}명`, s.squadX, ALLY_BASE_Y + 41);
        ctx.restore();
      }

      // Weapon-Matched Hit Impact Starbursts & Shockwaves (arrows, guns, arcane lightning, cannon explosions!)
      const drawStar = (x, y, spikes, outerR, innerR, rot) => {
        ctx.beginPath();
        for (let si = 0; si < spikes * 2; si += 1) {
          const r = si % 2 === 0 ? outerR : innerR;
          const a = rot + (si * Math.PI) / spikes;
          const px = x + Math.cos(a) * r;
          const py = y + Math.sin(a) * r;
          if (si === 0) ctx.moveTo(px, py);
          else ctx.lineTo(px, py);
        }
        ctx.closePath();
      };

      s.impacts.forEach((imp) => {
        const progress = 1 - Math.max(0, imp.life / imp.maxLife);
        const alpha = Math.max(0, 1 - progress * progress);
        const grow = 0.55 + progress * 0.75;
        ctx.save();
        ctx.globalAlpha = alpha;

        if (imp.kind === 'cannonball' || imp.kind === 'kill') {
          // Dramatic fiery orange/yellow explosion starburst + shockwave ring (matching reference image!)
          const baseR = (imp.kind === 'kill' ? 38 : 34) * imp.scale * grow;
          // Expanding shockwave ring
          ctx.strokeStyle = '#fde047';
          ctx.lineWidth = 3 * (1 - progress) + 1;
          ctx.beginPath();
          ctx.arc(imp.x, imp.y, baseR * 1.15, 0, Math.PI * 2);
          ctx.stroke();
          // Outer red-orange jagged blast star
          drawStar(imp.x, imp.y, 11, baseR, baseR * 0.44, imp.rotation);
          ctx.fillStyle = '#ea580c';
          ctx.fill();
          ctx.strokeStyle = '#7c2d12';
          ctx.lineWidth = 1.5;
          ctx.stroke();
          // Mid golden-yellow star
          drawStar(imp.x, imp.y, 9, baseR * 0.72, baseR * 0.3, imp.rotation + 0.35);
          ctx.fillStyle = '#facc15';
          ctx.fill();
          // White-hot core flash
          ctx.fillStyle = '#ffffff';
          ctx.beginPath();
          ctx.arc(imp.x, imp.y, baseR * 0.28, 0, Math.PI * 2);
          ctx.fill();
        } else if (imp.kind === 'plasma') {
          // Crackling icy-cyan & violet shatter starburst + lightning spikes (matching reference image!)
          const baseR = 28 * imp.scale * grow;
          ctx.strokeStyle = '#e0f2fe';
          ctx.lineWidth = 2.5;
          ctx.beginPath();
          ctx.arc(imp.x, imp.y, baseR * 1.1, 0, Math.PI * 2);
          ctx.stroke();
          drawStar(imp.x, imp.y, 8, baseR, baseR * 0.32, imp.rotation);
          ctx.fillStyle = '#a855f7';
          ctx.fill();
          drawStar(imp.x, imp.y, 8, baseR * 0.68, baseR * 0.22, imp.rotation + 0.4);
          ctx.fillStyle = '#7dd3fc';
          ctx.fill();
          ctx.fillStyle = '#ffffff';
          ctx.beginPath();
          ctx.arc(imp.x, imp.y, baseR * 0.24, 0, Math.PI * 2);
          ctx.fill();
        } else if (imp.kind === 'heavy_shell') {
          // Heavy shotgun orange-gold burst
          const baseR = 24 * imp.scale * grow;
          drawStar(imp.x, imp.y, 9, baseR, baseR * 0.4, imp.rotation);
          ctx.fillStyle = '#f97316';
          ctx.fill();
          drawStar(imp.x, imp.y, 7, baseR * 0.58, baseR * 0.24, imp.rotation + 0.25);
          ctx.fillStyle = '#fef08a';
          ctx.fill();
        } else if (imp.kind === 'arrow') {
          // Crisp arrow impact starburst + radial impact lines
          const baseR = 15 * imp.scale * grow;
          drawStar(imp.x, imp.y, 6, baseR, baseR * 0.34, imp.rotation);
          ctx.fillStyle = '#fde68a';
          ctx.fill();
          ctx.strokeStyle = '#ffffff';
          ctx.lineWidth = 1.6;
          for (let ri = 0; ri < 4; ri += 1) {
            const ang = imp.rotation + (ri * Math.PI) / 2;
            ctx.beginPath();
            ctx.moveTo(imp.x + Math.cos(ang) * (baseR * 0.5), imp.y + Math.sin(ang) * (baseR * 0.5));
            ctx.lineTo(imp.x + Math.cos(ang) * (baseR * 1.35), imp.y + Math.sin(ang) * (baseR * 1.35));
            ctx.stroke();
          }
        } else {
          // Gun bullet spark starburst + flash ring
          const baseR = 17 * imp.scale * grow;
          ctx.strokeStyle = '#7dd3fc';
          ctx.lineWidth = 1.6;
          ctx.beginPath();
          ctx.arc(imp.x, imp.y, baseR * 0.95, 0, Math.PI * 2);
          ctx.stroke();
          drawStar(imp.x, imp.y, 7, baseR, baseR * 0.35, imp.rotation);
          ctx.fillStyle = '#fde047';
          ctx.fill();
          ctx.fillStyle = '#ffffff';
          ctx.beginPath();
          ctx.arc(imp.x, imp.y, baseR * 0.26, 0, Math.PI * 2);
          ctx.fill();
        }
        ctx.restore();
      });

      // Particles
      s.particles.forEach((p) => {
        ctx.save();
        ctx.globalAlpha = Math.max(0, p.life / p.maxLife);
        ctx.fillStyle = p.color;
        ctx.beginPath();
        ctx.arc(p.x, p.y, p.r, 0, Math.PI * 2);
        ctx.fill();
        ctx.restore();
      });

      // Floating bold outlined damage & event texts (like -120 / -350 CRIT! in reference image)
      s.floatTexts.forEach((ft) => {
        ctx.save();
        ctx.globalAlpha = Math.min(1, ft.life * 1.7);
        const fSize = ft.fontSize || 14;
        ctx.font = `900 ${fSize}px sans-serif`;
        ctx.textAlign = 'center';
        ctx.lineWidth = ft.isCrit ? 4 : 3;
        ctx.strokeStyle = '#0f172a';
        ctx.strokeText(ft.text, ft.x, ft.y);
        ctx.fillStyle = ft.color;
        ctx.fillText(ft.text, ft.x, ft.y);
        ctx.restore();
      });
    };

    const tick = (now) => {
      const dt = Math.min(0.05, Math.max(0.001, (now - lastTs) / 1000));
      lastTs = now;
      stepSimulation(dt);
      renderFrame();
      hudSyncAccum += dt;
      if (hudSyncAccum >= 0.1) {
        hudSyncAccum = 0;
        syncHudFromSim();
      }
      rafId = window.requestAnimationFrame(tick);
    };

    rafId = window.requestAnimationFrame(tick);
    return () => window.cancelAnimationFrame(rafId);
  }, [handleRequestAiNextStage, syncHudFromSim]);

  // Pointer / touch horizontal drag directly on canvas
  const updatePointerX = (clientX) => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const rect = canvas.getBoundingClientRect();
    const relX = ((clientX - rect.left) / Math.max(1, rect.width)) * ARENA_W;
    simRef.current.pointerTargetX = Math.max(20, Math.min(ARENA_W - 20, relX));
  };

  const weaponList = useMemo(() => Object.values(weaponsCatalog), [weaponsCatalog]);

  return (
    <div className="space-y-3" data-testid="squad-defense-app">
      {/* 1. 컴팩트 상단 컨트롤 + 실시간 핵심 HUD 바 (설명·도감은 '게임정보 확인' 버튼 클릭 시 표시) */}
      <div className="rounded-2xl bg-white border border-slate-200 shadow-sm px-4 py-3 space-y-2.5">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex flex-wrap items-center gap-2.5">
            <img
              src="/service-icons/app-07.png"
              alt="몬스터 디펜스"
              className="w-11 h-11 rounded-xl object-cover ring-1 ring-slate-200 shadow-xs shrink-0"
            />
            <h1
              data-testid="squad-defense-title"
              className="text-lg font-bold text-slate-900"
            >
              몬스터 디펜스
            </h1>
            {stage && (
              <>
                <span
                  data-testid="squad-stage-badge"
                  className="rounded-full bg-slate-900 text-white px-2.5 py-0.5 text-xs font-bold"
                >
                  Stage {stage.stage_number}
                </span>
                {stage.source === 'ai' && (
                  <span
                    data-testid="squad-ai-generated-tag"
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
              data-testid="squad-info-toggle-btn"
              className="inline-flex items-center gap-1.5 rounded-lg border border-indigo-300 bg-indigo-50 px-3 py-1.5 text-xs font-bold text-indigo-800 hover:bg-indigo-100 transition-colors"
            >
              <Info className="w-3.5 h-3.5" aria-hidden="true" />
              <span>게임정보 확인</span>
            </button>

            <button
              type="button"
              disabled={!stage || generatingAiStage}
              onClick={() => openAiConfigModal(true)}
              data-testid="squad-sidebar-ai-gen-btn"
              className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-bold text-white hover:bg-indigo-700 disabled:opacity-60 transition-colors"
            >
              {generatingAiStage ? (
                <Loader2 className="w-3.5 h-3.5 animate-spin" aria-hidden="true" />
              ) : (
                <Play className="w-3.5 h-3.5" aria-hidden="true" />
              )}
              <span>{generatingAiStage ? 'AI 생성 중...' : 'AI 다음 스테이지'}</span>
            </button>

            <button
              type="button"
              disabled={!stage}
              onClick={() => loadStageIntoSim(stage, { keepUpgrades: false })}
              data-testid="squad-restart-btn"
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
              <span className="inline-flex items-center gap-1 rounded-lg bg-blue-50 border border-blue-200 px-2.5 py-1 font-mono font-bold text-blue-950">
                <Users className="w-3.5 h-3.5 text-blue-700" aria-hidden="true" />
                <span data-testid="squad-hud-allies">
                  {hud.squadCount} / {MAX_ALLIES}명
                </span>
              </span>

              <span className="inline-flex items-center gap-1 rounded-lg bg-slate-100 border border-slate-200 px-2.5 py-1 text-slate-800">
                <Crosshair className="w-3.5 h-3.5 text-slate-600" aria-hidden="true" />
                <strong data-testid="squad-hud-weapon">{hud.weaponName}</strong>
              </span>

              <span className="inline-flex items-center gap-1 rounded-lg bg-violet-50 border border-violet-200 px-2.5 py-1 font-mono font-bold text-violet-950">
                <Zap className="w-3.5 h-3.5 text-violet-700" aria-hidden="true" />
                <span data-testid="squad-hud-firerate">{hud.fireRateMult.toFixed(2)}×</span>
              </span>

              <span className="inline-flex items-center gap-1 rounded-lg bg-orange-50 border border-orange-200 px-2.5 py-1 font-mono font-bold text-orange-950">
                <Flame className="w-3.5 h-3.5 text-orange-600" aria-hidden="true" />
                <span data-testid="squad-hud-damage">{hud.damageMult.toFixed(2)}×</span>
              </span>

              <span className="inline-flex items-center gap-1 rounded-lg bg-rose-50 border border-rose-200 px-2.5 py-1 font-mono font-bold text-rose-950">
                <Shield className="w-3.5 h-3.5 text-rose-700" aria-hidden="true" />
                <span data-testid="squad-hud-kills">
                  {hud.killed}/{hud.totalEnemies} · {(hud.survivedRatio * 100).toFixed(1)}%
                </span>
              </span>
            </div>

            {hud.lastEventText && (
              <span className="text-xs font-semibold text-indigo-700 truncate max-w-[300px]">
                {hud.lastEventText}
              </span>
            )}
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
          <span>전투 스테이지를 준비하는 중...</span>
        </div>
      ) : (
        <div className="mx-auto w-full max-w-[1080px] space-y-3">
          {/* 2. 기본 2배 크기의 초대형 고해상도(2x DPI) 전투 캔버스 */}
          <div className="relative rounded-2xl bg-slate-950 p-2.5 border border-slate-800 shadow-xl">
            <canvas
              ref={canvasRef}
              width={ARENA_W * CANVAS_DPR}
              height={ARENA_H * CANVAS_DPR}
              data-testid="squad-battle-canvas"
              onPointerDown={(e) => updatePointerX(e.clientX)}
              onPointerMove={(e) => {
                if (e.buttons > 0) updatePointerX(e.clientX);
              }}
              onPointerUp={() => {
                simRef.current.pointerTargetX = null;
              }}
              style={{ aspectRatio: `${ARENA_W} / ${ARENA_H}` }}
              className="mx-auto block w-full max-w-[1080px] rounded-xl cursor-ew-resize touch-none"
            />

            {/* 게임 시작 대기 오버레이 (GAME START 클릭 시 전투 시작) */}
            {hud.status === 'ready' && (
              <div
                data-testid="squad-start-overlay"
                className="absolute inset-0 z-20 flex items-center justify-center rounded-2xl bg-slate-950/70 backdrop-blur-xs p-4"
              >
                <div className="w-full max-w-md rounded-2xl bg-white border border-slate-200 shadow-2xl p-6 text-center space-y-5">
                  <div className="flex justify-center">
                    <span className="inline-flex items-center justify-center w-16 h-16 rounded-2xl bg-rose-100 text-rose-700 shadow-inner">
                      <Crosshair className="w-9 h-9" aria-hidden="true" />
                    </span>
                  </div>
                  <div className="space-y-1.5">
                    <span className="inline-block rounded-full bg-rose-50 border border-rose-200 px-3 py-0.5 text-xs font-bold text-rose-700">
                      Stage {stage.stage_number} · {stage.title}
                    </span>
                    <h3 className="text-2xl font-extrabold text-slate-900">몬스터 디펜스</h3>
                    <p className="text-xs sm:text-sm text-slate-600 leading-relaxed">
                      아군 스쿼드를 좌우로 움직여 진격하는 몬스터와 장애물을 돌파하고,
                      보물 상자를 깨서 아군 수와 화력을 강화하세요!
                    </p>
                  </div>
                  <div className="flex flex-col gap-2">
                    <button
                      type="button"
                      onClick={handleStartGame}
                      data-testid="squad-start-btn"
                      className="w-full inline-flex items-center justify-center gap-2 rounded-xl bg-rose-600 px-5 py-3.5 text-base font-extrabold text-white hover:bg-rose-700 transition-colors shadow-md"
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
                      <span>게임정보 · 조작법 먼저 확인</span>
                    </button>
                  </div>
                </div>
              </div>
            )}

            {/* 스테이지 종료(Clear / Game Over) 결과 오버레이 */}
            {(hud.status === 'cleared' || hud.status === 'gameover') && (
              <div
                data-testid="squad-result-overlay"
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

                  <div className="space-y-1">
                    <span
                      data-testid="squad-result-badge"
                      className={`inline-block rounded-full border px-3 py-1 text-xs font-bold ${
                        hud.status === 'cleared'
                          ? 'bg-emerald-100 text-emerald-800 border-emerald-300'
                          : 'bg-rose-100 text-rose-800 border-rose-300'
                      }`}
                    >
                      {hud.status === 'cleared'
                        ? 'STAGE CLEAR!'
                        : hud.squadCount <= 0
                        ? 'STAGE 종료 · 아군 전멸'
                        : 'DEFENSE FAILED'}
                    </span>
                    <h3 className="text-lg font-bold text-slate-900">
                      Stage {stage.stage_number} · {stage.title}
                    </h3>
                    <p className="text-xs text-slate-600 leading-relaxed">
                      처치 {hud.killed}/{hud.totalEnemies}기 · 돌파(생존) {hud.escaped}기 (
                      {(hud.survivedRatio * 100).toFixed(1)}%, 기준 5% 미만) · 생존 아군 {hud.squadCount}명
                    </p>
                  </div>

                  {pendingAiStage?.ai_note && (
                    <div
                      data-testid="squad-overlay-ai-ready"
                      className="rounded-xl border border-indigo-200 bg-indigo-50 px-3 py-2 text-left text-xs text-indigo-900"
                    >
                      <div className="font-bold text-indigo-800 mb-0.5">
                        AI 다음 웨이브 준비 완료 · {pendingAiStage.title}
                      </div>
                      <div>{pendingAiStage.ai_note}</div>
                    </div>
                  )}

                  <div className="flex flex-col gap-2">
                    <button
                      type="button"
                      disabled={generatingAiStage}
                      onClick={() => {
                        if (pendingAiStage) {
                          loadStageIntoSim(pendingAiStage);
                        } else {
                          handleRequestAiNextStage({
                            cleared: hud.status === 'cleared',
                            loadImmediately: true,
                          });
                        }
                      }}
                      data-testid="squad-ai-next-stage-btn"
                      className="w-full inline-flex items-center justify-center gap-2 rounded-xl bg-indigo-600 px-4 py-2.5 text-sm font-bold text-white hover:bg-indigo-700 disabled:opacity-60 transition-colors shadow-sm"
                    >
                      {generatingAiStage ? (
                        <Loader2 className="w-4 h-4 animate-spin" aria-hidden="true" />
                      ) : (
                        <Bot className="w-4 h-4" aria-hidden="true" />
                      )}
                      <span>
                        {generatingAiStage
                          ? 'AI가 다음 스테이지 괴물·아이템을 구성 중...'
                          : pendingAiStage
                          ? `AI 생성 Stage ${pendingAiStage.stage_number} 출격`
                          : 'AI로 다음 스테이지 생성'}
                      </span>
                    </button>

                    <button
                      type="button"
                      disabled={generatingAiStage}
                      onClick={() => openAiConfigModal(hud.status === 'cleared')}
                      data-testid="squad-overlay-ai-config-btn"
                      className="w-full inline-flex items-center justify-center gap-1.5 rounded-xl border border-indigo-300 bg-indigo-50 px-4 py-2 text-xs font-bold text-indigo-800 hover:bg-indigo-100 disabled:opacity-60 transition-colors"
                    >
                      <SlidersHorizontal className="w-3.5 h-3.5" aria-hidden="true" />
                      <span>생성 조건 · Comment 변경 후 재구성</span>
                    </button>

                    <button
                      type="button"
                      onClick={() => loadStageIntoSim(stage, { autoPlay: true })}
                      className="w-full inline-flex items-center justify-center gap-1.5 rounded-xl border border-slate-300 bg-white px-4 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50"
                    >
                      <RotateCcw className="w-3.5 h-3.5" aria-hidden="true" />
                      <span>현재 스테이지 다시 도전</span>
                    </button>

                    <button
                      type="button"
                      onClick={handleReturnToStart}
                      data-testid="squad-return-start-btn"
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

          {/* 좌/우 이동 버튼 (터치·클릭 지원) */}
          <div className="grid grid-cols-2 gap-3">
            <button
              type="button"
              data-testid="squad-move-left-btn"
              onPointerDown={() => {
                simRef.current.pointerTargetX = null;
                simRef.current.moveDir = -1;
              }}
              onPointerUp={() => {
                if (simRef.current.moveDir === -1) simRef.current.moveDir = 0;
              }}
              onPointerLeave={() => {
                if (simRef.current.moveDir === -1) simRef.current.moveDir = 0;
              }}
              className="rounded-xl border border-slate-300 bg-white py-3 text-sm font-bold text-slate-800 hover:bg-indigo-50 hover:border-indigo-300 inline-flex items-center justify-center gap-2 select-none shadow-xs"
            >
              <ArrowLeft className="w-4 h-4" />
              <span>왼쪽 이동 (←)</span>
            </button>
            <button
              type="button"
              data-testid="squad-move-right-btn"
              onPointerDown={() => {
                simRef.current.pointerTargetX = null;
                simRef.current.moveDir = 1;
              }}
              onPointerUp={() => {
                if (simRef.current.moveDir === 1) simRef.current.moveDir = 0;
              }}
              onPointerLeave={() => {
                if (simRef.current.moveDir === 1) simRef.current.moveDir = 0;
              }}
              className="rounded-xl border border-slate-300 bg-white py-3 text-sm font-bold text-slate-800 hover:bg-indigo-50 hover:border-indigo-300 inline-flex items-center justify-center gap-2 select-none shadow-xs"
            >
              <span>오른쪽 이동 (→)</span>
              <ArrowRight className="w-4 h-4" />
            </button>
          </div>
        </div>
      )}

      {/* 3. '게임정보 확인' 버튼 클릭 시에만 표시되는 게임 설명·도감·기록 모달 (열려 있는 동안 전투 자동 일시정지) */}
      {showGameInfo && (
        <div
          data-testid="squad-info-modal"
          className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/65 backdrop-blur-xs p-4"
          onClick={(e) => {
            if (e.target === e.currentTarget) setShowGameInfo(false);
          }}
        >
          <div className="relative w-full max-w-3xl max-h-[88vh] overflow-y-auto rounded-2xl bg-slate-50 border border-slate-200 shadow-2xl p-5 space-y-4">
            <div className="flex items-center justify-between gap-3 pb-3 border-b border-slate-200">
              <div>
                <div className="inline-flex items-center gap-1.5 rounded-full bg-rose-50 px-2.5 py-0.5 text-xs font-semibold text-rose-700 mb-1">
                  <Crosshair className="w-3.5 h-3.5" aria-hidden="true" />
                  <span>Monster Rush Defense · 게임 정보 및 도감 (일시정지됨)</span>
                </div>
                <h2 className="text-lg font-bold text-slate-900">
                  몬스터 디펜스 게임 안내 {stage ? `· Stage ${stage.stage_number} (${stage.title})` : ''}
                </h2>
              </div>
              <button
                type="button"
                onClick={() => setShowGameInfo(false)}
                data-testid="squad-info-close-btn"
                className="inline-flex items-center gap-1 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-bold text-slate-700 hover:bg-slate-100"
              >
                <X className="w-4 h-4" aria-hidden="true" />
                <span>닫기</span>
              </button>
            </div>

            {/* 조작 방법 & AI 모델 정보 */}
            <div className="rounded-2xl bg-white border border-slate-200 p-4 space-y-2.5">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h3 className="text-xs font-bold text-slate-900">전투 규칙 및 조작 안내</h3>
                {providerInfo.model && (
                  <span
                    data-testid="squad-active-ai-badge"
                    className="inline-flex items-center gap-1.5 rounded-full bg-slate-100 border border-slate-200 px-3 py-1 text-xs font-mono text-slate-700"
                  >
                    <Sparkles className="w-3.5 h-3.5 text-rose-600" aria-hidden="true" />
                    <span>
                      {(providerInfo.provider || 'openai').toUpperCase()} · {providerInfo.model}
                    </span>
                  </span>
                )}
              </div>
              <ul className="text-xs text-slate-600 space-y-1 list-disc list-inside leading-relaxed">
                <li>
                  <strong>조작:</strong> 키보드 <code className="font-mono">←/→ (A/D)</code>, 캔버스 좌우 드래그, 또는 하단 이동 버튼으로 삼각대형 아군을 좌우 이동합니다.
                </li>
                <li>
                  <strong>자동 발사 & 성장:</strong> 아군(최대 20명)은 자동으로 공격하며, 하단 아이템 접촉 시 병종·무기 진화, 연사(최대 3×), 화력(최대 10×), 아군 증원이 적용됩니다.
                </li>
                <li>
                  <strong>승리 조건:</strong> 모든 적이 내려왔을 때 생존 돌파 비율이 5% 미만이면 Stage Clear, 아군이 전멸하면 즉시 스테이지가 종료됩니다.
                </li>
              </ul>

              {aiNoteBanner && (
                <div
                  data-testid="squad-ai-note-banner"
                  className="rounded-xl border border-indigo-200 bg-indigo-50/80 px-3.5 py-2.5 text-xs text-indigo-900 flex items-start gap-2"
                >
                  <Bot className="w-4 h-4 text-indigo-600 shrink-0 mt-0.5" aria-hidden="true" />
                  <span>
                    <strong>AI 스테이지 구성 메모:</strong> {aiNoteBanner}
                  </span>
                </div>
              )}
            </div>

            {/* AI 스테이지 자동 설계 설명 */}
            <div className="rounded-2xl bg-gradient-to-br from-rose-50 via-white to-indigo-50 border border-indigo-200 p-4 space-y-2">
              <div className="flex items-center gap-2 text-xs font-bold text-slate-900">
                <Bot className="w-4 h-4 text-indigo-600" aria-hidden="true" />
                <span>AI 스테이지 자동 설계</span>
              </div>
              <p className="text-xs text-slate-600 leading-relaxed">
                AI 모델이 현재 아군 수·무기·전투 결과에 맞춰 다음 스테이지에 등장할 괴물(방어력·크기·수), 장애물, 무기·증원 아이템을 자동 구성합니다.
              </p>
            </div>

            {/* 괴물 단계별 크기·방어력 도감 */}
            <div className="rounded-2xl bg-white border border-slate-200 p-4 space-y-2.5">
              <h3 className="text-xs font-bold text-slate-900">
                괴물 도감 (방어력 비례 크기 증가 · 방어력 100+ = 최대 5배 대형)
              </h3>
              <div className="grid grid-cols-5 gap-2 text-center">
                {monsterTiers.map((mt) => (
                  <div
                    key={mt.tier}
                    className="rounded-xl border border-slate-100 bg-slate-50 p-2 flex flex-col items-center gap-1"
                  >
                    <img
                      src={getMonsterSpriteUrl(mt.tier, 1)}
                      alt={mt.name}
                      className="w-12 h-12 object-contain"
                    />
                    <div className="text-[10px] font-bold text-slate-800 leading-tight">
                      T{mt.tier} {mt.name.split(' ')[0]}
                    </div>
                    <div className="text-[10px] font-mono text-rose-700">
                      방어 {mt.base_defense}
                    </div>
                    <div className="text-[9px] font-mono text-slate-500">
                      크기 {(mt.radius / BASE_MONSTER_RADIUS).toFixed(1)}×
                    </div>
                  </div>
                ))}
              </div>
            </div>

            {/* 장애물 & 아이템 도감 */}
            <div className="rounded-2xl bg-white border border-slate-200 p-4 space-y-3">
              <div>
                <h3 className="text-xs font-bold text-slate-900 mb-2">
                  장애물 (물 웅덩이 제외 바위·통나무·함정은 사격으로 파괴 가능 · 바위·통나무·웅덩이 크기 다양)
                </h3>
                <div className="grid grid-cols-4 gap-2 text-center">
                  {[
                    { key: 'obs_rock', label: '바위 (크기 다양·파괴)' },
                    { key: 'obs_log', label: '대형 통나무 (파괴)' },
                    { key: 'obs_puddle', label: '물 웅덩이 (파괴 불가)' },
                    { key: 'obs_trap', label: '가시 함정 (파괴)' },
                  ].map((obs) => (
                    <div
                      key={obs.key}
                      className="rounded-xl border border-slate-100 bg-slate-50 p-2 flex flex-col items-center gap-1"
                    >
                      <img src={SPRITE_SVGS[obs.key]} alt={obs.label} className="w-14 h-10 object-contain" />
                      <span className="text-[10px] font-semibold text-slate-700 leading-tight">{obs.label}</span>
                    </div>
                  ))}
                </div>
              </div>

              <div className="pt-2 border-t border-slate-100">
                <h3 className="text-xs font-bold text-slate-900 mb-2">
                  보물 상자 아이템 (총·포·강화는 방어력 0 달성 시 즉시 적용 · 아군 수 상자는 직접 접촉 시 적용 · 감소 상자는 사격 시 +1씩 증가!)
                </h3>
                <div className="grid grid-cols-5 gap-2 text-center">
                  {[
                    { key: 'item_ally_add', label: '아군 +N' },
                    { key: 'item_ally_sub', label: '아군 -N (함정)' },
                    { key: 'item_weapon', label: '병종 진화' },
                    { key: 'item_fire_rate_up', label: '연사 UP' },
                    { key: 'item_damage_up', label: '화력 UP' },
                  ].map((it) => (
                    <div
                      key={it.key}
                      className="rounded-xl border border-amber-200/80 bg-amber-50/40 p-2 flex flex-col items-center gap-1"
                    >
                      <div className="relative w-12 h-11 flex items-end justify-center">
                        <img
                          src={TREASURE_CHEST_URL}
                          alt="보물 상자"
                          className="w-10 h-10 object-contain"
                        />
                        <img
                          src={SPRITE_SVGS[it.key]}
                          alt={it.label}
                          className="absolute -top-1 right-0 w-5 h-5 rounded-full bg-slate-900/90 p-0.5 border border-amber-300 object-contain shadow-xs"
                        />
                      </div>
                      <span className="text-[10px] font-semibold text-slate-800 leading-tight">
                        {it.label}
                      </span>
                    </div>
                  ))}
                </div>
              </div>
            </div>

            {/* 아군 4대 병종 도감 (총병 · 경화병 · 중화병 · 포병) */}
            {weaponList.length > 0 && (
              <div className="rounded-2xl bg-white border border-slate-200 p-4 space-y-2.5">
                <h3 className="text-xs font-bold text-slate-900">
                  아군 병종 · 무기 진화 (총병 → 경화병 → 중화병 → 포병 · 연사 최대 3× · 화력 최대 10×)
                </h3>
                <div className="grid grid-cols-2 sm:grid-cols-4 gap-2.5 text-center">
                  {weaponList.map((w) => (
                    <div
                      key={w.id}
                      className={`rounded-xl border p-3 flex flex-col items-center gap-1.5 ${
                        hud.weaponId === w.id
                          ? 'border-indigo-500 bg-indigo-50 text-indigo-950 font-bold ring-1 ring-indigo-300'
                          : 'border-slate-100 bg-slate-50 text-slate-700'
                      }`}
                    >
                      <img
                        src={ALLY_SPRITE_URLS[w.ally_sprite] || ALLY_SPRITE_URLS.ally_rifleman}
                        alt={w.name}
                        className="w-20 h-20 object-contain"
                      />
                      <span className="text-xs font-bold leading-tight">{w.unit_class || w.name}</span>
                      <span className="text-[10px] text-slate-500 leading-tight">{w.name}</span>
                      <span className="font-mono text-[10px] text-indigo-700 font-semibold">
                        연사 {w.fire_rate_mult}× / 화력 {w.damage_mult}×
                      </span>
                    </div>
                  ))}
                </div>
              </div>
            )}

            {/* 최근 전투 기록 */}
            {recentRuns.length > 0 && (
              <div className="rounded-2xl bg-white border border-slate-200 p-4 space-y-2">
                <h3 className="text-xs font-bold text-slate-900">최근 전투 기록</h3>
                <div className="space-y-1.5 max-h-40 overflow-y-auto pr-1">
                  {recentRuns.slice(0, 6).map((run) => (
                    <div
                      key={run.id}
                      className="rounded-lg border border-slate-100 bg-slate-50 px-2.5 py-1.5 flex items-center justify-between gap-2 text-[11px]"
                    >
                      <div className="min-w-0">
                        <div className="font-semibold text-slate-800 truncate">
                          S{run.stage_number} · {run.stage_title}
                        </div>
                        <div className="text-[10px] text-slate-500">
                          처치 {run.killed_enemies}/{run.total_enemies} · 아군 {run.squad_remaining}명
                        </div>
                      </div>
                      <span
                        className={`rounded-full border px-2 py-0.5 text-[10px] font-bold shrink-0 ${
                          run.cleared
                            ? 'bg-emerald-100 text-emerald-800 border-emerald-200'
                            : 'bg-rose-100 text-rose-800 border-rose-200'
                        }`}
                      >
                        {run.cleared ? 'CLEAR' : 'FAIL'}
                      </span>
                    </div>
                  ))}
                </div>
              </div>
            )}
          </div>
        </div>
      )}
      {/* 4. AI 다음 스테이지 생성 조건 · Comment 설정 모달 (열려 있는 동안 전투 자동 일시정지) */}
      {showAiConfigModal && (
        <div
          data-testid="squad-ai-config-modal"
          className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/65 backdrop-blur-xs p-4"
          onClick={(e) => {
            if (e.target === e.currentTarget && !generatingAiStage) {
              setShowAiConfigModal(false);
            }
          }}
        >
          <div className="relative w-full max-w-lg rounded-2xl bg-white border border-slate-200 shadow-2xl p-5 space-y-4">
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
                data-testid="squad-ai-config-close-btn"
                className="inline-flex items-center justify-center rounded-lg border border-slate-300 bg-white p-1.5 text-slate-600 hover:bg-slate-100 disabled:opacity-50"
                aria-label="닫기"
              >
                <X className="w-4 h-4" aria-hidden="true" />
              </button>
            </div>

            <div className="space-y-3.5">
              {/* 1) 적군 수 증가/감소 */}
              <div className="space-y-1.5">
                <div className="flex items-center justify-between text-xs">
                  <span className="font-bold text-slate-800">적군 수 조절</span>
                  <span className="text-[11px] text-slate-500">웨이브에 등장하는 괴물 마릿수</span>
                </div>
                <div className="grid grid-cols-3 gap-2">
                  {[
                    { value: 'decrease', label: '적군 수 감소', activeCls: 'border-emerald-500 bg-emerald-50 text-emerald-900 ring-1 ring-emerald-300' },
                    { value: 'normal', label: '보통 (기본)', activeCls: 'border-indigo-500 bg-indigo-50 text-indigo-900 ring-1 ring-indigo-300' },
                    { value: 'increase', label: '적군 수 증가', activeCls: 'border-rose-500 bg-rose-50 text-rose-900 ring-1 ring-rose-300' },
                  ].map((opt) => (
                    <button
                      key={opt.value}
                      type="button"
                      data-testid={`ai-opt-enemy-count-${opt.value}`}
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

              {/* 2) 적군 레벨 증가/감소 */}
              <div className="space-y-1.5">
                <div className="flex items-center justify-between text-xs">
                  <span className="font-bold text-slate-800">적군 레벨 (Tier · 방어력)</span>
                  <span className="text-[11px] text-slate-500">괴물 등급과 체력·크기 배율</span>
                </div>
                <div className="grid grid-cols-3 gap-2">
                  {[
                    { value: 'decrease', label: '레벨 감소', activeCls: 'border-emerald-500 bg-emerald-50 text-emerald-900 ring-1 ring-emerald-300' },
                    { value: 'normal', label: '보통 (기본)', activeCls: 'border-indigo-500 bg-indigo-50 text-indigo-900 ring-1 ring-indigo-300' },
                    { value: 'increase', label: '레벨 증가', activeCls: 'border-rose-500 bg-rose-50 text-rose-900 ring-1 ring-rose-300' },
                  ].map((opt) => (
                    <button
                      key={opt.value}
                      type="button"
                      data-testid={`ai-opt-enemy-level-${opt.value}`}
                      onClick={() => setAiEnemyLevelAdj(opt.value)}
                      className={`rounded-xl border px-3 py-2 text-xs font-bold transition-colors ${
                        aiEnemyLevelAdj === opt.value
                          ? opt.activeCls
                          : 'border-slate-200 bg-slate-50 text-slate-600 hover:bg-slate-100'
                      }`}
                    >
                      {opt.label}
                    </button>
                  ))}
                </div>
              </div>

              {/* 3) 보물 상자(ITEM) 증가 */}
              <div className="space-y-1.5">
                <div className="flex items-center justify-between text-xs">
                  <span className="font-bold text-slate-800">보물 상자 (ITEM) 출현</span>
                  <span className="text-[11px] text-slate-500">무기·강화·아군 증원 상자 수</span>
                </div>
                <div className="grid grid-cols-3 gap-2">
                  {[
                    { value: 'normal', label: '보통 (기본)', activeCls: 'border-indigo-500 bg-indigo-50 text-indigo-900 ring-1 ring-indigo-300' },
                    { value: 'increase', label: 'ITEM 증가', activeCls: 'border-amber-500 bg-amber-50 text-amber-900 ring-1 ring-amber-300' },
                    { value: 'boost', label: 'ITEM 대폭 증가', activeCls: 'border-orange-500 bg-orange-50 text-orange-900 ring-1 ring-orange-300' },
                  ].map((opt) => (
                    <button
                      key={opt.value}
                      type="button"
                      data-testid={`ai-opt-item-${opt.value}`}
                      onClick={() => setAiItemAdj(opt.value)}
                      className={`rounded-xl border px-3 py-2 text-xs font-bold transition-colors ${
                        aiItemAdj === opt.value
                          ? opt.activeCls
                          : 'border-slate-200 bg-slate-50 text-slate-600 hover:bg-slate-100'
                      }`}
                    >
                      {opt.label}
                    </button>
                  ))}
                </div>
              </div>

              {/* 4) AI 생성 Comment 입력 */}
              <div className="space-y-1.5">
                <div className="flex items-center justify-between text-xs">
                  <label htmlFor="squad-ai-comment-input" className="font-bold text-slate-800">
                    AI 생성 Comment (요청 사항)
                  </label>
                  <span className="text-[11px] font-mono text-slate-400">
                    {aiCustomComment.length} / 240
                  </span>
                </div>
                <textarea
                  id="squad-ai-comment-input"
                  data-testid="squad-ai-comment-input"
                  rows={3}
                  maxLength={240}
                  value={aiCustomComment}
                  onChange={(e) => setAiCustomComment(e.target.value)}
                  placeholder="예: 초반에 보물 상자를 많이 배치해 화력을 빠르게 키우고, 후반에 대형 괴물 웨이브를 등장시켜 주세요."
                  className="w-full rounded-xl border border-slate-300 bg-slate-50 px-3 py-2 text-xs text-slate-800 placeholder:text-slate-400 focus:border-indigo-500 focus:bg-white focus:outline-none focus:ring-2 focus:ring-indigo-200 resize-none"
                />
                <div className="flex flex-wrap items-center gap-1.5">
                  {[
                    '초반 보물 상자를 많이 배치해 주세요',
                    '대형 보스 괴물 중심으로 빡빡하게 구성해 주세요',
                    '초반 연습용으로 가볍고 느리게 구성해 주세요',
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
                  setAiEnemyLevelAdj('normal');
                  setAiItemAdj('normal');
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
                  data-testid="squad-ai-cancel-btn"
                  className="rounded-xl border border-slate-300 bg-white px-4 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50"
                >
                  취소
                </button>
                <button
                  type="button"
                  disabled={generatingAiStage}
                  onClick={handleConfirmAiGenerate}
                  data-testid="squad-ai-confirm-gen-btn"
                  className="inline-flex items-center gap-1.5 rounded-xl bg-indigo-600 px-4 py-2 text-xs font-bold text-white hover:bg-indigo-700 disabled:opacity-60 shadow-xs transition-colors"
                >
                  {generatingAiStage ? (
                    <Loader2 className="w-3.5 h-3.5 animate-spin" aria-hidden="true" />
                  ) : (
                    <Sparkles className="w-3.5 h-3.5" aria-hidden="true" />
                  )}
                  <span>{generatingAiStage ? 'AI 스테이지 생성 중...' : 'AI 스테이지 생성 · 출격'}</span>
                </button>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
