import { useCallback, useEffect, useState } from 'react';
import apiClient from '../../api/client';
import { ServiceBadgeIcon } from '../../components/ServiceIconCard';
import ZodiacTab from './ZodiacTab';
import SajuTab from './SajuTab';
import WorkStyleTab from './WorkStyleTab';
import TarotTab from './TarotTab';
import GardenTab from './GardenTab';
import HistoryView from './HistoryView';
import { PotArt } from './GardenArt';

// 오늘의 쉼표 전용 UI. 이 폴더 밖의 다른 AI 앱, pages/, context/ 는 참조하지 않습니다.
const TABS = [
  { key: 'zodiac', label: '별자리 운세' },
  { key: 'saju', label: '사주 운세' },
  { key: 'tarot', label: '타로' },
  { key: 'test', label: '일하는 스타일' },
  { key: 'garden', label: '쉼 화분' },
];

// 메인 화면의 화분 카드는 주소에 ?tab=garden을 붙여 연다 (§18). 모르는 값이면 평소처럼 첫 탭을 연다.
function initialTab() {
  const wanted = new URLSearchParams(window.location.search).get('tab');
  return TABS.some((t) => t.key === wanted) ? wanted : 'zodiac';
}

export default function DailyPauseApp({ service }) {
  const [tab, setTab] = useState(initialTab);
  const [showHistory, setShowHistory] = useState(false); // 지난 운세 달력 (§22). 탭을 늘리지 않고 탭 자리에 바꿔 보여 준다.
  const [fatalError, setFatalError] = useState(null);

  const goTab = (key) => {
    setShowHistory(false);
    setTab(key);
  };

  if (fatalError) {
    throw fatalError; // ServiceErrorBoundary가 이 앱 안에서만 격리 처리
  }

  // 네 탭이 같은 주소(/run)를 mode만 바꿔 부르므로, 호출과 오류 처리를 한곳에 모았습니다.
  // 4xx(입력 문제)는 { error }로 돌려 탭 안에 안내하고, 5xx·연결 실패는 던져서 오류 화면으로 넘깁니다.
  // quiet: 머리말 작은 화분처럼 '곁들이' 요청은 실패해도 앱 전체를 오류 화면으로 넘기지 않는다.
  const run = useCallback(
    async (payload, { quiet = false } = {}) => {
      try {
        const res = await apiClient.post(`/api/ai-apps/${service.slug}/run`, payload);
        return { result: res.data?.result ?? null };
      } catch (err) {
        const status = err.response?.status;
        if (!status || status >= 500) {
          if (quiet) return { result: null };
          setFatalError(new Error('서비스 오류'));
          return { result: null };
        }
        return { error: '입력값을 확인해 주세요.' };
      }
    },
    [service.slug]
  );

  // 기억한 생일을 계정별로 나누는 데 쓰는 계정 번호. 실패해도 생일 기억만 안 될 뿐 운세는 그대로 볼 수 있다.
  const [owner, setOwner] = useState(null);
  useEffect(() => {
    apiClient
      .get('/api/auth/me')
      .then((res) => setOwner(res.data?.id ?? null))
      .catch(() => {});
  }, []);

  // 화분 상태는 머리말과 「쉼 화분」 탭이 함께 쓰므로 여기서 들고 있는다.
  const [garden, setGarden] = useState(null);
  useEffect(() => {
    run({ mode: 'garden' }, { quiet: true }).then(({ result }) => {
      if (result) setGarden(result.garden);
    });
  }, [run]);

  return (
    // break-keep: 한국어를 글자 단위가 아니라 낱말(띄어쓰기) 단위로 줄바꿈한다. 좁은 휴대폰 화면에서 「따라와/요」처럼 잘리지 않게.
    // 휴대폰에서는 바깥 여백을 줄여 내용 폭을 조금 더 확보한다.
    <div className="break-keep rounded-2xl bg-white border border-slate-200 shadow-sm p-4 sm:p-8">
      <div className="flex items-start gap-4 mb-6">
        <ServiceBadgeIcon iconKey={service.icon_key} badgeColor={service.badge_color} />
        <div className="flex-1">
          <h1 className="text-2xl font-bold text-slate-900">{service.name}</h1>
          <p className="text-sm text-slate-500 mt-1">{service.description}</p>
        </div>
        {garden && (
          <button
            type="button"
            data-testid="daily-pause-minipot"
            onClick={() => goTab('garden')}
            title="쉼 화분으로 가기"
            className="flex shrink-0 flex-col items-center rounded-xl border border-slate-200 px-2 py-1 text-[11px] text-slate-500 transition hover:border-violet-300 hover:bg-violet-50"
          >
            <PotArt stage={garden.pot?.stage ?? 0} flower={garden.pot?.flower ?? null} size={40} potStyle={garden.pot_style} />
            <span data-testid="daily-pause-minipot-today">
              {garden.pot ? (garden.test_mode ? '💧 ∞' : `💧 ${garden.water_left}`) : '씨앗 심기'}
            </span>
          </button>
        )}
      </div>

      {showHistory ? (
        <HistoryView run={run} onBack={() => setShowHistory(false)} />
      ) : (
        <div className="mb-2 flex justify-end">
          <button
            type="button"
            data-testid="daily-pause-history-open"
            onClick={() => setShowHistory(true)}
            className="rounded-full border border-slate-200 px-3 py-1 text-xs text-slate-600 transition hover:border-violet-300 hover:text-violet-700"
          >
            📅 지난 운세
          </button>
        </div>
      )}

      {/* 달력을 보는 동안에도 탭은 숨기기만 한다: 입력하던 생일이나 풀던 테스트가 사라지지 않게. */}
      <div hidden={showHistory}>
        <div role="tablist" className="flex gap-1 rounded-xl bg-slate-100 p-1 mb-6">
          {TABS.map((t) => (
            <button
              key={t.key}
              type="button"
              role="tab"
              aria-selected={tab === t.key}
              data-testid={`daily-pause-tab-${t.key}`}
              onClick={() => setTab(t.key)}
              // 휴대폰 폭에서는 탭 5개가 한 줄에 다 보이도록 글자를 줄이고, 긴 이름은 낱말 단위로 두 줄이 된다.
              className={`flex-1 rounded-lg px-1 py-2 text-xs leading-tight font-medium transition sm:px-3 sm:text-sm ${
                tab === t.key ? 'bg-white text-violet-700 shadow-sm' : 'text-slate-500 hover:text-slate-700'
              }`}
            >
              {t.label}
            </button>
          ))}
        </div>

        {/* 탭을 바꿔도 입력·진행 중인 테스트가 사라지지 않도록, 지우지 않고 숨기기만 합니다. */}
        <div hidden={tab !== 'zodiac'}>
          <ZodiacTab run={run} owner={owner} />
        </div>
        <div hidden={tab !== 'saju'}>
          <SajuTab run={run} owner={owner} />
        </div>
        <div hidden={tab !== 'tarot'}>
          <TarotTab run={run} active={tab === 'tarot'} />
        </div>
        <div hidden={tab !== 'test'}>
          <WorkStyleTab run={run} active={tab === 'test'} />
        </div>
        <div hidden={tab !== 'garden'}>
          <GardenTab garden={garden} run={run} onGarden={setGarden} active={tab === 'garden'} onGoTab={setTab} />
        </div>
      </div>
    </div>
  );
}
