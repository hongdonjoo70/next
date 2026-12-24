import { useEffect, useRef, useState } from 'react';
import { ChevronRight } from 'lucide-react';
import apiClient from '../../api/client';
import { PotArt, PouringCan } from './GardenArt';
import { GARDEN_CSS, POUR_MS, reducedMotion } from './gardenMotion';

const T = 'daily-pause-home';

// 넓은 화면(1280px 이상)에서 챗봇 오른쪽 칸에 놓일 때 덧붙이는 모양: 세로로 쌓고 화분을 크게 그린다.
// 위에서부터 쌓아, 대화가 길어져 칸이 늘어나도 화분은 제자리에 있다.
// 물조리개 자리는 「쉼 화분」 탭(화분 170px)의 값을 216px에 맞춰 1.27배 했다.
const SIDE = {
  card: 'xl:flex-1 xl:flex-col xl:justify-start xl:gap-5 xl:pt-20 xl:bg-gradient-to-b xl:from-violet-50 xl:to-white xl:px-5 xl:text-center',
  pot: 'xl:w-[216px]',
  can: 'xl:left-[91px] xl:top-[-56px] xl:scale-[1.27]',
  text: 'xl:w-full xl:flex-none',
  water: 'xl:flex-col xl:gap-y-2',
  notice: 'xl:min-h-[21px]',
};

// 다른 창에서 먼저 물을 줬거나 날짜가 바뀌면 화면과 서버가 다를 수 있다. 그때 서버가 알려 준 이유를 풀어 쓴다.
const REASON_TEXT = {
  no_water: '물조리개가 비었어요.',
  daily_limit: '오늘 물은 다 줬어요.',
  bloomed: '활짝 피었어요. 계속 키울지 골라 주세요.',
};

// 카드에 적을 두 줄과, 지금 물을 줄 수 있는지. 심기 전 / 키우는 중 / 만개를 나눈다.
function describe(garden) {
  const { pot } = garden;
  if (!pot) return { title: '아직 심은 씨앗이 없어요', detail: '씨앗을 심고 나만의 화분을 키워 보세요.' };
  // 무작위 씨앗은 피기 전까지 서버가 꽃 이름을 보내지 않는다 → 여기서도 이름을 알려 주지 않는다.
  const title = `${pot.flower_name || '무작위 씨앗'} · ${pot.stage_name}`;
  // 만개했는데 아직 고르지 않았으면 물 대신 선택하러 가도록 안내한다 (§23). 고르는 화면은 「쉼 화분」 탭에만 둔다.
  if (pot.drops >= pot.bloom_at && !pot.kept) return { title, detail: '활짝 피어 도감에 담았어요! 계속 키울지 골라 주세요.' };
  if (garden.test_mode) return { title, detail: '💧 물을 마음껏 줄 수 있어요', growing: true, canWater: true };
  if (garden.today_waters >= garden.daily_limit) return { title, detail: '오늘 물은 다 줬어요. 내일 또 만나요.', growing: true };
  if (garden.water_left <= 0) return { title, detail: '미션을 하면 물을 더 받을 수 있어요.', growing: true };
  return { title, detail: `💧 줄 수 있는 물 ${garden.water_left}번`, growing: true, canWater: true };
}

// 포털 메인에 보이는 내 화분 카드 (§18). 물 주기는 여기서도 되고, 심기·미션·꾸미기는 「쉼 화분」 탭에서 한다.
export default function HomePotCard({ service, onOpen, side = false }) {
  const s = (part) => (side ? SIDE[part] : '');
  const [garden, setGarden] = useState(null);
  const [failed, setFailed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [pouring, setPouring] = useState(false);
  const [notice, setNotice] = useState('');
  const mounted = useRef(true);
  const timer = useRef(null);
  const url = `/api/ai-apps/${service.slug}/run`;

  useEffect(() => {
    mounted.current = true;
    apiClient
      .post(url, { mode: 'garden' })
      .then((res) => {
        if (!mounted.current) return;
        const next = res.data?.result?.garden;
        if (next) setGarden(next);
        else setFailed(true);
      })
      .catch(() => {
        // 메인의 곁들이 카드라서, 못 불러오면 오류를 띄우지 않고 카드를 숨긴다.
        if (mounted.current) setFailed(true);
      });
    return () => {
      mounted.current = false;
      clearTimeout(timer.current);
    };
  }, [url]);

  const water = async () => {
    setBusy(true);
    setNotice('');
    if (!reducedMotion()) {
      setPouring(true);
      timer.current = setTimeout(() => setPouring(false), POUR_MS);
    }
    try {
      // 물이 남았는지는 서버가 기록으로 다시 판정한다. 화면은 받은 결과만 그린다.
      const res = await apiClient.post(url, { mode: 'garden_water' });
      if (!mounted.current) return;
      const { ok, reason, stage_up: stageUp, points_gained: points, garden: next } = res.data.result;
      setGarden(next);
      if (!ok) setNotice(REASON_TEXT[reason] ?? '');
      else setNotice(stageUp ? `🌱 ${next.pot.stage_name} 단계가 되었어요!${points ? ` +${points} 포인트` : ''}` : '한 방울 쏙!');
    } catch {
      if (mounted.current) setNotice('물을 주지 못했어요. 잠시 뒤 다시 해 주세요.');
    } finally {
      if (mounted.current) setBusy(false);
    }
  };

  if (failed) return null;
  // 불러오는 동안 카드 높이만큼 자리를 잡아 둔다. 나중에 뜨면서 아래 아이콘을 밀면 엉뚱한 것을 누르게 된다.
  if (!garden) return <div aria-hidden="true" className={`min-h-[192px] sm:min-h-[204px] ${side ? 'xl:flex-1' : ''}`} />;
  const { pot } = garden;
  const { title, detail, growing, canWater } = describe(garden);
  return (
    // 버튼 안에 버튼을 넣을 수 없어서, 이동 버튼의 눌리는 자리(after)를 카드 전체로 넓히고 물 주기만 그 위에 올린다.
    <div
      data-testid={`${T}-card`}
      className={`group relative flex min-h-[192px] w-full items-center gap-4 break-keep rounded-2xl border border-violet-100 bg-white p-4 shadow-sm transition hover:border-violet-300 hover:bg-violet-50/40 sm:min-h-[204px] sm:gap-8 sm:px-8 ${s('card')}`}
    >
      <style>{GARDEN_CSS}</style>
      <div data-testid={`${T}-pot`} data-stage={pot?.stage ?? 0} className="relative shrink-0">
        <PotArt
          stage={pot?.stage ?? 0}
          flower={pot?.flower ?? null}
          size={136}
          className={`h-auto w-24 sm:w-[136px] ${s('pot')}`} // 휴대폰에서는 글자 자리를 남기려고 작게
          sway={pouring ? POUR_MS : 0}
          potStyle={garden.pot_style}
          decor={(garden.decor_pieces ?? []).filter((p) => p.placed)}
        />
        {pouring && (
          // 「쉼 화분」 탭(화분 170px, 왼쪽 72·위 -44)과 같은 자리를 화분 크기 비율로 줄였다: 96px은 0.565배, 136px은 0.8배
          <div
            data-testid={`${T}-pouring`}
            className={`pointer-events-none absolute left-[41px] top-[-25px] z-10 origin-top-left scale-[0.565] sm:left-[58px] sm:top-[-35px] sm:scale-[0.8] ${s('can')}`}
          >
            <PouringCan duration={POUR_MS} />
          </div>
        )}
      </div>
      <div className={`min-w-0 flex-1 ${s('text')}`}>
        <p className="text-xs font-semibold text-violet-700">내 쉼 화분</p>
        <p data-testid={`${T}-title`} className="mt-1 text-base font-bold text-slate-900 sm:text-xl">{title}</p>
        <p data-testid={`${T}-detail`} className="mt-1 text-sm text-slate-600 sm:text-base">{detail}</p>
        {growing && (
          <div className={`mt-3 flex flex-wrap items-center gap-x-2 gap-y-1 sm:gap-x-3 ${s('water')}`}>
            <button
              type="button"
              data-testid={`${T}-water`}
              disabled={!canWater || busy || pouring}
              onClick={water}
              className="relative z-10 rounded-xl bg-sky-500 px-3 py-2 text-sm font-semibold text-white transition hover:bg-sky-600 sm:px-4 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-300 disabled:opacity-50"
            >
              💧 물 주기
            </button>
            <span role="status" data-testid={`${T}-notice`} className={`min-h-[21px] w-full text-xs text-slate-600 sm:min-h-0 sm:w-auto sm:text-sm ${s('notice')}`}>{notice}</span>
          </div>
        )}
      </div>
      <button
        type="button"
        data-testid={`${T}-open`}
        onClick={() => onOpen({ tab: 'garden' })}
        className="flex shrink-0 items-center gap-1 text-sm font-medium text-violet-700 after:absolute after:inset-0 after:rounded-2xl focus-visible:outline-none focus-visible:after:ring-2 focus-visible:after:ring-violet-400"
      >
        <span className="sr-only sm:not-sr-only">{pot ? '화분 보러 가기' : '씨앗 심으러 가기'}</span>
        <ChevronRight className="h-5 w-5 transition group-hover:translate-x-0.5" aria-hidden="true" />
      </button>
    </div>
  );
}
