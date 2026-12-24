import { useState } from 'react';
import apiClient from '../../api/client';
import { ServiceBadgeIcon } from '../../components/ServiceIconCard';
import ResultCard from './ResultCard';

// 주식 판단 훈련 전용 UI. 이 폴더 밖의 다른 AI 앱, pages/, context/ 는 참조하지 않습니다.
const DISCLAIMER =
  '이 서비스는 매수·매도를 추천하지 않습니다. 과거 사례로 연습하고 공개 자료와 대조해 볼 뿐이며, 투자 판단과 책임은 이용자에게 있습니다.';
const MAX_LENGTH = 4000; // 서버 스키마(text 최대 4000자)와 같은 값

// 판단 훈련 화면은 파일이 있을 때만 붙입니다.
// 왜: 팀 포털에는 실전 체크 → 결과 예상 → 모의 투자 대응 순서로 나눠 보내므로, 아직 없는 화면 파일 때문에 빌드가 깨지면 안 됩니다.
// import.meta.glob은 Vite가 빌드할 때 실제로 있는 파일만 모아 주는 기능입니다 (eager: 따로 나눠 받지 않고 함께 묶음).
const PANELS = import.meta.glob(
  ['./QuizPanel.jsx', './SimPanel.jsx', './TradePanel.jsx', './ReportPanel.jsx', './CaptureUpload.jsx'],
  { eager: true }
);
// 캡처 업로드(§17)도 같은 이유로 파일이 없으면 입력 폼만 그대로 보여 줍니다.
const CaptureUpload = PANELS['./CaptureUpload.jsx']?.default ?? (({ children }) => children);

// 판단 훈련 안의 방식: 결과만 예상하기 / 세 번 주문해 보기 / 하루씩 넘기며 매매하기
const MODES = [
  ['quiz', '결과 예상', PANELS['./QuizPanel.jsx']?.default],
  ['sim', '모의 투자 대응', PANELS['./SimPanel.jsx']?.default],
  ['trade', '실전 매매', PANELS['./TradePanel.jsx']?.default], // §21
  ['report', '내 습관', PANELS['./ReportPanel.jsx']?.default], // §18: 훈련 기록에서 찾은 습관
].filter(([, , Panel]) => Panel);

// 판단 훈련이 이 서비스의 대표 기능이라 맨 앞에 두고, 실전 체크는 보조 도구로 뒤에 둡니다 (§20).
const TABS = [
  ...(MODES.length > 0 ? [['quiz', '판단 훈련']] : []),
  ['check', '실전 체크'],
];

export default function StockCheckApp({ service }) {
  const [tab, setTab] = useState(TABS[0][0]);
  const [mode, setMode] = useState(MODES[0]?.[0]);
  const [text, setText] = useState('');
  const [result, setResult] = useState(null);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);
  const [fatalError, setFatalError] = useState(null);

  if (fatalError) {
    throw fatalError; // ServiceErrorBoundary가 이 앱 안에서만 격리 처리
  }

  const handleSubmit = async (e) => {
    e.preventDefault();
    setLoading(true);
    setError('');
    try {
      const res = await apiClient.post(`/api/ai-apps/${service.slug}/run`, {
        action: 'check',
        text,
      });
      setResult(res.data?.result ?? null);
    } catch (err) {
      const status = err.response?.status;
      if (!status || status >= 500) {
        // 서버 오류(5xx)·연결 실패는 던져서 오류 화면으로 넘깁니다. 다른 서비스에는 영향이 없습니다.
        setFatalError(new Error(err.response?.data?.detail || '서비스 오류'));
        return;
      }
      // 429: AI 이용이 몰린 경우. 오류 화면으로 넘기지 않아 붙여 넣은 글이 그대로 남습니다.
      setError(status === 429 ? err.response.data?.detail : '입력값을 확인해 주세요. (1~4000자)');
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="rounded-2xl bg-white border border-slate-200 shadow-sm p-8">
      <div className="flex items-start gap-4 mb-6">
        <ServiceBadgeIcon iconKey={service.icon_key} badgeColor={service.badge_color} />
        <div>
          <h1 className="text-2xl font-bold text-slate-900">{service.name}</h1>
          <p className="text-sm text-slate-500 mt-1">{service.description}</p>
        </div>
      </div>

      {/* 원칙 2: 어느 탭을 열어도 안내가 보이도록 탭 바깥에 둡니다 */}
      <p
        data-testid="stock-check-disclaimer"
        className="mb-4 rounded-lg border border-amber-200 bg-amber-50 p-3 text-xs text-amber-800"
      >
        {DISCLAIMER}
      </p>

      <div className="mb-4 flex gap-1 border-b border-slate-200">
        {TABS.map(([key, name]) => (
          <button
            key={key}
            type="button"
            data-testid={`stock-check-tab-${key}`}
            onClick={() => setTab(key)}
            className={`-mb-px border-b-2 px-4 py-2 text-sm font-medium ${
              tab === key ? 'border-slate-900 text-slate-900' : 'border-transparent text-slate-500'
            }`}
          >
            {name}
          </button>
        ))}
      </div>

      {/* 탭을 바꿔도 입력·결과가 사라지지 않게 두 화면을 모두 두고 숨기기만 합니다 */}
      <div hidden={tab !== 'check'}>
        <CaptureUpload slug={service.slug} hasText={!!text.trim()} onText={setText} onFatal={setFatalError}>
        <form onSubmit={handleSubmit} className="space-y-3">
          <textarea
            data-testid="stock-check-input"
            value={text}
            onChange={(e) => setText(e.target.value)}
            maxLength={MAX_LENGTH}
            rows={6}
            className="w-full rounded-lg border border-slate-300 p-3 text-sm"
            placeholder="리딩방·커뮤니티에서 받은 글을 붙여 넣으세요. 예) 한빛전자 2025년 매출 5,000억 달성. 목표가 10만원 간다."
          />
          <div className="flex items-center justify-between">
            <span className="text-xs text-slate-400">
              {text.length} / {MAX_LENGTH}
            </span>
            <button
              type="submit"
              data-testid="stock-check-submit"
              disabled={loading || !text.trim()}
              className="rounded-lg bg-slate-900 text-white px-4 py-2 text-sm font-medium disabled:opacity-50"
            >
              {loading ? '대조하는 중...' : '30초 체크'}
            </button>
          </div>
        </form>
        </CaptureUpload>

        {error && (
          <p data-testid="stock-check-error" className="mt-3 text-sm text-red-600">
            {error}
          </p>
        )}
        {result && <ResultCard result={result} />}
      </div>

      <div hidden={tab !== 'quiz'}>
        {MODES.length > 1 && (
          <div className="mb-4 inline-flex flex-wrap rounded-lg bg-slate-100 p-1">
            {MODES.map(([key, name]) => (
              <button
                key={key}
                type="button"
                data-testid={`stock-check-mode-${key}`}
                onClick={() => setMode(key)}
                className={`rounded-md px-3 py-1.5 text-sm font-medium ${
                  mode === key ? 'bg-white text-slate-900 shadow-sm' : 'text-slate-500'
                }`}
              >
                {name}
              </button>
            ))}
          </div>
        )}
        {/* 방식을 바꿔도 진행 중인 문제가 사라지지 않게 모두 두고 숨기기만 합니다 */}
        {MODES.map(([key, , Panel]) => (
          <div key={key} hidden={mode !== key}>
            {/* active: 지금 보이는 화면인지. 리포트는 열릴 때마다 새 기록을 받아 옴 */}
            <Panel slug={service.slug} onFatal={setFatalError} active={tab === 'quiz' && mode === key} />
          </div>
        ))}
      </div>
    </div>
  );
}
