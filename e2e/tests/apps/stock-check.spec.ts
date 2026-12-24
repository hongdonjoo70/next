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
  name: '주식 판단 훈련 E2E',
  email: 'stock_check_e2e@example.com',
  password: 'Password!123',
};

test.describe('주식 판단 훈련 (stock-check)', () => {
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
    // 대표 기능인 판단 훈련이 첫 화면이고, 실전 체크는 두 번째 탭 (§20)
    await expect(page.getByTestId(`${ID}-quiz-next`)).toBeVisible();
    await expect(page.getByTestId(`${ID}-input`)).toBeHidden();
    await page.getByTestId(`${ID}-tab-check`).click();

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
    await expect(page.getByTestId(`${ID}-signal`)).toContainText([
      '과장·사기성 문구',
      '급등',
      '시장경보',
      '전환사채·유상증자',
      '임원·주요주주 지분 감소 보고 1건 (급등 전후)',
    ]);

    // 30초 요약 카드: 불일치·강한 신호가 있어 '확인 필요 많음', 먼저 확인할 것 3개 (§16-3)
    await expect(page.getByTestId(`${ID}-summary-level`)).toHaveAttribute('data-level', 'high');
    await expect(page.getByTestId(`${ID}-summary`)).toContainText('위험 신호 5');
    await expect(page.getByTestId(`${ID}-checklist-item`)).toContainText([
      '임원·주요주주 지분 변동',
      '시장경보',
      'DART 원문을 열어',
    ]);

    // 캔들 차트: 캔버스가 그려지고, 표시 지점(급등 시작·시장경보·내부자 지분 감소·글 받은 날)이 글로도 보임
    await expect(page.getByTestId(`${ID}-chart`).locator('canvas').first()).toBeVisible();
    const markers = page.getByTestId(`${ID}-chart-marker`);
    await expect(markers).toHaveCount(6);
    await expect(markers).toContainText([
      '유상증자결정',
      '급등 시작',
      '전환사채권발행결정',
      '대표이사 지분 감소 보고',
      '투자주의',
      '글 받은 날',
    ]);

    // 주봉으로 바꾸면 같은 차트가 주 단위로 다시 그려짐 (표시 지점도 주봉에 붙음)
    await page.getByTestId(`${ID}-chart-unit-week`).click();
    await expect(page.getByTestId(`${ID}-chart`).locator('canvas').first()).toBeVisible();
    await expect(markers).toHaveCount(6);
  });

  test('주가 주장을 실제 종가 등락률과 대조한다', async ({ page }) => {
    await page.getByTestId(`service-icon-${SLUG}`).first().click();
    await page.getByTestId(`${ID}-tab-check`).click();
    // 한빛전자 마지막 5거래일 실제 등락률은 -4.0%
    await page.getByTestId(`${ID}-input`).fill('한빛전자 최근 5일 4% 하락. 한빛전자 5일 만에 35% 급등');
    await page.getByTestId(`${ID}-submit`).click();
    await expect(page.getByTestId(`${ID}-grade`)).toHaveText(['일치', '불일치']);
    await expect(page.getByTestId(`${ID}-claim`).nth(1)).toContainText('실제 -4.0%');
  });

  test('분기 실적 전환과 오래된 공시를 구분한다', async ({ page }) => {
    await page.getByTestId(`service-icon-${SLUG}`).first().click();
    await page.getByTestId(`${ID}-tab-check`).click();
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
    await page.getByTestId(`${ID}-tab-check`).click();
    await page.getByTestId(`${ID}-input`).fill('오류 주입');
    await page.getByTestId(`${ID}-submit`).click();
    await expect(page.getByTestId('service-error-fallback')).toBeVisible();
    await expect(page.getByTestId('fallback-back-to-dashboard-btn')).toBeVisible();
  });

  test('AI 이용이 몰리면 글을 지우지 않고 다시 눌러 달라고 안내한다', async ({ page }) => {
    const pattern = '**/api/ai-apps/app-03/**';
    await page.route(pattern, (route) =>
      route.fulfill({
        status: 429,
        contentType: 'application/json',
        body: JSON.stringify({ detail: '지금 AI 이용이 몰려 처리하지 못했습니다.' }),
      })
    );
    await page.getByTestId(`service-icon-${SLUG}`).first().click();
    await page.getByTestId(`${ID}-tab-check`).click();
    await page.getByTestId(`${ID}-input`).fill('한빛전자 2025년 매출 5,000억 달성');
    await page.getByTestId(`${ID}-submit`).click();
    await expect(page.getByTestId(`${ID}-error`)).toContainText('AI 이용이 몰려');
    await expect(page.getByTestId('service-error-fallback')).toHaveCount(0);
    await expect(page.getByTestId(`${ID}-input`)).toHaveValue('한빛전자 2025년 매출 5,000억 달성');

    // 한도가 풀린 뒤 그대로 다시 누르면 안내가 사라지고 결과가 나옴
    await page.unroute(pattern);
    await page.getByTestId(`${ID}-submit`).click();
    await expect(page.getByTestId(`${ID}-grade`)).toHaveText(['일치']);
    await expect(page.getByTestId(`${ID}-error`)).toHaveCount(0);
  });

  // === 캡처 업로드 (§17) ===
  test('캡처를 올리면 글자를 옮겨 입력 칸에 채우고, 고친 뒤 체크할 수 있다', async ({ page }) => {
    await page.getByTestId(`service-icon-${SLUG}`).first().click();
    await expect(page.getByTestId(`app-workspace-${SLUG}`)).toBeVisible();
    await page.getByTestId(`${ID}-tab-check`).click();

    // 1x1 PNG. 백엔드 Mock 모드는 이미지를 보지 않고 고정 샘플 글(한빛전자 + 오픈채팅 링크)을 돌려줍니다.
    const png = Buffer.from(
      'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==',
      'base64'
    );
    await page.getByTestId(`${ID}-image-input`).setInputFiles({ name: 'capture.png', mimeType: 'image/png', buffer: png });

    // B안: 옮긴 글은 입력 칸에만 채워지고, 체크는 이용자가 확인한 뒤 누름
    await expect(page.getByTestId(`${ID}-input`)).toHaveValue(/한빛전자 2025년 매출 5,000억/);
    await expect(page.getByTestId(`${ID}-image-notice`)).toHaveAttribute('data-kind', 'ok');
    await expect(page.getByTestId(`${ID}-result`)).toHaveCount(0);

    await page.getByTestId(`${ID}-submit`).click();
    await expect(page.getByTestId(`${ID}-summary-level`)).toHaveAttribute('data-level', 'high');
    await expect(page.getByTestId(`${ID}-signal`)).toContainText(['메신저']);
  });

  // === 결과 예상 ===
  test('판단 훈련: 가린 문제에 답하면 정답과 실제 회사가 공개된다', async ({ page }) => {
    await page.getByTestId(`service-icon-${SLUG}`).first().click();
    await page.getByTestId(`${ID}-tab-quiz`).click();
    await page.getByTestId(`${ID}-quiz-next`).click();

    // 답하기 전: 가린 회사(A사)와 공시만, 실제 회사명은 없음
    await expect(page.getByTestId(`${ID}-quiz-disclosure`)).toContainText('A사');
    await expect(page.getByTestId(`${ID}-quiz-chart`).locator('canvas').first()).toBeVisible();
    await expect(page.getByText(/가온테크|누리소재|다솜푸드/)).toHaveCount(0);
    // 공시 핵심 숫자: 문제 화면에는 비율만, 금액은 답한 뒤에
    await expect(page.getByTestId(`${ID}-quiz-figure`)).toHaveCount(2);
    await expect(page.getByTestId(`${ID}-quiz-disclosure`)).toContainText('최근 매출액 대비 35.0%');
    await expect(page.getByText('350억')).toHaveCount(0);

    // 푸는 중에는 다음 문제 버튼이 없고, 답한 뒤 해설 맨 아래에 나타남
    await expect(page.getByTestId(`${ID}-quiz-next`)).toHaveCount(0);
    await page.getByTestId(`${ID}-quiz-choice-flat`).click();
    await expect(page.getByTestId(`${ID}-quiz-verdict`)).toHaveText(/정답|오답/);
    await expect(page.getByTestId(`${ID}-quiz-reveal`)).toContainText(/가온테크|누리소재|다솜푸드/);
    await expect(page.getByTestId(`${ID}-quiz-model-answer`)).toContainText('모범답안');
    await expect(page.getByTestId(`${ID}-quiz-fact`).first()).toBeVisible();
    await expect(page.getByTestId(`${ID}-quiz-reveal-figure`).first()).toContainText('계약금액 350억 원');
    // 기술적 해설: 신호 목록, 대응 지점 3개, 해설 상자
    await expect(page.getByTestId(`${ID}-quiz-tech`).first()).toBeVisible();
    await expect(page.getByTestId(`${ID}-quiz-checkpoint`)).toHaveCount(3);
    await expect(page.getByTestId(`${ID}-quiz-technical-answer`)).toContainText('기술적 해설');
    await expect(page.getByTestId(`${ID}-quiz-reveal-chart-marker`)).toHaveCount(5);
    // 결과 차트가 해설 글(모범답안)보다 먼저(위에) 보여야 함
    const chartBox = await page.getByTestId(`${ID}-quiz-reveal-chart`).boundingBox();
    const answerBox = await page.getByTestId(`${ID}-quiz-model-answer`).boundingBox();
    expect(chartBox!.y).toBeLessThan(answerBox!.y);
    // 답한 뒤에는 선택을 바꿀 수 없음
    await expect(page.getByTestId(`${ID}-quiz-choice-up`)).toBeDisabled();

    const next = page.getByTestId(`${ID}-quiz-result`).getByTestId(`${ID}-quiz-next`);
    await expect(next).toHaveText('다음 문제');
    await next.click();
    await expect(page.getByTestId(`${ID}-quiz-result`)).toHaveCount(0);
    await expect(page.getByTestId(`${ID}-quiz-choice-up`)).toBeEnabled();
  });

  // === 모의 투자 대응 ===
  test('모의 투자 대응: 금액으로 주문하고, 진행 중에는 실제 수량·가격 대신 가상 수량으로 진행하다 끝나면 결과를 공개한다', async ({ page }) => {
    await page.getByTestId(`service-icon-${SLUG}`).first().click();
    await page.getByTestId(`${ID}-tab-quiz`).click();
    await page.getByTestId(`${ID}-mode-sim`).click();
    await page.getByTestId(`${ID}-sim-start`).click();
    await expect(page.getByTestId(`${ID}-sim-weight`)).toHaveText('0.0%');
    // 처음에는 보유분이 없어 매도 버튼이 꺼져 있음
    await expect(page.getByTestId(`${ID}-sim-side-sell`)).toBeDisabled();

    await page.getByTestId(`${ID}-sim-side-buy`).click();
    await page.getByTestId(`${ID}-sim-amount`).fill('5000000');
    await expect(page.getByTestId(`${ID}-sim-amount`)).toHaveValue('5,000,000');
    await expect(page.getByTestId(`${ID}-sim-preview`)).toContainText('50%');
    const [first] = await Promise.all([
      page.waitForResponse((r) => r.url().includes(`/api/ai-apps/${SLUG}/run`) && r.request().method() === 'POST'),
      page.getByTestId(`${ID}-sim-submit`).click(),
    ]);
    // 진행 중 응답에는 주식 수·체결가·회사명이 없어야 함 (가림)
    const body = await first.text();
    for (const secret of ['"qty"', '"price"', '가온테크', '900101']) expect(body).not.toContain(secret);
    await expect(page.getByTestId(`${ID}-sim-fill`)).toContainText('체결 4,999,000원');
    await expect(page.getByTestId(`${ID}-sim-weight`)).toHaveText('51.5%');
    // 실제 수량 대신 가상 수량(공시 전날 종가 = 1주 10,000원 기준)과 시점별 표
    await expect(page.getByTestId(`${ID}-sim-holding`)).toContainText('약 500주');
    await expect(page.getByTestId(`${ID}-sim-history-row`)).toHaveCount(2);
    await expect(page.getByTestId(`${ID}-sim-history-row`).first()).toContainText('매수 500만 → 체결 499.9만');

    await page.getByTestId(`${ID}-sim-side-sell`).click();
    await page.getByTestId(`${ID}-sim-quick-50`).click();
    await page.getByTestId(`${ID}-sim-submit`).click();
    await expect(page.getByTestId(`${ID}-sim-fill`)).toHaveCount(2);

    await page.getByTestId(`${ID}-sim-side-hold`).click();
    await page.getByTestId(`${ID}-sim-submit`).click();
    await expect(page.getByTestId(`${ID}-sim-final`)).toBeVisible();
    await expect(page.getByTestId(`${ID}-sim-reveal`)).toContainText('가온테크');
    await expect(page.getByTestId(`${ID}-sim-fill-detail`)).toHaveCount(2);
    await expect(page.getByTestId(`${ID}-sim-fill-detail`).first()).toContainText('4,999주');
    await expect(page.getByTestId(`${ID}-sim-benchmark`)).toHaveCount(4);
    await expect(page.getByTestId(`${ID}-sim-history-row`)).toHaveCount(4); // D-1·D+5·D+10·D+20
    await expect(page.getByTestId(`${ID}-sim-explanation`)).toContainText('모의 투자 대응 해설');
    // 결과 예상 탭으로 바꿔도 같은 사례(가온테크)는 다시 나오지 않음: 결과를 이미 알기 때문
    await page.getByTestId(`${ID}-mode-quiz`).click();
    await page.getByTestId(`${ID}-quiz-next`).click();
    await page.getByTestId(`${ID}-quiz-choice-flat`).click();
    await expect(page.getByTestId(`${ID}-quiz-reveal`)).toContainText('누리소재');
  });

  // 실전 매매 (§21). 체결 규칙은 pytest에서 하나씩 확인하고, 여기서는 화면 흐름을 봅니다.
  test('실전 매매: 손절·익절을 걸어 사고, 하루씩 넘기고, 이어서 끝까지 진행하면 결과를 공개한다', async ({ page }) => {
    const open = async () => {
      await page.getByTestId(`service-icon-${SLUG}`).first().click();
      await page.getByTestId(`${ID}-mode-trade`).click();
      await page.getByTestId(`${ID}-trade-start`).click();
    };
    await open();
    await expect(page.getByTestId(`${ID}-trade-day`)).toHaveText('D0');
    await expect(page.getByTestId(`${ID}-trade-side-sell`)).toBeDisabled();
    for (const key of ['bb', 'rsi', 'macd']) await page.getByTestId(`${ID}-trade-indicator-${key}`).click();
    await expect(page.getByTestId(`${ID}-trade-chart`).locator('canvas').first()).toBeVisible();

    // 손실 한도 1%, 손절 5% → 10만 원 ÷ (10,010원 × 5%) = 199주
    await page.getByTestId(`${ID}-trade-bracket`).check();
    await page.getByTestId(`${ID}-trade-risk-apply`).click();
    await expect(page.getByTestId(`${ID}-trade-qty`)).toHaveValue('199');
    await page.getByTestId(`${ID}-trade-memo`).fill('계약 규모가 커서');
    await page.getByTestId(`${ID}-trade-submit`).click();
    await expect(page.getByTestId(`${ID}-trade-order`)).toHaveCount(1);

    await page.getByTestId(`${ID}-trade-advance`).click();
    await expect(page.getByTestId(`${ID}-trade-day`)).toHaveText('D+1');
    await expect(page.getByTestId(`${ID}-trade-holding`)).toContainText('199주');
    await expect(page.getByTestId(`${ID}-trade-order`)).toHaveCount(2); // 손절 + 익절
    await expect(page.getByTestId(`${ID}-trade-fill`)).toContainText('계약 규모가 커서');

    // 걸어 두고 취소: 지정가 매수
    await page.getByTestId(`${ID}-trade-kind-limit`).click();
    await page.getByTestId(`${ID}-trade-quick-10`).click();
    await page.getByTestId(`${ID}-trade-submit`).click();
    await expect(page.getByTestId(`${ID}-trade-order`)).toHaveCount(3);
    await page.getByTestId(`${ID}-trade-cancel`).last().click();
    await expect(page.getByTestId(`${ID}-trade-order`)).toHaveCount(2);

    // 껐던 지표도 이번 판에서 쓴 것으로 기억함 (아래 결과 화면에서 확인)
    await page.getByTestId(`${ID}-trade-indicator-macd`).click();
    await expect(page.getByTestId(`${ID}-trade-indicator-macd`)).toHaveAttribute('aria-pressed', 'false');

    // 새로고침해도 이어서 진행
    await page.goto('/');
    await open();
    await expect(page.getByTestId(`${ID}-trade-day`)).toHaveText('D+1');

    await page.getByTestId(`${ID}-trade-advance-end`).click();
    await expect(page.getByTestId(`${ID}-trade-final`)).toHaveCount(0); // 한 번 더 눌러야 끝남
    await page.getByTestId(`${ID}-trade-advance-end`).click();
    await expect(page.getByTestId(`${ID}-trade-final`)).toBeVisible();
    await expect(page.getByTestId(`${ID}-trade-reveal`)).toContainText('가온테크');
    for (const key of ['ma', 'bb', 'rsi', 'macd']) {
      await expect(page.getByTestId(`${ID}-trade-indicator-${key}`)).toHaveAttribute('aria-pressed', 'true');
    }
    await expect(page.getByTestId(`${ID}-trade-fill`)).toHaveCount(2); // 매수 + 익절
    const [download] = await Promise.all([page.waitForEvent('download'), page.getByTestId(`${ID}-trade-csv`).click()]);
    expect(download.suggestedFilename()).toContain('.csv');
  });

  // 판단 습관 리포트 (§18). 약점 판정·실전 개인 경고는 같은 종류 3문제 이상이 필요해 pytest에서 확인합니다.
  test('내 습관: 처음엔 기록이 더 필요하다고 안내하고, 문제를 풀면 바로 반영된다', async ({ page }) => {
    await page.getByTestId(`service-icon-${SLUG}`).first().click();
    await page.getByTestId(`${ID}-tab-quiz`).click();

    await page.getByTestId(`${ID}-mode-report`).click();
    await expect(page.getByTestId(`${ID}-report-counts`)).toContainText('0');
    await expect(page.getByTestId(`${ID}-report-more`)).toBeVisible();
    await expect(page.getByTestId(`${ID}-report`)).toContainText('추천이 아닙니다');

    // 결과 예상 한 문제를 '상승'으로 답하고 돌아오면, 화면을 열 때 새 기록을 받아 옴
    await page.getByTestId(`${ID}-mode-quiz`).click();
    await page.getByTestId(`${ID}-quiz-next`).click();
    await page.getByTestId(`${ID}-quiz-choice-up`).click();
    await expect(page.getByTestId(`${ID}-quiz-verdict`)).toHaveText(/정답|오답/);

    await page.getByTestId(`${ID}-mode-report`).click();
    await expect(page.getByTestId(`${ID}-report-counts`)).toContainText('1문제');
    await expect(page.getByTestId(`${ID}-report-mine`)).toContainText('상승 100%');
    await expect(page.getByTestId(`${ID}-report-kind-row`)).toHaveCount(1);
    await expect(page.getByTestId(`${ID}-report-weakness`)).toHaveCount(0); // 1문제로는 약점을 말하지 않음
  });
});
