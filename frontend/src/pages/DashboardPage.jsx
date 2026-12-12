import { useCallback, useEffect, useMemo, useState } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import apiClient from '../api/client';
import { useAuth } from '../context/AuthContext';
import AssistantChatbot from '../components/AssistantChatbot';
import Header from '../components/Header';
import RecommendBanner from '../components/RecommendBanner';
import ServiceIconCard from '../components/ServiceIconCard';
import TodayWeatherBanner from '../components/TodayWeatherBanner';
import { markServiceVisitedForSession } from '../utils/assistantChatStorage';

const DEFAULT_CATEGORIES = ['그림', '게임', '주식', '일상생활', '역량강화'];

const CATEGORY_STYLE = {
  그림: {
    badge: 'bg-violet-50 text-violet-700 border-violet-200',
    dot: 'bg-violet-500',
    activeTab: 'bg-violet-600 text-white border-violet-600',
  },
  게임: {
    badge: 'bg-rose-50 text-rose-700 border-rose-200',
    dot: 'bg-rose-500',
    activeTab: 'bg-rose-600 text-white border-rose-600',
  },
  주식: {
    badge: 'bg-emerald-50 text-emerald-700 border-emerald-200',
    dot: 'bg-emerald-500',
    activeTab: 'bg-emerald-600 text-white border-emerald-600',
  },
  일상생활: {
    badge: 'bg-amber-50 text-amber-800 border-amber-200',
    dot: 'bg-amber-500',
    activeTab: 'bg-amber-600 text-white border-amber-600',
  },
  역량강화: {
    badge: 'bg-sky-50 text-sky-800 border-sky-200',
    dot: 'bg-sky-500',
    activeTab: 'bg-sky-600 text-white border-sky-600',
  },
  기타: {
    badge: 'bg-slate-100 text-slate-700 border-slate-200',
    dot: 'bg-slate-500',
    activeTab: 'bg-slate-800 text-white border-slate-800',
  },
};

export default function DashboardPage() {
  const { token } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const justLoggedIn = Boolean(location.state?.justLoggedIn);
  const returnedFromService = Boolean(location.state?.returnedFromService);
  const [dashboard, setDashboard] = useState({
    personal_top3: [],
    global_top3: [],
    all_services: [],
    category_order: DEFAULT_CATEGORIES,
  });
  const [selectedCategory, setSelectedCategory] = useState('전체');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  const fetchDashboard = useCallback(async () => {
    setError('');
    try {
      const res = await apiClient.get('/api/services/dashboard');
      setDashboard(res.data);
    } catch (err) {
      setError(
        err.response?.data?.detail || '대시보드 데이터를 불러오지 못했습니다.'
      );
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    fetchDashboard();
  }, [fetchDashboard]);

  const handleSelectService = async (service) => {
    markServiceVisitedForSession(token);
    try {
      const res = await apiClient.post('/api/usage/start', {
        service_id: service.id,
      });
      const sessionId = res.data?.session_id;
      const target = sessionId
        ? `${service.route_path}?session=${sessionId}`
        : service.route_path;
      navigate(target);
    } catch {
      navigate(service.route_path);
    }
  };

  const categoryOrder = useMemo(() => {
    const baseOrder =
      Array.isArray(dashboard.category_order) && dashboard.category_order.length > 0
        ? dashboard.category_order.filter((c) => c !== '기타')
        : DEFAULT_CATEGORIES;
    const hasUncategorized = (dashboard.all_services || []).some((svc) => {
      const cats = Array.isArray(svc.categories) ? svc.categories : [];
      return !cats.some((cat) => cat !== '기타' && baseOrder.includes(cat));
    });
    return hasUncategorized ? [...baseOrder, '기타'] : baseOrder;
  }, [dashboard.category_order, dashboard.all_services]);

  // Group services by category; a single service can belong to multiple categories.
  // '기타' appears only when at least one service does not belong to any other category.
  const categorizedSections = useMemo(() => {
    const nonOtherCategories = categoryOrder.filter((c) => c !== '기타');
    return categoryOrder.map((category) => {
      const services = (dashboard.all_services || []).filter((svc) => {
        const cats =
          Array.isArray(svc.categories) && svc.categories.length > 0 ? svc.categories : ['기타'];
        if (category === '기타') {
          return !cats.some((c) => c !== '기타' && nonOtherCategories.includes(c));
        }
        return cats.includes(category);
      });
      return { category, services };
    });
  }, [categoryOrder, dashboard.all_services]);

  const visibleSections = useMemo(() => {
    if (selectedCategory === '전체') return categorizedSections;
    return categorizedSections.filter((sec) => sec.category === selectedCategory);
  }, [categorizedSections, selectedCategory]);

  // Ensure each service slug keeps a unique primary `service-icon-${slug}` testid on first appearance
  const renderedSections = useMemo(() => {
    const seenSlugs = new Set();
    return visibleSections.map((sec) => ({
      ...sec,
      items: sec.services.map((service) => {
        const isFirstOccurrence = !seenSlugs.has(service.slug);
        seenSlugs.add(service.slug);
        return {
          service,
          testId: isFirstOccurrence
            ? `service-icon-${service.slug}`
            : `service-icon-${service.slug}-${sec.category}`,
        };
      }),
    }));
  }, [visibleSections]);

  return (
    <div className="min-h-screen bg-slate-50">
      <Header />

      <main className="max-w-7xl mx-auto px-3 sm:px-4 lg:px-5 py-8">
        {error && (
          <div
            role="alert"
            className="mb-6 rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700"
          >
            {error}
          </div>
        )}

        {loading ? (
          <div className="py-20 text-center text-sm text-slate-500">
            서비스 목록을 불러오는 중...
          </div>
        ) : (
          <>
            <TodayWeatherBanner justLoggedIn={justLoggedIn} />

            <AssistantChatbot returnedFromService={returnedFromService} />

            <RecommendBanner
              personalTop3={dashboard.personal_top3}
              globalTop3={dashboard.global_top3}
              allServices={dashboard.all_services}
              onSelectService={handleSelectService}
            />

            <hr className="border-slate-200 my-8" />

            <section
              data-testid="all-services-section"
              aria-labelledby="all-services-heading"
              className="space-y-6"
            >
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div>
                  <h2
                    id="all-services-heading"
                    className="text-lg font-bold text-slate-900"
                  >
                    전체 서비스 (All Services)
                  </h2>
                </div>
                <span className="text-xs text-slate-500">
                  총 {dashboard.all_services.length}개 서비스
                </span>
              </div>

              {/* 카테고리 필터 탭 */}
              <div
                data-testid="service-category-tabs"
                className="flex flex-wrap items-center gap-2"
                role="tablist"
                aria-label="서비스 카테고리"
              >
                <button
                  type="button"
                  role="tab"
                  aria-selected={selectedCategory === '전체'}
                  data-testid="service-category-tab-전체"
                  onClick={() => setSelectedCategory('전체')}
                  className={`inline-flex items-center gap-1.5 rounded-full border px-3.5 py-1.5 text-xs font-bold transition-colors ${
                    selectedCategory === '전체'
                      ? 'bg-indigo-600 text-white border-indigo-600 shadow-xs'
                      : 'bg-white text-slate-700 border-slate-200 hover:bg-slate-100'
                  }`}
                >
                  <span>전체</span>
                  <span className="font-mono opacity-80">({dashboard.all_services.length})</span>
                </button>
                {categorizedSections.map(({ category, services }) => {
                  const style = CATEGORY_STYLE[category] || CATEGORY_STYLE.기타;
                  const active = selectedCategory === category;
                  return (
                    <button
                      key={category}
                      type="button"
                      role="tab"
                      aria-selected={active}
                      data-testid={`service-category-tab-${category}`}
                      onClick={() => setSelectedCategory(category)}
                      className={`inline-flex items-center gap-1.5 rounded-full border px-3.5 py-1.5 text-xs font-bold transition-colors ${
                        active
                          ? `${style.activeTab} shadow-xs`
                          : 'bg-white text-slate-700 border-slate-200 hover:bg-slate-100'
                      }`}
                    >
                      <span
                        className={`w-2 h-2 rounded-full ${active ? 'bg-white/90' : style.dot}`}
                        aria-hidden="true"
                      />
                      <span>{category}</span>
                      <span className="font-mono opacity-80">({services.length})</span>
                    </button>
                  );
                })}
              </div>

              {/* 카테고리별 서비스 그룹 (한 줄에 최대 4개 아이콘, 2/3 좌우 여백) */}
              <div
                className={
                  renderedSections.length === 1
                    ? 'max-w-[600px]'
                    : 'grid grid-cols-1 xl:grid-cols-2 gap-4'
                }
              >
                {renderedSections.map(({ category, items }) => {
                  const style = CATEGORY_STYLE[category] || CATEGORY_STYLE.기타;
                  return (
                    <div
                      key={category}
                      data-testid={`service-category-section-${category}`}
                      className="rounded-2xl bg-white/80 border border-slate-200/90 px-3.5 py-4 shadow-xs space-y-3.5"
                    >
                      <div className="flex items-center justify-between gap-2 pb-2 border-b border-slate-100">
                        <div className="flex items-center gap-2">
                          <span
                            className={`inline-flex items-center gap-1.5 rounded-full border px-3 py-1 text-xs font-bold ${style.badge}`}
                          >
                            <span className={`w-2 h-2 rounded-full ${style.dot}`} aria-hidden="true" />
                            <span>{category}</span>
                          </span>
                          <span className="text-xs text-slate-500 font-medium">
                            {items.length}개 서비스
                          </span>
                        </div>
                      </div>

                      {items.length === 0 ? (
                        <div className="py-6 text-center text-xs text-slate-400">
                          해당 카테고리에 등록된 서비스가 없습니다.
                        </div>
                      ) : (
                        <div className="grid grid-cols-2 sm:grid-cols-4 gap-x-3 sm:gap-x-4 gap-y-4 w-fit max-w-full">
                          {items.map(({ service, testId }) => (
                            <ServiceIconCard
                              key={`${category}-${service.id}`}
                              service={service}
                              category={category}
                              testId={testId}
                              onClick={handleSelectService}
                            />
                          ))}
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            </section>
          </>
        )}
      </main>
    </div>
  );
}
