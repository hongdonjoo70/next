import { Suspense, useEffect, useState } from 'react';
import { useNavigate, useParams, useSearchParams } from 'react-router-dom';
import { ArrowLeft, Clock } from 'lucide-react';
import apiClient from '../api/client';
import Header from '../components/Header';
import ServiceErrorBoundary from '../components/ServiceErrorBoundary';
import { resolveAppComponent } from '../ai_apps/registry';
import { formatTimer, useUsageTracker } from '../hooks/useUsageTracker';

function ServiceMount({ slug }) {
  const [service, setService] = useState(null);
  const [loadError, setLoadError] = useState(null);

  useEffect(() => {
    let active = true;
    setService(null);
    setLoadError(null);
    apiClient
      .get(`/api/services/${slug}`)
      .then((res) => {
        if (active) setService(res.data);
      })
      .catch((err) => {
        if (active) {
          setLoadError(
            new Error(
              err.response?.data?.detail || `AI 서비스(${slug})를 불러올 수 없습니다.`
            )
          );
        }
      });

    return () => {
      active = false;
    };
  }, [slug]);

  if (loadError) {
    throw loadError;
  }

  if (!service) {
    return (
      <div className="rounded-2xl bg-white border border-slate-200 p-8 text-center text-sm text-slate-500">
        서비스 환경을 준비하는 중...
      </div>
    );
  }

  const AppComponent = resolveAppComponent(slug);

  return (
    <Suspense
      fallback={
        <div className="rounded-2xl bg-white border border-slate-200 p-8 text-center text-sm text-slate-500">
          컴포넌트를 로드하는 중...
        </div>
      }
    >
      <AppComponent service={service} />
    </Suspense>
  );
}

export default function AppWorkspacePage() {
  const { slug } = useParams();
  const [searchParams] = useSearchParams();
  const navigate = useNavigate();

  const initialSessionId = searchParams.get('session');
  const { elapsedSeconds, endSession } = useUsageTracker({
    slug,
    initialSessionId,
  });

  const handleReturnDashboard = async () => {
    await endSession();
    navigate('/');
  };

  return (
    <div className="min-h-screen bg-slate-50" data-testid={`app-workspace-${slug}`}>
      <Header />

      <div
        className={`${
          slug === 'app-07' ||
          slug === 'app-08' ||
          slug === 'app-09' ||
          slug === 'app-10' ||
          slug === 'app-11' ||
          slug === 'app-13' ||
          slug === 'app-14' ||
          slug === 'app-15'
            ? 'max-w-7xl'
            : 'max-w-5xl'
        } mx-auto px-4 sm:px-6 lg:px-8 py-4 sm:py-6`}
      >
        <div className="flex flex-wrap items-center justify-between gap-4 mb-6">
          <button
            type="button"
            onClick={handleReturnDashboard}
            data-testid="back-to-dashboard-btn"
            className="inline-flex items-center gap-2 rounded-lg border border-slate-300 bg-white px-4 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50 transition-colors"
          >
            <ArrowLeft className="w-4 h-4" aria-hidden="true" />
            <span>전체 서비스로 돌아가기</span>
          </button>

          <div
            data-testid="connection-timer"
            className="inline-flex items-center gap-2 rounded-full bg-indigo-50 border border-indigo-200 px-3.5 py-1.5 text-sm font-medium text-indigo-700"
          >
            <Clock className="w-4 h-4" aria-hidden="true" />
            <span>연결 시간: {formatTimer(elapsedSeconds)}</span>
          </div>
        </div>

        <ServiceErrorBoundary
          key={slug}
          slug={slug}
          onReturnDashboard={handleReturnDashboard}
        >
          <ServiceMount slug={slug} />
        </ServiceErrorBoundary>
      </div>
    </div>
  );
}
