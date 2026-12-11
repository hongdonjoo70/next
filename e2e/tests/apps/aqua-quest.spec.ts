import { test, expect } from '@playwright/test';
import {
  loginViaUI,
  registerUserViaApi,
  resetTestDb,
} from '../../fixtures/auth.fixture';

test.describe('Standalone Frog Pond Adventure Game Spec (app-08)', () => {
  test.beforeEach(() => {
    resetTestDb();
  });

  test('renders enlarged frog/cobra/prey canvas, hides settings/guide behind info modal, verifies 3s evaporation gameover, AI adaptive generation, and 11 preset stages', async ({
    page,
    request,
  }) => {
    const user = {
      username: 'aqua_e2e_user',
      name: '개구리유저',
      email: 'aqua_e2e@example.com',
      password: 'Password!123',
    };
    await registerUserViaApi(request, user);
    await loginViaUI(page, { username: user.username, password: user.password });

    // Dashboard shows 초원의 개구리 on app-08 with new meadow/frog/cobra/prey PNG icon
    const card = page.getByTestId('service-icon-app-08');
    await expect(card).toContainText('초원의 개구리');
    const cardImg = page.getByTestId('service-card-image-app-08');
    await expect(cardImg).toHaveAttribute('src', '/service-icons/app-08.png');
    await expect
      .poll(() =>
        cardImg.evaluate((el) => {
          const img = el as HTMLImageElement;
          return img.complete && img.naturalWidth > 0;
        })
      )
      .toBe(true);
    await card.click();
    await expect(page).toHaveURL(/\/apps\/app-08/);
    await expect(page.getByTestId('aqua-quest-title')).toHaveText('초원의 개구리');

    // 1) Enlarged >=20x20 canvas board; settings/guide modal is hidden until '게임정보 확인' is clicked
    const board = page.getByTestId('aqua-game-board');
    const canvas = page.getByTestId('aqua-game-canvas');
    await expect(board).toBeVisible();
    await expect(canvas).toBeVisible();
    const box = await canvas.boundingBox();
    expect(box && box.width).toBeGreaterThanOrEqual(760);
    expect(Number(await board.getAttribute('data-rows'))).toBeGreaterThanOrEqual(20);
    expect(Number(await board.getAttribute('data-cols'))).toBeGreaterThanOrEqual(20);
    await expect(page.getByTestId('aqua-hud-time-limit')).toContainText('남은 시간');
    await expect(page.getByTestId('aqua-info-modal')).toHaveCount(0);

    // Starts paused on GAME START overlay; movement before clicking GAME START is ignored
    await expect(page.getByTestId('aqua-start-overlay')).toBeVisible();
    await expect(page.getByTestId('aqua-start-btn')).toHaveText(/GAME START/i);
    await page.getByTestId('aqua-dpad-right').click();
    await expect(board).toHaveAttribute('data-temp-water-count', '0');

    // Verify frog hop strip, cobra slither strip, 8 prey bugs, and 3 rock sprites are served cleanly
    for (const assetPath of [
      '/frog-game/meadow_bg.png',
      '/frog-game/frog_hop.png',
      '/frog-game/frog_idle.png',
      '/frog-game/cobra_walk.png',
      '/frog-game/cobra_idle.png',
      '/frog-game/wall_rock_1.png',
      '/frog-game/wall_rock_2.png',
      '/frog-game/wall_rock_3.png',
      '/frog-game/wall_log_1.png',
      '/frog-game/wall_log_2.png',
      '/frog-game/wall_log_3.png',
      '/frog-game/water_channel_h.png',
      '/frog-game/water_channel_v.png',
      '/frog-game/water_pool_1.png',
      '/frog-game/water_pool_2.png',
      '/frog-game/water_pool_3.png',
      '/frog-game/prey_1.png',
      '/frog-game/prey_2.png',
      '/frog-game/prey_3.png',
      '/frog-game/prey_4.png',
      '/frog-game/prey_5.png',
      '/frog-game/prey_6.png',
      '/frog-game/prey_7.png',
      '/frog-game/prey_8.png',
    ]) {
      const resp = await page.request.get(assetPath);
      expect(resp.status()).toBe(200);
    }

    // Open '게임정보 확인' modal -> verify 11 built-in preset counts & character/prey images, then close
    await page.getByTestId('aqua-info-toggle-btn').click();
    await expect(page.getByTestId('aqua-info-modal')).toBeVisible();
    await expect(page.getByTestId('aqua-diff-filter-easy')).toContainText('쉬움 (3)');
    await expect(page.getByTestId('aqua-diff-filter-normal')).toContainText('보통 (3)');
    await expect(page.getByTestId('aqua-diff-filter-hard')).toContainText('어려움 (2)');
    await expect(page.getByTestId('aqua-diff-filter-master')).toContainText('최고 (3)');
    const preyImgs = page.locator('img[src^="/frog-game/prey_"]');
    await expect(preyImgs).toHaveCount(8);
    await page.getByTestId('aqua-info-close-btn').click();
    await expect(page.getByTestId('aqua-info-modal')).toHaveCount(0);

    // Click GAME START to begin playing!
    await page.getByTestId('aqua-start-btn').click();
    await expect(page.getByTestId('aqua-start-overlay')).toHaveCount(0);

    // 2) Move frog from water (2,2) -> (2,3) -> down into empty ground (3,3): creates distinct temporary 3s trail water
    await page.getByTestId('aqua-dpad-right').click();
    await page.getByTestId('aqua-dpad-down').click();
    await expect(page.getByTestId('aqua-hud-dry-steps')).toContainText('1 / 10칸');
    await expect(board).toHaveAttribute('data-temp-water-count', '1');
    await expect(page.getByTestId('aqua-hud-water-timer')).toContainText('초 남음');

    // 3) Staying on temporary water for >3s evaporates water -> Game Over + AI auto-generates next stage!
    await expect(page.getByTestId('aqua-result-overlay')).toBeVisible({ timeout: 6000 });
    await expect(page.getByTestId('aqua-result-outcome')).toHaveText('Game Over');
    await expect(page.getByTestId('aqua-overlay-ai-ready-note')).toBeVisible({ timeout: 5000 });

    // Verify option to return to initial GAME START screen on Game Over, then start again
    await expect(page.getByTestId('aqua-return-start-btn')).toBeVisible();
    await page.getByTestId('aqua-return-start-btn').click();
    await expect(page.getByTestId('aqua-result-overlay')).toHaveCount(0);
    await expect(page.getByTestId('aqua-start-overlay')).toBeVisible();
    await page.getByTestId('aqua-start-btn').click();
    await expect(page.getByTestId('aqua-start-overlay')).toHaveCount(0);

    // Trigger Game Over once more to proceed with AI auto-generated stage verification
    await page.getByTestId('aqua-dpad-right').click();
    await page.getByTestId('aqua-dpad-down').click();
    await expect(page.getByTestId('aqua-result-overlay')).toBeVisible({ timeout: 6000 });
    await expect(page.getByTestId('aqua-overlay-ai-ready-note')).toBeVisible({ timeout: 5000 });

    // Start the AI auto-generated stage -> AI 생성 tag appears & AI note visible inside '게임정보 확인'
    await page.getByTestId('aqua-ai-next-stage-btn').click();
    await expect(page.getByTestId('aqua-result-overlay')).toHaveCount(0);
    await expect(page.getByTestId('aqua-ai-generated-tag')).toBeVisible();

    // 4) Customize AI stage generation via config modal (enemies, obstacle count & size, prey boost, custom Comment)
    await page.getByTestId('aqua-top-ai-gen-btn').click();
    await expect(page.getByTestId('aqua-ai-config-modal')).toBeVisible();
    await page.getByTestId('aqua-ai-opt-enemy-increase').click();
    await page.getByTestId('aqua-ai-opt-obs-count-increase').click();
    await page.getByTestId('aqua-ai-opt-obs-size-large').click();
    await page.getByTestId('aqua-ai-opt-prey-boost').click();
    const frogComment = '큰 바위 미로와 먹이를 아주 많이 배치해 주세요';
    await page.getByTestId('aqua-ai-comment-input').fill(frogComment);
    await page.getByTestId('aqua-ai-confirm-gen-btn').click();
    await expect(page.getByTestId('aqua-ai-config-modal')).toHaveCount(0);
    await expect(page.getByTestId('aqua-ai-generated-tag')).toBeVisible();

    // 5) Open '게임정보 확인' -> verify custom Comment in AI note, switch to Preset Mode (AI 미사용), and load Master Stage 11 (24x24)
    await page.getByTestId('aqua-info-toggle-btn').click();
    await expect(page.getByTestId('aqua-ai-note-banner')).toBeVisible();
    await expect(page.getByTestId('aqua-ai-note-banner')).toContainText(frogComment);
    await page.getByTestId('aqua-mode-preset').click();
    await page.getByTestId('aqua-diff-filter-master').click();
    await page.getByTestId('aqua-preset-btn-11').click();
    await expect(page.getByTestId('aqua-info-modal')).toHaveCount(0);
    await expect(page.getByTestId('aqua-stage-badge')).toHaveText('Stage 11');
    await expect(page.getByTestId('aqua-difficulty-badge')).toHaveText('최고 난이도');
    expect(Number(await board.getAttribute('data-rows'))).toBe(24);
    expect(Number(await board.getAttribute('data-cols'))).toBe(24);
  });
});
