import { test, expect } from '@playwright/test';
import {
  loginViaUI,
  registerUserViaApi,
  resetTestDb,
} from '../fixtures/auth.fixture';

test.describe('Recommendations & Layout (TC-05)', () => {
  test.beforeEach(() => {
    resetTestDb();
  });

  test('TC-05: top recommendations sit above all-services grid and reflect multi-user personal vs global rankings', async ({
    browser,
    request,
  }) => {
    const userA = {
      username: 'rec_user_a',
      name: '유저A',
      email: 'reca@example.com',
      password: 'Password!123',
    };
    const userB = {
      username: 'rec_user_b',
      name: '유저B',
      email: 'recb@example.com',
      password: 'Password!123',
    };
    await registerUserViaApi(request, userA);
    await registerUserViaApi(request, userB);

    const ctxA = await browser.newContext();
    const pageA = await ctxA.newPage();
    await loginViaUI(pageA, { username: userA.username, password: userA.password });

    // Verify layout position: personal & global Top 3 above all-services-section
    const personalBox = await pageA
      .getByTestId('personal-top3-section')
      .boundingBox();
    const globalBox = await pageA
      .getByTestId('global-top3-section')
      .boundingBox();
    const allBox = await pageA
      .getByTestId('all-services-section')
      .boundingBox();

    expect(personalBox).not.toBeNull();
    expect(globalBox).not.toBeNull();
    expect(allBox).not.toBeNull();
    expect(personalBox!.y).toBeLessThan(allBox!.y);
    expect(globalBox!.y).toBeLessThan(allBox!.y);

    for (let i = 0; i < 3; i++) {
      await expect(pageA.getByTestId(`personal-rec-item-${i}`)).toBeVisible();
      await expect(pageA.getByTestId(`global-rec-item-${i}`)).toBeVisible();
    }

    // User A clicks and stays in app-05 (x2), app-06, app-07
    for (const [slug, waitMs] of [
      ['app-05', 1500],
      ['app-05', 1500],
      ['app-06', 1200],
      ['app-07', 1000],
    ] as const) {
      await pageA.getByTestId(`service-icon-${slug}`).click();
      await expect(pageA).toHaveURL(new RegExp(`/apps/${slug}`));
      await pageA.waitForTimeout(waitMs);
      await pageA.getByTestId('back-to-dashboard-btn').click();
      await expect(pageA).toHaveURL('/');
    }

    // User B in separate context clicks app-02 exclusively
    const ctxB = await browser.newContext();
    const pageB = await ctxB.newPage();
    await loginViaUI(pageB, { username: userB.username, password: userB.password });

    await pageB.getByTestId('service-icon-app-02').click();
    await expect(pageB).toHaveURL(/\/apps\/app-02/);
    await pageB.waitForTimeout(1500);
    await pageB.getByTestId('back-to-dashboard-btn').click();
    await expect(pageB).toHaveURL('/');

    // User B personal top 1 should be app-02
    await expect(pageB.getByTestId('personal-rec-item-0')).toHaveAttribute(
      'data-slug',
      'app-02'
    );
    // Global top 3 should reflect combined usage (app-05 as #1)
    await expect(pageB.getByTestId('global-rec-item-0')).toHaveAttribute(
      'data-slug',
      'app-05'
    );

    // Verify 2/3 compact service icon & card sizes, compact horizontal gap, and up to 4 icons per row
    const app01ImgBox = await pageB.getByTestId('service-card-image-app-01').boundingBox();
    const app01CardBox = await pageB.getByTestId('service-icon-app-01').boundingBox();
    const app02CardBox = await pageB.getByTestId('service-icon-app-02').boundingBox();
    const app09CardBox = await pageB.getByTestId('service-icon-app-09').boundingBox();
    expect(app01ImgBox).not.toBeNull();
    expect(app01CardBox).not.toBeNull();
    expect(app02CardBox).not.toBeNull();
    expect(app09CardBox).not.toBeNull();
    expect(app01ImgBox!.width).toBeGreaterThanOrEqual(76);
    expect(app01ImgBox!.width).toBeLessThanOrEqual(104);
    expect(app01CardBox!.width).toBeGreaterThanOrEqual(112);
    expect(app01CardBox!.width).toBeLessThanOrEqual(140);
    const horizontalGap = app02CardBox!.x - (app01CardBox!.x + app01CardBox!.width);
    expect(horizontalGap).toBeGreaterThanOrEqual(12);
    expect(horizontalGap).toBeLessThanOrEqual(24);
    // Up to 4 services per row: all 3 services in 그림 sit on the same row
    expect(Math.abs(app09CardBox!.y - app01CardBox!.y)).toBeLessThan(10);
    expect(app09CardBox!.x).toBeGreaterThan(app02CardBox!.x);

    // 7 services in 역량강화 (app-04, app-10, app-11, app-12, app-13, app-14, app-15);
    // the first 4 sit on 1 row (up to 4 services per row)
    const skillCards = pageB
      .getByTestId('service-category-section-역량강화')
      .locator('[data-testid^="service-icon-"]');
    await expect(skillCards).toHaveCount(7);
    const firstSkillBox = await skillCards.nth(0).boundingBox();
    const fourthSkillBox = await skillCards.nth(3).boundingBox();
    expect(firstSkillBox).not.toBeNull();
    expect(fourthSkillBox).not.toBeNull();
    expect(Math.abs(fourthSkillBox!.y - firstSkillBox!.y)).toBeLessThan(10);

    // Recommendation cards show ICON picture only (no text / click stats inline)
    await expect(pageB.getByTestId('personal-rec-image-0')).toBeVisible();
    await expect(pageB.getByTestId('global-rec-image-0')).toBeVisible();
    await expect(pageB.getByTestId('personal-rec-item-0')).toHaveText('');
    await expect(pageB.getByTestId('global-rec-item-0')).toHaveText('');

    // Clicking separate all-service usage button displays per-service click count & duration
    await expect(pageB.getByTestId('all-service-usage-btn')).toBeVisible();
    await pageB.getByTestId('all-service-usage-btn').click();
    const usageDialog = pageB.getByTestId('all-service-usage-dialog');
    await expect(usageDialog).toBeVisible();
    await expect(pageB.getByTestId('all-service-usage-row-app-02')).toContainText('1회');
    await expect(pageB.getByTestId('all-service-usage-row-app-05')).toContainText('2회');
    await pageB.getByTestId('all-service-usage-close-btn').click();
    await expect(usageDialog).toHaveCount(0);

    await ctxA.close();
    await ctxB.close();
  });

  test('groups 독서 토론, 영어 공부, 기술 면접 모의 코치 under 역량강화 and renders 기타 only for uncategorized services', async ({
    page,
    request,
  }) => {
    const user = {
      username: 'cat_e2e_user',
      name: '카테고리유저',
      email: 'cat_e2e@example.com',
      password: 'Password!123',
    };
    await registerUserViaApi(request, user);
    await loginViaUI(page, { username: user.username, password: user.password });

    const skillSection = page.getByTestId('service-category-section-역량강화');
    await expect(skillSection).toContainText('기술 면접 모의 코치');
    await expect(skillSection).toContainText('독서 토론');
    await expect(skillSection).toContainText('영어 공부');
    await expect(skillSection).toContainText('역량 게임 연습장');
    await expect(page.getByTestId('service-category-section-게임')).toContainText('역량 게임 연습장');

    // No uncategorized service -> 기타 tab and section are hidden
    await expect(page.getByTestId('service-category-tab-기타')).toHaveCount(0);
    await expect(page.getByTestId('service-category-section-기타')).toHaveCount(0);

    // If an uncategorized service exists in dashboard payload, 기타 is dynamically shown
    await page.route('**/api/services/dashboard', async (route) => {
      const resp = await route.fetch();
      const json = await resp.json();
      json.all_services.push({
        id: 999,
        slug: 'app-99',
        name: '미분류 테스트 앱',
        description: '다른 분류에 포함되지 않은 테스트 서비스',
        icon_key: 'Sparkles',
        badge_color: 'indigo',
        route_path: '/apps/app-99',
        is_active: true,
        default_order: 99,
        categories: ['기타'],
      });
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify(json),
      });
    });

    await page.reload();
    await expect(page.getByTestId('service-category-tab-기타')).toBeVisible();
    await expect(page.getByTestId('service-category-section-기타')).toContainText('미분류 테스트 앱');
  });
});
