import fs from 'node:fs';
import path from 'node:path';
import { execFileSync } from 'node:child_process';
import { test, expect, type Page } from '@playwright/test';
import {
  loginViaUI,
  registerUserViaApi,
  resetTestDb,
} from '../../fixtures/auth.fixture';

// 이 서비스는 포털 DB와 다른 전용 DB 파일을 씁니다(db.py). 공용 resetTestDb()는 포털 DB만 비우므로,
// 이전 테스트의 연습 기록이 같은 user id로 다시 보이지 않게 여기서 전용 DB도 비웁니다.
function resetServiceDb() {
  const backendDir = path.resolve(__dirname, '../../../backend');
  // 개발 포털은 test_app.db 옆 service_dbs/, 팀 포털은 SERVICE_DB_DIR(test_service_dbs/)에 만듭니다 (db.py 위치 규칙).
  const candidates = [
    path.join(backendDir, 'service_dbs', 'interview_coach.test_app.db'),
    path.join(backendDir, 'test_service_dbs', 'interview_coach.db'),
  ];
  candidates.filter((p) => fs.existsSync(p)).forEach((dbPath) => clearTables(backendDir, dbPath));
}

function clearTables(backendDir: string, dbPath: string) {
  const script = `
import sqlite3, sys
conn = sqlite3.connect(sys.argv[1])
for (name,) in conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name LIKE 'app!_interview!_coach!_%' ESCAPE '!'").fetchall():
    conn.execute(f'DELETE FROM "{name}"')
conn.commit()
conn.close()
`;
  execFileSync(path.join(backendDir, '.venv', 'Scripts', 'python.exe'), ['-c', script, dbPath], { cwd: backendDir });
}

// interview-coach 단독 스펙: npx playwright test tests/apps/interview-coach.spec.ts
// 모킹은 반드시 '**/api/ai-apps/<서비스 주소>/**' 로만 한정합니다.
// 백엔드는 Mock 모드라 AI를 부르지 않습니다. 출제 순서는 세션마다 섞이므로 특정 질문 내용에 기대지 않습니다.
// SLUG: 포털에 등록된 서비스 주소 (개발 포털 'interview-coach', 팀 포털 'app-04')
// ID: 화면 요소(data-testid) 앞머리. 앱 안에서 정한 값이라 포털과 상관없이 같습니다.
const SLUG = 'app-04';
const ID = 'interview-coach';
const user = {
  username: 'interview_coach_e2e',
  name: '기술 면접 모의 코치 E2E',
  email: 'interview_coach_e2e@example.com',
  password: 'Password!123',
};
// 어느 질문의 채점표 키워드에도 걸리지 않는 답 → 0점, 핵심 포인트로 꼬리질문이 나옴
const WEAK_ANSWER = '잘 모르겠지만 경험상 그때그때 상황에 맞게 처리하면 된다고 생각합니다.';

async function openApp(page: Page) {
  await expect(page.getByTestId('service-category-section-역량강화')).toContainText('기술 면접 모의 코치');
  await page.getByTestId(`service-icon-${SLUG}`).first().click();
  await expect(page).toHaveURL(new RegExp(`/apps/${SLUG}`));
  await expect(page.getByTestId(`app-workspace-${SLUG}`)).toBeVisible();
}

async function answerWeakly(page: Page) {
  await page.getByTestId(`${ID}-answer`).fill(WEAK_ANSWER);
  await page.getByTestId(`${ID}-submit`).click();
  await expect(page.getByTestId(`${ID}-score-card`)).toBeVisible();
}

test.describe('기술 면접 모의 코치 (interview-coach)', () => {
  test.beforeEach(async ({ page, request }) => {
    resetTestDb();
    resetServiceDb();
    await registerUserViaApi(request, user);
    await loginViaUI(page, { username: user.username, password: user.password });
  });

  test('트랙을 골라 3문항을 풀고 요약과 내 기록을 본다 (백엔드 Mock 모드)', async ({ page }) => {
    await openApp(page);
    // 진입만으로는 API를 부르지 않고 설정 화면이 먼저 보입니다.
    await expect(page.getByTestId(`${ID}-setup`)).toBeVisible();
    await page.getByTestId(`${ID}-track-backend`).click();
    await page.getByTestId(`${ID}-start`).click();

    for (let i = 1; i <= 3; i += 1) {
      await expect(page.getByTestId(`${ID}-progress`)).toContainText(`문항 ${i} / 3`);
      await expect(page.getByTestId(`${ID}-question`)).not.toBeEmpty();
      // 20자 미만이면 제출 버튼이 잠겨 있습니다.
      await page.getByTestId(`${ID}-answer`).fill('짧은 답');
      await expect(page.getByTestId(`${ID}-submit`)).toBeDisabled();
      await answerWeakly(page);
      await expect(page.getByTestId(`${ID}-score`)).toContainText('0');
      await expect(page.getByTestId(`${ID}-grade`)).toHaveText('보완 필요');
      await expect(page.getByTestId(`${ID}-followup-question`)).not.toBeEmpty();
      // 꼬리질문을 마치기 전에는 모범 답안 요지가 보이지 않고, 건너뛰면 보입니다.
      await expect(page.getByTestId(`${ID}-model-answer`)).toHaveCount(0);
      await page.getByTestId(`${ID}-followup-skip`).click();
      await expect(page.getByTestId(`${ID}-model-answer`)).toBeVisible();
      await page.getByTestId(`${ID}-next`).click();
    }

    await expect(page.getByTestId(`${ID}-summary`)).toBeVisible();
    await expect(page.getByTestId(`${ID}-average`)).toContainText('평균 0점');

    await page.getByTestId(`${ID}-open-report`).click();
    await expect(page.getByTestId(`${ID}-report`)).toBeVisible();
    await expect(page.getByTestId(`${ID}-weak-points`).locator('li')).toHaveCount(5);
  });

  test('꼬리질문에 답하면 그 포인트만 다시 채점한다', async ({ page }) => {
    await openApp(page);
    await page.getByTestId(`${ID}-start`).click();
    // Mock 모드는 실무 상황으로 바꾼 질문을 냅니다. 원래 질문은 채점한 뒤에만 열어 볼 수 있습니다.
    await expect(page.getByTestId(`${ID}-base-question`)).toHaveCount(0);
    await answerWeakly(page);
    await expect(page.getByTestId(`${ID}-base-question`)).toBeVisible();

    await page.getByTestId(`${ID}-followup-answer`).fill('그 부분은 아직 정리하지 못했습니다.');
    await page.getByTestId(`${ID}-followup-submit`).click();
    // 키워드가 없는 답이라 점수는 그대로이고, 결과 문구가 나온 뒤 꼬리질문 입력은 사라집니다.
    await expect(page.getByTestId(`${ID}-improved`)).toContainText('찾지 못했습니다');
    await expect(page.getByTestId(`${ID}-followup`)).toHaveCount(0);
    await expect(page.getByTestId(`${ID}-model-answer`)).toBeVisible();
    await expect(page.getByTestId(`${ID}-next`)).toBeVisible();
  });

  test('채점표 밖 좋은 언급과 틀린 설명을 따로 보여 준다', async ({ page }) => {
    await openApp(page);
    await page.getByTestId(`${ID}-start`).click();
    // Mock 모드는 '추가로' / '항상 빠릅니다'가 든 문장을 각각 좋은 언급 / 틀린 설명으로 처리합니다.
    await page
      .getByTestId(`${ID}-answer`)
      .fill(`${WEAK_ANSWER} 추가로 사용자 경험도 함께 봐야 합니다. 이 방식은 항상 빠릅니다.`);
    await page.getByTestId(`${ID}-submit`).click();
    await expect(page.getByTestId(`${ID}-extras`)).toContainText('사용자 경험');
    await expect(page.getByTestId(`${ID}-misconceptions`)).toContainText('항상 빠릅니다');
  });

  test('질문 속 용어를 열어 보면 용어 도움으로 표시되고, 채점 뒤 이 문항의 용어가 보인다', async ({ page }) => {
    await openApp(page);
    await page.getByTestId(`${ID}-track-backend`).click();
    await page.getByTestId(`${ID}-count`).selectOption('5');
    await page.getByTestId(`${ID}-start`).click();
    // 출제 순서가 섞이므로, 밑줄 용어가 있는 질문이 나올 때까지 넘깁니다.
    // (백엔드 5문항이 모두 용어 없는 문장일 확률은 0.1% 미만)
    const termButtons = page.getByTestId(`${ID}-question`).locator('button');
    for (let i = 1; i <= 5; i += 1) {
      await expect(page.getByTestId(`${ID}-progress`)).toContainText(`문항 ${i} / 5`);
      if ((await termButtons.count()) > 0) {
        await termButtons.first().click();
        await expect(page.getByTestId(`${ID}-term-detail`)).toBeVisible();
        await answerWeakly(page);
        // 표시만 붙고 점수는 그대로입니다.
        await expect(page.getByTestId(`${ID}-term-help`)).toBeVisible();
        await expect(page.getByTestId(`${ID}-score`)).toContainText('0');
        await expect(page.getByTestId(`${ID}-terms`)).toBeVisible();
        return;
      }
      await answerWeakly(page);
      await expect(page.getByTestId(`${ID}-term-help`)).toHaveCount(0);
      await page.getByTestId(`${ID}-followup-skip`).click();
      await page.getByTestId(`${ID}-next`).click();
    }
    throw new Error('밑줄 용어가 있는 질문이 나오지 않았습니다');
  });

  test('기록이 없으면 내 기록 탭에 안내가 나온다', async ({ page }) => {
    await openApp(page);
    await page.getByTestId(`${ID}-tab-report`).click();
    await expect(page.getByTestId(`${ID}-report-empty`)).toBeVisible();
  });

  test('서비스 오류는 이 앱 안에서만 격리된다', async ({ page }) => {
    await page.route('**/api/ai-apps/app-04/**', (route) =>
      route.fulfill({
        status: 500,
        contentType: 'application/json',
        body: JSON.stringify({ detail: 'injected' }),
      })
    );
    await openApp(page);
    await page.getByTestId(`${ID}-start`).click();
    await expect(page.getByTestId('service-error-fallback')).toBeVisible();
    await expect(page.getByTestId('back-to-dashboard-btn')).toBeVisible();
  });
});
