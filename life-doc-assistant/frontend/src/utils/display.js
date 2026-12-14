// ==========================================
// 화면 표시 규칙 모음 (3-1차)
// ==========================================
// 컴포넌트에서 쓰는 '계산'만 모아 둔 파일입니다. (React와 관계없는 순수 함수 → node --test로 시험)
// 서버가 계산한 값(due_state 등)을 우선 쓰고, 예전 저장 데이터처럼 값이 없을 때만 대신 계산합니다.

// ----- 1. 기한 배지 -----
// state: 서버가 한국 시간 기준으로 계산한 기한 상태
//   check(기한 확인 필요) / none(기한 없음) / overdue(기한 초과) / today(오늘까지) / soon(D-3~D-1) / normal(D-4 이상)
const STATE_FROM_DAYS = (days) => {
  if (days === null || days === undefined) return 'none'
  if (days < 0) return 'overdue'
  if (days === 0) return 'today'
  return days <= 3 ? 'soon' : 'normal'
}

export function dueBadge(state, days) {
  const s = state || STATE_FROM_DAYS(days) // 예전 데이터: 남은 날짜로 대신 계산
  switch (s) {
    case 'check':
      // 날짜를 확정할 수 없으면 D-Day·기한 초과를 보여 주지 않음
      return { label: '기한 확인 필요', cls: 'bg-amber-50 text-amber-700' }
    case 'none':
      return { label: '기한 없음', cls: 'bg-slate-100 text-slate-500' }
    case 'overdue':
      return { label: '기한 초과', cls: 'bg-red-100 text-red-700' }
    case 'today':
      return { label: '오늘까지', cls: 'bg-orange-100 text-orange-800' }
    case 'soon':
      return { label: days != null ? `D-${days}` : '곧 마감', cls: 'bg-amber-100 text-amber-800' }
    default:
      return { label: days != null ? `D-${days}` : '기한 있음', cls: 'bg-slate-100 text-slate-700' }
  }
}

// ----- 2. 날짜 글자 -----
// 연도를 추정한 날짜는 확정된 연도로 보여 주지 않음: '12월 18일 (연도 확인 필요)'
export function dateText(d) {
  if (!d || !d.date) return '날짜 불명'
  let text = d.date
  if (d.year_inferred) {
    const [, m, day] = d.date.split('-')
    text = `${Number(m)}월 ${Number(day)}일 (연도 확인 필요)`
  }
  return d.time ? `${text} ${d.time}` : text
}

// ----- 3. 납부 합계 -----
// 백엔드·챗봇과 같은 원칙: 분석 단계에서 확실할 때만 만든 합계를 쓰고,
// 지원금·환급금(받는 돈)이 하나라도 있으면 합계를 보여 주지 않음. 지원금을 빼서 계산하지도 않음.
// 금액 표기 (500,000원 / 50만 원 / 5천원 / 1억 원 / 1.5만원 / 단위 없이 '125,000')
const AMOUNT = /\d[\d,]*(?:\.\d+)?\s*(?:천|만|억)?\s*원|\d[\d,]*(?:\.\d+)?\s*(?:천|만|억)(?![가-힣])|\d{1,3}(?:,\d{3})+/g
// 금액을 나타내는 항목 이름 (값에 단위가 없어도 금액 정보로 봄)
const MONEY_LABEL = /금액|금$|액$|요금|보험료|수수료|수강료|지원금|환급금|비용|납부|부담금|등록금|회비|이용료/
// 이 말로 끝나는 이름은 금액 정보가 아님 ('납부 기한', '납부 방법', '문의처' 등)
// 백엔드 document_rules.py의 _SHOW_NOT_MONEY_LABEL과 같은 말
// 단, 값에 금액이 적혀 있거나 금액 분류(money)가 있으면 이름과 관계없이 금액 정보로 봄 (무조건 제외하지 않음)
const NOT_MONEY_LABEL = /(?:기한|기간|마감|일|일자|날짜|방법|장소|계좌|은행|문의|대상|절차|안내|번호|처)$/
// '앞으로 연체되면 생기는 돈'을 뜻하는 조건 표현 (백엔드 _LATE_COND와 같은 말)
// 이미 확정된 '연체금 2,300원'은 조건이 아님 → 합계를 막지 않음
const LATE_COND =
  '연체\\s*(?:시|하면|되면|될|할|된|중|이자|일수|기간)|(?:지나|넘기|넘|경과하|초과하)면' +
  '|(?:미납|체납|경과|초과)\\s*시|(?:부과|발생)\\s*(?:될|됩|할|합|되|돼)'
// 따로 확정된 납부가 아닐 수 있는 조건
// 백엔드 document_rules.py의 _SHOW_CONDITIONAL과 같은 말
const CONDITIONAL = new RegExp(
  [
    '1인당', '인당', '최대', '최소', '(?<![가-힣])약\\s*\\d', '매\\s*월', '월별', '월정액', '(?<![가-힣\\d])월\\s*\\d',
    '회당', '1\\s*회', '해당', '선택', '희망자', '별도', '이상', '이하', '미만', '초과', '포함', '내외', '가량',
    '분할', '분납', '할부', '할인', '감면', '면제', '또는', '중\\s*하나', LATE_COND, '가산', '차감', '공제', '환급',
  ].join('|'),
)

// 금액 글자를 비교용으로 정리: 공백 제거 ('50만 원' → '50만원')
const amountKey = (s) => String(s || '').replace(/\s+/g, '')
const amountsIn = (s) => (String(s || '').match(AMOUNT) || []).map(amountKey)
const nameKey = (s) => String(s || '').replace(/\s+/g, '')

// 화면에 보여 줄 납부 합계. 하나라도 확실하지 않으면 null
// - 합계는 백엔드(payment_total)가 '확실할 때만' 만든 값만 씀 (화면에서 다시 더하거나 지원금을 빼지 않음)
// - 챗봇(백엔드 document_rules.safe_payment_total)도 같은 순서·같은 기준으로 확인
// - payment_total.items 구조: [{ name: '신청 수수료', amount: '20,000원', due_date: '2026-12-18' }, ...]
export function shownTotal(analysis) {
  const total = analysis?.payment_total
  if (!total || typeof total !== 'object' || typeof total.amount !== 'string' || !total.amount) return null
  const facts = (Array.isArray(analysis.key_facts) ? analysis.key_facts : []).filter(
    (f) => f && typeof f === 'object',
  )
  // 1) 금액 표기와 관계없이 지원금·환급금(받는 돈)이 하나라도 있으면 표시하지 않음
  if (facts.some((f) => f.money === 'receive')) return null
  // 2) 금액 관련 정보 모으기 (분류가 있거나, 금액 표기가 있거나, 이름이 금액 항목인 것). 없으면 표시하지 않음
  //    '납부 기한'·'납부 방법'처럼 금액이 아닌 이름은 값에 금액이 없을 때만 제외
  const moneyFacts = facts.filter(
    (f) =>
      f.money ||
      amountsIn(f.value).length > 0 ||
      (MONEY_LABEL.test(String(f.label || '')) && !NOT_MONEY_LABEL.test(nameKey(f.label))),
  )
  if (moneyFacts.length === 0) return null
  // 3) 모두 '납부 금액'으로 분류되어 있어야 함 (분류가 없는 예전 데이터는 불확실)
  if (moneyFacts.some((f) => f.money !== 'pay')) return null
  // 4) 조건부 금액(1인당·최대·선택·해당·포함 등)이 있으면 불확실
  if (moneyFacts.some((f) => CONDITIONAL.test(`${f.label || ''} ${f.value || ''}`))) return null
  // 5) 백엔드 합계 항목이 정상 데이터인지 (null·이름 없음·금액 없음 → 표시하지 않음)
  const items = Array.isArray(total.items) ? total.items : []
  if (items.length < 2) return null
  if (items.some((i) => !i || typeof i !== 'object' || !nameKey(i.name) || typeof i.amount !== 'string' || !amountKey(i.amount))) {
    return null
  }
  // 6) 항목별 1:1 연결: 각 항목마다 '같은 이름 + 금액이 하나뿐이고 같은 금액'인 납부 정보가 딱 하나
  //    (금액이 같아도 이름이 다르면 다른 항목으로 그대로 유지), 남는 납부 정보가 있어도 불확실
  if (items.length !== moneyFacts.length) return null
  const used = new Set()
  for (const item of items) {
    const matches = moneyFacts.filter((f, idx) => {
      const amts = amountsIn(f.value)
      return !used.has(idx) && nameKey(f.label) === nameKey(item.name) && amts.length === 1 && amts[0] === amountKey(item.amount)
    })
    if (matches.length !== 1) return null
    used.add(moneyFacts.indexOf(matches[0]))
  }
  // 7) 저장된 합계가 항목 금액을 더한 값과 정확히 같아야 함 (다르거나 읽을 수 없으면 숨김)
  //    '검증'만 하고, 다르다고 새 합계를 만들어 보여 주지 않음
  const values = items.map((i) => parseWon(i.amount))
  const stored = parseWon(total.amount)
  if (stored === null || values.some((v) => v === null)) return null
  if (values.reduce((a, b) => a + b, 0) !== stored) return null
  return total
}

// 금액 글자를 원 단위 숫자로 (백엔드 document_rules.parse_won과 같은 규칙)
// '500,000원' → 500000, '50만 원' → 500000, '1.5만원' → 15000, 읽을 수 없으면(5천원·1억 원 포함) null
export function parseWon(s) {
  const m = /^(\d[\d,]*(?:\.\d+)?)\s*(만)?\s*원$/.exec(String(s ?? '').trim())
  if (!m) return null
  const n = Number(m[1].replace(/,/g, ''))
  if (!Number.isFinite(n)) return null
  return Math.round(m[2] ? n * 10000 : n)
}

// 핵심 정보를 받는 돈 / 내야 할 돈 / 그 밖의 정보로 나눔
export function groupFacts(facts) {
  const list = Array.isArray(facts) ? facts.filter((f) => f && f.value) : []
  return {
    receive: list.filter((f) => f.money === 'receive'),
    pay: list.filter((f) => f.money === 'pay'),
    other: list.filter((f) => f.money !== 'receive' && f.money !== 'pay'),
  }
}

// ----- 4. 주의사항 -----
// 화면 아래 문구와 겹치는 안내 문구, 앞의 글머리 기호를 정리 (예전 저장 데이터에도 적용)
const SYSTEM_NOTES = [
  '법률·세무 자문이 아닌 참고용 정리입니다. 중요한 날짜·금액은 원문과 발신 기관에 확인하세요.',
  '규칙 기반 분석 결과입니다. 원문과 반드시 대조하세요.',
]
export function cleanCautions(cautions) {
  const out = []
  for (const c of Array.isArray(cautions) ? cautions : []) {
    const t = String(c || '').replace(/^\s*(?:[-•·*▪◦※]\s*)+/, '').trim()
    if (t && !SYSTEM_NOTES.includes(t) && !out.includes(t)) out.push(t)
  }
  return out
}

// 경고 문구: 예전 데이터에 남아 있는 기술적인 원인(괄호 속 OPENAI_API_KEY 등)은 보여 주지 않음
export function friendlyWarning(warning) {
  if (!warning) return ''
  if (/OPENAI|API|오류\s*\d{3}|Error/i.test(warning)) {
    return 'AI 연결 없이 규칙 기반으로 분석했어요. 중요한 날짜와 금액은 원문에서 한 번 더 확인해 주세요.'
  }
  return warning
}

// ----- 5. '직접 확인이 필요한 내용' 나누기 -----
// 사용자에게 중요한 확인 사항은 위에 보이고, 프로그램이 원문과 대조해 고친 기록은 '분석 근거'에 접어 둠
const IMPORTANT = ['날짜 확인 필요', '제출 여부 확인 필요', '기한을 원문에서 확정하지 못했', '내용 확인 필요',
  '체크리스트에 넣지 않은 납부']
export function splitChecks(checks) {
  const important = []
  const notes = []
  for (const c of Array.isArray(checks) ? checks : []) {
    ;(IMPORTANT.some((w) => String(c).includes(w)) ? important : notes).push(String(c))
  }
  return { important, notes }
}

// ----- 6. 할 일 -----
// 제목 뒤의 상태 안내는 배지로 보여 주므로 제목에서는 뺌 (저장된 제목은 바꾸지 않음)
export function displayTitle(title) {
  return String(title || '').replace(/\s*\(기한 확인 필요\)\s*/g, ' ').trim()
}

export const CATEGORIES = [
  { id: 'prepare', label: '서류 준비' },
  { id: 'apply', label: '신청' },
  { id: 'payment', label: '납부' },
  { id: 'result', label: '결과 확인' },
  { id: 'other', label: '기타' },
]

// 할 일을 단계별로 묶음 (예전 데이터처럼 단계가 없으면 '기타')
export function groupTasks(tasks) {
  const list = Array.isArray(tasks) ? tasks : []
  return CATEGORIES.map((c) => ({
    ...c,
    tasks: list.filter((t) => (CATEGORIES.some((x) => x.id === t.category) ? t.category : 'other') === c.id),
  })).filter((g) => g.tasks.length > 0)
}

// ----- 7. 원문 기한과 할 일의 완료 상태 연결 -----
// 기한 하나와 '확실히' 연결되는 할 일만 보고 완료 상태를 정합니다.
//
// 연결 전 확인
// - 현재 마감(d)이 전달받은 deadlines 목록에 실제로 들어 있어야 함 (목록이 비었거나 없으면 연결 안 함)
// - 연도가 불확실하거나 확인이 필요한 날짜는 연결 안 함 (완료 여부와 관계없이 '확인 필요' 유지)
// 마감 종류: 명확한 label을 먼저 보고, label로 정할 수 없을 때만 evidence를 봄
//   납부 마감 ↔ 납부 할 일 / 신청·제출 마감 ↔ 신청·서류 준비 할 일 / 결과 확인 할 일은 연결 안 함
// 연결 규칙 (아래 두 가지에 해당하는 할 일을 '모두' 모아서 완료 여부를 판단)
//   1) 같은 날짜 + 같은 근거 문장: 같은 날짜·같은 근거의 마감이 딱 하나일 때만
//      (여러 개면 구분할 수 없으므로 null), 마감 종류와 할 일 단계가 명백히 다르면 제외
//   2) 근거는 다르지만 같은 날짜 + 단계가 맞는 할 일 (예: 신청 마감 ↔ 같은 날짜의 서류 준비 할 일)
//      - 그 날짜의 기한이 이 기한 하나뿐이고(불확실한 기한까지 포함해 셈) 마감 종류를 알 때만 연결
//      - 다른 기한의 근거 문장으로 연결된 할 일(다른 납부 항목 등)은 그 기한의 것이므로 제외
//      - 같은 날짜에 다른 기한(확정·불확실 모두)이 있어 어느 기한의 할 일인지 알 수 없으면
//        날짜·단계만으로 연결하지 않음. 그런 할 일 중 미완료가 있으면 완료로 표시하지 않음 (null)
// 결과
// - 연결된 할 일이 모두 완료 → 'done' (그 기한의 D-Day를 숨김)
// - 연결된 할 일 중 하나라도 남음 → 'open'
// - 연결된 할 일이 없거나 불확실 → null (기존 기한 표시 유지, 임의로 완료 처리하지 않음)
const ws = (s) => String(s || '').replace(/\s+/g, '')
// 확정된 마감: 날짜가 있고, 연도 추정·확인 필요·원문 검증 실패가 아니며, 역할이 마감(또는 예전 데이터)
const isConfirmedDeadline = (d) =>
  Boolean(
    d && d.date && !d.year_inferred && !d.needs_check && d.verified !== false && (!d.role || d.role === 'deadline'),
  )
const PAY_DEADLINE = /납부|납입|보험료|요금|세금|세액|수수료|수강료|과태료|참가비|등록금|이용료|회비/
const APPLY_DEADLINE = /신청|접수|제출|모집/
// 기한 구분용 열쇠: 날짜 + 원문 근거 + 역할 + 마감 시각 + 기한 이름이 모두 같으면 '같은 기한'(단순 중복 데이터)
// 백엔드 document_rules._deadline_key와 같은 기준
// (같은 날짜·같은 문장이라도 시각·역할·이름이 다르면 서로 다른 기한 → 어느 기한의 할 일인지 구분할 수 없음)
const deadlineKey = (x) =>
  JSON.stringify([x.date ?? null, ws(x.evidence), x.role ?? null, x.time ?? null, ws(x.label)])
const sameDeadline = (a, b) => a === b || deadlineKey(a) === deadlineKey(b)
// 기한이 '정확히' 가리키는 할 일 근거 목록: 자기 근거 문장 + 분석 때 원문 구조로 확인해 기록한 금액 줄(applies_to)
// (applies_to가 없는 예전 데이터는 자기 근거 문장만 → 기존 연결 규칙과 같음)
const linksOf = (x) =>
  new Set([x.evidence, ...(Array.isArray(x.applies_to) ? x.applies_to : [])].map(ws).filter(Boolean))

// 글 하나로 마감 종류 판단: 납부 말만 있으면 납부, 신청 말만 있으면 신청, 아니면 모름(null)
function kindOf(text) {
  const pay = PAY_DEADLINE.test(text || '')
  const apply = APPLY_DEADLINE.test(text || '')
  if (pay && !apply) return 'payment'
  if (apply && !pay) return 'apply'
  return null
}
// 마감 종류에 맞는 할 일 단계 (label 우선, evidence 보조, 모르면 null)
function categoriesFor(d) {
  const kind = kindOf(d.label) || kindOf(d.evidence)
  if (kind === 'payment') return ['payment']
  if (kind === 'apply') return ['apply', 'prepare']
  return null
}

export function deadlineDone(d, tasks, deadlines) {
  if (!isConfirmedDeadline(d)) return null
  const all = Array.isArray(deadlines) ? deadlines : []
  if (!all.some((x) => x && sameDeadline(x, d))) return null // 목록에 없는 마감 → 연결 안 함
  // 같은 날짜의 모든 기한 (확정·불확실 모두) — 연결 충돌 검사에 불확실한 기한도 포함
  const sameDateAll = all.filter((x) => x && x.date === d.date)
  const cats = categoriesFor(d)
  const onDate = (Array.isArray(tasks) ? tasks : []).filter(
    (t) => t && t.due_date === d.date && t.category !== 'result',
  )

  // 1) 같은 날짜 + 정확한 연결 (같은 근거 문장, 또는 분석 때 원문 구조로 확인해 기록한 금액 줄 applies_to)
  //    → 정확히 연결된 할 일은 하나하나 완료 여부를 봄
  //    그 할 일을 가리키는 기한(확정·불확실 모두)을 모아서 확인 — 백엔드 task_due_unsure와 같은 기준
  //    - 하나라도 확정되지 않은 기한이면 → null (확인 필요 기한을 완료 처리하거나 D-Day를 숨기지 않음)
  //      (같은 deadlineKey에 확정 정보와 확인 필요 정보가 섞여 있어도 null)
  //    - 서로 다른 기한(deadlineKey가 다름)이 함께 가리키면 → null (어느 기한의 할 일인지 구분할 수 없음)
  //    - 같은 확정 기한이 두 번 저장된 단순 중복은 deadlineKey가 같아 하나로 봄
  const mine = linksOf(d)
  const byEvidence = onDate.filter((t) => mine.has(ws(t.evidence)))
  const conflict = (t) => {
    const claimers = sameDateAll.filter((x) => linksOf(x).has(ws(t.evidence)))
    return claimers.some((x) => !isConfirmedDeadline(x)) || new Set(claimers.map(deadlineKey)).size !== 1
  }
  if (byEvidence.some(conflict)) return null // 구분할 수 없거나 불확실 → 기존 표시 유지
  const exact = byEvidence.filter((t) => !cats || cats.includes(t.category))

  // 2) 근거는 다르지만 같은 날짜 + 단계가 맞는 할 일 (마감 종류를 알 때만 후보)
  //    다른 기한(불확실한 기한 포함)에 정확히 연결된 할 일은 그 기한의 것이므로 후보에서 제외
  const others = all.filter((x) => x && x.date === d.date && !sameDeadline(x, d)) // 확정·불확실 모두
  const otherEv = new Set(others.flatMap((x) => [...linksOf(x)]))
  let loose = cats
    ? onDate.filter((t) => !byEvidence.includes(t) && !otherEv.has(ws(t.evidence)) && cats.includes(t.category))
    : []
  if (loose.length > 0 && others.length > 0) {
    // 같은 날짜에 다른 기한이 있음 → 이 할 일들이 어느 기한의 것인지 알 수 없음 (날짜·단계만으로 연결하지 않음)
    if (loose.some((t) => !t.done)) return null // 미완료가 있으면 임의로 완료 처리하지 않음
    loose = [] // 모두 완료면 결과를 바꾸지 않으므로 연결에서 뺌
  }

  const linked = [...exact, ...loose]
  if (linked.length === 0) return null
  return linked.every((t) => t.done) ? 'done' : 'open'
}

// 진행률: 할 일이 1개 이상이고 모두 끝났을 때만 '처리 완료'
export function progress(tasks) {
  const list = Array.isArray(tasks) ? tasks : []
  const done = list.filter((t) => t.done).length
  return {
    done,
    total: list.length,
    percent: list.length ? Math.round((done / list.length) * 100) : 0,
    allDone: list.length > 0 && done === list.length,
  }
}

