import { dueBadge } from '../utils/display'

// 기한 배지 (3-1차)
// - state: 서버가 한국 시간으로 계산한 상태 (check / none / overdue / today / soon / normal)
// - days : 남은 날짜 (예전 데이터처럼 state가 없으면 이것으로 대신 계산)
// 색: D-4 이상 일반, D-3~D-1 주의, 당일 '오늘까지', 지남 '기한 초과', 확정 못한 날짜 '기한 확인 필요'
export default function DdayBadge({ days, state }) {
  const b = dueBadge(state, days)
  return <span className={`rounded-full px-2 py-0.5 text-xs font-semibold ${b.cls}`}>{b.label}</span>
}
