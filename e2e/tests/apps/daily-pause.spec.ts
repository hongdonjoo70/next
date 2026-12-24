import { test, expect, type Page } from '@playwright/test';
import { execFileSync } from 'child_process';
import path from 'path';
import {
  BACKEND_URL,
  loginViaUI,
  registerUserViaApi,
  resetTestDb,
  resolvePythonExe,
} from '../../fixtures/auth.fixture';

// daily-pause 단독 스펙: npx playwright test tests/apps/daily-pause.spec.ts
// 모킹은 반드시 '**/api/ai-apps/<서비스 주소>/**' 로만 한정합니다.
// SLUG: 포털에 등록된 서비스 주소 (개발 포털 'daily-pause', 팀 포털 'app-06')
// ID: 화면 요소(data-testid) 앞머리. 앱 안에서 정한 값이라 포털과 상관없이 같습니다.
const SLUG = 'app-06';
const ID = 'daily-pause';
const user = {
  username: 'daily_pause_e2e',
  name: '오늘의 쉼표 E2E',
  email: 'daily_pause_e2e@example.com',
  password: 'Password!123',
};

// 「내 장식」 목록에서 그 장식의 번호(piece id)를 읽는다. 같은 장식이 여러 개면 nth번째(교환 순서).
async function pieceIdOf(page: Page, decor: string, nth = 0) {
  const el = page.locator(`[data-testid^="${ID}-garden-decor-piece-"][data-decor="${decor}"]`).nth(nth);
  return (await el.getAttribute('data-testid'))!.split('-').pop()!;
}

// 쉼 포인트가 필요한 E2E(§17)용: 만개해 도감에 담은 튤립 화분(물 30방울) + 지금 키우는 씨앗 화분을 서비스 DB에 직접 적는다.
// 포인트는 서버가 이 기록에서 계산하므로(튤립 60 + 새 꽃 뱃지 20 = 80P), 교환·놓기는 실제 서버 판정을 그대로 거친다.
// 브라우저로 물을 30번 주려면 하루 물 제한 때문에 며칠이 걸려서 기록을 바로 넣는다.
function seedFinishedTulip(username: string) {
  const backendDir = path.resolve(__dirname, '../../../backend');
  const script = `
import sqlite3, sys
core = sqlite3.connect(sys.argv[1])
uid = core.execute("SELECT id FROM users WHERE username=?", (sys.argv[3],)).fetchone()[0]
core.close()
conn = sqlite3.connect(sys.argv[2])
cur = conn.execute("INSERT INTO app_daily_pause_garden_pots (user_id, pot_no, seed_kind, flower, planted_at, collected_at) "
                   "VALUES (?, 1, 'chosen', 'tulip', '2026-11-01 00:00:00', '2026-11-05 00:00:00')", (uid,))
pot_id = cur.lastrowid
for n in range(30):
    conn.execute("INSERT INTO app_daily_pause_garden_waters (user_id, pot_id, day, seq, watered_at) VALUES (?, ?, ?, ?, '2026-11-01 00:00:00')",
                 (uid, pot_id, f"2026-11-0{1 + n // 10}", n % 10 + 1))
conn.execute("INSERT INTO app_daily_pause_garden_pots (user_id, pot_no, seed_kind, flower, planted_at, collected_at) "
             "VALUES (?, 2, 'random', 'iris', '2026-11-06 00:00:00', NULL)", (uid,))
conn.commit()
conn.close()
`;
  execFileSync(
    resolvePythonExe(),
    ['-c', script, path.join(backendDir, 'test_app.db'), path.join(backendDir, 'test_service_dbs', 'daily_pause.db'), username],
    { cwd: backendDir },
  );
}

// 만개 직전(29방울) 튤립 화분을 지난달 기록으로 적는다 (§23). 마지막 한 방울은 화면에서 실제로 준다.
function seedAlmostBloomed(username: string) {
  const backendDir = path.resolve(__dirname, '../../../backend');
  const script = `
import sqlite3, sys
core = sqlite3.connect(sys.argv[1])
uid = core.execute("SELECT id FROM users WHERE username=?", (sys.argv[3],)).fetchone()[0]
core.close()
conn = sqlite3.connect(sys.argv[2])
pot_id = conn.execute("INSERT INTO app_daily_pause_garden_pots (user_id, pot_no, seed_kind, flower, planted_at) "
                      "VALUES (?, 1, 'chosen', 'tulip', '2026-11-01 00:00:00')", (uid,)).lastrowid
for n in range(29):
    conn.execute("INSERT INTO app_daily_pause_garden_waters (user_id, pot_id, day, seq, watered_at) VALUES (?, ?, ?, ?, '2026-11-01 00:00:00')",
                 (uid, pot_id, f"2026-11-0{1 + n // 10}", n % 10 + 1))
conn.commit()
conn.close()
`;
  execFileSync(
    resolvePythonExe(),
    ['-c', script, path.join(backendDir, 'test_app.db'), path.join(backendDir, 'test_service_dbs', 'daily_pause.db'), username],
    { cwd: backendDir },
  );
}

test.describe('오늘의 쉼표 (daily-pause)', () => {
  test.beforeEach(async ({ page, request }) => {
    resetTestDb();
    await registerUserViaApi(request, user);
    await loginViaUI(page, { username: user.username, password: user.password });
    await page.getByTestId(`service-icon-${SLUG}`).first().click();
    await expect(page).toHaveURL(new RegExp(`/apps/${SLUG}`));
    await expect(page.getByTestId(`app-workspace-${SLUG}`)).toBeVisible();
  });

  // 응답을 고쳐 주는 route는 route.fetch()로 실제 서버를 부른다. 테스트가 끝나는 순간 그 요청이
  // 아직 진행 중이면 "Test ended" 오류가 나서, 다음 테스트의 실패로 잘못 잡힌다(가끔만 실패).
  // 테스트마다 끝에서 route를 걷어 내고, 진행 중이던 요청의 오류는 무시한다.
  test.afterEach(async ({ page }) => {
    await page.unrouteAll({ behavior: 'ignoreErrors' });
  });

  test('별자리 운세를 보여 준다 (백엔드 Mock 모드)', async ({ page }) => {
    await page.getByTestId(`${ID}-zodiac-month-3`).click();
    await page.getByTestId(`${ID}-zodiac-day-14`).click();
    // 고르는 즉시 별자리를 미리 보여 준다
    await expect(page.getByTestId(`${ID}-zodiac-preview`)).toContainText('물고기자리');
    await page.getByTestId(`${ID}-zodiac-submit`).click();

    const result = page.getByTestId(`${ID}-fortune-result`);
    await expect(result).toBeVisible();
    await expect(result).toContainText('물고기자리');
    // 총운은 100점 게이지: 「82/100 좋음」처럼 숫자·단계 이름과 막대(meter)
    const overall = page.getByTestId(`${ID}-fortune-overall`);
    await expect(overall).toContainText(/\d+\/100(아주 좋음|좋음|보통|숨 고르기|쉬어 가기)/);
    const now = Number(await overall.getByRole('meter').getAttribute('aria-valuenow'));
    expect(now).toBeGreaterThanOrEqual(30);
    expect(now).toBeLessThanOrEqual(100);
    await expect(page.getByTestId(`${ID}-fortune-message`)).toContainText('(예시 문장)');
  });

  test('사주 일주와 시주를 보여 준다', async ({ page }) => {
    await page.getByTestId(`${ID}-tab-saju`).click();
    await page.getByTestId(`${ID}-saju-year`).selectOption('2000');
    await page.getByTestId(`${ID}-saju-month`).selectOption('1');
    await page.getByTestId(`${ID}-saju-day`).selectOption('1');
    await page.getByTestId(`${ID}-saju-sijin-6`).click(); // 오시(11~13시) → 서버에는 12시로 보낸다
    await expect(page.getByTestId(`${ID}-saju-preview`)).toContainText('2000년 1월 1일, 오시');
    await page.getByTestId(`${ID}-saju-submit`).click();

    const result = page.getByTestId(`${ID}-fortune-result`).filter({ hasText: '일주' });
    await expect(result).toBeVisible();
    await expect(result).toContainText('戊午');
    await expect(result).toContainText('시주');
  });

  test('운세 기간: 이번 주 막대 7칸 → 다음 달 달력, 사주 월간 관계 분포', async ({ page }) => {
    await page.getByTestId(`${ID}-zodiac-month-3`).click();
    await page.getByTestId(`${ID}-zodiac-day-14`).click();
    await page.getByTestId(`${ID}-zodiac-period-week`).click();
    await expect(page.getByTestId(`${ID}-zodiac-submit`)).toHaveText('물고기자리의 이번 주 읽기');
    await page.getByTestId(`${ID}-zodiac-submit`).click();

    // 이번 주: 월~일 7칸, 오늘이 그 안에 있다 (실제 날짜를 쓰므로 모양만 확인)
    const week = page.getByTestId(`${ID}-zodiac-week`);
    await expect(week).toBeVisible();
    await expect(week.locator(`[data-testid^="${ID}-zodiac-day-"]`)).toHaveCount(7);
    await expect(week).toContainText('오늘');
    await expect(page.getByTestId(`${ID}-fortune-range`)).toContainText('이번 주');
    await expect(page.getByTestId(`${ID}-fortune-message`)).toContainText('이번 주');

    // 막대를 누르면 그날 점수·설명이 열리고, 같은 막대를 다시 누르면 닫힌다
    const detail = page.getByTestId(`${ID}-zodiac-selected-day`);
    await expect(detail).toHaveCount(0);
    const firstBar = week.locator(`[data-testid^="${ID}-zodiac-day-"]`).first();
    await firstBar.click();
    await expect(firstBar).toHaveAttribute('aria-pressed', 'true');
    await expect(detail).toContainText('(월)');
    await expect(detail).toContainText(/총운 \d+점 · /);
    await firstBar.click();
    await expect(detail).toHaveCount(0);

    // 결과를 본 뒤에는 기간 단추만 눌러도 같은 생일로 바로 다시 보여 준다
    await page.getByTestId(`${ID}-zodiac-period-month`).click();
    await page.getByTestId(`${ID}-zodiac-offset-1`).click();
    const month = page.getByTestId(`${ID}-zodiac-calendar`);
    await expect(page.getByTestId(`${ID}-fortune-range`)).toContainText('다음 달');
    const days = await month.locator(`[data-testid^="${ID}-zodiac-day-"]`).count();
    expect(days).toBeGreaterThanOrEqual(28);
    expect(days).toBeLessThanOrEqual(31);
    await expect(page.getByTestId(`${ID}-zodiac-best-days`)).toContainText('월');

    // 사주 월간: 날마다의 관계를 세어 합이 그 달 날짜 수가 된다
    await page.getByTestId(`${ID}-tab-saju`).click();
    await page.getByTestId(`${ID}-saju-year`).selectOption('2000');
    await page.getByTestId(`${ID}-saju-month`).selectOption('1');
    await page.getByTestId(`${ID}-saju-day`).selectOption('1');
    await page.getByTestId(`${ID}-saju-period-month`).click();
    await expect(page.getByTestId(`${ID}-saju-preview`)).toContainText('당신의 이번 달');
    await page.getByTestId(`${ID}-saju-submit`).click();
    const rel = page.getByTestId(`${ID}-saju-relations`);
    await expect(rel).toBeVisible();
    const total = (await rel.innerText()).match(/(\d+)일/g)!.reduce((a, x) => a + parseInt(x, 10), 0);
    const sajuDays = await page.getByTestId(`${ID}-saju-calendar`).locator(`[data-testid^="${ID}-saju-day-"]`).count();
    expect(total).toBe(sajuDays);

    // 사주 달력의 날짜를 누르면 그날의 관계 이름과 설명까지 보인다
    await page.getByTestId(`${ID}-saju-calendar`).locator(`[data-testid^="${ID}-saju-day-"]`).nth(9).click();
    await expect(page.getByTestId(`${ID}-saju-selected-day`)).toContainText(/날 — /);
  });

  test('일하는 스타일: 안내 → 40문항 → 결과', async ({ page }) => {
    await page.getByTestId(`${ID}-tab-test`).click();
    await expect(page.getByTestId(`${ID}-test-notice`)).toContainText('따돌리는');
    await page.getByTestId(`${ID}-test-start`).click();

    // 고르면 다음 문항으로 넘어간다. 40개 모두 '확실히 A'로 답한다.
    for (let i = 1; i <= 40; i++) {
      await expect(page.getByTestId(`${ID}-test-progress`)).toHaveText(`${i} / 40`);
      await page.getByTestId(`${ID}-test-option-2`).click();
    }
    // 이전으로 돌아가도 답이 남아 있다
    await page.getByTestId(`${ID}-test-prev`).click();
    await expect(page.getByTestId(`${ID}-test-option-2`)).toHaveAttribute('aria-checked', 'true');

    await page.getByTestId(`${ID}-test-submit`).click();
    await expect(page.getByTestId(`${ID}-test-result`)).toBeVisible();
    await expect(page.getByTestId(`${ID}-test-type-code`)).toHaveText(/^[ST][PR][DC][QX]$/);
  });

  test('타로: 섞기 → 22장 펼치기 → 세 장 고르기 → 그림 카드, 새로고침하면 오늘 뽑은 카드로 잠긴다', async ({ page }) => {
    await page.getByTestId(`${ID}-tab-tarot`).click();
    await page.getByTestId(`${ID}-tarot-topic-work`).click();
    await page.getByTestId(`${ID}-tarot-spread-three`).click();
    await page.getByTestId(`${ID}-tarot-shuffle`).click();

    // 섞기가 끝나면 뒷면 22장이 펼쳐진다
    await expect(page.locator(`[data-testid^="${ID}-tarot-slot-"]`)).toHaveCount(22);
    const open = page.getByTestId(`${ID}-tarot-open`);
    await expect(open).toBeDisabled();
    // 부채꼴에서는 카드가 겹쳐 있어 마우스로 가운데를 누르면 옆 카드가 눌린다. 키보드(Enter)로 고른다 — 키보드 접근성 확인도 겸한다.
    const pick = (i: number) => page.getByTestId(`${ID}-tarot-slot-${i}`).press('Enter');
    for (const i of [3, 11, 18]) {
      await pick(i);
    }
    // 세 장을 다 고르면 나머지 카드는 더 고를 수 없고, 고른 카드를 다시 누르면 취소된다
    await expect(page.getByTestId(`${ID}-tarot-slot-0`)).toBeDisabled();
    await pick(18);
    await expect(open).toBeDisabled();
    await pick(20);
    await expect(page.getByTestId(`${ID}-tarot-slot-20`)).toHaveAttribute('aria-pressed', 'true');
    await open.click();

    for (let i = 0; i < 3; i++) {
      await expect(page.getByTestId(`${ID}-tarot-card-${i}`)).toBeVisible();
      await expect(page.getByTestId(`${ID}-tarot-image-${i}`)).toHaveAttribute('src', /\d\d.*\.jpg/);
    }
    await expect(page.getByTestId(`${ID}-tarot-card-0`)).toContainText('지금');
    await expect(page.getByTestId(`${ID}-tarot-message`)).toContainText('(예시 문장) 오늘 당신에게 온 카드는');
    await expect(page.getByTestId(`${ID}-tarot-attribution`)).toContainText('public domain');
    await expect(page.getByTestId(`${ID}-tarot-locked`)).toHaveCount(0);
    const first = await page.getByTestId(`${ID}-tarot-message`).textContent();

    // 새로고침 뒤 같은 주제·방식으로 들어가면 섞기 없이 오늘 뽑은 카드가 바로 나온다
    await page.reload();
    await page.getByTestId(`${ID}-tab-tarot`).click();
    await page.getByTestId(`${ID}-tarot-topic-work`).click();
    await page.getByTestId(`${ID}-tarot-spread-three`).click();
    await expect(page.getByTestId(`${ID}-tarot-locked`)).toContainText('오늘 이미 뽑은 카드');
    await expect(page.getByTestId(`${ID}-tarot-shuffle`)).toHaveCount(0);
    await expect(page.getByTestId(`${ID}-tarot-message`)).toHaveText(first ?? '');
  });

  test('타로 주간·월간: 이번 주 세 장(초반·중반·후반) → 새로고침 뒤 잠김, 다음 달·오늘은 따로 뽑는다', async ({ page }) => {
    const T = `${ID}-tarot`;
    await page.getByTestId(`${ID}-tab-tarot`).click();
    await page.getByTestId(`${T}-period-week`).click();
    await expect(page.getByTestId(`${T}-topic-today`)).toHaveText('한 주 전체');
    await expect(page.getByTestId(`${T}-limit`)).toContainText('한 주에 한 번');
    await page.getByTestId(`${T}-spread-three`).click();
    await page.getByTestId(`${T}-shuffle`).click();
    for (const i of [2, 9, 15]) await page.getByTestId(`${T}-slot-${i}`).press('Enter');
    await page.getByTestId(`${T}-open`).click();
    for (const [i, label] of ['초반', '중반', '후반'].entries()) {
      await expect(page.getByTestId(`${T}-card-${i}`)).toContainText(label);
    }
    await expect(page.getByTestId(`${T}-result`)).toContainText('이번 주 (');
    await expect(page.getByTestId(`${T}-message`)).toContainText('이번 주에 당신에게 온 카드는');

    await page.reload();
    await page.getByTestId(`${ID}-tab-tarot`).click();
    await page.getByTestId(`${T}-spread-three`).click();
    await expect(page.getByTestId(`${T}-shuffle`)).toBeEnabled(); // 오늘 타로는 아직 뽑지 않았다
    await page.getByTestId(`${T}-period-week`).click();
    await expect(page.getByTestId(`${T}-locked`)).toContainText('이번 주 카드는 이미 뽑았어요');

    // 휴대폰 폭에서 다음 달 한 장
    await page.setViewportSize({ width: 375, height: 812 });
    await page.getByTestId(`${T}-period-month`).click();
    await page.getByTestId(`${T}-offset-1`).click();
    await page.getByTestId(`${T}-spread-one`).click();
    await page.getByTestId(`${T}-shuffle`).click();
    await page.getByTestId(`${T}-slot-4`).press('Enter');
    await page.getByTestId(`${T}-open`).click();
    await expect(page.getByTestId(`${T}-card-0`)).toContainText('다음 달의 카드');
    const box = (await page.getByTestId(`${T}-result`).boundingBox())!;
    expect(box.x + box.width).toBeLessThanOrEqual(375);
  });

  test('지난 운세: 켜야 남고, 달력에서 다시 보고, 지운 타로는 되살아나지 않는다 (휴대폰 폭 포함)', async ({ page }) => {
    const id = (s: string) => page.getByTestId(`${ID}-${s}`);
    const fortune = async () => {
      await id('tab-zodiac').click();
      await id('zodiac-month-7').click();
      await id('zodiac-day-1').click();
      // 앞서 본 결과가 화면에 남아 있어, 보이는지로는 새 결과인지 알 수 없다. 응답이 온 것을 기다린다.
      const done = page.waitForResponse((r) => r.url().endsWith('/run') && !!r.request().postData()?.includes('"zodiac"'));
      await id('zodiac-submit').click();
      await done;
      await expect(id('fortune-result')).toBeVisible();
    };
    await fortune(); // 켜기 전에 본 것은 남지 않는다

    await id('history-open').click();
    await expect(id('history-intro')).toContainText('생년월일과 별자리·일주 이름은 저장하지 않아요');
    await expect(id('history-calendar')).toHaveCount(0);
    await id('history-on').click();
    await expect(id('history-hint')).toContainText('남긴 기록이 없어요');
    await id('history-back').click();

    await fortune();
    const score = (await id('fortune-overall').innerText()).match(/\d+/)![0];
    await id('tab-tarot').click();
    await id('tarot-shuffle').click();
    await id('tarot-slot-4').press('Enter'); // 펼친 카드가 서로 겹쳐 마우스로는 옆 카드에 가릴 수 있다
    await id('tarot-open').click();
    await expect(id('tarot-result')).toBeVisible();
    const card = await id('tarot-result').getByRole('img').first().getAttribute('alt');

    await id('history-open').click();
    await expect(id('tab-zodiac')).toBeHidden();
    const cells = id('history-calendar').locator('button:not([disabled])');
    await expect(cells).toHaveCount(1);
    await expect(cells).toHaveAttribute('aria-label', new RegExp(`총운 ${score}점, 타로 1번`));
    await cells.click();
    await expect(id('history-zodiac')).toContainText(score);
    await expect(id('history-tarot-today-one').getByRole('img')).toHaveAttribute('alt', card!);
    await expect(id('history-next')).toBeDisabled();
    await id('history-kind-saju').click();
    await expect(cells).toHaveAttribute('aria-label', /타로 1번/); // 사주는 보지 않아 점수 없이 타로 표시만

    await page.setViewportSize({ width: 375, height: 812 });
    // 페이지 전체가 아니라 이 화면만 잰다: 포털 공통 머리말의 폭은 이 서비스가 정하지 않는다.
    const over = await id('history').evaluate((el) =>
      [el, ...el.querySelectorAll('*')].filter((e) => e.getBoundingClientRect().right > window.innerWidth).length
    );
    expect(over).toBe(0);

    // 하루치 지우기 → 타로 탭이 오늘 카드를 다시 불러와도 기록은 되살아나지 않는다
    await id('history-delete-day').click();
    await id('history-delete-day-yes').click();
    await expect(cells).toHaveCount(0);
    await page.reload();
    await id('tab-tarot').click();
    await expect(id('tarot-locked')).toBeVisible();
    await id('history-open').click();
    await expect(id('history-hint')).toContainText('남긴 기록이 없어요');

    // 이전 달로 넘겼다 돌아오기, 그만 남기기
    const month = await id('history-month').innerText();
    await id('history-prev').click();
    await expect(id('history-month')).not.toHaveText(month);
    await id('history-next').click();
    await expect(id('history-month')).toHaveText(month);
    await id('history-off').click();
    await expect(id('history-intro')).toBeVisible();
  });

  test('쉼 화분: 만개하면 바로 보상을 받고, 계속 키우거나 새 씨앗을 고른다', async ({ page }) => {
    const g = (s: string) => page.getByTestId(`${ID}-garden-${s}`);
    // 서비스 표는 처음 쓸 때 만들어지므로, 화분 탭을 한 번 연 뒤에 기록을 적는다.
    await page.getByTestId(`${ID}-tab-garden`).click();
    await expect(g('message')).toBeVisible();
    seedAlmostBloomed(user.username);
    await page.reload();
    await page.getByTestId(`${ID}-tab-garden`).click();
    await g('water').click();

    // 고르기 전에 이미 뱃지·화분·포인트를 받았다
    await expect(g('stage')).toHaveText('만개');
    await expect(g('new-badges')).toBeVisible();
    await expect(g('new-pots')).toBeVisible();
    await expect(g('notice')).toContainText('+50 포인트');
    await expect(g('after-bloom')).toBeVisible();
    await expect(g('water')).toHaveCount(0);

    // 새 씨앗은 한 번 더 묻고, 취소하면 그대로다
    await g('leave').click();
    await expect(g('leave-confirm')).toContainText('분홍 튤립을 화분에서 빼고');
    await g('leave-no').click();
    await g('keep').click();
    await expect(g('kept')).toHaveText('함께한 지 1일 · 만개 뒤 물 0번');
    await expect(g('after-bloom')).toHaveCount(0);
    await g('water').click();
    await expect(g('kept')).toHaveText('함께한 지 1일 · 만개 뒤 물 1번');

    // 새로고침해도 꽃과 선택이 남는다
    await page.reload();
    await page.getByTestId(`${ID}-tab-garden`).click();
    await expect(g('kept')).toHaveText('함께한 지 1일 · 만개 뒤 물 1번');
    await expect(g('stage')).toHaveText('만개');

    await g('leave').click();
    await g('leave-yes').click();
    await expect(g('message')).toContainText('도감에 남아 있어요');
    await expect(g('pot')).toHaveCount(0);
  });

  test('쉼 화분: 씨앗 심기 → 기본 물 3번 → 미션(운세)으로 물 받기, 머리말 화분과 새로고침 뒤에도 유지', async ({ page }) => {
    const G = `${ID}-garden`;
    // 처음에는 씨앗이 없어 머리말 화분이 '씨앗 심기'를 안내한다
    await expect(page.getByTestId(`${ID}-minipot`)).toContainText('씨앗 심기');
    await page.getByTestId(`${ID}-minipot`).click();
    await expect(page.getByTestId(`${G}-seed-picker`)).toBeVisible();
    await expect(page.getByTestId(`${G}-plant`)).toBeDisabled();

    await page.getByTestId(`${G}-seed-tulip`).click();
    await expect(page.getByTestId(`${G}-plant`)).toContainText('튤립 심기');
    await page.getByTestId(`${G}-plant`).click();
    await expect(page.getByTestId(`${G}-stage`)).toHaveText('씨앗');
    await expect(page.getByTestId(`${G}-drops`)).toContainText('0 / 30방울');
    // 화분 아래에는 응원 글귀: 씨앗 단계 글귀로 시작해 물을 줄 때마다 바뀐다
    await expect(page.getByTestId(`${G}-cheer`)).toContainText('시작은 늘 작아요');

    // 기다리지 않고 기본 물 3번을 바로 줄 수 있다
    const water = page.getByTestId(`${G}-water`);
    await expect(water).toContainText('남은 물 3');
    await water.click();
    await expect(page.getByTestId(`${G}-drops`)).toContainText('1 / 30방울');
    await expect(page.getByTestId(`${G}-notice`)).toContainText('한 방울');
    await expect(page.getByTestId(`${G}-cheer`)).not.toContainText('시작은 늘 작아요');
    await expect(page.getByTestId(`${G}-meaning`)).toHaveCount(0); // 꽃말은 만개 때만
    for (const n of [2, 3]) {
      await expect(water).toBeEnabled(); // 물 주는 애니메이션이 끝나면 다시 누를 수 있다
      await water.click();
      await expect(page.getByTestId(`${G}-drops`)).toContainText(`${n} / 30방울`);
    }
    await expect(water).toBeDisabled();
    await expect(water).toContainText('미션을 하면');
    await expect(page.getByTestId(`${ID}-minipot-today`)).toHaveText('💧 0');

    // 미션: 「하러 가기」 → 운세 보기 → 화분으로 돌아와 「물 받기」 → 한 방울 더
    await expect(page.getByTestId(`${G}-mission-fortune-1`)).toHaveAttribute('data-done', 'false');
    await page.getByTestId(`${G}-go-fortune-1`).click();
    await page.getByTestId(`${ID}-zodiac-month-3`).click();
    await page.getByTestId(`${ID}-zodiac-day-14`).click();
    await page.getByTestId(`${ID}-zodiac-submit`).click();
    await expect(page.getByTestId(`${ID}-fortune-result`)).toBeVisible();
    await page.getByTestId(`${ID}-tab-garden`).click();
    await page.getByTestId(`${G}-claim-fortune-1`).click();
    await expect(page.getByTestId(`${G}-notice`)).toContainText('물을 한 번 받았어요');
    await expect(page.getByTestId(`${ID}-minipot-today`)).toHaveText('💧 1');
    await water.click();
    await expect(page.getByTestId(`${G}-drops`)).toContainText('4 / 30방울');

    // 새로고침해도 방울·받은 미션은 서버 기록을 따른다
    await page.reload();
    await page.getByTestId(`${ID}-tab-garden`).click();
    await expect(page.getByTestId(`${G}-drops`)).toContainText('4 / 30방울');
    await expect(page.getByTestId(`${G}-water`)).toBeDisabled();
    await expect(page.getByTestId(`${G}-mission-fortune-1`)).toContainText('받았어요');
    await expect(page.getByTestId(`${G}-book-tulip`)).toHaveAttribute('data-collected', 'false');
  });

  test('쉼 화분 뱃지: 마우스 올리면 통계 말풍선, 누르면 고정·Esc로 닫기, 좁은 화면에서도 화면 안', async ({ page }) => {
    const G = `${ID}-garden`;
    // 뱃지는 만개(30방울)해야 받으므로, 실제 서버 응답에 뱃지만 덧붙인다. 모킹은 이 서비스 주소로만 한정한다.
    // 맨 왼쪽은 이름이 짧은(버튼이 좁은) 뱃지에 긴 안내 문구(percent=null)를 넣어, 말풍선을 가운데 맞추면
    // 화면 왼쪽 밖으로 넘치는 경우를 재현한다.
    const badges = [
      { id: 'flower:daisy', kind: 'flower', flower: 'daisy', name: '데이지 뱃지', earned_on: '2026-12-01', holders: 3, my_rank: 2, percent: null },
      { id: 'flower:sunflower', kind: 'flower', flower: 'sunflower', name: '해바라기 뱃지', earned_on: '2026-12-02', holders: 12, my_rank: 3, percent: 18 },
    ];
    await page.route(`**/api/ai-apps/${SLUG}/**`, async (route) => {
      const response = await route.fetch();
      const json = await response.json();
      if (json?.result?.garden) json.result.garden.badges = badges;
      await route.fulfill({ response, json });
    });
    await page.setViewportSize({ width: 320, height: 720 }); // 좁은 휴대폰
    await page.reload();
    await page.getByTestId(`${ID}-tab-garden`).click();

    const daisy = page.getByTestId(`${G}-badge-flower-daisy`);
    const tip = page.getByTestId(`${G}-badge-stats-flower-daisy`);
    await expect(daisy).toBeVisible();
    await expect(tip).toHaveCount(0);

    // 마우스를 올리면 열리고(화면 안에 들어옴), 치우면 닫힌다
    await daisy.hover();
    await expect(tip).toContainText('3명이 받았어요');
    await expect(tip).toContainText('나는 2번째');
    await expect(tip).toContainText('아직 함께 키우는 사람이 적어요'); // 심어 본 사람이 적으면 % 대신 안내
    const box = await tip.boundingBox();
    expect(box!.x).toBeGreaterThanOrEqual(0);
    expect(box!.x + box!.width).toBeLessThanOrEqual(320);
    await page.mouse.move(2, 2);
    await expect(tip).toHaveCount(0);

    // 누르면 마우스를 치워도 열린 채로 고정되고, Esc로 닫힌다
    const sun = page.getByTestId(`${G}-badge-flower-sunflower`);
    const sunTip = page.getByTestId(`${G}-badge-stats-flower-sunflower`);
    await sun.click();
    await page.mouse.move(2, 2);
    await expect(sunTip).toContainText('화분 키우는 사람의 18%');
    await expect(sun).toHaveAttribute('aria-expanded', 'true');
    await page.keyboard.press('Escape');
    await expect(sunTip).toHaveCount(0);
  });

  test('쉼 화분 꾸미기: 잠긴 화분은 여는 방법 안내, 열린 화분을 고르면 큰 화분·머리말 화분이 바뀐다', async ({ page }) => {
    const G = `${ID}-garden`;
    // 화분이 열리려면 뱃지(만개 30방울)가 필요하므로, 실제 서버 응답에서 튤립 화분만 열린 것으로 바꾼다.
    // 화분 고르기 요청은 서버가 잠김을 다시 판정하므로(pytest가 확인), 여기서는 고른 결과만 흉내 낸다.
    // 모킹은 이 서비스 주소로만 한정한다.
    await page.route(`**/api/ai-apps/${SLUG}/**`, async (route) => {
      const body = route.request().postDataJSON() ?? {};
      const choosing = body.mode === 'garden_pot_style';
      const response = await route.fetch(choosing ? { postData: JSON.stringify({ mode: 'garden' }) } : undefined);
      const json = await response.json();
      const garden = json?.result?.garden;
      if (garden) {
        for (const st of garden.pot_styles) if (st.id === 'flower:tulip') st.unlocked = true;
        if (choosing) {
          Object.assign(json.result, { mode: 'garden_pot_style', ok: true, reason: null });
          garden.pot_style = body.pot_style;
          garden.message = '델프트 블루 화분에 옮겨 심었어요.';
        }
      }
      await route.fulfill({ response, json });
    });
    await page.reload();
    await page.getByTestId(`${ID}-tab-garden`).click();
    await page.getByTestId(`${G}-seed-tulip`).click();
    await page.getByTestId(`${G}-plant`).click();
    await expect(page.getByTestId(`${G}-stage`)).toHaveText('씨앗');

    // 처음에는 기본 토분
    const basic = page.getByTestId(`${G}-potstyle-basic`);
    await expect(basic).toHaveAttribute('aria-pressed', 'true');
    await expect(page.getByTestId(`${G}-pot`).locator('[data-pot-style]')).toHaveAttribute('data-pot-style', 'basic');

    // 잠긴 화분: 누르면 여는 방법을 알려 주고 고르지 않는다
    await page.getByTestId(`${G}-potstyle-gold`).click();
    await expect(page.getByTestId(`${G}-potstyle-hint`)).toContainText('무작위 꽃 10종을 모두 피우면 열려요');
    await expect(page.getByTestId(`${G}-potstyle-gold`)).toHaveAttribute('aria-pressed', 'false');

    // 열린 화분: 고르면 큰 화분과 머리말 작은 화분이 함께 바뀐다
    const tulip = page.getByTestId(`${G}-potstyle-flower-tulip`);
    await expect(tulip).toHaveAttribute('data-unlocked', 'true');
    await tulip.click();
    await expect(tulip).toHaveAttribute('aria-pressed', 'true');
    await expect(page.getByTestId(`${G}-message`)).toContainText('델프트 블루 화분');
    await expect(page.getByTestId(`${G}-pot`).locator('[data-pot-style]')).toHaveAttribute('data-pot-style', 'flower:tulip');
    await expect(page.getByTestId(`${ID}-minipot`).locator('[data-pot-style]')).toHaveAttribute('data-pot-style', 'flower:tulip');
  });

  test('쉼 화분 전시관: 별명 금칙어 안내 → 전시 켜기 → 이웃 화분에 하트 하루 한 번, 내 화분에는 못 누름', async ({ page, request }) => {
    const G = `${ID}-garden`;
    // 이웃 정원사: API로 가입·로그인해 무작위 씨앗을 심고 전시를 켠다 (다른 사람 화면을 따로 열 필요 없음)
    const neighbor = { username: 'daily_pause_e2e_nb', name: '이웃', email: 'daily_pause_e2e_nb@example.com', password: 'Password!123' };
    await registerUserViaApi(request, neighbor);
    const login = await request.post(`${BACKEND_URL}/api/auth/login`, { data: { username: neighbor.username, password: neighbor.password } });
    const headers = { Authorization: `Bearer ${(await login.json()).access_token}` };
    const call = (data: object) => request.post(`${BACKEND_URL}/api/ai-apps/${SLUG}/run`, { headers, data });
    await call({ mode: 'garden_plant', seed: 'random' });
    const on = await call({ mode: 'garden_showcase_set', is_on: true, nickname: '이웃 정원사', flowers: [] });
    expect((await on.json()).result.ok).toBe(true);

    await page.getByTestId(`${ID}-tab-garden`).click();
    // 전시를 켜기 전에도 전시관은 볼 수 있다: 이웃 카드 하나
    await page.getByTestId(`${G}-view-showcase`).click();
    await expect(page.locator(`[data-testid^="${G}-showcase-card-"]`)).toHaveCount(1);

    // 내 전시 켜기: 금칙어는 저장되지 않고 안내만, 올바른 별명이면 전시관에 걸린다
    await page.getByTestId(`${G}-view-mine`).click();
    await page.getByTestId(`${G}-showcase-toggle`).click();
    await page.getByTestId(`${G}-showcase-nickname`).fill('운영자');
    await page.getByTestId(`${G}-showcase-save`).click();
    await expect(page.getByTestId(`${G}-showcase-note`)).toContainText('쓸 수 없는 낱말');
    await page.getByTestId(`${G}-showcase-nickname`).fill('쉼표 정원사');
    await page.getByTestId(`${G}-showcase-save`).click();
    await expect(page.getByTestId(`${G}-showcase-note`)).toContainText('걸었어요');

    await page.getByTestId(`${G}-view-showcase`).click();
    const cards = page.locator(`[data-testid^="${G}-showcase-card-"]`);
    await expect(cards).toHaveCount(2);
    const mine = cards.filter({ hasText: '내 화분' });
    await expect(mine).toContainText('쉼표 정원사');
    await expect(mine.locator(`[data-testid^="${G}-showcase-heart-"]`)).toBeDisabled();

    const nb = cards.filter({ hasText: '이웃 정원사' });
    const heart = nb.locator(`[data-testid^="${G}-showcase-heart-"]`);
    await expect(heart).toContainText('0');
    await heart.click();
    await expect(heart).toHaveAttribute('aria-pressed', 'true');
    await expect(heart).toContainText('1');
    await expect(heart).toBeDisabled(); // 오늘은 한 번만

    // 이웃이 받은 하트는 이웃의 내 전시 설정에 숫자로만 보인다
    const nbGarden = await (await call({ mode: 'garden' })).json();
    expect(nbGarden.result.garden.my_showcase.hearts_total).toBe(1);
  });

  test('크리스마스 장식: 교환소 맨 위에 4종이 모여 있고, 교환하면 화분에 그려진다', async ({ page }) => {
    const G = `${ID}-garden`;
    await page.getByTestId(`${ID}-tab-garden`).click();
    await expect(page.getByTestId(`${G}-points`)).toHaveText('0');
    seedFinishedTulip(user.username);
    await page.reload();
    await page.getByTestId(`${ID}-tab-garden`).click();
    await expect(page.getByTestId(`${G}-points`)).toHaveText('80');

    const group = page.getByTestId(`${G}-decor-group-christmas`);
    await expect(group.locator(`[data-testid^="${G}-decor-buy-"]`)).toHaveCount(4);
    // 모양 종류 칸에 한 번 더 나오지 않는다
    await expect(page.getByTestId(`${G}-decor-gift`)).toHaveCount(1);
    await expect(page.getByTestId(`${G}-decor-buy-xmas_tree`)).toBeDisabled(); // 100P

    await page.getByTestId(`${G}-decor-buy-gift`).click();
    await expect(page.getByTestId(`${G}-decor-note`)).toContainText('선물 상자를 교환해 화분에 놓았어요');
    await page.getByTestId(`${G}-decor-buy-bell`).click();
    await expect(page.getByTestId(`${G}-points`)).toHaveText('0');
    await expect(page.locator('[data-decor="gift"]').first()).toBeVisible();
    await expect(page.locator('[data-decor="bell"]').first()).toBeVisible();
  });

  test('쉼 포인트와 장식: 교환하면 바로 놓이고, 같은 모양도 여러 개 놓으며, 「내 장식」에서 빼기·놓기', async ({ page }) => {
    const G = `${ID}-garden`;
    // 먼저 화분 탭을 한 번 열어 서비스 DB의 표가 만들어지게 한 뒤 기록을 넣는다.
    await page.getByTestId(`${ID}-tab-garden`).click();
    await expect(page.getByTestId(`${G}-points`)).toHaveText('0');
    seedFinishedTulip(user.username);
    await page.reload();
    await page.getByTestId(`${ID}-tab-garden`).click();
    await expect(page.getByTestId(`${G}-points`)).toHaveText('80');

    // 나비(90P)는 10P가 모자라 잠겨 있다
    await expect(page.getByTestId(`${G}-decor-buy-butterfly`)).toBeDisabled();
    await expect(page.getByTestId(`${G}-decor-butterfly`)).toContainText('10P 더 필요');

    // 빨간 버섯(50P) 교환 → 바로 화분에 놓인다
    await page.getByTestId(`${G}-decor-buy-mushroom`).click();
    await expect(page.getByTestId(`${G}-decor-note`)).toContainText('빨간 버섯을 교환해 화분에 놓았어요');
    await expect(page.getByTestId(`${G}-points`)).toHaveText('30');
    await expect(page.getByTestId(`${G}-decor-mushroom`)).toContainText('가진 1개');
    const pot = page.getByTestId(`${G}-pot`);
    await expect(pot.locator('[data-decor="mushroom"]')).toHaveCount(1);

    // 조약돌(30P)도 같은 흙 위 모양이지만 자리 제한이 없어(§17-11) 둘 다 놓인다
    await page.getByTestId(`${G}-decor-buy-pebbles`).click();
    await expect(page.getByTestId(`${G}-points`)).toHaveText('0');
    await expect(pot.locator('[data-decor="pebbles"]')).toHaveCount(1);
    await expect(pot.locator('[data-decor="mushroom"]')).toHaveCount(1);
    await expect(page.getByTestId(`${G}-decor-placed-count`)).toHaveText('2/6');

    // 「내 장식」에서 빼면 그림에서 사라지고, 다시 놓으면 돌아온다 (가진 장식은 그대로)
    const id = await pieceIdOf(page, 'mushroom');
    const toggle = page.getByTestId(`${G}-decor-toggle-${id}`);
    await toggle.click();
    await expect(toggle).toHaveText('놓기');
    await expect(pot.locator('[data-decor="mushroom"]')).toHaveCount(0);
    await expect(page.getByTestId(`${G}-decor-placed-count`)).toHaveText('1/6');
    await toggle.click();
    await expect(toggle).toHaveText('빼기');
    await expect(pot.locator('[data-decor="mushroom"]')).toHaveCount(1);
  });

  test('장식 자유 배치: 옮기기 모드에서 끌어 놓으면 저장되어 새로고침 뒤에도 그 자리, 제자리로 돌아가기', async ({ page }) => {
    const G = `${ID}-garden`;
    await page.getByTestId(`${ID}-tab-garden`).click();
    await expect(page.getByTestId(`${G}-points`)).toHaveText('0');
    seedFinishedTulip(user.username);
    await page.reload();
    await page.getByTestId(`${ID}-tab-garden`).click();
    await page.getByTestId(`${G}-decor-buy-mushroom`).click();
    await expect(page.getByTestId(`${G}-decor-placed-count`)).toHaveText('1/6');
    const id = await pieceIdOf(page, 'mushroom');

    const pot = page.getByTestId(`${G}-pot`);
    const mushroom = pot.locator('[data-decor="mushroom"]');
    await expect(mushroom).toHaveAttribute('transform', 'translate(44 104)'); // 기본 위치

    // 옮기기 모드에 들어가 점선 손잡이를 오른쪽 아래로 끈다
    await page.getByTestId(`${G}-decor-move`).click();
    const handle = page.getByTestId(`${G}-decor-handle-${id}`);
    await handle.scrollIntoViewIfNeeded();
    const box = (await handle.boundingBox())!;
    const saved = page.waitForResponse((r) => r.url().includes(`/api/ai-apps/${SLUG}/`) && r.request().postDataJSON()?.mode === 'garden_decor_move');
    await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
    await page.mouse.down();
    for (let i = 1; i <= 8; i++) await page.mouse.move(box.x + box.width / 2 + i * 5, box.y + box.height / 2 + i * 3);
    await page.mouse.up();
    const body = (await (await saved).json()).result;
    expect(body.ok).toBe(true);
    const moved = body.garden.decor_pieces.find((p: { id: number }) => String(p.id) === id);
    expect(moved.x).toBeGreaterThan(44);
    expect(moved.y).toBeGreaterThan(104);
    await page.getByTestId(`${G}-decor-move-done`).click();
    await expect(mushroom).toHaveAttribute('transform', `translate(${moved.x} ${moved.y})`);

    // 새로고침해도 옮긴 자리에 있다 (서버에 저장됨)
    await page.reload();
    await page.getByTestId(`${ID}-tab-garden`).click();
    await expect(mushroom).toHaveAttribute('transform', `translate(${moved.x} ${moved.y})`);

    // 제자리로: 장식을 눌러 고르면 아래 막대에 버튼이 생긴다
    await page.getByTestId(`${G}-decor-move`).click();
    await handle.scrollIntoViewIfNeeded();
    await handle.click();
    await page.getByTestId(`${G}-decor-reset`).click();
    await expect(mushroom).toHaveAttribute('transform', 'translate(44 104)');
  });

  test('장식 뒤집기·돌리기: 버튼으로 반전·15°, 새로고침 뒤 유지, 회전 손잡이를 끌면 90°에 딱 맞춰진다', async ({ page }) => {
    const G = `${ID}-garden`;
    await page.getByTestId(`${ID}-tab-garden`).click();
    await expect(page.getByTestId(`${G}-points`)).toHaveText('0');
    seedFinishedTulip(user.username);
    await page.reload();
    await page.getByTestId(`${ID}-tab-garden`).click();
    await page.getByTestId(`${G}-decor-buy-mushroom`).click();
    await expect(page.getByTestId(`${G}-decor-placed-count`)).toHaveText('1/6');
    const id = await pieceIdOf(page, 'mushroom');

    const pot = page.getByTestId(`${G}-pot`);
    const mushroom = pot.locator('[data-decor="mushroom"]');
    await page.getByTestId(`${G}-decor-move`).click();
    const handle = page.getByTestId(`${G}-decor-handle-${id}`);
    await handle.scrollIntoViewIfNeeded();
    await handle.click(); // 누르면 골라지고 뒤집기·돌리기 버튼이 나온다
    await expect(handle).toHaveAttribute('data-selected', 'on');
    await expect(page.getByTestId(`${G}-decor-pose-bar`)).toContainText('빨간 버섯');

    await page.getByTestId(`${G}-decor-flip`).click();
    await expect(mushroom).toHaveAttribute('data-flip', 'on');
    await page.getByTestId(`${G}-decor-turn-right`).click();
    await expect(mushroom).toHaveAttribute('data-angle', '15');
    await expect(page.getByTestId(`${G}-decor-angle`)).toHaveText('15°');

    // 새로고침해도 그대로 (서버에 저장됨)
    await page.reload();
    await page.getByTestId(`${ID}-tab-garden`).click();
    await expect(mushroom).toHaveAttribute('data-flip', 'on');
    await expect(mushroom).toHaveAttribute('data-angle', '15');

    // 회전 손잡이를 회전 중심의 오른쪽(시계 방향 90°, 3°만큼 덜)으로 끌면 90°에 딱 맞춰져 저장된다
    await page.getByTestId(`${G}-decor-move`).click();
    await handle.scrollIntoViewIfNeeded();
    await handle.click();
    const turn = page.getByTestId(`${G}-decor-turn-${id}`);
    await expect(turn).toBeVisible();
    const center = await handle.evaluate((el) => {
      const m = (el as SVGGraphicsElement).getScreenCTM()!; // 장식 기준점까지 옮긴 좌표계 → 화면
      const [cx, cy] = [0, -8.5]; // 흙 위 장식의 회전 중심
      return { x: m.a * cx + m.c * cy + m.e, y: m.b * cx + m.d * cy + m.f };
    });
    const tb = (await turn.locator('circle').nth(1).boundingBox())!;
    const saved = page.waitForResponse((r) => r.url().includes(`/api/ai-apps/${SLUG}/`) && r.request().postDataJSON()?.mode === 'garden_decor_pose');
    await page.mouse.move(tb.x + tb.width / 2, tb.y + tb.height / 2);
    await page.mouse.down();
    const R = 50;
    for (let i = 1; i <= 10; i++) {
      const a = ((15 + (87 - 15) * (i / 10)) * Math.PI) / 180;
      await page.mouse.move(center.x + R * Math.sin(a), center.y - R * Math.cos(a));
    }
    await page.mouse.up();
    const body = (await (await saved).json()).result;
    const posed = body.garden.decor_pieces.find((p: { id: number }) => String(p.id) === id);
    expect([posed.flip, posed.angle]).toEqual([true, 90]);
    await expect(mushroom).toHaveAttribute('data-angle', '90');

    // 제자리로: 위치와 모양이 함께 처음으로
    await page.getByTestId(`${G}-decor-reset`).click();
    await expect(mushroom).toHaveAttribute('data-flip', 'off');
    await expect(mushroom).toHaveAttribute('data-angle', '0');
  });

  test('메인 화분 카드: 누르면 「쉼 화분」 탭이 바로 열리고, 심고 돌아오면 카드가 바뀐다', async ({ page }) => {
    await page.locator('header a[href="/"]').click();
    const card = page.getByTestId(`${ID}-home-card`);
    await expect(card).toContainText('아직 심은 씨앗이 없어요');

    // 서비스 아이콘과 같은 길로 열리므로 이용 기록은 딱 한 번만 시작되어야 한다(두 번이면 클릭 수가 부풀려진다).
    let starts = 0;
    page.on('request', (r) => {
      if (r.url().endsWith('/api/usage/start')) starts += 1;
    });
    await card.click();
    await expect(page).toHaveURL(new RegExp(`/apps/${SLUG}\\?.*tab=garden`));
    await expect(page).toHaveURL(/session=\d+/);
    await expect(page.getByTestId(`${ID}-tab-garden`)).toHaveAttribute('aria-selected', 'true');
    await expect(page.getByTestId(`${ID}-garden-seed-picker`)).toBeVisible();
    expect(starts).toBe(1);

    await page.getByTestId(`${ID}-garden-seed-tulip`).click();
    await page.getByTestId(`${ID}-garden-plant`).click();
    await expect(page.getByTestId(`${ID}-garden-seed-picker`)).toBeHidden();
    await page.locator('header a[href="/"]').click();
    await expect(page.getByTestId(`${ID}-home-title`)).toContainText('튤립');
    await expect(page.getByTestId(`${ID}-home-detail`)).toContainText('물 3번');

    // 메인에서 바로 물 주기: 화면을 옮기지 않고 남은 물이 줄고, 다 쓰면 버튼이 잠긴다
    const waterBtn = page.getByTestId(`${ID}-home-water`);
    for (const left of ['물 2번', '물 1번', '미션을 하면']) {
      await waterBtn.click();
      await expect(page.getByTestId(`${ID}-home-detail`)).toContainText(left);
    }
    await expect(waterBtn).toBeDisabled();
    await expect(page).toHaveURL('/');
    expect(starts).toBe(1); // 물 주기는 서비스를 연 것이 아니다

    // 휴대폰 폭에서도 화면이 가로로 넘치지 않는다
    await page.setViewportSize({ width: 375, height: 812 });
    await expect(card).toBeVisible();
    const box = (await card.boundingBox())!;
    expect(box.x).toBeGreaterThanOrEqual(0);
    expect(box.x + box.width).toBeLessThanOrEqual(375);
  });

  test('메인 화분 카드: 물 주기가 실패하면 안내만 하고, 카드와 남은 물은 그대로다', async ({ page }) => {
    await page.getByTestId(`${ID}-tab-garden`).click();
    await page.getByTestId(`${ID}-garden-seed-tulip`).click();
    await page.getByTestId(`${ID}-garden-plant`).click();
    await expect(page.getByTestId(`${ID}-garden-seed-picker`)).toBeHidden();
    await page.locator('header a[href="/"]').click();
    await expect(page.getByTestId(`${ID}-home-detail`)).toContainText('물 3번');
    await page.route(`**/api/ai-apps/${SLUG}/**`, (route) => route.fulfill({ status: 502, json: { detail: '오류' } }));
    await page.getByTestId(`${ID}-home-water`).click();
    await expect(page.getByTestId(`${ID}-home-notice`)).toContainText('물을 주지 못했어요');
    await expect(page.getByTestId(`${ID}-home-detail`)).toContainText('물 3번');
  });

  test('메인 화분 카드 자리: 넓은 화면은 챗봇 오른쪽, 챗봇을 접거나 좁은 화면이면 챗봇 아래', async ({ page }) => {
    await page.setViewportSize({ width: 1280, height: 760 });
    await page.locator('header a[href="/"]').click();
    const card = page.getByTestId(`${ID}-home-card`);
    const chat = page.getByTestId('assistant-chatbot');
    await expect(card).toBeVisible();
    // 카드가 챗봇의 '오른쪽'인지 '아래'인지
    const place = async () => {
      const [c, b] = [(await card.boundingBox())!, (await chat.boundingBox())!];
      if (c.x >= b.x + b.width) return 'right';
      return c.y >= b.y + b.height ? 'below' : 'overlap';
    };
    await expect.poll(place).toBe('right');
    await expect(page.getByTestId(`${ID}-home-title`)).toBeInViewport(); // 스크롤하지 않아도 보인다

    await page.getByTestId('assistant-toggle-btn').click();
    await expect.poll(place).toBe('below');
    await page.getByTestId('assistant-toggle-btn').click();
    await expect.poll(place).toBe('right');

    await page.setViewportSize({ width: 1024, height: 760 });
    await expect.poll(place).toBe('below');
  });

  test('메인 화분 카드: 화분을 못 불러오면 카드만 숨고 서비스 목록은 그대로다', async ({ page }) => {
    await page.route(`**/api/ai-apps/${SLUG}/**`, (route) => route.fulfill({ status: 502, json: { detail: '오류' } }));
    const failed = page.waitForResponse((r) => r.url().includes(`/api/ai-apps/${SLUG}/run`) && r.status() === 502);
    await page.goto('/');
    await failed;
    await expect(page.getByTestId(`service-icon-${SLUG}`).first()).toBeVisible();
    await expect(page.getByTestId(`${ID}-home-card`)).toHaveCount(0);
    // 넓은 화면에서도 오른쪽에 빈 칸을 남기지 않고 챗봇이 전체 폭을 쓴다
    const widthOf = async (id: string) => (await page.getByTestId(id).boundingBox())!.width;
    await expect.poll(async () => (await widthOf('assistant-chatbot')) - (await widthOf('all-services-section'))).toBe(0);
  });

  test('서비스 오류는 이 앱 안에서만 격리된다', async ({ page }) => {
    await page.route(`**/api/ai-apps/${SLUG}/**`, (route) =>
      route.fulfill({
        status: 500,
        contentType: 'application/json',
        body: JSON.stringify({ detail: 'injected' }),
      })
    );
    await page.getByTestId(`${ID}-zodiac-month-7`).click();
    await page.getByTestId(`${ID}-zodiac-day-1`).click();
    await page.getByTestId(`${ID}-zodiac-submit`).click();
    await expect(page.getByTestId('service-error-fallback')).toBeVisible();
    await expect(page.getByTestId('fallback-back-to-dashboard-btn')).toBeVisible();
  });

  test('기억한 생일은 같은 계정에만 다시 보이고, 다른 계정에는 보이지 않는다', async ({ page, request }) => {
    const other = { ...user, username: 'daily_pause_e2e_b', email: 'daily_pause_e2e_b@example.com' };
    await registerUserViaApi(request, other);
    // 계정 구분 없이 남기던 예전 값: 누구에게도 보이지 않고 지워져야 한다.
    await page.evaluate(() => localStorage.setItem('daily-pause:birthday:zodiac', '{"month":1,"day":1}'));

    const open = async () => {
      const me = page.waitForResponse((r) => r.url().endsWith('/api/auth/me') && r.ok());
      await page.goto(`/apps/${SLUG}`);
      await me;
      await expect(page.getByTestId(`${ID}-minipot`)).toBeVisible();
    };
    const preview = page.getByTestId(`${ID}-zodiac-preview`);
    const box = page.getByTestId(`${ID}-zodiac-remember`);

    await open();
    await expect.poll(() => page.evaluate(() => localStorage.getItem('daily-pause:birthday:zodiac'))).toBeNull();
    await expect(box).not.toBeChecked();
    await page.getByTestId(`${ID}-zodiac-month-3`).click();
    await page.getByTestId(`${ID}-zodiac-day-25`).click();
    await box.check();
    await page.getByTestId(`${ID}-zodiac-submit`).click();
    await expect.poll(() => page.evaluate(() => Object.keys(localStorage).filter((k) => k.startsWith('daily-pause:birthday:zodiac:')).length)).toBe(1);

    await open();
    await expect(box).toBeChecked();
    await expect(preview).toContainText('3월 25일');

    await page.getByRole('button', { name: '로그아웃' }).click();
    await loginViaUI(page, { username: other.username, password: other.password });
    await open();
    await page.waitForLoadState('networkidle');
    await expect(box).not.toBeChecked();
    await expect(preview).not.toContainText('3월 25일');
  });
});
