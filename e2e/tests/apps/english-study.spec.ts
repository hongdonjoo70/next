import { test, expect } from '@playwright/test';
import {
  loginViaUI,
  registerUserViaApi,
  resetTestDb,
} from '../../fixtures/auth.fixture';

test.describe('Standalone English Study App Spec (app-11)', () => {
  test.beforeEach(() => {
    resetTestDb();
  });

  test('allows selecting location and situation (5 defaults, AI extra, custom input), roleplaying in English, and showing natural example corrections', async ({
    page,
    request,
  }) => {
    const user = {
      username: 'english_e2e_user',
      name: '영어유저',
      email: 'english_e2e@example.com',
      password: 'Password!123',
    };
    await registerUserViaApi(request, user);
    await loginViaUI(page, { username: user.username, password: user.password });

    // Dashboard shows 영어 공부 in 역량강화 (and hides 기타 when no uncategorized services exist)
    await expect(page.getByTestId('service-category-section-역량강화')).toContainText('영어 공부');
    await expect(page.getByTestId('service-category-section-기타')).toHaveCount(0);
    await expect(page.getByTestId('service-category-tab-기타')).toHaveCount(0);
    await page.getByTestId('service-icon-app-11').click();
    await expect(page).toHaveURL(/\/apps\/app-11/);
    await expect(page.getByTestId('english-study-title')).toHaveText('영어 공부');
    await expect(page.getByTestId('english-model-badge')).toBeVisible();
    await expect(page.getByTestId('english-image-model-badge')).toBeVisible();

    // 1) Verify key locations & 5 default situations at Restaurant
    await expect(page.getByTestId('english-location-airport')).toBeVisible();
    await expect(page.getByTestId('english-location-amusement_park')).toBeVisible();
    await expect(page.getByTestId('english-location-movie_theater')).toBeVisible();
    await expect(page.getByTestId('english-location-gym')).toBeVisible();
    await expect(page.getByTestId('english-location-park')).toBeVisible();
    await expect(page.getByTestId('english-location-supermarket')).toBeVisible();
    await expect(page.getByTestId('english-location-department_store')).toBeVisible();
    await expect(page.getByTestId('english-location-hospital')).toBeVisible();
    await expect(page.getByTestId('english-location-pharmacy')).toBeVisible();
    await expect(page.getByTestId('english-location-car_rental')).toBeVisible();
    await expect(page.getByTestId('english-location-real_estate')).toBeVisible();
    await expect(page.getByTestId('english-location-custom')).toBeVisible();

    await page.getByTestId('english-location-restaurant').click();
    await expect(
      page.locator('[data-testid^="english-situation-restaurant_"]')
    ).toHaveCount(6);
    await expect(page.getByTestId('english-situation-restaurant_6')).toContainText('데이트');

    // Situation cards show title only by default; detail tooltip appears only on hover
    await expect(page.getByTestId('english-situation-detail-restaurant_1')).toHaveCount(0);
    await page.getByTestId('english-situation-restaurant_1').hover();
    await expect(page.getByTestId('english-situation-detail-restaurant_1')).toBeVisible();
    await expect(page.getByTestId('english-situation-detail-restaurant_1')).toContainText('대화 상대');

    // 2) Generate AI additional situations -> adds >= 3 new AI-recommended cards
    await page.getByTestId('english-ai-hint-input').fill('채식 메뉴');
    await page.getByTestId('english-generate-situations-btn').click();
    await expect(
      page.locator('[data-testid^="english-situation-ai_"]').first()
    ).toBeVisible({ timeout: 8000 });

    // 3) Add a user custom situation and start conversation
    await page
      .getByTestId('english-custom-situation-input')
      .fill('창가 자리에서 스테이크 굽기 정도 요청하기');
    await page.getByTestId('english-add-custom-situation-btn').click();
    await page.getByTestId('english-start-chat-btn').click();

    await expect(page.getByTestId('english-chat-view')).toBeVisible({ timeout: 8000 });
    await expect(page.getByTestId('english-scene-banner')).toBeVisible();
    await expect(page.getByTestId('english-scene-image')).toBeVisible();
    await expect(page.getByTestId('english-scene-image')).toHaveAttribute(
      'src',
      /\/english-scenes\/restaurant_(host|order|service)\.jpg$/
    );
    await expect(page.getByTestId('english-active-location')).toContainText('식당');
    await expect(page.getByTestId('english-active-situation')).toContainText(
      '창가 자리에서 스테이크 굽기 정도 요청하기'
    );

    // Recommended expressions panel is hidden by default and toggles open on click
    await expect(page.getByTestId('english-recommended-expressions-panel')).not.toBeVisible();
    await page.getByTestId('english-expressions-toggle-btn').click();
    await expect(page.getByTestId('english-recommended-expressions-panel')).toBeVisible();
    await expect(page.getByTestId('english-recommended-expr-0')).toBeVisible();
    await expect(page.getByTestId('english-expr-speak-btn-0')).toBeVisible();
    await page.getByTestId('english-recommended-expr-0').click();
    await expect(page.getByTestId('english-chat-input')).not.toHaveValue('');

    // Learner draft preview TTS button triggers speak API with scene-matched male voice
    await expect(page.getByTestId('english-learner-voice-gender-toggle')).toContainText('내 목소리: 남성');
    await expect(page.getByTestId('english-draft-speak-btn')).toBeVisible();
    await expect(page.getByTestId('english-draft-speak-btn')).toBeEnabled();
    const draftSpeakReqPromise = page.waitForRequest(
      (req) =>
        req.url().includes('/api/ai-apps/') &&
        req.method() === 'POST' &&
        req.postDataJSON()?.action === 'speak'
    );
    await page.getByTestId('english-draft-speak-btn').click();
    const draftSpeakReq = await draftSpeakReqPromise;
    expect(draftSpeakReq.postDataJSON()?.text).toBeTruthy();
    expect(draftSpeakReq.postDataJSON()?.gender).toBe('male');

    // 4) Send an awkward English sentence -> icon-only by default, card opens ONLY when icon clicked!
    await page
      .getByTestId('english-chat-input')
      .fill('I want change my seat to window and give me medium steak.');
    await page.getByTestId('english-chat-send-btn').click();
    const userSpeakBtn = page.locator('[data-testid^="english-user-speak-btn-"]').first();
    await expect(userSpeakBtn).toBeVisible({ timeout: 8000 });
    const userSpeakReqPromise = page.waitForRequest(
      (req) =>
        req.url().includes('/api/ai-apps/') &&
        req.method() === 'POST' &&
        req.postDataJSON()?.action === 'speak' &&
        req.postDataJSON()?.text?.includes('I want change my seat')
    );
    await userSpeakBtn.click();
    const userSpeakReq = await userSpeakReqPromise;
    expect(userSpeakReq.postDataJSON()?.text).toContain('I want change my seat');
    expect(userSpeakReq.postDataJSON()?.gender).toBe('male');
    const correctionIcon = page.locator('[data-testid^="english-correction-icon-"]').first();
    await expect(correctionIcon).toBeVisible({ timeout: 8000 });
    await expect(page.locator('[data-testid^="english-correction-card-"]')).toHaveCount(0);
    await correctionIcon.click();
    await expect(page.locator('[data-testid^="english-correction-card-"]').first()).toBeVisible();
    await expect(page.locator('[data-testid^="english-correction-card-"]').first()).toContainText(
      '자연스러운 영어 예시문'
    );

    // 5) Send a natural English sentence -> icon-only by default, praise/alt panel opens ONLY when icon clicked!
    await page
      .getByTestId('english-chat-input')
      .fill('Could I have a medium-rare steak and a glass of water, please?');
    await page.getByTestId('english-chat-send-btn').click();
    const naturalIcon = page.locator('[data-testid^="english-natural-icon-"]').first();
    await expect(naturalIcon).toBeVisible({ timeout: 8000 });
    await expect(page.locator('[data-testid^="english-natural-badge-"]')).toHaveCount(0);
    await naturalIcon.click();
    await expect(page.locator('[data-testid^="english-natural-badge-"]').first()).toBeVisible();

    // 6) Toggle Korean translation on AI partner message
    await page.locator('[data-testid^="english-translate-btn-"]').first().click();
    await expect(page.locator('[data-testid^="english-ko-translation-"]').first()).toBeVisible({
      timeout: 8000,
    });

    // 6.5) Update mid-conversation special condition -> triggers immediate partner reaction!
    await page.getByTestId('english-special-condition-btn').click();
    await expect(page.getByTestId('english-special-condition-panel')).toBeVisible();
    await page
      .getByTestId('english-special-condition-input')
      .fill('원하는 스테이크가 방금 품절됨');
    await page.getByTestId('english-special-condition-trigger-btn').click();
    await expect(page.getByTestId('english-active-special-banner')).toContainText(
      '원하는 스테이크가 방금 품절됨',
      { timeout: 8000 }
    );
    await expect(page.getByTestId('english-messages-list')).toContainText(
      '원하는 스테이크가 방금 품절됨'
    );

    // 7) Switch to custom location -> automatically generates AI scene image!
    await page.getByTestId('english-change-scenario-btn').click();
    await expect(page.getByTestId('english-setup-view')).toBeVisible();
    await page.getByTestId('english-location-custom').click();
    await page.getByTestId('english-custom-location-input').fill('스타벅스 카페');
    await page.getByTestId('english-start-chat-btn').click();

    await expect(page.getByTestId('english-chat-view')).toBeVisible({ timeout: 8000 });
    await expect(page.getByTestId('english-active-location')).toContainText('스타벅스 카페');
    await expect(page.getByTestId('english-scene-ai-badge')).toBeVisible({ timeout: 10000 });
    await expect(page.getByTestId('english-scene-image')).toBeVisible();

    // 8) Return to first screen -> click '복습하기' -> shows random 7-day saved expressions one by one!
    await page.getByTestId('english-change-scenario-btn').click();
    await expect(page.getByTestId('english-review-btn')).toBeVisible();
    await page.getByTestId('english-review-btn').click();
    await expect(page.getByTestId('english-review-view')).toBeVisible({ timeout: 8000 });
    await expect(page.getByTestId('english-review-card')).toBeVisible();
    await expect(page.getByTestId('english-review-progress')).toContainText('1 /');
    await expect(page.getByTestId('english-review-expressions')).toBeVisible();
    await page.getByTestId('english-review-next-btn').click();
    await expect(page.getByTestId('english-review-progress')).toContainText('2 /');
    await page.getByTestId('english-review-back-btn').click();
    await expect(page.getByTestId('english-setup-view')).toBeVisible();
  });
});
