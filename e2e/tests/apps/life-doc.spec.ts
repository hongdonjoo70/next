import { test, expect } from '@playwright/test';
import {
  loginViaUI,
  registerUserViaApi,
  resetTestDb,
} from '../../fixtures/auth.fixture';

test.describe('LifeDoc App E2E Spec (app-17)', () => {
  test.beforeEach(() => {
    resetTestDb();
  });

  test('mounts LifeDoc, analyzes pasted notice text, switches to tasks tab, and verifies results', async ({
    page,
    request,
  }) => {
    const user = {
      username: 'lifedoc_e2e_user',
      name: '생활서류유저',
      email: 'lifedoc_e2e@example.com',
      password: 'Password!123',
    };
    await registerUserViaApi(request, user);
    await loginViaUI(page, { username: user.username, password: user.password });

    await page.getByTestId('service-icon-app-17').click();
    const prereqProceed = page.getByTestId('prereq-proceed-btn');
    if (await prereqProceed.isVisible({ timeout: 500 }).catch(() => false)) {
      await prereqProceed.click();
    }
    await expect(page).toHaveURL(/\/apps\/app-17/);
    await expect(page.getByTestId('life-doc-app')).toBeVisible();

    const sampleNotice = [
      '국민건강보험공단 지역가입자 보험료 정산 안내',
      '납부 금액: 120,000원',
      '납부 기한: 2026년 12월 28일 18:00까지 가상계좌로 납부해 주세요.',
      '필요 서류: 신분증 사본 (분할납부 신청 시 제출)',
    ].join('\n');

    await page
      .getByPlaceholder('안내문, 고지서, 계약서 내용을 붙여넣으세요')
      .fill(sampleNotice);
    await page.getByRole('button', { name: '분석하기' }).click();

    // Analysis view displays parsed amount/deadline
    await expect(page.getByTestId('life-doc-app')).toContainText('120,000원', {
      timeout: 15000,
    });

    // Switch to Tasks tab and verify derived task list appears
    await page.getByRole('button', { name: '할 일 관리' }).click();
    await expect(page.getByTestId('life-doc-app')).toContainText('납부', {
      timeout: 8000,
    });
  });
});
