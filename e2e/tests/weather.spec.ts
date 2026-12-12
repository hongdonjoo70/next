import { test, expect } from '@playwright/test';
import {
  loginViaUI,
  registerUserViaApi,
  resetTestDb,
} from '../fixtures/auth.fixture';

test.describe('Login Today Weather Banner (IP-based + Suwon fallback)', () => {
  test.beforeEach(() => {
    resetTestDb();
  });

  test('auto-detects location from IP upon login, supports manual city switch, and returns to IP mode', async ({
    page,
    request,
  }) => {
    const user = {
      username: 'weather_e2e_user',
      name: '수원유저',
      email: 'weather_e2e@example.com',
      password: 'Password!123',
    };
    await registerUserViaApi(request, user);

    const requestedQueries: Array<{ city: string | null; refresh: string | null }> = [];

    await page.route('**/api/weather/today*', async (route) => {
      const url = new URL(route.request().url());
      const city = url.searchParams.get('city');
      const refresh = url.searchParams.get('refresh');
      requestedQueries.push({ city, refresh });

      if (city === '부산') {
        await route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({
            city: '부산',
            resolved_location: '부산광역시',
            condition: '비',
            icon_key: 'rain',
            temperature_c: 11.4,
            feels_like_c: 9.8,
            temp_min_c: 8.0,
            temp_max_c: 14.2,
            humidity_pct: 78,
            wind_speed_kmh: 16.5,
            precipitation_prob_pct: 85,
            advice: '비 소식이 있으니 외출 시 우산을 챙기세요.',
            summary: '오늘 부산 날씨는 비, 현재 11.4°C (최저 8.0°C / 최고 14.2°C)입니다.',
            source: 'Open-Meteo',
            location_source: 'manual',
            fetched_at: new Date().toISOString(),
            error: null,
          }),
        });
        return;
      }

      // No city query -> IP-based auto-detected region (e.g. 서울)
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          city: '서울',
          resolved_location: '서울특별시',
          condition: refresh === 'true' ? '구름 조금' : '맑음',
          icon_key: refresh === 'true' ? 'partly_cloudy' : 'clear',
          temperature_c: refresh === 'true' ? 8.9 : 8.2,
          feels_like_c: 6.4,
          temp_min_c: 2.1,
          temp_max_c: 13.0,
          humidity_pct: 45,
          wind_speed_kmh: 7.2,
          precipitation_prob_pct: 10,
          advice: '야외 활동하기 무난한 오늘 날씨입니다.',
          summary: '오늘 서울 날씨는 맑음, 현재 8.2°C (최저 2.1°C / 최고 13.0°C)입니다.',
          source: 'Open-Meteo',
          location_source: 'ip',
          fetched_at: new Date().toISOString(),
          error: null,
        }),
      });
    });

    // 1) Login -> omits `city` param so backend uses IP geolocation
    await loginViaUI(page, { username: user.username, password: user.password });

    const banner = page.getByTestId('today-weather-banner');
    await expect(banner).toBeVisible();
    await expect(page.getByTestId('weather-login-welcome')).toHaveCount(0);
    await expect(page.getByTestId('weather-city-label')).toContainText('서울특별시');
    await expect(page.getByTestId('weather-location-source')).toHaveCount(0);
    await expect(page.getByTestId('weather-temperature')).toHaveText('8.2°C');
    await expect(page.getByTestId('weather-condition')).toHaveText('맑음');
    expect(requestedQueries[0]?.city).toBeNull();

    // Only the change-location button remains directly in the weather banner
    await expect(page.getByTestId('weather-change-location-btn')).toBeVisible();
    await expect(page.getByTestId('weather-auto-ip-btn')).toHaveCount(0);
    await expect(page.getByTestId('weather-refresh-btn')).toHaveCount(0);
    await expect(page.getByTestId('weather-city-input')).toHaveCount(0);

    // 2) Open "위치 변경" dialog and switch city to 부산
    await page.getByTestId('weather-change-location-btn').click();
    await expect(page.getByTestId('weather-location-dialog')).toBeVisible();
    await page.getByTestId('weather-city-input').fill('부산');
    await page.getByTestId('weather-search-btn').click();
    await expect(page.getByTestId('weather-location-dialog')).toHaveCount(0);
    await expect(page.getByTestId('weather-city-label')).toContainText('부산광역시');
    await expect(page.getByTestId('weather-location-source')).toHaveCount(0);
    await expect(page.getByTestId('weather-advice')).toContainText('우산');

    // 3) Reopen "위치 변경" dialog and click "현재 위치로 복원" -> returns to IP auto-detection
    await page.getByTestId('weather-change-location-btn').click();
    await expect(page.getByTestId('weather-location-dialog')).toBeVisible();
    await page.getByTestId('weather-auto-ip-btn').click();
    await expect(page.getByTestId('weather-location-dialog')).toHaveCount(0);
    await expect(page.getByTestId('weather-city-label')).toContainText('서울특별시');
    await expect(page.getByTestId('weather-temperature')).toHaveText('8.9°C');
    await expect(page.getByTestId('weather-condition')).toHaveText('구름 조금');
    expect(requestedQueries.some((q) => q.city === null && q.refresh === 'true')).toBe(true);
  });

  test('displays automatic Suwon fallback badge when IP geolocation cannot determine region', async ({
    page,
    request,
  }) => {
    const user = {
      username: 'weather_fb_user',
      name: '폴백유저',
      email: 'weather_fb@example.com',
      password: 'Password!123',
    };
    await registerUserViaApi(request, user);

    await page.route('**/api/weather/today*', async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          city: '수원',
          resolved_location: '경기도 수원시',
          condition: '흐림',
          icon_key: 'cloudy',
          temperature_c: 7.5,
          feels_like_c: 5.4,
          temp_min_c: 1.2,
          temp_max_c: 12.4,
          humidity_pct: 58,
          wind_speed_kmh: 8.4,
          precipitation_prob_pct: 20,
          advice: '야외 활동하기 무난한 오늘 날씨입니다.',
          summary: '오늘 수원 날씨는 흐림, 현재 7.5°C (최저 1.2°C / 최고 12.4°C)입니다.',
          source: 'Open-Meteo',
          location_source: 'default_fallback',
          cached: true,
          hour_slot: '2026-12-07 09',
          fetched_at: new Date().toISOString(),
          error: null,
        }),
      });
    });

    await loginViaUI(page, { username: user.username, password: user.password });

    await expect(page.getByTestId('weather-city-label')).toContainText('경기도 수원시');
    await expect(page.getByTestId('weather-location-source')).toHaveCount(0);
    await expect(page.getByTestId('weather-cache-badge')).toContainText('로컬 DB 캐시 (09시 기준)');
    await expect(page.getByTestId('weather-temperature')).toHaveText('7.5°C');
  });
});
