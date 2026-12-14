// ==========================================
// 화면 표시 규칙(utils/display.js) 테스트 (3-1차)
// ==========================================
// - React·서버·네트워크 없이 순수 함수만 시험합니다.
// 실행: frontend 폴더에서  node --test tests/

import { test } from 'node:test'
import assert from 'node:assert/strict'
import { dateText, deadlineDone, dueBadge, parseWon, progress, shownTotal } from '../src/utils/display.js'

// ==========================================
// 1. 납부 합계 (shownTotal)
// ==========================================
const pay = (label, value) => ({ label, value, money: 'pay' })
const TOTAL = {
  amount: '520,000원',
  items: [
    { name: '신청 수수료', amount: '20,000원', due_date: '2026-12-18' },
    { name: '수강료', amount: '500,000원', due_date: '2026-12-20' },
  ],
}
const NORMAL = { key_facts: [pay('신청 수수료', '20,000원'), pay('수강료', '500,000원')], payment_total: TOTAL }

test('합계: 독립된 납부 항목이 1:1로 맞으면 서버 합계를 그대로 보여 준다 (다시 계산하지 않음)', () => {
  assert.equal(shownTotal(NORMAL), TOTAL)
  assert.equal(shownTotal(NORMAL).amount, '520,000원')
})

test('합계: 서버 합계가 없거나 형식이 깨졌으면 보여 주지 않는다', () => {
  assert.equal(shownTotal({ key_facts: NORMAL.key_facts }), null)
  assert.equal(shownTotal({ ...NORMAL, payment_total: null }), null)
  assert.equal(shownTotal({ ...NORMAL, payment_total: { amount: 520000, items: TOTAL.items } }), null)
  assert.equal(shownTotal(null), null)
  assert.equal(shownTotal(undefined), null)
})

test('합계: 핵심 정보가 비어 있으면 보여 주지 않는다', () => {
  assert.equal(shownTotal({ key_facts: [], payment_total: TOTAL }), null)
  assert.equal(shownTotal({ payment_total: TOTAL }), null)
})

test('합계: 지원금·환급금이 하나라도 있으면 금액 표기와 관계없이 보여 주지 않는다', () => {
  for (const value of ['500,000원', '5천원', '1억 원', '50만 원', '125,000', '지원 예정']) {
    const a = { ...NORMAL, key_facts: [...NORMAL.key_facts, { label: '지원금', value, money: 'receive' }] }
    assert.equal(shownTotal(a), null, value)
  }
})

test('합계: 분류가 없는 예전 데이터는 보여 주지 않는다', () => {
  const old = { key_facts: [{ label: '신청 수수료', value: '20,000원' }, { label: '수강료', value: '500,000원' }], payment_total: TOTAL }
  assert.equal(shownTotal(old), null)
  // 단위 없는 금액('125,000')도 금액 정보로 보고, 분류가 없으면 불확실
  const unitless = { ...NORMAL, key_facts: [...NORMAL.key_facts, { label: '교재비', value: '125,000' }] }
  assert.equal(shownTotal(unitless), null)
})

test('합계: 조건부 금액(1인당·최대·선택·포함·초과·이하)이 있으면 보여 주지 않는다', () => {
  for (const value of ['1인당 20,000원', '최대 20,000원', '20,000원 (교재비 포함)', '20,000원 초과', '20,000원 이하']) {
    const a = { ...NORMAL, key_facts: [pay('신청 수수료', value), pay('수강료', '500,000원')] }
    assert.equal(shownTotal(a), null, value)
  }
})

test('합계: 항목과 납부 정보가 1:1로 맞지 않으면 보여 주지 않는다', () => {
  // 같은 항목을 두 번 적은 합계
  const dup = { ...NORMAL, payment_total: { amount: '1,000,000원', items: [TOTAL.items[1], TOTAL.items[1]] } }
  assert.equal(shownTotal(dup), null)
  // 납부 정보가 더 많음 (합계에 빠진 돈이 있을 수 있음)
  const more = { ...NORMAL, key_facts: [...NORMAL.key_facts, pay('교재비', '30,000원')] }
  assert.equal(shownTotal(more), null)
  // 금액이 두 개 적힌 정보 (어느 금액인지 알 수 없음)
  const two = { ...NORMAL, key_facts: [pay('신청 수수료', '20,000원 / 30,000원'), pay('수강료', '500,000원')] }
  assert.equal(shownTotal(two), null)
  // 금액이 다른 항목
  const diff = { ...NORMAL, key_facts: [pay('신청 수수료', '30,000원'), pay('수강료', '500,000원')] }
  assert.equal(shownTotal(diff), null)
})

test('합계: 금액이 같아도 이름이 다른 항목은 각각 유지된다', () => {
  const total = {
    amount: '40,000원',
    items: [
      { name: '신청 수수료', amount: '20,000원', due_date: '2026-12-18' },
      { name: '참가비', amount: '20,000원', due_date: '2026-12-20' },
    ],
  }
  const a = { key_facts: [pay('신청 수수료', '20,000원'), pay('참가비', '20,000원')], payment_total: total }
  assert.equal(shownTotal(a), total)
})

test('합계: 비정상 항목 데이터(null·이름 없음·금액이 숫자)는 보여 주지 않는다', () => {
  for (const items of [[null, TOTAL.items[1]], [{ amount: '20,000원' }, TOTAL.items[1]],
    [{ name: '신청 수수료', amount: 20000 }, TOTAL.items[1]], 'x', [TOTAL.items[0]]]) {
    assert.equal(shownTotal({ ...NORMAL, payment_total: { amount: '520,000원', items } }), null)
  }
  // 핵심 정보에 null이 섞여 있어도 오류 없이 처리
  assert.equal(shownTotal({ ...NORMAL, key_facts: [null, ...NORMAL.key_facts] }), TOTAL)
})

test('합계: 금액이 아닌 정보(납부 기한·납부 방법·신청 기간) 때문에 정상 합계가 숨겨지지 않는다', () => {
  const extra = [
    { label: '납부 기한', value: '2026년 12월 20일' },
    { label: '납부 방법', value: '계좌이체' },
    { label: '신청 기간', value: '2026년 12월 7일 ~ 12월 18일' },
  ]
  assert.equal(shownTotal({ ...NORMAL, key_facts: [...NORMAL.key_facts, ...extra] }), TOTAL)
})

test('합계: 저장된 합계가 항목 금액의 합과 다르면 숨기고 새 합계를 만들지 않는다', () => {
  const wrong = { amount: '530,000원', items: TOTAL.items }
  assert.equal(shownTotal({ ...NORMAL, payment_total: wrong }), null)
  // 같은 금액의 다른 표기는 일치로 봄
  const same = { amount: '52만 원', items: TOTAL.items }
  assert.equal(shownTotal({ ...NORMAL, payment_total: same }), same)
  // 읽을 수 없는 표기(천·억)는 확인할 수 없으므로 숨김
  const unreadable = { amount: '52만원', items: [{ name: '신청 수수료', amount: '2만원' }, { name: '수강료', amount: '5억 원' }] }
  const facts = [pay('신청 수수료', '2만원'), pay('수강료', '5억 원')]
  assert.equal(shownTotal({ key_facts: facts, payment_total: unreadable }), null)
})

test('금액 읽기(parseWon): 백엔드 parse_won과 같은 규칙', () => {
  assert.equal(parseWon('500,000원'), 500000)
  assert.equal(parseWon('1,000,000 원'), 1000000)
  assert.equal(parseWon('50만 원'), 500000)
  assert.equal(parseWon('1.5만원'), 15000)
  for (const s of ['5천원', '1억 원', '125,000', '', null, undefined, '원', '약 5만원']) {
    assert.equal(parseWon(s), null, String(s))
  }
})

// ==========================================
// 2. 기한과 할 일 완료 연결 (deadlineDone)
// ==========================================
const APPLY = { label: '신청 마감', date: '2026-12-18', role: 'deadline', evidence: '- 신청 마감: 2026년 12월 18일', verified: true }
const PAY = { label: '수강료 납부', date: '2026-12-20', role: 'deadline', evidence: '- 수강료 500,000원 (2026년 12월 20일까지)', verified: true }
const task = (category, due_date, evidence, done = false) => ({ category, due_date, evidence, done })

test('기한 완료: 연결된 할 일을 모두 체크하면 done, 하나라도 남으면 open, 체크 해제하면 다시 open', () => {
  const tasks = [task('apply', APPLY.date, APPLY.evidence, true), task('prepare', APPLY.date, '- 주민등록등본', true)]
  assert.equal(deadlineDone(APPLY, tasks, [APPLY, PAY]), 'done')
  tasks[1].done = false // 일부만 완료
  assert.equal(deadlineDone(APPLY, tasks, [APPLY, PAY]), 'open')
  tasks[1].done = true
  tasks[0].done = false // 체크 해제 → D-Day 다시 표시
  assert.equal(deadlineDone(APPLY, tasks, [APPLY, PAY]), 'open')
})

// ---- 같은 날짜에 확정된 기한과 불확실한 기한이 함께 있을 때 ----
const UNSURE_PAY = { label: '수강료 납부', date: APPLY.date, role: 'deadline', evidence: '- 수강료 납부: 12월 18일', verified: true, needs_check: true }

test('기한 완료(같은 날짜 불확실 기한): 정확히 연결된 할 일만 개별 판단하고, 다른 기한의 할 일은 넣지 않는다', () => {
  const tasks = [
    task('apply', APPLY.date, APPLY.evidence, true), // 신청 마감에 정확히 연결 (완료)
    task('payment', APPLY.date, UNSURE_PAY.evidence, false), // 불확실한 납부 기한의 할 일 (미완료)
    task('prepare', APPLY.date, UNSURE_PAY.evidence, false), // 불확실한 기한 근거로 연결된 할 일 (미완료)
    task('apply', '2026-12-25', '- 다른 날짜 신청', false), // 다른 날짜
  ]
  assert.equal(deadlineDone(APPLY, tasks, [APPLY, UNSURE_PAY]), 'done')
  tasks[0].done = false // 정확히 연결된 할 일 체크 해제 → 다시 open
  assert.equal(deadlineDone(APPLY, tasks, [APPLY, UNSURE_PAY]), 'open')
})

test('기한 완료(같은 날짜 불확실 기한): 근거가 다른 할 일을 날짜·단계만으로 연결해 완료 처리하지 않는다', () => {
  // 근거가 다른 서류 준비 할 일만 있음 → 신청 마감의 것인지, 같은 날짜 불확실 기한의 것인지 알 수 없음
  const prepDone = [task('prepare', APPLY.date, '- 주민등록등본', true)]
  assert.equal(deadlineDone(APPLY, prepDone, [APPLY, UNSURE_PAY]), null)
  // 정확히 연결된 할 일은 완료지만, 소속이 불분명한 미완료 할 일이 있으면 완료로 표시하지 않음
  const mixed = [task('apply', APPLY.date, APPLY.evidence, true), task('prepare', APPLY.date, '- 주민등록등본', false)]
  assert.equal(deadlineDone(APPLY, mixed, [APPLY, UNSURE_PAY]), null)
  // 소속이 불분명한 할 일까지 모두 완료면 결과가 바뀌지 않으므로 정확히 연결된 할 일 기준으로 done
  mixed[1].done = true
  assert.equal(deadlineDone(APPLY, mixed, [APPLY, UNSURE_PAY]), 'done')
})

test('기한 완료: 기한 목록이 비었거나 목록에 없는 기한이면 연결하지 않는다', () => {
  const tasks = [task('apply', APPLY.date, APPLY.evidence, true)]
  assert.equal(deadlineDone(APPLY, tasks, []), null)
  assert.equal(deadlineDone(APPLY, tasks, undefined), null)
  assert.equal(deadlineDone(APPLY, tasks, [PAY]), null)
})

test('기한 완료: 같은 날짜·같은 근거라도 할 일 단계가 다르면 연결하지 않는다', () => {
  const tasks = [task('payment', APPLY.date, APPLY.evidence, true)]
  assert.equal(deadlineDone(APPLY, tasks, [APPLY, PAY]), null)
})

test('기한 완료: 같은 날짜·같은 근거의 기한이 여러 개면 구분할 수 없으므로 연결하지 않는다', () => {
  const twin = { ...APPLY, label: '서류 제출 마감' }
  const tasks = [task('apply', APPLY.date, APPLY.evidence, true)]
  assert.equal(deadlineDone(APPLY, tasks, [APPLY, twin]), null)
})

test('기한 완료: 결과 확인 할 일은 기한과 연결하지 않는다', () => {
  const tasks = [task('result', APPLY.date, APPLY.evidence, true)]
  assert.equal(deadlineDone(APPLY, tasks, [APPLY]), null)
})

test('기한 완료: 확인 필요·연도 추정·원문 불일치 기한은 완료로 표시하지 않는다', () => {
  const tasks = [task('apply', APPLY.date, APPLY.evidence, true)]
  for (const d of [{ ...APPLY, needs_check: true }, { ...APPLY, year_inferred: true }, { ...APPLY, verified: false }]) {
    assert.equal(deadlineDone(d, tasks, [d]), null)
  }
})

test('기한 완료: 근거가 다르면 그 날짜의 확정된 마감이 하나이고 단계가 맞을 때만 연결한다', () => {
  const prep = [task('prepare', APPLY.date, '- 주민등록등본', true)]
  assert.equal(deadlineDone(APPLY, prep, [APPLY, PAY]), 'done')
  const other = { ...PAY, date: APPLY.date } // 같은 날짜에 확정된 마감이 둘
  assert.equal(deadlineDone(APPLY, prep, [APPLY, other]), null)
})

// ==========================================
// 3. 기한 배지 · 날짜 글자 · 진행률
// ==========================================
test('기한 배지: 상태별 문구', () => {
  assert.equal(dueBadge('check', 3).label, '기한 확인 필요') // 확인 필요가 D-Day보다 먼저
  assert.equal(dueBadge('none', null).label, '기한 없음')
  assert.equal(dueBadge('overdue', -1).label, '기한 초과')
  assert.equal(dueBadge('today', 0).label, '오늘까지')
  assert.equal(dueBadge('soon', 2).label, 'D-2')
  assert.equal(dueBadge('normal', 10).label, 'D-10')
  // 예전 데이터: 상태 없이 남은 날짜만 있을 때
  assert.equal(dueBadge(undefined, 0).label, '오늘까지')
  assert.equal(dueBadge(undefined, -3).label, '기한 초과')
  assert.equal(dueBadge(undefined, null).label, '기한 없음')
})

test('날짜 글자: 연도를 추정한 날짜는 연도 없이 확인 필요로 표시', () => {
  assert.equal(dateText({ date: '2026-12-18', year_inferred: true }), '12월 18일 (연도 확인 필요)')
  assert.equal(dateText({ date: '2026-12-18', time: '18:00' }), '2026-12-18 18:00')
  assert.equal(dateText(null), '날짜 불명')
})

test('진행률: 할 일이 없으면 완료로 보지 않고, 체크 해제하면 완료가 풀린다', () => {
  assert.equal(progress([]).allDone, false)
  assert.equal(progress(undefined).allDone, false)
  const tasks = [{ done: true }, { done: true }]
  assert.equal(progress(tasks).allDone, true)
  tasks[1].done = false
  const p = progress(tasks)
  assert.equal(p.allDone, false)
  assert.equal(p.percent, 50)
})

// ==========================================
// 4. 3-1차 1단계(1-A·1-B) 회귀: 연체금 합계 · 공통 납부 기한(applies_to) · 기한 구분 열쇠
// ==========================================
// 테스트 C(국민건강보험료 미납 안내)를 분석해 저장한 모양
const C_LINES = ['- 건강보험료: 128,500원', '- 장기요양보험료: 16,640원', '- 연체금: 2,300원']
const C_TOTAL = {
  amount: '147,440원',
  basis: 'items_sum',
  items: [
    { name: '건강보험료', amount: '128,500원', due_date: '2026-12-14' },
    { name: '장기요양보험료', amount: '16,640원', due_date: '2026-12-14' },
    { name: '연체금', amount: '2,300원', due_date: '2026-12-14' },
  ],
}
const C_FACTS = [
  pay('건강보험료', '128,500원'),
  pay('장기요양보험료', '16,640원'),
  pay('연체금', '2,300원'),
  { label: '문의', value: '국민건강보험공단 고객센터 1577-1000' }, // 전화번호는 금액이 아님
]

test('1-A 합계: 이미 확정된 연체금은 조건이 아니므로 안내된 항목 합계를 보여 준다', () => {
  const a = { key_facts: C_FACTS, payment_total: C_TOTAL }
  assert.equal(shownTotal(a), C_TOTAL)
  assert.equal(shownTotal(a).amount, '147,440원')
})

test('1-A 합계: 앞으로 생길 연체금(연체 시·경과 시·지나면·부과될)은 합계를 숨긴다', () => {
  for (const value of ['2,300원 (연체 시 부과)', '기한 경과 시 2,300원', '기한이 지나면 2,300원', '2,300원 부과될 수 있음']) {
    const facts = [...C_FACTS.slice(0, 2), pay('연체금', value), C_FACTS[3]]
    assert.equal(shownTotal({ key_facts: facts, payment_total: C_TOTAL }), null, value)
  }
})

test('1-A 합계: 금액이 아닌 이름(납부 기한 등)이라도 값에 금액이 있으면 금액 정보로 보고 숨긴다', () => {
  // 분류(money)가 없는 금액 → 불확실 → 합계를 보여 주지 않음 (이름만 보고 제외하지 않음)
  const a = { key_facts: [...C_FACTS, { label: '납부 기한', value: '10,000원' }], payment_total: C_TOTAL }
  assert.equal(shownTotal(a), null)
  // 금액이 없는 '납부 방법'·'납부 기한'은 합계를 막지 않음
  const b = {
    key_facts: [...C_FACTS, { label: '납부 방법', value: '인터넷지로' }, { label: '납부 기한', value: '2026년 12월 14일' }],
    payment_total: C_TOTAL,
  }
  assert.equal(shownTotal(b), C_TOTAL)
})

// 공통 '■ 납부 기한' (분석 때 원문 구조로 확인한 금액 줄을 applies_to에 기록)
const C_DUE = {
  label: '납부 기한', date: '2026-12-14', time: '18:00', role: 'deadline',
  evidence: '2026년 12월 14일 18:00까지', verified: true, needs_check: false, applies_to: C_LINES,
}
const cTasks = (done = [true, true, true]) => C_LINES.map((ev, i) => task('payment', C_DUE.date, ev, done[i]))

test('1-B 기한 완료: applies_to로 연결된 납부 할 일을 모두 체크하면 done, 하나라도 남으면 open', () => {
  const tasks = cTasks()
  assert.equal(deadlineDone(C_DUE, tasks, [C_DUE]), 'done')
  tasks[2].done = false // 연체금 체크 해제 → 다시 D-Day 표시
  assert.equal(deadlineDone(C_DUE, tasks, [C_DUE]), 'open')
  tasks[2].done = true // 다시 완료
  assert.equal(deadlineDone(C_DUE, tasks, [C_DUE]), 'done')
})

test('1-B 기한 완료: applies_to가 없는 예전 데이터는 기존 규칙(같은 날짜 + 단계)으로 판단한다', () => {
  const old = { ...C_DUE }
  delete old.applies_to
  const tasks = cTasks()
  assert.equal(deadlineDone(old, tasks, [old]), 'done')
  tasks[0].done = false
  assert.equal(deadlineDone(old, tasks, [old]), 'open')
})

test('1-B 기한 완료: 같은 할 일을 가리키는 불확실한 기한이 있으면 완료로 표시하지 않는다 (null)', () => {
  const unsure = {
    ...C_DUE, label: '납부 기한(추정)', evidence: '12월 14일까지', needs_check: true, applies_to: ['- 연체금: 2,300원'],
  }
  assert.equal(deadlineDone(C_DUE, cTasks(), [C_DUE, unsure]), null)
  // 연도 추정·원문 불일치 기한도 같음
  for (const extra of [{ year_inferred: true, needs_check: false }, { verified: false, needs_check: false }]) {
    assert.equal(deadlineDone(C_DUE, cTasks(), [C_DUE, { ...unsure, ...extra }]), null)
  }
})

test('1-B 기한 완료: 같은 deadlineKey에 확정 정보와 확인 필요 정보가 섞여 있으면 null', () => {
  const twin = { ...C_DUE, needs_check: true } // 날짜·근거·역할·시각·이름이 모두 같지만 확인 필요
  assert.equal(deadlineDone(C_DUE, cTasks(), [C_DUE, twin]), null)
})

test('1-B 기한 완료: 완전히 같은 확정 기한의 단순 중복은 하나로 보고 정상 연결한다', () => {
  assert.equal(deadlineDone(C_DUE, cTasks(), [C_DUE, { ...C_DUE }]), 'done')
  // 공백만 다른 이름은 같은 기한 (원문 비교와 같은 기준)
  assert.equal(deadlineDone(C_DUE, cTasks(), [C_DUE, { ...C_DUE, label: '납부  기한' }]), 'done')
  const tasks = cTasks([true, false, true])
  assert.equal(deadlineDone(C_DUE, tasks, [C_DUE, { ...C_DUE }]), 'open')
})

test('1-B 기한 완료: 시각·역할·이름·근거가 다른 기한이 같은 할 일을 가리키면 구분할 수 없으므로 null', () => {
  const cases = {
    '시각이 다름': { ...C_DUE, time: '17:00' },
    '역할이 다름': { ...C_DUE, role: 'start' },
    '이름이 다름': { ...C_DUE, label: '연체금 납부 기한' },
    '근거 문장이 다름': { ...C_DUE, evidence: '2026년 12월 14일까지 납부', applies_to: ['- 연체금: 2,300원'] },
  }
  for (const [name, other] of Object.entries(cases)) {
    assert.equal(deadlineDone(C_DUE, cTasks(), [C_DUE, other]), null, name)
  }
})

test('1-B 기한 완료: 다른 날짜의 기한·결과 확인 할 일은 공통 납부 기한 판단에 섞이지 않는다', () => {
  const submit = { label: '서류 제출 기한', date: '2026-12-17', time: '18:00', role: 'deadline', evidence: '2026년 12월 17일 18:00까지', verified: true }
  const tasks = [...cTasks(), task('apply', submit.date, submit.evidence, false)]
  assert.equal(deadlineDone(C_DUE, tasks, [C_DUE, submit]), 'done') // 제출 할 일이 남아 있어도 납부 기한은 완료
  assert.equal(deadlineDone(submit, tasks, [C_DUE, submit]), 'open')
})
