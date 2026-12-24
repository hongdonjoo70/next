import fs from 'node:fs';
import path from 'node:path';
import { execFileSync } from 'node:child_process';
import { test, expect, type Page } from '@playwright/test';
import {
  loginViaUI,
  registerUserViaApi,
  resetTestDb,
  resolvePythonExe,
} from '../../fixtures/auth.fixture';

// brain-check 단독 스펙: npx playwright test tests/apps/brain-check.spec.ts
// 모킹은 반드시 '**/api/ai-apps/app-12/**' 로만 한정합니다.
// 백엔드는 Mock 모드라 AI를 부르지 않고, 문제는 판마다 seed가 달라 특정 정답에 기대지 않습니다.
// SLUG: 포털에 등록된 서비스 주소 (개발 포털 'brain-check', 팀 포털 'app-12').
// 화면 요소(data-testid)의 'brain-check-' 앞머리는 앱 안에서 정한 값이라 포털과 상관없이 같습니다.
const SLUG = 'app-12';
const user = {
  username: 'brain_check_e2e',
  name: '역량 게임 연습장 E2E',
  email: 'brain_check_e2e@example.com',
  password: 'Password!123',
};

// 이 서비스는 포털 DB와 다른 전용 DB 파일을 씁니다(db.py). 공용 resetTestDb()는 포털 DB만 비우므로,
// 이전 테스트의 기록이 같은 user id로 다시 보이지 않게 여기서 전용 DB도 비웁니다.
function resetServiceDb() {
  const backendDir = path.resolve(__dirname, '../../../backend');
  const candidates = [
    path.join(backendDir, 'service_dbs', 'brain_check.test_app.db'),
    path.join(backendDir, 'test_service_dbs', 'brain_check.db'),
  ];
  const script = `
import sqlite3, sys
conn = sqlite3.connect(sys.argv[1])
for (name,) in conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name LIKE 'app!_brain!_check!_%' ESCAPE '!'").fetchall():
    conn.execute(f'DELETE FROM "{name}"')
conn.commit()
conn.close()
`;
  candidates
    .filter((p) => fs.existsSync(p))
    .forEach((dbPath) =>
      execFileSync(resolvePythonExe(), ['-c', script, dbPath], {
        cwd: backendDir,
      })
    );
}

// 원판 옮기기 최단 풀이(테스트 전용). 서버는 풀이를 보내지 않으므로, 화면이 받은 시작·목표 모양으로 직접 찾습니다.
// 막대 표현: [[아래→위 원판 크기], [...], [...]]
type Pegs = number[][];
function solveHanoi(start: Pegs, goal: Pegs): [number, number][] {
  const key = (p: Pegs) => JSON.stringify(p);
  const target = key(goal);
  const prev = new Map<string, { from: string; move: [number, number] } | null>([[key(start), null]]);
  const queue: Pegs[] = [start];
  while (queue.length) {
    const cur = queue.shift()!;
    if (key(cur) === target) break;
    for (let s = 0; s < 3; s += 1) {
      for (let d = 0; d < 3; d += 1) {
        const disc = cur[s][cur[s].length - 1];
        const top = cur[d][cur[d].length - 1];
        if (s === d || disc === undefined || (top !== undefined && top < disc)) continue;
        const next = cur.map((p) => [...p]);
        next[s].pop();
        next[d].push(disc);
        if (!prev.has(key(next))) {
          prev.set(key(next), { from: key(cur), move: [s, d] });
          queue.push(next);
        }
      }
    }
  }
  const moves: [number, number][] = [];
  let k = target;
  while (prev.get(k)) {
    const step = prev.get(k)!;
    moves.unshift(step.move);
    k = step.from;
  }
  return moves;
}

async function playHanoi(page: Page, puzzle: { start: Pegs; goal: Pegs }) {
  for (const [s, d] of solveHanoi(puzzle.start, puzzle.goal)) {
    await page.getByTestId(`brain-check-hanoi-peg-${s}`).click();
    await page.getByTestId(`brain-check-hanoi-peg-${d}`).click();
  }
}

test.describe('역량 게임 연습장 (brain-check)', () => {
  test.beforeEach(async ({ page, request }) => {
    resetTestDb();
    resetServiceDb();
    await registerUserViaApi(request, user);
    await loginViaUI(page, { username: user.username, password: user.password });
  });

  test('규칙 찾기 한 판을 끝내고 결과·AI 해설·기록을 본다', async ({ page }) => {
    await page.getByTestId(`service-icon-${SLUG}`).first().click();
    await expect(page).toHaveURL(new RegExp(`/apps/${SLUG}`));
    await expect(page.getByTestId(`app-workspace-${SLUG}`)).toBeVisible();

    // 홈에는 게임 6개가 있습니다.
    for (const key of ['nback', 'rule', 'stroop', 'rotation', 'hanoi', 'digits']) {
      await expect(page.getByTestId(`brain-check-game-${key}`)).toBeVisible();
    }
    await page.getByTestId('brain-check-game-rule').click();
    await page.getByTestId('brain-check-start').click();

    // 연습 2문항: 답하면 바로 맞음·틀림이 나오고 「다음」을 눌러야 넘어갑니다(채점하지 않음).
    await expect(page.getByTestId('brain-check-practice')).toBeVisible();
    for (let i = 1; i <= 2; i += 1) {
      await expect(page.getByTestId('brain-check-progress')).toHaveText(`${i} / 2`);
      await page.getByTestId('brain-check-rule-option-0').click();
      await expect(page.getByTestId('brain-check-practice-feedback')).toBeVisible();
      await page.getByTestId('brain-check-practice-next').click();
    }
    await expect(page.getByTestId('brain-check-practice-done')).toContainText('연습 2개 중');
    await page.getByTestId('brain-check-main-start').click();

    for (let i = 1; i <= 10; i += 1) {
      await expect(page.getByTestId('brain-check-progress')).toHaveText(`${i} / 10`);
      await page.getByTestId('brain-check-rule-option-0').click();
    }

    await expect(page.getByTestId('brain-check-result')).toBeVisible();
    // 정답이 판마다 달라 점수 값은 보지 않고 0~100의 10점 단위인지만 확인합니다.
    await expect(page.getByTestId('brain-check-score')).toHaveText(/^(100|[1-9]?0)$/);

    // 틀린 문제 다시 보기: 틀린 문항 수만큼 펼쳐지고 내 답과 정답이 글자로 적힙니다.
    // (10문항 모두 1번만 골라 전부 맞을 확률은 백만분의 1쯤이라 틀린 문항이 있다고 봅니다.)
    const wrong = await page.locator('[data-correct="false"]').count();
    await expect(page.getByTestId('brain-check-review-toggle')).toHaveText(`틀린 문제 보기 (${wrong})`);
    await page.getByTestId('brain-check-review-toggle').click();
    const reviewed = page.getByTestId('brain-check-review-item');
    await expect(reviewed).toHaveCount(wrong);
    await expect(reviewed.first()).toContainText('정답');
    await expect(reviewed.first()).toContainText('바뀌는 규칙이에요');

    await page.getByTestId('brain-check-explain').click();
    await expect(page.getByTestId('brain-check-explanation')).toContainText('규칙 찾기');

    await page.getByTestId('brain-check-home').click();
    await page.getByTestId('brain-check-tab-history').click();
    await expect(page.getByTestId('brain-check-history')).toBeVisible();
    await expect(page.getByTestId('brain-check-history-item')).toHaveCount(1);
  });

  test('기억 짝 찾기: 단계를 골라 진행하고 결과에서 다음 단계를 추천받는다', async ({ page }) => {
    // ?speed=fast: 도형을 0.3초 간격으로 넘겨 한 판을 몇 초 안에 끝냅니다(채점 방식은 같음).
    await page.goto(`/apps/${SLUG}?speed=fast`);
    await page.getByTestId('brain-check-game-nback').click();
    // 기본은 2단계, 4단계를 고르면 안내 문구도 "4칸 전"으로 바뀝니다.
    await expect(page.getByTestId('brain-check-level-2')).toHaveAttribute('aria-checked', 'true');
    await page.getByTestId('brain-check-level-4').click();
    await expect(page.getByTestId('brain-check-intro')).toContainText('4칸 전');
    await page.getByTestId('brain-check-start').click();
    // 연습은 건너뛸 수 있습니다.
    await page.getByTestId('brain-check-practice-skip').click();
    await expect(page.getByTestId('brain-check-practice')).toHaveCount(0);
    await expect(page.getByTestId('brain-check-nback')).toContainText('4단계');
    await expect(page.getByTestId('brain-check-progress')).toContainText('/ 24');

    // 다섯 번째 도형(4칸 전이 생기는 칸)부터 누를 수 있습니다. 0.3초마다 도형이 바뀌어 버튼 문구는 금방 돌아가므로 확인하지 않고,
    // 누른 칸의 채점 정확성은 백엔드 단독 테스트(test_nback_flow_and_history_filter)가 맡습니다.
    await expect(page.getByTestId('brain-check-nback-shape')).toHaveAttribute('data-index', /^([4-9]|1\d|2[0-3])$/);
    await page.keyboard.press('Space');

    await expect(page.getByTestId('brain-check-result')).toBeVisible({ timeout: 15_000 });
    await expect(page.getByTestId('brain-check-score')).toHaveText(/^\d{1,3}$/);
    await expect(page.getByTestId('brain-check-result')).toContainText('4단계');
    // 0.3초 간격으로 넘긴 판은 정해진 속도가 아니라서 참여자 비교에서 빠지고, 그 이유를 알려 줍니다.
    await expect(page.getByTestId('brain-check-standing-text')).toContainText('정해진 속도보다 빨리');
    // 점수가 판마다 달라 추천 단계 숫자는 보지 않고, 추천 문구와 「N단계로 한 판 더」가 나오는지만 봅니다.
    await expect(page.getByTestId('brain-check-next-level')).toBeVisible();
    await expect(page.getByTestId('brain-check-retry')).toHaveText(/[3-5]단계로 한 판 더/);
  });

  test('색 글자 집중: 연습을 건너뛰고 24문항을 끝내면 간섭 비용과 해설을 본다', async ({ page }) => {
    await page.goto(`/apps/${SLUG}`);
    await page.getByTestId('brain-check-game-stroop').click();
    await page.getByTestId('brain-check-start').click();
    await page.getByTestId('brain-check-practice-skip').click();
    for (let i = 1; i <= 24; i += 1) {
      await expect(page.getByTestId('brain-check-progress')).toHaveText(`${i} / 24`);
      // 잉크 색 버튼을 고릅니다. 화면에 표시된 잉크(data-ink)로 버튼 번호를 찾아 모두 맞히게 합니다.
      const ink = await page.getByTestId('brain-check-stroop-word').getAttribute('data-ink');
      await page.getByTestId(`brain-check-stroop-option-${['red', 'blue', 'green', 'yellow'].indexOf(ink ?? '')}`).click();
    }
    await expect(page.getByTestId('brain-check-result')).toBeVisible();
    await expect(page.getByTestId('brain-check-interference')).toBeVisible();
    await page.getByTestId('brain-check-explain').click();
    await expect(page.getByTestId('brain-check-explanation')).toContainText('색 글자 집중');
  });

  test('도형 회전 판단: 20문항을 키보드로 답하고 각도별 반응 시간을 본다', async ({ page }) => {
    await page.goto(`/apps/${SLUG}`);
    await page.getByTestId('brain-check-game-rotation').click();
    await page.getByTestId('brain-check-start').click();
    await page.getByTestId('brain-check-practice-skip').click();
    await expect(page.getByTestId('brain-check-rotation-base')).toBeVisible();
    for (let i = 1; i <= 20; i += 1) {
      await expect(page.getByTestId('brain-check-progress')).toHaveText(`${i} / 20`);
      await page.keyboard.press(i % 2 ? 'f' : 'j');
    }
    await expect(page.getByTestId('brain-check-result')).toBeVisible();
    await expect(page.getByTestId('brain-check-result')).toContainText('도형 회전 판단');
    await expect(page.getByTestId('brain-check-angle-times')).toBeVisible();
    await page.getByTestId('brain-check-review-toggle').click();
    await expect(page.getByTestId('brain-check-review-item').first()).toContainText('비교를 되돌린 모습');
  });

  test('원판 옮기기: 연습을 풀고 본 게임 6문제를 최소 이동으로 푼다', async ({ page }) => {
    await page.goto(`/apps/${SLUG}`);
    await page.getByTestId('brain-check-game-hanoi').click();
    // 시작 응답에서 문제(시작·목표 모양)를 읽습니다. 화면 DOM에 풀이를 심지 않기 위해서입니다.
    const startRes = page.waitForResponse((r) => r.url().includes(`/api/ai-apps/${SLUG}/run`) && r.request().postData()?.includes('"start"') === true);
    await page.getByTestId('brain-check-start').click();
    const game = (await (await startRes).json()).result;

    await expect(page.getByTestId('brain-check-practice')).toBeVisible();
    await playHanoi(page, game.practice[0]);
    await expect(page.getByTestId('brain-check-practice-feedback')).toContainText('최소 이동으로 풀었어요');
    await page.getByTestId('brain-check-practice-next').click();
    await page.getByTestId('brain-check-main-start').click();

    for (let i = 0; i < 6; i += 1) {
      await expect(page.getByTestId('brain-check-progress')).toHaveText(`${i + 1} / 6`);
      await expect(page.getByTestId('brain-check-hanoi-moves')).toHaveText('0');
      await playHanoi(page, game.items[i]);
    }
    await expect(page.getByTestId('brain-check-result')).toBeVisible();
    await expect(page.getByTestId('brain-check-score')).toHaveText('100');
    await expect(page.getByTestId('brain-check-hanoi-summary')).toContainText('6문제를 풀었어요');
  });

  test('숫자 순서 기억: 두 번 모두 틀리면 그 단계를 마치고 기억폭을 본다', async ({ page }) => {
    // ?speed=fast: 숫자를 0.3초 간격으로 보여 줍니다(채점 방식은 같음).
    await page.goto(`/apps/${SLUG}?speed=fast`);
    await page.getByTestId('brain-check-game-digits').click();
    const startRes = page.waitForResponse((r) => r.url().includes(`/api/ai-apps/${SLUG}/run`) && r.request().postData()?.includes('"start"') === true);
    await page.getByTestId('brain-check-start').click();
    const game = (await (await startRes).json()).result;
    await page.getByTestId('brain-check-practice-skip').click();

    const answer = (it: { direction: string; digits: string }) =>
      it.direction === 'forward' ? it.digits : [...it.digits].reverse().join('');
    // 바로: 3자리 2번 맞힘 → 4자리 2번 틀림(멈춤) / 거꾸로: 2자리 2번 맞힘 → 3자리 2번 틀림(멈춤)
    const plan: [number, boolean][] = [];
    for (const it of game.items) {
      if ((it.direction === 'forward' && it.length <= 4) || (it.direction === 'backward' && it.length <= 3)) {
        plan.push([it.index, it.direction === 'forward' ? it.length === 3 : it.length === 2]);
      }
    }
    expect(plan).toHaveLength(8);
    for (const [index, correct] of plan) {
      const display = page.getByTestId('brain-check-digits-display');
      await expect(display).toHaveAttribute('data-index', String(index));
      await expect(display).toHaveAttribute('data-phase', 'input', { timeout: 10_000 });
      await page.keyboard.type(correct ? answer(game.items[index]) : '0');
      await page.keyboard.press('Enter');
    }
    await expect(page.getByTestId('brain-check-result')).toBeVisible();
    await expect(page.getByTestId('brain-check-spans')).toContainText('3자리');
    await expect(page.getByTestId('brain-check-spans')).toContainText('2자리');
    await expect(page.getByTestId('brain-check-score')).toHaveText(String(Math.round((5 / 17) * 100)));
  });

  test('종합 모의 세트: 중간에 쉬었다 이어 하고, 6개를 끝내면 역량 리포트와 성장 그래프를 본다', async ({ page }) => {
    test.setTimeout(180_000); // 게임 6개를 실제로 진행하므로 기본 시간보다 길게
    await page.goto(`/apps/${SLUG}?speed=fast`);
    await page.getByTestId('brain-check-set-new').click();
    await page.getByTestId('brain-check-set-level-1').click();
    await page.getByTestId('brain-check-set-start').click();

    // 첫 게임은 새 이용자라 연습부터 하고, 이 시나리오에서는 건너뜁니다.
    const startGame = async () => {
      // 시작 응답에서 문제를 읽습니다(원판 옮기기는 화면이 받은 모양으로 풀이를 계산).
      const res = page.waitForResponse(
        (r) => r.url().includes(`/api/ai-apps/${SLUG}/run`) && r.request().postData()?.includes('"start"') === true
      );
      await page.getByTestId('brain-check-start').click();
      const game = (await (await res).json()).result;
      expect(game.practice.length).toBeGreaterThan(0); // 처음 하는 게임이라 세트 안에서도 연습이 있습니다
      await page.getByTestId('brain-check-practice-skip').click();
      return game;
    };
    const nextGame = async () => {
      await expect(page.getByTestId('brain-check-result')).toBeVisible({ timeout: 20_000 });
      await page.getByTestId('brain-check-set-next').click();
      await expect(page.getByTestId('brain-check-set-banner')).toBeVisible();
    };

    // 1/6 기억 짝 찾기(세트에서 고른 1단계). 아무것도 누르지 않고 끝까지 기다립니다.
    await expect(page.getByTestId('brain-check-set-banner')).toContainText('1/6');
    await expect(page.getByTestId('brain-check-level-1')).toHaveCount(0); // 세트 안에서는 단계를 바꾸지 않음
    const nback = await startGame();
    expect(nback.config.n).toBe(1);
    await expect(page.getByTestId('brain-check-result')).toBeVisible({ timeout: 20_000 });

    // 잠깐 쉬기 → 홈에서 이어 하기(1/6)
    await page.getByTestId('brain-check-set-rest').click();
    await expect(page.getByTestId('brain-check-set-continue')).toHaveText(/1\/6/);
    await page.getByTestId('brain-check-set-continue').click();
    await expect(page.getByTestId('brain-check-set-banner')).toContainText('2/6');
    await expect(page.getByTestId('brain-check-intro')).toContainText('규칙 찾기');

    // 2/6 규칙 찾기
    await startGame();
    for (let i = 1; i <= 10; i += 1) {
      await expect(page.getByTestId('brain-check-progress')).toHaveText(`${i} / 10`);
      await page.getByTestId('brain-check-rule-option-0').click();
    }
    await nextGame();

    // 3/6 색 글자 집중
    await startGame();
    for (let i = 1; i <= 24; i += 1) {
      await expect(page.getByTestId('brain-check-progress')).toHaveText(`${i} / 24`);
      await page.getByTestId('brain-check-stroop-option-0').click();
    }
    await nextGame();

    // 4/6 도형 회전 판단
    await startGame();
    for (let i = 1; i <= 20; i += 1) {
      await expect(page.getByTestId('brain-check-progress')).toHaveText(`${i} / 20`);
      await page.keyboard.press('f');
    }
    await nextGame();

    // 5/6 원판 옮기기: 최소 이동으로 풀기
    const hanoi = await startGame();
    for (let i = 0; i < 6; i += 1) {
      await expect(page.getByTestId('brain-check-progress')).toHaveText(`${i + 1} / 6`);
      await playHanoi(page, hanoi.items[i]);
    }
    await expect(page.getByTestId('brain-check-score')).toHaveText('100');
    await nextGame();

    // 6/6 숫자 순서 기억: 바로 3자리·거꾸로 2자리를 두 번씩 틀려 4문항 만에 끝냅니다.
    await startGame();
    // 바로 3자리는 0·1번, 두 번 틀리면 거꾸로 2자리(14·15번)로 건너뜁니다(바로 7단계 × 2번 = 14문항).
    for (const index of [0, 1, 14, 15]) {
      const display = page.getByTestId('brain-check-digits-display');
      await expect(display).toHaveAttribute('data-index', String(index));
      await expect(display).toHaveAttribute('data-phase', 'input', { timeout: 10_000 });
      await page.keyboard.type('0');
      await page.keyboard.press('Enter');
    }

    // 리포트: 육각형 차트, 표(원판 옮기기 100점), AI 종합 해설
    await expect(page.getByTestId('brain-check-result')).toBeVisible();
    await page.getByTestId('brain-check-set-report-open').click();
    await expect(page.getByTestId('brain-check-radar')).toBeVisible();
    await expect(page.getByTestId('brain-check-report-table')).toContainText('계획');
    await expect(page.getByTestId('brain-check-report-table').getByRole('row', { name: /계획/ })).toContainText('100');
    await expect(page.getByTestId('brain-check-report-explanation')).toContainText('평균 점수는');

    // 홈: 세트 카드는 다시 「세트 시작」, 성장 그래프·세트 리포트 탭
    await page.getByTestId('brain-check-home').click();
    await expect(page.getByTestId('brain-check-set-continue')).toHaveCount(0);
    await page.getByTestId('brain-check-tab-growth').click();
    await page.getByTestId('brain-check-growth-game-hanoi').click();
    await expect(page.getByTestId('brain-check-growth-chart')).toBeVisible();
    await page.getByTestId('brain-check-growth-chart').hover();
    await expect(page.getByTestId('brain-check-growth-tooltip')).toContainText('100점');
    await page.getByTestId('brain-check-tab-reports').click();
    await expect(page.getByTestId('brain-check-report-item')).toHaveCount(1);
  });

  test('키 입력: 한글 입력 상태에서도 F·J가 먹히고, 길게 눌러 반복된 키는 무시한다', async ({ page }) => {
    await page.goto(`/apps/${SLUG}`);
    await page.getByTestId('brain-check-game-rotation').click();
    await page.getByTestId('brain-check-start').click();
    await page.getByTestId('brain-check-practice-skip').click();
    await expect(page.getByTestId('brain-check-progress')).toHaveText('1 / 20');

    // 한글 입력 상태의 F: 글자(key)는 'ㄹ'이지만 자판 위치(code)는 KeyF
    const sendKey = (init: KeyboardEventInit) =>
      page.evaluate((i) => window.dispatchEvent(new KeyboardEvent('keydown', i)), init);
    await sendKey({ key: 'ㄹ', code: 'KeyF' });
    await expect(page.getByTestId('brain-check-progress')).toHaveText('2 / 20');
    // 길게 눌러 생긴 반복 입력(repeat)은 다음 문항에 답하지 않습니다.
    await sendKey({ key: 'ㄹ', code: 'KeyF', repeat: true });
    await sendKey({ key: 'ㅓ', code: 'KeyJ', repeat: true });
    await page.waitForTimeout(300);
    await expect(page.getByTestId('brain-check-progress')).toHaveText('2 / 20');
    await sendKey({ key: 'ㅓ', code: 'KeyJ' });
    await expect(page.getByTestId('brain-check-progress')).toHaveText('3 / 20');
  });

  test('게임 중 다른 탭으로 가면 그 판을 멈추고 기록하지 않는다', async ({ page }) => {
    await page.goto(`/apps/${SLUG}?speed=fast`);
    await page.getByTestId('brain-check-game-stroop').click();
    await page.getByTestId('brain-check-start').click();
    await page.getByTestId('brain-check-practice-skip').click();
    await expect(page.getByTestId('brain-check-progress')).toHaveText('1 / 24');

    // 탭이 숨겨진 상황을 흉내 냅니다(Playwright 창은 항상 보이는 상태라 값을 바꿔 이벤트를 보냄).
    await page.evaluate(() => {
      Object.defineProperty(document, 'visibilityState', { configurable: true, get: () => 'hidden' });
      document.dispatchEvent(new Event('visibilitychange'));
    });
    await expect(page.getByTestId('brain-check-interrupted')).toBeVisible();
    await expect(page.getByTestId('brain-check-stroop')).toHaveCount(0);
    await page.evaluate(() => {
      Object.defineProperty(document, 'visibilityState', { configurable: true, get: () => 'visible' });
    });

    // 다시 하기 → 같은 게임 안내 화면. 멈춘 판은 기록에 없습니다.
    await page.getByTestId('brain-check-interrupted-restart').click();
    await expect(page.getByTestId('brain-check-intro')).toContainText('색 글자 집중');
    await page.getByRole('button', { name: '뒤로' }).click();
    await page.getByTestId('brain-check-tab-history').click();
    await expect(page.getByTestId('brain-check-history')).toBeVisible();
    await expect(page.getByTestId('brain-check-history-item')).toHaveCount(0);
  });

  test('게임 중 그만두기: 확인하면 홈으로 가고 기록은 남지 않는다', async ({ page }) => {
    await page.goto(`/apps/${SLUG}`);
    await page.getByTestId('brain-check-game-rule').click();
    await page.getByTestId('brain-check-start').click();
    await page.getByTestId('brain-check-practice-skip').click();
    await page.getByTestId('brain-check-rule-option-0').click();
    await expect(page.getByTestId('brain-check-progress')).toHaveText('2 / 10');

    // 「계속하기」를 누르면 그대로 이어지고, 「그만두기」를 눌러야 홈으로 갑니다.
    await page.getByTestId('brain-check-quit').click();
    await page.getByTestId('brain-check-leave-stay').click();
    await expect(page.getByTestId('brain-check-leave')).toHaveCount(0);
    await expect(page.getByTestId('brain-check-progress')).toHaveText('2 / 10');
    await page.getByTestId('brain-check-quit').click();
    await page.getByTestId('brain-check-leave-confirm').click();
    await expect(page.getByTestId('brain-check-home-view')).toBeVisible();
    await page.getByTestId('brain-check-tab-history').click();
    await expect(page.getByTestId('brain-check-history')).toBeVisible();
    await expect(page.getByTestId('brain-check-history-item')).toHaveCount(0);
  });

  test('휴대폰: 기억 짝 찾기에서 도형 칸을 탭하면 「같아요」로 처리된다', async ({ page }) => {
    await page.goto(`/apps/${SLUG}?speed=fast`);
    await page.getByTestId('brain-check-game-nback').click();
    await page.getByTestId('brain-check-level-1').click();
    await page.getByTestId('brain-check-start').click();
    await page.getByTestId('brain-check-practice-skip').click();
    await expect(page.getByTestId('brain-check-nback-shape')).toHaveAttribute('data-index', /^([1-9]|1\d|20)$/);

    const submit = page.waitForRequest(
      (r) => r.url().includes(`/api/ai-apps/${SLUG}/run`) && r.postData()?.includes('"submit"') === true,
      { timeout: 20_000 }
    );
    // 손가락 탭(pointerType: touch)을 도형 칸에 보냅니다. 마우스 클릭은 실수 방지를 위해 무시합니다.
    await page.getByTestId('brain-check-nback-tap').dispatchEvent('pointerdown', { pointerType: 'touch', isPrimary: true });
    const body = JSON.parse((await submit).postData() ?? '{}');
    expect(body.answers.length).toBe(1);
    expect(body.answers[0].choice).toBe(1);
  });

  test('꾸준함: 한 판을 끝내면 오늘이 채워지고, 주간 목표를 바꾸면 달성 표시가 바뀐다', async ({ page }) => {
    await page.goto(`/apps/${SLUG}`);
    // 기록이 없을 때: 오늘 칸은 비어 있고 연속 기록 시작을 권합니다.
    const todayIdx = (new Date().getDay() + 6) % 7; // 월요일 0 (서버와 같은 기준, 같은 기기 시간대)
    await expect(page.getByTestId('brain-check-habit-week')).toHaveText('0일 연습했어요');
    await expect(page.getByTestId(`brain-check-habit-day-${todayIdx}`)).toHaveAttribute('data-done', 'false');

    await page.getByTestId('brain-check-game-rule').click();
    await page.getByTestId('brain-check-start').click();
    await page.getByTestId('brain-check-practice-skip').click();
    for (let i = 1; i <= 10; i += 1) {
      await expect(page.getByTestId('brain-check-progress')).toHaveText(`${i} / 10`);
      await page.getByTestId('brain-check-rule-option-0').click();
    }
    // 오늘 첫 판이라 결과 위에 한 줄이 뜹니다.
    await expect(page.getByTestId('brain-check-today-note')).toHaveText('오늘 연습 완료 · 1일 연속');

    await page.getByTestId('brain-check-home').click();
    await expect(page.getByTestId(`brain-check-habit-day-${todayIdx}`)).toHaveAttribute('data-done', 'true');
    await expect(page.getByTestId('brain-check-habit-streak')).toContainText('1일');

    await page.getByTestId('brain-check-habit-goal').selectOption('3');
    await expect(page.getByTestId('brain-check-habit-week')).toContainText('목표 3일 중 1일');
    await expect(page.getByTestId('brain-check-habit-met')).toHaveCount(0);
    await page.getByTestId('brain-check-habit-goal').selectOption('1');
    await expect(page.getByTestId('brain-check-habit-met')).toBeVisible();
    // 달성 표시를 누르면 이번 주 상세와 최근 8주 기록이 펼쳐지고, 다시 누르면 접힙니다.
    const weekday = ['월', '화', '수', '목', '금', '토', '일'][todayIdx];
    await expect(page.getByTestId('brain-check-habit-detail')).toHaveCount(0);
    await page.getByTestId('brain-check-habit-met').click();
    await expect(page.getByTestId('brain-check-habit-met')).toHaveAttribute('aria-expanded', 'true');
    await expect(page.getByTestId('brain-check-habit-detail')).toContainText('이번 주 목표 1일을 채웠어요 · 1일 동안 1판');
    await expect(page.getByTestId('brain-check-habit-detail-days')).toHaveText(`${weekday} 1판`);
    await expect(page.getByTestId('brain-check-habit-detail')).toContainText('최근 8주 중 1주 달성');
    await page.getByTestId('brain-check-habit-met').click();
    await expect(page.getByTestId('brain-check-habit-detail')).toHaveCount(0);

    // 목표는 서버에 저장돼 다시 들어와도 남아 있습니다.
    await page.reload();
    await expect(page.getByTestId('brain-check-habit-goal')).toHaveValue('1');
  });

  test('내 위치 구간: 참여자가 적으면 안내하고, 구간이 오면 성장 탭에 내 위치를 보여 준다', async ({ page }) => {
    await page.goto(`/apps/${SLUG}`);
    await page.getByTestId('brain-check-game-rule').click();
    await page.getByTestId('brain-check-start').click();
    await page.getByTestId('brain-check-practice-skip').click();
    for (let i = 1; i <= 10; i += 1) {
      await expect(page.getByTestId('brain-check-progress')).toHaveText(`${i} / 10`);
      // 0.15초보다 빨리 누르면 「대충 누른 판」으로 비교에서 빠지므로(§14-2) 사람처럼 잠깐 기다렸다 누릅니다.
      await page.waitForTimeout(200);
      await page.getByTestId('brain-check-rule-option-0').click();
    }
    // 테스트 DB에는 다른 참여자가 없어 구간 대신 안내가 나옵니다(실제 서버 계산).
    await expect(page.getByTestId('brain-check-standing-text')).toHaveText(
      '참여자가 20명 이상 모이면 내 위치를 보여 드려요 (지금 0명).'
    );

    // 20명을 실제로 만들기는 무거워서, 구간 응답만 모킹해 화면 표시를 확인합니다(이 서비스 주소로만 한정).
    await page.route('**/api/ai-apps/app-12/**', async (route) => {
      const body = route.request().postDataJSON?.() ?? {};
      if (body.mode !== 'standing') return route.continue();
      return route.fulfill({
        json: { result: { game: 'rule', level: null, score: 80, participants: 34, band: 'top25', reason: null } },
      });
    });
    await page.getByTestId('brain-check-home').click();
    await page.getByTestId('brain-check-tab-growth').click();
    await page.getByTestId('brain-check-growth-game-rule').click();
    await expect(page.getByTestId('brain-check-standing')).toHaveAttribute('data-band', 'top25');
    await expect(page.getByTestId('brain-check-standing-text')).toHaveText(
      '내 최고 점수는 규칙 찾기 참여자 34명 중 상위 25% 구간이에요.'
    );
    await expect(page.getByTestId('brain-check-standing')).toContainText('표준화된 검사 기준이 아니에요');
  });

  test('리더보드: 별명을 정해 참여하면 내 최고 점수가 순위표에 나오고, 끄면 사라진다', async ({ page }) => {
    await page.goto(`/apps/${SLUG}`);
    await page.getByTestId('brain-check-tab-leaderboard').click();
    // 홈 위쪽 미리보기 카드: 처음에는 기록이 없고 참여를 권합니다.
    const peek = page.getByTestId('brain-check-lb-peek');
    await expect(peek).toContainText('이번 주에는 아직 기록이 없어요');
    await expect(page.getByTestId('brain-check-lb-peek-me')).toHaveText('별명을 정하고 참여하면 이번 주 순위에 들어가요.');
    await page.getByTestId('brain-check-lb-game-rule').click();
    // 기본은 「이번 주」 순위입니다.
    await expect(page.getByTestId('brain-check-lb-period-week')).toHaveAttribute('aria-pressed', 'true');
    await expect(page.getByTestId('brain-check-lb-empty')).toContainText('이번 주에는 아직 기록이 없어요');

    // 사칭 단어는 서버가 거절하고, 그 안내 문장이 그대로 보입니다.
    await page.getByTestId('brain-check-lb-nickname').fill('관리자1');
    await page.getByTestId('brain-check-lb-join').click();
    await expect(page.getByTestId('brain-check-lb-error')).toHaveText('쓸 수 없는 말이 들어 있어요. 다른 별명을 골라 주세요.');
    await page.getByTestId('brain-check-lb-nickname').fill('연습왕');
    await page.getByTestId('brain-check-lb-join').click();
    await expect(page.getByTestId('brain-check-lb-joined')).toContainText('연습왕');

    // 한 판 하기(0.15초보다 빨리 누르면 순위에서 빠지므로 잠깐 기다렸다 누릅니다).
    await page.getByTestId('brain-check-game-rule').click();
    await page.getByTestId('brain-check-start').click();
    await page.getByTestId('brain-check-practice-skip').click();
    for (let i = 1; i <= 10; i += 1) {
      await expect(page.getByTestId('brain-check-progress')).toHaveText(`${i} / 10`);
      await page.waitForTimeout(200);
      await page.getByTestId('brain-check-rule-option-0').click();
    }
    await expect(page.getByTestId('brain-check-result')).toBeVisible();
    await page.getByTestId('brain-check-home').click();
    // 미리보기 카드는 가장 최근에 한 게임(규칙 찾기)의 이번 주 상위와 내 위치를 보여 줍니다.
    await expect(peek).toContainText('규칙 찾기');
    await expect(page.getByTestId('brain-check-lb-peek-row')).toHaveCount(1);
    await expect(page.getByTestId('brain-check-lb-peek-row')).toHaveAttribute('data-me', 'true');
    await expect(page.getByTestId('brain-check-lb-peek-me')).toHaveText('나: 1위 · 지금 1위예요.');
    // 「전체 순위 보기」는 아래 리더보드 탭으로 이어 줍니다.
    await page.getByTestId('brain-check-tab-history').click();
    await page.getByTestId('brain-check-lb-peek-open').click();
    await expect(page.getByTestId('brain-check-tab-leaderboard')).toHaveAttribute('aria-selected', 'true');
    await expect(page.getByTestId('brain-check-leaderboard')).toBeInViewport();
    await page.getByTestId('brain-check-lb-game-rule').click();
    const row = page.getByTestId('brain-check-lb-row');
    await expect(row).toHaveCount(1);
    await expect(row).toHaveAttribute('data-me', 'true');
    await expect(row).toContainText('연습왕');
    await expect(page.getByTestId('brain-check-lb-gap')).toHaveText('지금 1위예요.');
    // 「전체」로 바꿔도 같은 기록이 보입니다(이번 주에 낸 판이므로).
    await page.getByTestId('brain-check-lb-period-all').click();
    await expect(page.getByTestId('brain-check-lb-period-all')).toHaveAttribute('aria-pressed', 'true');
    await expect(row).toHaveCount(1);
    await expect(row).toContainText('연습왕');

    // 별명을 바꾸면 순위표에 바로 반영되고, 참여를 끄면 사라집니다.
    await page.getByTestId('brain-check-lb-rename').click();
    await page.getByTestId('brain-check-lb-nickname').fill('연습왕2');
    await page.getByTestId('brain-check-lb-join').click();
    await expect(row).toContainText('연습왕2');
    await page.getByTestId('brain-check-lb-leave').click();
    await expect(page.getByTestId('brain-check-lb-empty')).toBeVisible();
  });

  test('오늘의 추천 게임: 안 해 본 게임을 권하고, 해 보기로 안내 화면을 열며, 한 판 하면 다음 게임으로 바뀐다', async ({ page }) => {
    await page.goto(`/apps/${SLUG}?speed=fast`);
    const rec = page.getByTestId('brain-check-recommend');
    // 처음에는 게임 순서상 첫 게임(기억 짝 찾기)을 「아직 안 해 봤어요」로 권합니다.
    await expect(rec).toHaveAttribute('data-game', 'nback');
    await expect(rec).toContainText('기억 짝 찾기');
    await expect(rec).toContainText('아직 안 해 봤어요');

    // 「해 보기」는 바로 시작하지 않고 그 게임의 안내 화면을 엽니다.
    await page.getByTestId('brain-check-recommend-go').click();
    await expect(page.getByTestId('brain-check-intro')).toContainText('기억 짝 찾기');
    await expect(page.getByTestId('brain-check-level-2')).toHaveAttribute('aria-checked', 'true');
    await page.getByTestId('brain-check-start').click();
    await page.getByTestId('brain-check-practice-skip').click();
    // 아무것도 누르지 않아도 판은 끝납니다(점수는 이 시나리오에서 보지 않음).
    await expect(page.getByTestId('brain-check-result')).toBeVisible({ timeout: 15_000 });

    // 오늘 한 게임은 빠지므로 다음으로 안 해 본 게임(규칙 찾기)을 권합니다.
    await page.getByTestId('brain-check-home').click();
    await expect(rec).toHaveAttribute('data-game', 'rule');
    await expect(rec).toContainText('규칙 찾기');
  });

  test('기억 짝 찾기 자동 단계: 3구간을 끝내면 단계 흐름을 보여 주고, 다 넘기면 단계가 내려간다', async ({ page }) => {
    await page.goto(`/apps/${SLUG}?speed=fast`);
    await page.getByTestId('brain-check-game-nback').click();
    await expect(page.getByTestId('brain-check-mode-fixed')).toHaveAttribute('aria-checked', 'true'); // 기본은 단계 고정
    await page.getByTestId('brain-check-mode-adaptive').click();
    await expect(page.getByTestId('brain-check-adaptive-note')).toContainText('비교에는 들어가지 않아요');
    await page.getByTestId('brain-check-start').click();
    await page.getByTestId('brain-check-practice-skip').click();
    await expect(page.getByTestId('brain-check-block')).toHaveText('구간 1/3');

    // 아무것도 누르지 않으면 구간 점수가 50점(60점 미만)이라 다음 구간은 한 단계 내려갑니다.
    const pause = page.getByTestId('brain-check-block-break');
    await expect(pause).toContainText('다음 구간: 1단계', { timeout: 15_000 });
    await expect(page.getByTestId('brain-check-block')).toHaveText('구간 2/3', { timeout: 5_000 });
    await expect(pause).toContainText('다음 구간: 1단계', { timeout: 15_000 }); // 1단계 아래로는 내려가지 않음
    await expect(page.getByTestId('brain-check-block')).toHaveText('구간 3/3', { timeout: 5_000 });

    await expect(page.getByTestId('brain-check-result')).toBeVisible({ timeout: 15_000 });
    await expect(page.getByTestId('brain-check-adaptive-flow')).toContainText('2단계 → 1단계 → 1단계');
    await expect(page.getByTestId('brain-check-adaptive-flow')).toContainText('50점 · 50점 · 50점');
    // 문항은 구간별로 나눠 1번부터 다시 매깁니다(띄엄띄엄한 번호가 나오지 않게).
    const block2 = page.getByTestId('brain-check-items-block-1');
    await expect(block2).toContainText('구간 2 · 1단계');
    await expect(block2.locator('[data-correct]')).toHaveCount(10);
    await expect(block2.locator('[data-correct]').first()).toHaveText('1');
    await page.getByTestId('brain-check-home').click();
    await page.getByTestId('brain-check-tab-history').click();
    await expect(page.getByTestId('brain-check-history-item').first()).toContainText('자동 2→1→1단계');
    // 성장 그래프는 자동 단계 판을 넣지 않고, 그 이유를 알려 줍니다.
    await page.getByTestId('brain-check-tab-growth').click();
    await expect(page.getByTestId('brain-check-growth-adaptive-note')).toContainText('자동 단계로 한 1판');
    await expect(page.getByTestId('brain-check-growth-empty')).toHaveText('아직 단계 고정으로 한 기록이 없어요.');
  });

  // 규칙 찾기를 마지막 문항까지 풉니다(제출은 마지막 답을 고르는 순간 일어남).
  async function playRule(page: Page) {
    await page.getByTestId('brain-check-game-rule').click();
    await page.getByTestId('brain-check-start').click();
    await page.getByTestId('brain-check-practice-skip').click();
    for (let i = 1; i <= 10; i += 1) {
      await expect(page.getByTestId('brain-check-progress')).toHaveText(`${i} / 10`);
      await page.getByTestId('brain-check-rule-option-0').click();
    }
  }

  test('제출할 때 연결이 끊기면 답을 보관하고, 다시 보내면 결과가 나온다', async ({ page }) => {
    let failures = 1;
    await page.route('**/api/ai-apps/app-12/**', (route) => {
      if (route.request().postDataJSON()?.mode === 'submit' && failures > 0) {
        failures -= 1;
        return route.abort('internetdisconnected');
      }
      return route.continue();
    });
    await page.goto(`/apps/${SLUG}`);
    await playRule(page);
    await expect(page.getByTestId('brain-check-submit-failed')).toContainText('보관했어요');
    await page.getByTestId('brain-check-resend').click();
    await expect(page.getByTestId('brain-check-result')).toBeVisible();
    // 보냈으므로 홈에 안내가 남지 않고, 기록은 한 건입니다.
    await page.getByTestId('brain-check-home').click();
    await page.getByTestId('brain-check-tab-history').click();
    await expect(page.getByTestId('brain-check-history-item')).toHaveCount(1);
    await expect(page.getByTestId('brain-check-pending')).toHaveCount(0);
  });

  test('제출할 때 서버 오류가 나도 답이 남아, 다시 들어와 홈에서 보낼 수 있다', async ({ page }) => {
    let failures = 1;
    await page.route('**/api/ai-apps/app-12/**', (route) => {
      if (route.request().postDataJSON()?.mode === 'submit' && failures > 0) {
        failures -= 1;
        return route.fulfill({ status: 502, contentType: 'application/json', body: JSON.stringify({ detail: 'injected' }) });
      }
      return route.continue();
    });
    await page.goto(`/apps/${SLUG}`);
    await playRule(page);
    await expect(page.getByTestId('service-error-fallback')).toBeVisible();

    await page.goto(`/apps/${SLUG}`);
    await expect(page.getByTestId('brain-check-pending')).toContainText('규칙 찾기');
    await page.getByTestId('brain-check-pending-send').click();
    await expect(page.getByTestId('brain-check-result')).toBeVisible();
    await page.getByTestId('brain-check-home').click();
    await expect(page.getByTestId('brain-check-home-view')).toBeVisible();
    await expect(page.getByTestId('brain-check-pending')).toHaveCount(0);
  });

  test('자동 단계 중간 구간에서 응답이 끊겨도 다시 보내면 한 번만 채점된다', async ({ page }) => {
    let failures = 1;
    await page.route('**/api/ai-apps/app-12/**', async (route) => {
      if (route.request().postDataJSON()?.mode === 'nback_block' && failures > 0) {
        failures -= 1;
        await route.fetch(); // 서버는 처리했지만
        return route.abort('connectionreset'); // 화면은 응답을 못 받은 상황
      }
      return route.continue();
    });
    await page.goto(`/apps/${SLUG}?speed=fast`);
    await page.getByTestId('brain-check-game-nback').click();
    await page.getByTestId('brain-check-mode-adaptive').click();
    await page.getByTestId('brain-check-start').click();
    await page.getByTestId('brain-check-practice-skip').click();
    await expect(page.getByTestId('brain-check-submit-failed')).toBeVisible({ timeout: 15_000 });
    await page.getByTestId('brain-check-resend').click();
    // 두 번 채점됐다면 구간 3으로 건너뜁니다.
    await expect(page.getByTestId('brain-check-block')).toHaveText('구간 2/3', { timeout: 10_000 });
  });

  test('뒤로 가기: 게임 중에는 물어보고, 결과에서는 이 앱의 홈으로, 홈에서는 포털로 간다', async ({ page }) => {
    await page.getByTestId(`service-icon-${SLUG}`).first().click(); // 대시보드에서 들어와야 앞 페이지가 있습니다
    await page.getByTestId('brain-check-game-rule').click();
    await page.getByTestId('brain-check-start').click();
    await page.getByTestId('brain-check-practice-skip').click();
    await expect(page.getByTestId('brain-check-ready')).toContainText('다음 칸에 올 그림');
    await expect(page.getByTestId('brain-check-progress')).toHaveText('1 / 10');

    await page.evaluate(() => window.history.back());
    await expect(page.getByTestId('brain-check-leave')).toContainText('시간은 계속 가요');
    // 확인 줄이 떠 있어도 게임은 이어지고, 판이 끝나면 그대로 제출됩니다.
    for (let i = 1; i <= 10; i += 1) {
      await expect(page.getByTestId('brain-check-progress')).toHaveText(`${i} / 10`);
      await page.getByTestId('brain-check-rule-option-0').click();
    }
    await expect(page.getByTestId('brain-check-result')).toBeVisible();
    await expect(page.getByTestId('brain-check-leave')).toHaveCount(0);

    await page.evaluate(() => window.history.back());
    await expect(page.getByTestId('brain-check-home-view')).toBeVisible();

    // 두 번째 판은 뒤로 가기 → 그만두기. 기록은 첫 판 하나뿐입니다.
    await page.getByTestId('brain-check-game-rule').click();
    await page.getByTestId('brain-check-start').click();
    await expect(page.getByTestId('brain-check-progress')).toHaveText('1 / 10');
    await page.evaluate(() => window.history.back());
    await page.getByTestId('brain-check-leave-confirm').click();
    await expect(page.getByTestId('brain-check-home-view')).toBeVisible();
    await page.getByTestId('brain-check-tab-history').click();
    await expect(page.getByTestId('brain-check-history-item')).toHaveCount(1);

    // 버튼으로 홈에 왔을 때 쌓아 둔 칸도 치웠으므로, 한 번만 눌러도 포털로 나갑니다.
    await page.evaluate(() => window.history.back());
    await expect(page.getByTestId(`service-icon-${SLUG}`).first()).toBeVisible();
  });

  test('한 판 더는 연습 없이 시작하고, 변화를 보여 주며, 지난 기록을 다시 열 수 있다', async ({ page }) => {
    await page.goto(`/apps/${SLUG}`);
    // 사람처럼 0.2초 넘게 걸려 답합니다. 너무 빠른 답이 많은 판은 지난번과 견주지 않기 때문입니다.
    const answerAll = async () => {
      for (let i = 1; i <= 10; i += 1) {
        await expect(page.getByTestId('brain-check-progress')).toHaveText(`${i} / 10`);
        await page.waitForTimeout(200);
        await page.getByTestId('brain-check-rule-option-0').click();
      }
      await expect(page.getByTestId('brain-check-result')).toBeVisible();
    };
    await page.getByTestId('brain-check-game-rule').click();
    await expect(page.getByTestId('brain-check-start')).toHaveText('연습하고 시작');
    await page.getByTestId('brain-check-start').click();
    await page.getByTestId('brain-check-practice-skip').click();
    await answerAll();
    await expect(page.getByTestId('brain-check-compare')).toContainText('첫 기록이에요');
    const firstScore = await page.getByTestId('brain-check-score').innerText();
    await page.getByTestId('brain-check-explain').click();
    await expect(page.getByTestId('brain-check-explanation')).toBeVisible();

    // 안내도 연습도 없이 준비 화면으로 바로 갑니다.
    await page.getByTestId('brain-check-retry').click();
    await expect(page.getByTestId('brain-check-ready')).toBeVisible();
    await answerAll();
    // 점수는 판마다 달라, 첫 판 점수가 문구에 이전 기록으로 쓰였는지만 봅니다.
    await expect(page.getByTestId('brain-check-compare')).toHaveText(new RegExp(`(이전 최고|내 최고) ${firstScore}점`));

    // 해 본 게임은 「바로 시작」이 큰 버튼입니다.
    await page.getByTestId('brain-check-guide').click();
    await expect(page.getByTestId('brain-check-start')).toHaveText('바로 시작');
    await page.getByTestId('brain-check-start-practice').click();
    await expect(page.getByTestId('brain-check-practice')).toBeVisible();
    await page.getByTestId('brain-check-quit').click();
    await page.getByTestId('brain-check-leave-confirm').click();

    // 첫 판(목록에서는 두 번째 줄)을 열면 그때의 점수·비교·해설이 그대로 나옵니다.
    await page.getByTestId('brain-check-tab-history').click();
    await expect(page.getByTestId('brain-check-history-item')).toHaveCount(2);
    await page.getByTestId('brain-check-history-item').nth(1).click();
    await expect(page.getByTestId('brain-check-past-note')).toContainText('에 한 판');
    await expect(page.getByTestId('brain-check-past-note')).toBeInViewport(); // 맨 위에서 시작
    await expect(page.getByTestId('brain-check-score')).toHaveText(firstScore);
    await expect(page.getByTestId('brain-check-compare')).toContainText('첫 기록이에요');
    await expect(page.getByTestId('brain-check-explanation')).toBeVisible();
    await expect(page.getByTestId('brain-check-today-note')).toHaveCount(0);
    await page.getByTestId('brain-check-home').click();
    await expect(page.getByTestId('brain-check-tab-history')).toHaveAttribute('aria-selected', 'true');
    await expect(page.getByTestId('brain-check-history-item')).toHaveCount(2);
    await expect(page.getByTestId('brain-check-history-item').first()).toBeInViewport(); // 목록 자리로 돌아옴
  });

  test('틀린 문제 다시 풀기(규칙 찾기): 또 틀린 문제만 이어 풀고, 기록과 해설은 그대로다', async ({ page }) => {
    const modes: string[] = [];
    page.on('request', (r) => {
      if (r.url().includes(`/api/ai-apps/${SLUG}/run`)) modes.push(r.postDataJSON()?.mode);
    });
    await page.goto(`/apps/${SLUG}`);
    await page.getByTestId('brain-check-game-rule').click();
    await page.getByTestId('brain-check-start').click();
    await page.getByTestId('brain-check-practice-skip').click();
    for (let i = 1; i <= 10; i += 1) {
      await expect(page.getByTestId('brain-check-progress')).toHaveText(`${i} / 10`);
      await page.getByTestId('brain-check-rule-option-0').click();
    }
    await expect(page.getByTestId('brain-check-result')).toBeVisible();
    const score = await page.getByTestId('brain-check-score').innerText();
    await page.getByTestId('brain-check-explain').click();
    await expect(page.getByTestId('brain-check-explanation')).toBeVisible();

    // 보기 섞기를 예측할 수 있게 난수를 0으로 고정합니다. 그러면 원래 k번 보기는 (k + 3) % 4번 자리로 갑니다.
    await page.evaluate(() => {
      Math.random = () => 0;
    });
    modes.length = 0;
    const reviewed = page.waitForResponse((r) => r.request().postDataJSON()?.mode === 'review');
    await page.getByTestId('brain-check-wrong-start').click();
    const items: { answer: number }[] = (await (await reviewed).json()).result.items;
    const right = (i: number) => (items[i].answer + 3) % 4;
    const answer = async (i: number, total: number, option: number, correct: boolean) => {
      await expect(page.getByTestId('brain-check-progress')).toHaveText(`${i + 1} / ${total}`);
      await page.getByTestId(`brain-check-rule-option-${option}`).click();
      await expect(page.getByTestId('brain-check-practice-feedback')).toHaveAttribute('data-correct', String(correct));
      await page.getByTestId('brain-check-practice-next').click();
    };

    // 첫 문제만 또 틀립니다.
    await expect(page.getByTestId('brain-check-wrong-retry')).toContainText('점수에 들어가지 않아요');
    await expect(page.getByTestId('brain-check-result')).toBeHidden();
    await answer(0, items.length, (right(0) + 1) % 4, false);
    for (let i = 1; i < items.length; i += 1) await answer(i, items.length, right(i), true);
    await expect(page.getByTestId('brain-check-wrong-done')).toContainText(
      `${items.length}문제 중 ${items.length - 1}문제를 맞혔어요`
    );
    await page.getByTestId('brain-check-wrong-again').click();
    // 섞인 보기를 한 번 더 섞으므로 자리도 한 번 더 옮겨집니다.
    await answer(0, 1, (right(0) + 3) % 4, true);
    await expect(page.getByTestId('brain-check-wrong-done')).toContainText('틀렸던 문제를 맞혔어요!');
    await expect(page.getByTestId('brain-check-wrong-again')).toHaveCount(0);

    // 돌아오면 점수·해설·틀린 개수가 그대로이고, 서버에는 문제를 읽는 요청만 갔습니다.
    await page.getByTestId('brain-check-wrong-back').click();
    await expect(page.getByTestId('brain-check-score')).toHaveText(score);
    await expect(page.getByTestId('brain-check-explanation')).toBeVisible();
    await expect(page.getByTestId('brain-check-wrong-start')).toHaveText(`틀린 문제 다시 풀기 (${items.length})`);
    await expect(page.getByTestId('brain-check-wrong-start')).toBeInViewport();
    expect(modes).toEqual(['review']);

    // 지난 기록에서 열어도 다시 풀 수 있고, 기록은 한 판뿐입니다.
    await page.getByTestId('brain-check-home').click();
    await page.getByTestId('brain-check-tab-history').click();
    await expect(page.getByTestId('brain-check-history-item')).toHaveCount(1);
    await page.getByTestId('brain-check-history-item').click();
    // 문제를 불러오는 사이에 나가면, 늦게 온 응답이 다시 풀기 화면을 띄우지 않습니다.
    await page.route('**/api/ai-apps/app-12/**', async (route) => {
      if (route.request().postDataJSON()?.mode === 'review') await new Promise((done) => setTimeout(done, 1000));
      await route.continue();
    });
    const late = page.waitForResponse((r) => r.request().postDataJSON()?.mode === 'review');
    await page.getByTestId('brain-check-wrong-start').click();
    await page.getByTestId('brain-check-home').click();
    await late;
    await page.waitForTimeout(300);
    await expect(page.getByTestId('brain-check-home-view')).toBeVisible();
    await page.getByTestId('brain-check-history-item').click();
    await page.getByTestId('brain-check-wrong-start').click();
    await expect(page.getByTestId('brain-check-progress')).toHaveText(`1 / ${items.length}`);
  });

  test('틀린 문제 다시 풀기(도형 회전): 키보드로 답하고, 뒤로 가기는 결과로 돌아온다', async ({ page }) => {
    await page.getByTestId(`service-icon-${SLUG}`).first().click();
    await page.getByTestId('brain-check-game-rotation').click();
    await page.getByTestId('brain-check-start').click();
    await page.getByTestId('brain-check-practice-skip').click();
    for (let i = 1; i <= 20; i += 1) {
      await expect(page.getByTestId('brain-check-progress')).toHaveText(`${i} / 20`);
      await page.waitForTimeout(200); // 0.15초 미만이면 맞아도 틀린 문제가 되어, 정답 개수가 10개로 정해지지 않습니다
      await page.keyboard.press('f');
    }
    // 뒤집힌 문항이 늘 10개라 전부 「같아요」로 답하면 10개를 틀립니다. 그 10개의 정답은 모두 「뒤집혔어요」(J)입니다.
    await expect(page.getByTestId('brain-check-wrong-start')).toHaveText('틀린 문제 다시 풀기 (10)');
    await page.getByTestId('brain-check-wrong-start').click();
    await expect(page.getByTestId('brain-check-progress')).toHaveText('1 / 10');
    await page.keyboard.press('f');
    await expect(page.getByTestId('brain-check-practice-feedback')).toHaveAttribute('data-correct', 'false');
    await expect(page.getByTestId('brain-check-rotation-restored')).toBeVisible();
    await page.keyboard.press('Enter');

    // 기록할 것이 없으므로 묻지 않고 결과로 돌아오고, 한 번 더 누르면 홈입니다.
    await page.evaluate(() => window.history.back());
    await expect(page.getByTestId('brain-check-result')).toBeVisible();
    await expect(page.getByTestId('brain-check-leave')).toHaveCount(0);
    await expect(page.getByTestId('brain-check-wrong-start')).toBeInViewport();

    // 다시 들어가면 처음부터입니다. 이번에는 모두 맞힙니다.
    await page.getByTestId('brain-check-wrong-start').click();
    for (let i = 1; i <= 10; i += 1) {
      await expect(page.getByTestId('brain-check-progress')).toHaveText(`${i} / 10`);
      await page.keyboard.press('j');
      await expect(page.getByTestId('brain-check-practice-feedback')).toHaveAttribute('data-correct', 'true');
      await page.keyboard.press('Enter');
    }
    await expect(page.getByTestId('brain-check-wrong-done')).toContainText('틀렸던 10문제를 모두 맞혔어요!');
    await page.getByTestId('brain-check-wrong-back').click();
    await page.evaluate(() => window.history.back());
    await expect(page.getByTestId('brain-check-home-view')).toBeVisible();
  });

  test('모두 맞힌 판에는 틀린 문제 버튼이 없다', async ({ page }) => {
    // 정답은 화면에 오지 않으므로, 제출 응답만 「모두 맞힘」으로 바꿔 화면을 확인합니다.
    await page.route('**/api/ai-apps/app-12/**', async (route) => {
      if (route.request().postDataJSON()?.mode !== 'submit') return route.continue();
      const res = await route.fetch();
      const body = await res.json();
      body.result.items.forEach((it: { correct: boolean }) => {
        it.correct = true;
      });
      return route.fulfill({ response: res, json: body });
    });
    await page.goto(`/apps/${SLUG}`);
    await page.getByTestId('brain-check-game-rule').click();
    await page.getByTestId('brain-check-start').click();
    await page.getByTestId('brain-check-practice-skip').click();
    for (let i = 1; i <= 10; i += 1) {
      await expect(page.getByTestId('brain-check-progress')).toHaveText(`${i} / 10`);
      await page.getByTestId('brain-check-rule-option-0').click();
    }
    await expect(page.getByTestId('brain-check-result')).toBeVisible();
    await expect(page.getByTestId('brain-check-wrong-start')).toHaveCount(0);
    await expect(page.getByTestId('brain-check-review-toggle')).toHaveCount(0);
  });

  test('서비스 오류는 이 앱 안에서만 격리된다', async ({ page }) => {
    await page.route('**/api/ai-apps/app-12/**', (route) =>
      route.fulfill({
        status: 500,
        contentType: 'application/json',
        body: JSON.stringify({ detail: 'injected' }),
      })
    );
    await page.getByTestId(`service-icon-${SLUG}`).first().click();
    await expect(page.getByTestId('service-error-fallback')).toBeVisible();
    await expect(page.getByTestId('fallback-back-to-dashboard-btn')).toBeVisible();
  });
});
