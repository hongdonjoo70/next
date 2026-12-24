import { test, expect, devices } from '@playwright/test';
import {
  loginViaUI,
  registerUserViaApi,
  resetTestDb,
} from '../fixtures/auth.fixture';

test.use({
  viewport: devices['Pixel 7'].viewport,
  isMobile: true,
  hasTouch: true,
});

test.describe('Mobile Viewport E2E Smoke (Pixel 7)', () => {
  test.beforeEach(() => {
    resetTestDb();
  });

  test('login, dashboard rendering, modal controls, and app routing work on mobile viewport', async ({
    page,
    request,
  }) => {
    const user = {
      username: 'mobile_user',
      name: '모바일유저',
      email: 'mobile_e2e@example.com',
      password: 'Password!123',
    };
    await registerUserViaApi(request, user);

    // Dismiss the login notice modal automatically whenever it finishes loading (even late on CI).
    await page.addLocatorHandler(page.getByTestId('login-notice-close-btn'), async (closeBtn) => {
      await closeBtn.click({ force: true });
    });

    await test.step('login and verify dashboard layout', async () => {
      await loginViaUI(page, { username: user.username, password: user.password }, { dismissNotice: false });
      await expect(page.getByTestId('all-services-section')).toBeVisible({ timeout: 15000 });
      await expect(page.getByRole('img', { name: 'NEXT 로고' })).toBeVisible({ timeout: 15000 });

      // Ensure main page does not overflow horizontally far beyond mobile viewport
      const overflowPx = await page.evaluate(
        () => document.documentElement.scrollWidth - window.innerWidth
      );
      expect(overflowPx).toBeLessThanOrEqual(24);
    });

    await test.step('open and close settings and folder modals', async () => {
      const settingsBtn = page.getByTestId('header-settings-btn');
      await expect(settingsBtn).toBeVisible();
      await settingsBtn.click();

      const folderBtn = page.getByTestId('data-directory-toggle');
      await expect(folderBtn).toBeVisible();
      await folderBtn.click();
      await expect(page.getByTestId('data-directory-settings')).toBeVisible();
      await expect(page.getByTestId('data-directory-status')).toBeVisible();
      // Close via header X button (same as desktop flow) after status settles to avoid mobile layout shift
      await page.getByRole('button', { name: '폴더 설정 닫기' }).click();
      await expect(page.getByTestId('data-directory-settings')).toHaveCount(0);
      if (await page.getByTestId('profile-save-btn').isVisible().catch(() => false)) {
        await page.keyboard.press('Escape');
        await expect(page.getByTestId('profile-save-btn')).toHaveCount(0);
      }
    });

    await test.step('navigate to app-01', async () => {
      const appIcon = page.getByTestId('service-icon-app-01');
      await appIcon.scrollIntoViewIfNeeded();
      await appIcon.click();
      await expect(page).toHaveURL(/\/apps\/app-01/);
    });
  });
});
