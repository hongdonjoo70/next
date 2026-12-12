import { useEffect, useState } from 'react';
import { BarChart3, Globe, UserCheck, X } from 'lucide-react';
import { getServiceImageUrl } from './ServiceIconCard';

export function formatDurationShort(seconds) {
  const s = Math.max(0, Number(seconds) || 0);
  if (s < 60) return `${s}초`;
  const m = Math.floor(s / 60);
  const rem = s % 60;
  return rem > 0 ? `${m}분 ${rem}초` : `${m}분`;
}

export default function RecommendBanner({
  personalTop3 = [],
  globalTop3 = [],
  allServices = [],
  onSelectService,
}) {
  const [usageModalOpen, setUsageModalOpen] = useState(false);

  useEffect(() => {
    if (!usageModalOpen) return undefined;
    const onKeyDown = (e) => {
      if (e.key === 'Escape') setUsageModalOpen(false);
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [usageModalOpen]);

  return (
    <section aria-label="추천 서비스" className="mb-10">
      <div className="flex flex-wrap items-center justify-between gap-3 mb-4">
        <h2 className="text-lg font-bold text-slate-900">추천 서비스</h2>
        <button
          type="button"
          onClick={() => setUsageModalOpen(true)}
          data-testid="all-service-usage-btn"
          className="inline-flex items-center gap-1.5 rounded-xl border border-indigo-200 bg-white hover:bg-indigo-50 px-3.5 py-2 text-xs sm:text-sm font-bold text-indigo-700 shadow-xs transition-colors"
        >
          <BarChart3 className="w-4 h-4" aria-hidden="true" />
          <span>전체 서비스 접속·이용시간 확인</span>
        </button>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        {/* Personal Top 3 (Icon-only cards) */}
        <div
          data-testid="personal-top3-section"
          className="rounded-2xl bg-white border border-indigo-100 shadow-sm p-5"
        >
          <div className="flex items-center gap-2 mb-4">
            <UserCheck className="w-5 h-5 text-indigo-600" aria-hidden="true" />
            <h3 className="font-bold text-slate-900">나의 추천 Top 3 (개인별)</h3>
          </div>
          <div className="flex flex-wrap items-center justify-center sm:justify-start gap-4">
            {personalTop3.slice(0, 3).map((item, idx) => (
              <button
                key={item.id}
                type="button"
                onClick={() => onSelectService(item)}
                data-testid={`personal-rec-item-${idx}`}
                data-slug={item.slug}
                aria-label={item.name}
                title={item.name}
                className="group p-2 rounded-2xl border border-slate-200 bg-slate-50/70 hover:bg-indigo-50/60 hover:border-indigo-300 transition-all focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-indigo-500"
              >
                <div className="w-20 h-20 sm:w-24 sm:h-24 rounded-xl overflow-hidden bg-slate-900 ring-1 ring-slate-200/80 shrink-0">
                  <img
                    src={getServiceImageUrl(item.slug)}
                    alt={item.name}
                    data-testid={`personal-rec-image-${idx}`}
                    className="h-full w-full object-cover transition-transform duration-300 group-hover:scale-105"
                  />
                </div>
              </button>
            ))}
          </div>
        </div>

        {/* Global Top 3 (Icon-only cards) */}
        <div
          data-testid="global-top3-section"
          className="rounded-2xl bg-white border border-emerald-100 shadow-sm p-5"
        >
          <div className="flex items-center gap-2 mb-4">
            <Globe className="w-5 h-5 text-emerald-600" aria-hidden="true" />
            <h3 className="font-bold text-slate-900">전체 인기 Top 3 (전체 사용자)</h3>
          </div>
          <div className="flex flex-wrap items-center justify-center sm:justify-start gap-4">
            {globalTop3.slice(0, 3).map((item, idx) => (
              <button
                key={item.id}
                type="button"
                onClick={() => onSelectService(item)}
                data-testid={`global-rec-item-${idx}`}
                data-slug={item.slug}
                aria-label={item.name}
                title={item.name}
                className="group p-2 rounded-2xl border border-slate-200 bg-slate-50/70 hover:bg-emerald-50/60 hover:border-emerald-300 transition-all focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-emerald-500"
              >
                <div className="w-20 h-20 sm:w-24 sm:h-24 rounded-xl overflow-hidden bg-slate-900 ring-1 ring-slate-200/80 shrink-0">
                  <img
                    src={getServiceImageUrl(item.slug)}
                    alt={item.name}
                    data-testid={`global-rec-image-${idx}`}
                    className="h-full w-full object-cover transition-transform duration-300 group-hover:scale-105"
                  />
                </div>
              </button>
            ))}
          </div>
        </div>
      </div>

      {/* All-Service Usage Stats Modal */}
      {usageModalOpen && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4"
          onClick={() => setUsageModalOpen(false)}
        >
          <div
            role="dialog"
            aria-modal="true"
            aria-labelledby="all-service-usage-heading"
            data-testid="all-service-usage-dialog"
            className="w-full max-w-3xl max-h-[85vh] overflow-hidden rounded-2xl bg-white border border-slate-200 shadow-xl flex flex-col"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-center justify-between gap-3 px-6 py-4 border-b border-slate-200 bg-slate-50">
              <div className="flex items-center gap-2">
                <BarChart3 className="w-5 h-5 text-indigo-600" aria-hidden="true" />
                <h3
                  id="all-service-usage-heading"
                  className="text-base sm:text-lg font-bold text-slate-900"
                >
                  전체 서비스별 접속 횟수 · 이용 시간
                </h3>
              </div>
              <button
                type="button"
                onClick={() => setUsageModalOpen(false)}
                data-testid="all-service-usage-close-btn"
                aria-label="닫기"
                className="rounded-lg p-1.5 text-slate-500 hover:bg-slate-200/70 hover:text-slate-800 transition-colors"
              >
                <X className="w-5 h-5" aria-hidden="true" />
              </button>
            </div>

            <div className="overflow-y-auto p-5 sm:p-6">
              {allServices.length === 0 ? (
                <p className="py-8 text-center text-sm text-slate-500">
                  등록된 서비스 정보가 없습니다.
                </p>
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-left border-collapse text-sm">
                    <thead>
                      <tr className="border-b border-slate-200 text-xs font-bold text-slate-500 uppercase">
                        <th className="py-2.5 pr-4">서비스</th>
                        <th className="py-2.5 px-3 text-right">내 접속</th>
                        <th className="py-2.5 px-3 text-right">내 이용시간</th>
                        <th className="py-2.5 px-3 text-right">전체 접속</th>
                        <th className="py-2.5 pl-3 text-right">전체 이용시간</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100">
                      {allServices.map((svc) => (
                        <tr
                          key={svc.id || svc.slug}
                          data-testid={`all-service-usage-row-${svc.slug}`}
                          className="hover:bg-slate-50/80"
                        >
                          <td className="py-2.5 pr-4">
                            <div className="flex items-center gap-2.5">
                              <img
                                src={getServiceImageUrl(svc.slug)}
                                alt={svc.name}
                                className="w-8 h-8 rounded-lg object-cover bg-slate-900 shrink-0"
                              />
                              <span className="font-semibold text-slate-900">
                                {svc.name}
                              </span>
                            </div>
                          </td>
                          <td className="py-2.5 px-3 text-right font-mono text-indigo-700 font-semibold">
                            {svc.my_clicks ?? 0}회
                          </td>
                          <td className="py-2.5 px-3 text-right text-slate-700">
                            {formatDurationShort(svc.my_duration_seconds ?? 0)}
                          </td>
                          <td className="py-2.5 px-3 text-right font-mono text-emerald-700 font-semibold">
                            {svc.total_clicks ?? 0}회
                          </td>
                          <td className="py-2.5 pl-3 text-right text-slate-700">
                            {formatDurationShort(svc.total_duration_seconds ?? 0)}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          </div>
        </div>
      )}
    </section>
  );
}
