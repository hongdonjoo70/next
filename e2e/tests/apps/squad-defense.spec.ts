import { test, expect } from '@playwright/test';
import {
  loginViaUI,
  registerUserViaApi,
  resetTestDb,
} from '../../fixtures/auth.fixture';

test.describe('Standalone Squad Rush Defense Game Spec (app-07)', () => {
  test.beforeEach(() => {
    resetTestDb();
  });

  test('renders squad battle canvas, auto-firing stats, horizontal movement, and AI next-stage generation', async ({
    page,
    request,
  }) => {
    const user = {
      username: 'squad_e2e_user',
      name: '스쿼드유저',
      email: 'squad_e2e@example.com',
      password: 'Password!123',
    };
    await registerUserViaApi(request, user);
    await loginViaUI(page, { username: user.username, password: user.password });

    // Dashboard shows 몬스터 디펜스 on app-07 with real enemy/ally composite PNG icon
    const card = page.getByTestId('service-icon-app-07');
    await expect(card).toContainText('몬스터 디펜스');
    const cardImg = page.getByTestId('service-card-image-app-07');
    await expect(cardImg).toHaveAttribute('src', '/service-icons/app-07.png');
    await expect
      .poll(() =>
        cardImg.evaluate((el) => {
          const img = el as HTMLImageElement;
          return img.complete && img.naturalWidth > 0;
        })
      )
      .toBe(true);
    await card.click();
    await expect(page).toHaveURL(/\/apps\/app-07/);
    await expect(page.getByTestId('squad-defense-title')).toHaveText('몬스터 디펜스');

    // Battle canvas (2x larger display!) & starting squad HUD (1 ally archer, 1.00x fire rate, 1.00x damage)
    const canvas = page.getByTestId('squad-battle-canvas');
    await expect(canvas).toBeVisible();
    const box = await canvas.boundingBox();
    expect(box && box.width).toBeGreaterThanOrEqual(900);
    await expect(page.getByTestId('squad-info-modal')).toHaveCount(0);
    await expect(page.getByTestId('squad-stage-badge')).toHaveText('Stage 1');
    await expect(page.getByTestId('squad-hud-allies')).toContainText('1 / 20명');
    await expect(page.getByTestId('squad-hud-weapon')).toHaveText('총병 (소총)');
    await expect(page.getByTestId('squad-hud-firerate')).toContainText('1.00×');
    await expect(page.getByTestId('squad-hud-damage')).toContainText('1.00×');

    // Starts paused on GAME START overlay until clicked
    await expect(page.getByTestId('squad-start-overlay')).toBeVisible();
    await expect(page.getByTestId('squad-start-btn')).toHaveText(/GAME START/i);
    await page.getByTestId('squad-start-btn').click();
    await expect(page.getByTestId('squad-start-overlay')).toHaveCount(0);

    // Open '게임정보 확인' modal -> verify 5 Monster Guide + 3 Ally Class portraits load cleanly, then close
    await page.getByTestId('squad-info-toggle-btn').click();
    await expect(page.getByTestId('squad-info-modal')).toBeVisible();
    const monsterImgs = page.locator('img[src^="/squad-monsters/monster_"]');
    await expect(monsterImgs).toHaveCount(5);
    for (let i = 0; i < 5; i += 1) {
      await expect
        .poll(() =>
          monsterImgs.nth(i).evaluate((el) => {
            const img = el as HTMLImageElement;
            return img.complete && img.naturalWidth > 0;
          })
        )
        .toBe(true);
    }
    const allyImgs = page.locator('img[src^="/squad-allies/ally_"]');
    await expect(allyImgs).toHaveCount(4);
    for (let i = 0; i < 4; i += 1) {
      await expect
        .poll(() =>
          allyImgs.nth(i).evaluate((el) => {
            const img = el as HTMLImageElement;
            return img.complete && img.naturalWidth > 0;
          })
        )
        .toBe(true);
    }
    await page.getByTestId('squad-info-close-btn').click();
    await expect(page.getByTestId('squad-info-modal')).toHaveCount(0);

    // Verify all 4 ally walk-cycle sprite strips (총병/경화병/중화병/포병) & treasure chest are served cleanly
    for (const allyKey of ['ally_rifleman', 'ally_light', 'ally_heavy', 'ally_artillery']) {
      const resp = await page.request.get(`/squad-allies/${allyKey}_walk.png`);
      expect(resp.status()).toBe(200);
    }
    const chestResp = await page.request.get('/squad-items/treasure_chest.png');
    expect(chestResp.status()).toBe(200);
    const bgResp = await page.request.get('/squad-bg/battlefield_road.png');
    expect(bgResp.status()).toBe(200);
    for (const obsType of ['puddle', 'rock', 'log']) {
      for (const v of [1, 2, 3]) {
        const obsResp = await page.request.get(`/squad-obstacles/obs_${obsType}_${v}.png`);
        expect(obsResp.status()).toBe(200);
      }
    }

    // Verify ALL 17 walk-cycle sprite strips (Tier 1~5) are served cleanly
    const walkKeys = [
      '1_1', '1_2', '1_3', '1_4',
      '2_1', '2_2', '2_3', '2_4',
      '3_1', '3_2', '3_3', '3_4',
      '4_1', '4_2', '4_3', '4_4',
      '5_1',
    ];
    for (const key of walkKeys) {
      const resp = await page.request.get(`/squad-monsters/monster_${key}_walk.png`);
      expect(resp.status()).toBe(200);
    }

    // Exercise left/right horizontal movement controls cleanly
    await page.getByTestId('squad-move-left-btn').dispatchEvent('pointerdown');
    await page.waitForTimeout(250);
    await page.getByTestId('squad-move-left-btn').dispatchEvent('pointerup');
    await page.getByTestId('squad-move-right-btn').dispatchEvent('pointerdown');
    await page.waitForTimeout(250);
    await page.getByTestId('squad-move-right-btn').dispatchEvent('pointerup');

    // Trigger AI next-stage composition via config modal -> customize enemy count/level/items & Comment -> loads Stage 2
    await page.getByTestId('squad-sidebar-ai-gen-btn').click();
    await expect(page.getByTestId('squad-ai-config-modal')).toBeVisible();
    await page.getByTestId('ai-opt-enemy-count-increase').click();
    await page.getByTestId('ai-opt-enemy-level-increase').click();
    await page.getByTestId('ai-opt-item-increase').click();
    const customComment = '오크 보스와 보물 상자를 많이 배치해 주세요';
    await page.getByTestId('squad-ai-comment-input').fill(customComment);
    await page.getByTestId('squad-ai-confirm-gen-btn').click();

    await expect(page.getByTestId('squad-ai-config-modal')).toHaveCount(0);
    await expect(page.getByTestId('squad-stage-badge')).toHaveText('Stage 2');
    await expect(page.getByTestId('squad-ai-generated-tag')).toBeVisible();
    await expect(page.getByTestId('squad-hud-allies')).toContainText('1 / 20명');
    await expect(page.getByTestId('squad-hud-weapon')).toHaveText('총병 (소총)');
    await expect(page.getByTestId('squad-hud-firerate')).toContainText('1.00×');
    await expect(page.getByTestId('squad-hud-damage')).toContainText('1.00×');
    await page.getByTestId('squad-info-toggle-btn').click();
    await expect(page.getByTestId('squad-ai-note-banner')).toBeVisible();
    await expect(page.getByTestId('squad-ai-note-banner')).toContainText(customComment);
    await page.getByTestId('squad-info-close-btn').click();
  });
});
