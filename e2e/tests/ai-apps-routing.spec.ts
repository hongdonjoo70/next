import { test, expect } from '@playwright/test';
import {
  loginViaUI,
  registerUserViaApi,
  resetTestDb,
} from '../fixtures/auth.fixture';

test.describe('All AI Apps Routing (TC-06)', () => {
  test.beforeEach(() => {
    resetTestDb();
  });

  test('TC-06: clicking every AI app icon mounts /apps/{slug} without error', async ({
    page,
    request,
  }) => {
    const user = {
      username: 'router_user',
      name: '라우터유저',
      email: 'router@example.com',
      password: 'Password!123',
    };
    await registerUserViaApi(request, user);
    await loginViaUI(page, { username: user.username, password: user.password });

    await expect(page.getByTestId('all-services-section')).toBeVisible();
    await expect(page.getByTestId('service-icon-app-01')).toBeVisible();

    // Verify compact icon image on top + title below (no description text)
    const app01Card = page.getByTestId('service-icon-app-01');
    const app01Img = page.getByTestId('service-card-image-app-01');
    const app01Title = page.getByTestId('service-card-title-app-01');
    await expect(app01Img).toBeVisible();
    await expect(app01Title).toBeVisible();
    await expect
      .poll(async () =>
        app01Img.evaluate((el: HTMLImageElement) => el.complete && el.naturalWidth > 0)
      )
      .toBe(true);
    await expect(app01Card).toHaveText('스토리북');
    await expect(app01Card).not.toContainText('초안과 지역');

    const app01CardBox = await app01Card.boundingBox();
    const app02CardBox = await page.getByTestId('service-icon-app-02').boundingBox();
    const app01ImgBox = await app01Img.boundingBox();
    const app01TitleBox = await app01Title.boundingBox();
    expect(app01CardBox).not.toBeNull();
    expect(app02CardBox).not.toBeNull();
    expect(app01ImgBox).not.toBeNull();
    expect(app01TitleBox).not.toBeNull();
    // 2/3 compact icon image (80px mobile / 96px desktop) inside a compact card (~128px max-w), 2 services per row
    expect(app01ImgBox!.width).toBeGreaterThanOrEqual(76);
    expect(app01ImgBox!.width).toBeLessThanOrEqual(104);
    expect(app01CardBox!.width).toBeGreaterThanOrEqual(112);
    expect(app01CardBox!.width).toBeLessThanOrEqual(140);
    expect(app02CardBox!.x - (app01CardBox!.x + app01CardBox!.width)).toBeGreaterThanOrEqual(12);
    expect(app02CardBox!.x - (app01CardBox!.x + app01CardBox!.width)).toBeLessThanOrEqual(24);
    expect(app01ImgBox!.y + app01ImgBox!.height).toBeLessThanOrEqual(app01TitleBox!.y + 4);

    const allIcons = page.locator('[data-testid^="service-icon-"]');
    const count = await allIcons.count();
    expect(count).toBeGreaterThanOrEqual(8);

    const slugs: string[] = [];
    for (let i = 0; i < count; i++) {
      const slugAttr = await allIcons.nth(i).getAttribute('data-service-slug');
      if (slugAttr && !slugs.includes(slugAttr)) slugs.push(slugAttr);
    }

    for (const slug of slugs) {
      await page.getByTestId(`service-icon-${slug}`).click();
      const prereqProceed = page.getByTestId('prereq-proceed-btn');
      if (await prereqProceed.isVisible({ timeout: 500 }).catch(() => false)) {
        await prereqProceed.click();
      }
      await expect(page).toHaveURL(new RegExp(`/apps/${slug}`));
      await expect(page.getByTestId(`app-workspace-${slug}`)).toBeVisible();
      await expect(page.getByTestId('service-error-fallback')).toHaveCount(0);
      await page.locator('header a[href="/"]').click();
      await expect(page).toHaveURL('/');
    }
  });
});
