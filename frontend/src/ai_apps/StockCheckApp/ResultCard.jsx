import CandleChart from './CandleChart';

// 체크 결과 카드. 서버가 정한 등급(grade)을 그대로 보여 줄 뿐, 화면에서 판정을 바꾸지 않습니다.

// 등급별 색: 안심(일치)은 초록, 주의(맥락 누락)는 노랑, 경고(불일치)는 빨강, 판정 불가는 회색 계열
const GRADE_STYLE = {
  일치: 'bg-emerald-100 text-emerald-700 border-emerald-200',
  '맥락 누락': 'bg-amber-100 text-amber-700 border-amber-200',
  불일치: 'bg-rose-100 text-rose-700 border-rose-200',
  '확인 불가': 'bg-slate-100 text-slate-600 border-slate-200',
  '판단 제외': 'bg-violet-100 text-violet-700 border-violet-200',
};

function GradeBadge({ grade }) {
  return (
    <span
      data-testid="stock-check-grade"
      className={`inline-block shrink-0 rounded-full border px-2.5 py-0.5 text-xs font-semibold ${
        GRADE_STYLE[grade] || GRADE_STYLE['확인 불가']
      }`}
    >
      {grade}
    </span>
  );
}

function ClaimItem({ claim }) {
  const { evidence } = claim;
  return (
    <li data-testid="stock-check-claim" className="rounded-xl border border-slate-200 bg-white p-4">
      <div className="flex items-start gap-3">
        <GradeBadge grade={claim.grade} />
        <div className="min-w-0 flex-1">
          <p className="text-sm font-medium text-slate-900">
            <span className="mr-2 text-xs text-slate-400">[{claim.kind}]</span>
            {claim.text}
          </p>
          {claim.explanation && <p className="mt-1 text-sm text-slate-600">{claim.explanation}</p>}
          {evidence && (
            <p className="mt-2 text-xs text-slate-500">
              근거: {evidence.source}
              {evidence.value && <> · {evidence.value}</>}
              {evidence.url && (
                <>
                  {' · '}
                  {/* 외부 링크는 새 탭 + noopener: 우리 페이지 정보를 외부 페이지가 건드리지 못하게 */}
                  <a
                    data-testid="stock-check-evidence-link"
                    href={evidence.url}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="text-blue-600 underline"
                  >
                    DART 원문
                  </a>
                </>
              )}
            </p>
          )}
        </div>
      </div>
    </li>
  );
}

export default function ResultCard({ result }) {
  return (
    <section data-testid="stock-check-result" className="mt-6 space-y-4">
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <span className="text-slate-500">인식된 종목</span>
        <span data-testid="stock-check-stock" className="font-semibold text-slate-900">
          {result.stock ? `${result.stock.name} (${result.stock.code})` : '찾지 못함'}
        </span>
        {result.cached && <span className="text-xs text-slate-400">· 최근 같은 글의 저장된 결과</span>}
      </div>

      {/* 외부 조회 일부가 실패해 건너뛴 판정 안내 (실패해도 나머지 결과는 보여 줌) */}
      {result.notices?.length > 0 && (
        <ul className="space-y-1 rounded-xl border border-slate-200 bg-slate-50 p-3">
          {result.notices.map((n) => (
            <li key={n} data-testid="stock-check-notice" className="text-xs text-slate-600">
              ℹ {n}
            </li>
          ))}
        </ul>
      )}

      {result.chart && <CandleChart chart={result.chart} />}

      {result.risk_signals.length > 0 && (
        <ul className="space-y-1 rounded-xl border border-rose-200 bg-rose-50 p-3">
          {result.risk_signals.map((s) => (
            <li key={s.code} data-testid="stock-check-signal" className="text-sm text-rose-700">
              ⚠ {s.label}
            </li>
          ))}
        </ul>
      )}

      {result.claims.length === 0 ? (
        <p className="text-sm text-slate-500">검증할 주장을 찾지 못했습니다.</p>
      ) : (
        <ul className="space-y-3">
          {result.claims.map((c, i) => (
            <ClaimItem key={i} claim={c} />
          ))}
        </ul>
      )}
    </section>
  );
}
