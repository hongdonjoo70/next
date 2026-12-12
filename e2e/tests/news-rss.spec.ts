import { test, expect } from '@playwright/test';
import {
  loginViaUI,
  registerUserViaApi,
  resetTestDb,
} from '../fixtures/auth.fixture';

const MOCK_NEWS_INITIAL = {
  feed_title: '주요 뉴스 - Google 뉴스',
  feed_url: 'https://news.google.com/rss?hl=ko&gl=KR&ceid=KR:ko',
  fetched_at: '2026-12-04T11:00:00Z',
  error: null,
  items: [
    {
      id: 'news-1',
      title: '오늘의 AI 기술 동향 요약',
      summary: 'AI 플랫폼과 에이전트 기술이 빠르게 확산되고 있습니다.',
      link: 'https://news.example.com/article-1',
      source: '테크데일리',
      published_at: '2026-12-04 18:00',
      related_links: [],
    },
    {
      id: 'news-2',
      title: '국내 클라우드 인프라 투자 확대',
      summary: '클라우드 데이터센터 확충 소식입니다.',
      link: 'https://news.example.com/article-2',
      source: '경제신문',
      published_at: '2026-12-04 17:30',
      related_links: [],
    },
    {
      id: 'news-3',
      title: '차세대 반도체 공정 발표',
      summary: '신규 저전력 공정 기술이 공개되었습니다.',
      link: 'https://news.example.com/article-3',
      source: '사이언스타임즈',
      published_at: '2026-12-04 16:45',
      related_links: [],
    },
    {
      id: 'news-4',
      title: '오픈소스 보안 표준 업데이트',
      summary: '웹 보안 가이드라인이 개정되었습니다.',
      link: 'https://news.example.com/article-4',
      source: '보안뉴스',
      published_at: '2026-12-04 15:20',
      related_links: [],
    },
    {
      id: 'news-5',
      title: '겨울철 한파 대비 생활 정보',
      summary: '주말 기온 하락에 따른 유의사항 안내입니다.',
      link: 'https://news.example.com/article-5',
      source: '생활뉴스',
      published_at: '2026-12-04 14:10',
      related_links: [],
    },
  ],
};

test.describe("Today's News RSS Widget", () => {
  test.beforeEach(() => {
    resetTestDb();
  });

  test('does not display Today News section on the main dashboard after login', async ({
    page,
    request,
  }) => {
    const user = {
      username: 'news_e2e',
      name: '뉴스테스터',
      email: 'newse2e@example.com',
      password: 'Password!123',
    };
    await registerUserViaApi(request, user);

    let callCount = 0;
    await page.route('**/api/news/today**', async (route) => {
      callCount += 1;
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify(MOCK_NEWS_INITIAL),
      });
    });

    await loginViaUI(page, {
      username: user.username,
      password: user.password,
    });

    await expect(page.getByTestId('all-services-section')).toBeVisible();
    await expect(page.getByTestId('today-news-section')).toHaveCount(0);
    expect(callCount).toBe(0);
  });
});
