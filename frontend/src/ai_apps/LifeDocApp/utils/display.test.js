import test from 'node:test';
import assert from 'node:assert/strict';

import {
  cleanCautions,
  dateText,
  deadlineDone,
  displayTitle,
  dueBadge,
  friendlyWarning,
  groupFacts,
  groupTasks,
  parseWon,
  progress,
  shownTotal,
  splitChecks,
} from './display.js';

test('dueBadge and dateText prioritize check status and inferred years safely', () => {
  assert.equal(dueBadge('check', -5).label, '기한 확인 필요');
  assert.equal(dueBadge('overdue', -2).label, '기한 초과');
  assert.equal(dueBadge('today', 0).label, '오늘까지');
  assert.equal(dueBadge('soon', 2).label, 'D-2');
  assert.equal(dueBadge(null, 5).label, 'D-5');
  assert.equal(dueBadge(null, null).label, '기한 없음');

  assert.equal(dateText(null), '날짜 불명');
  assert.equal(dateText({ date: '2026-12-25', time: '18:00' }), '2026-12-25 18:00');
  assert.equal(
    dateText({ date: '2026-12-18', year_inferred: true }),
    '12월 18일 (연도 확인 필요)',
  );
});

test('parseWon and shownTotal enforce strict 1:1 pay-fact matching and hide unsafe totals', () => {
  assert.equal(parseWon('500,000원'), 500000);
  assert.equal(parseWon('50만 원'), 500000);
  assert.equal(parseWon('1.5만원'), 15000);
  assert.equal(parseWon('5천원'), null);
  assert.equal(parseWon('1억 원'), null);

  const valid = {
    key_facts: [
      { label: '등록금', value: '100,000원', money: 'pay' },
      { label: '접수 수수료', value: '20,000원', money: 'pay' },
      { label: '납부 기한', value: '2026-12-25' },
    ],
    payment_total: {
      amount: '120,000원',
      items: [
        { name: '등록금', amount: '100,000원' },
        { name: '접수 수수료', amount: '20,000원' },
      ],
    },
  };
  assert.deepEqual(shownTotal(valid), valid.payment_total);

  // Rejects when any receive fact exists
  assert.equal(
    shownTotal({
      ...valid,
      key_facts: [...valid.key_facts, { label: '장학금', value: '50,000원', money: 'receive' }],
    }),
    null,
  );
  // Rejects conditional wording
  assert.equal(
    shownTotal({
      ...valid,
      key_facts: [
        { label: '등록금(1인당)', value: '100,000원', money: 'pay' },
        { label: '접수 수수료', value: '20,000원', money: 'pay' },
      ],
    }),
    null,
  );
  // Rejects mismatched stored sum
  assert.equal(
    shownTotal({
      ...valid,
      payment_total: { ...valid.payment_total, amount: '130,000원' },
    }),
    null,
  );
});

test('groupFacts, cleanCautions, friendlyWarning, splitChecks, groupTasks, and progress behave cleanly', () => {
  const grouped = groupFacts([
    { label: '지원금', value: '10만원', money: 'receive' },
    { label: '수강료', value: '20만원', money: 'pay' },
    { label: '문의처', value: '02-1234-5678' },
  ]);
  assert.equal(grouped.receive.length, 1);
  assert.equal(grouped.pay.length, 1);
  assert.equal(grouped.other.length, 1);

  assert.deepEqual(
    cleanCautions([
      '- 첫 번째 주의사항',
      '• 첫 번째 주의사항',
      '규칙 기반 분석 결과입니다. 원문과 반드시 대조하세요.',
    ]),
    ['첫 번째 주의사항'],
  );

  assert.match(friendlyWarning('OPENAI_API_KEY Error 401'), /규칙 기반/);
  assert.equal(friendlyWarning('일반 안내입니다.'), '일반 안내입니다.');

  const checks = splitChecks(['날짜 확인 필요: 마감일', 'AI가 놓친 항목 보완']);
  assert.deepEqual(checks.important, ['날짜 확인 필요: 마감일']);
  assert.deepEqual(checks.notes, ['AI가 놓친 항목 보완']);

  assert.equal(displayTitle('등록금 납부 (기한 확인 필요)'), '등록금 납부');

  const tasks = [
    { category: 'prepare', done: true },
    { category: 'payment', done: false },
    { category: 'unknown_cat', done: true },
  ];
  assert.deepEqual(
    groupTasks(tasks).map((g) => g.id),
    ['prepare', 'payment', 'other'],
  );
  assert.deepEqual(progress(tasks), { done: 2, total: 3, percent: 67, allDone: false });
  assert.deepEqual(progress([]), { done: 0, total: 0, percent: 0, allDone: false });
});

test('deadlineDone links confirmed deadlines strictly and refuses ambiguous or unconfirmed dates', () => {
  const payDeadline = {
    date: '2026-12-25',
    label: '납부 마감',
    evidence: '등록금 100,000원 (12월 25일까지)',
    role: 'deadline',
  };
  const applyDeadline = {
    date: '2026-12-25',
    label: '신청 마감',
    evidence: '신청서 제출 마감 12월 25일',
    role: 'deadline',
  };
  const inferredDeadline = {
    date: '2026-12-25',
    label: '납부 마감',
    evidence: '등록금 100,000원 (12월 25일까지)',
    role: 'deadline',
    year_inferred: true,
  };

  assert.equal(deadlineDone(inferredDeadline, [], [inferredDeadline]), null);
  assert.equal(
    deadlineDone(
      payDeadline,
      [{ due_date: '2026-12-25', category: 'payment', evidence: payDeadline.evidence, done: true }],
      [payDeadline],
    ),
    'done',
  );
  assert.equal(
    deadlineDone(
      payDeadline,
      [{ due_date: '2026-12-25', category: 'payment', evidence: payDeadline.evidence, done: false }],
      [payDeadline],
    ),
    'open',
  );
  // Conflicting confirmed + unconfirmed claimers on same evidence must stay null
  assert.equal(
    deadlineDone(
      payDeadline,
      [{ due_date: '2026-12-25', category: 'payment', evidence: payDeadline.evidence, done: true }],
      [payDeadline, inferredDeadline],
    ),
    null,
  );
  // Loose unmatched incomplete task when two deadlines share same date blocks premature completion
  assert.equal(
    deadlineDone(
      applyDeadline,
      [
        { due_date: '2026-12-25', category: 'apply', evidence: applyDeadline.evidence, done: true },
        { due_date: '2026-12-25', category: 'prepare', evidence: '다른 근거 문장', done: false },
      ],
      [applyDeadline, payDeadline],
    ),
    null,
  );
});
