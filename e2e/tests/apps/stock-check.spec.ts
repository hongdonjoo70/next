import { test, expect } from '@playwright/test';
import {
  loginViaUI,
  registerUserViaApi,
  resetTestDb,
} from '../../fixtures/auth.fixture';

// stock-check 단독 스펙: npx playwright test tests/apps/stock-check.spec.ts
// 모킹은 반드시 '**/api/ai-apps/<서비스 주소>/**' 로만 한정합니다.
// SLUG: 포털에 등록된 서비스 주소 (개발 포털 'stock-check', 팀 포털 'app-03')
// ID: 화면 요소(data-testid) 앞머리. 앱 안에서 정한 값이라 포털과 상관없이 같습니다.
const SLUG = 'app-03';
const ID = 'stock-check';
const user = {
  username: 'stock_check_e2e',
  name: '주식 정보 30초 체크 E2E',
  email: 'stock_check_e2e@example.com',
  password: 'Password!123',
};

test.describe('주식 정보 30초 체크 (stock-check)', () => {
  test.beforeEach(async ({ page, request }) => {
    resetTestDb();
    await registerUserViaApi(request, user);
    await loginViaUI(page, { username: user.username, password: user.password });
  });

  // === 실전 체크 ===
  test('글을 붙여 넣으면 주장별 등급·근거·위험 신호를 보여 준다 (백엔드 Mock 모드)', async ({ page }) => {
    await page.getByTestId(`service-icon-${SLUG}`).first().click();
    await expect(page).toHaveURL(new RegExp(`/apps/${SLUG}`));
    await expect(page.getByTestId(`app-workspace-${SLUG}`)).toBeVisible();
    // 원칙 2: 매수·매도 비추천 안내가 입력 화면에 항상 보여야 함
    await expect(page.getByTestId(`${ID}-disclaimer`)).toContainText('매수·매도를 추천하지 않습니다');

    // 가상의 회사 한빛전자: 2025 매출 5,000억(일치), 영업이익 400억(1000억 주장은 불일치)
    await page
      .getByTestId(`${ID}-input`)
      .fill('한빛전자 2025년 매출 5,000억 달성. 한빛전자 영업이익 1000억 돌파. 목표가 10만원 간다. 지금 안 사면 늦습니다');
    await page.getByTestId(`${ID}-submit`).click();

    await expect(page.getByTestId(`${ID}-result`)).toBeVisible();
    await expect(page.getByTestId(`${ID}-stock`)).toHaveText('한빛전자 (900001)');
    await expect(page.getByTestId(`${ID}-grade`)).toHaveText(['일치', '불일치', '판단 제외', '확인 불가']);
    await expect(page.getByTestId(`${ID}-evidence-link`).first()).toHaveAttribute(
      'href',
      /^https:\/\/dart\.fss\.or\.kr\//
    );
    await expect(page.getByTestId(`${ID}-signal`)).toContainText(['과장·사기성 문구', '급등', '시장경보', '전환사채·유상증자']);

    // 캔들 차트: 캔버스가 그려지고, 표시 지점(급등 시작·시장경보·글 받은 날)이 글로도 보임
    await expect(page.getByTestId(`${ID}-chart`).locator('canvas').first()).toBeVisible();
    const markers = page.getByTestId(`${ID}-chart-marker`);
    await expect(markers).toHaveCount(5);
    await expect(markers).toContainText(['유상증자결정', '급등 시작', '전환사채권발행결정', '투자주의', '글 받은 날']);

    // 주봉으로 바꾸면 같은 차트가 주 단위로 다시 그려짐 (표시 지점도 주봉에 붙음)
    await page.getByTestId(`${ID}-chart-unit-week`).click();
    await expect(page.getByTestId(`${ID}-chart`).locator('canvas').first()).toBeVisible();
    await expect(markers).toHaveCount(5);
  });

  test('주가 주장을 실제 종가 등락률과 대조한다', async ({ page }) => {
    await page.getByTestId(`service-icon-${SLUG}`).first().click();
    // 한빛전자 마지막 5거래일 실제 등락률은 -4.0%
    await page.getByTestId(`${ID}-input`).fill('한빛전자 최근 5일 4% 하락. 한빛전자 5일 만에 35% 급등');
    await page.getByTestId(`${ID}-submit`).click();
    await expect(page.getByTestId(`${ID}-grade`)).toHaveText(['일치', '불일치']);
    await expect(page.getByTestId(`${ID}-claim`).nth(1)).toContainText('실제 -4.0%');
  });

  test('분기 실적 전환과 오래된 공시를 구분한다', async ({ page }) => {
    await page.getByTestId(`service-icon-${SLUG}`).first().click();
    // 한빛전자 2026 3분기 영업이익: 전년 동기 -30억 → 120억 (흑자전환), 회사합병결정은 200일 전 공시
    await page.getByTestId(`${ID}-input`).fill('한빛전자 2026년 3분기 영업이익 흑자전환. 한빛전자 합병 공시 나왔다');
    await page.getByTestId(`${ID}-submit`).click();
    await expect(page.getByTestId(`${ID}-grade`)).toHaveText(['일치', '맥락 누락']);
    await expect(page.getByTestId(`${ID}-claim`).nth(0)).toContainText('3분기보고서');
    await expect(page.getByTestId(`${ID}-claim`).nth(1)).toContainText('200일 전 공시');
  });

  test('서비스 오류는 이 앱 안에서만 격리된다', async ({ page }) => {
    await page.route('**/api/ai-apps/app-03/**', (route) =>
      route.fulfill({
        status: 500,
        contentType: 'application/json',
        body: JSON.stringify({ detail: 'injected' }),
      })
    );
    await page.getByTestId(`service-icon-${SLUG}`).first().click();
    await page.getByTestId(`${ID}-input`).fill('오류 주입');
    await page.getByTestId(`${ID}-submit`).click();
    await expect(page.getByTestId('service-error-fallback')).toBeVisible();
    await expect(page.getByTestId('back-to-dashboard-btn')).toBeVisible();
  });
});
