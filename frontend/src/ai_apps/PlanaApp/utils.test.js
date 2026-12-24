import test from 'node:test';
import assert from 'node:assert/strict';

import { calcScore, errText, parseSchedule, parseTeam, toLines } from './utils.js';

test('toLines, parseSchedule, and parseTeam parse Korean plan lines cleanly', () => {
  assert.deepEqual(toLines('  첫 줄 \n\n  둘째 줄  '), ['첫 줄', '둘째 줄']);

  assert.deepEqual(
    parseSchedule('- **1주차**: 현황 파악 | 전략팀\n2주차：시범 운영\n마무리 보고 | 임원실'),
    [
      { week: 1, task: '현황 파악', dept: '전략팀' },
      { week: 2, task: '시범 운영', dept: '' },
      { week: null, task: '마무리 보고', dept: '임원실' },
    ],
  );

  assert.deepEqual(parseTeam('- 기획: 민지\n• 개발：준호\n홍길동'), [
    { role: '기획', name: '민지' },
    { role: '개발', name: '준호' },
    { role: '팀원', name: '홍길동' },
  ]);
});

test('calcScore caps score at 100 and handles empty projects', () => {
  assert.equal(calcScore(null), 0);
  assert.equal(
    calcScore({
      overview: '개요',
      market_analysis: '분석',
      schedule: Array.from({ length: 10 }, (_, i) => `${i + 1}주차: 일`).join('\n'),
      expected_effect: '효과',
      team: '기획: A\n개발: B\n운영: C\n재무: D\n법무: E',
    }),
    100,
  );
  assert.equal(calcScore({ overview: '개요', schedule: '1주차: 시작', team: '기획: 민지' }), 37);
});

test('errText extracts string detail or returns default Korean fallback', () => {
  assert.equal(errText({ response: { data: { detail: '입력 오류' } } }), '입력 오류');
  assert.equal(errText({ response: { data: { detail: ['array'] } } }), '요청에 실패했어요. 백엔드가 켜져 있는지 확인해 주세요.');
  assert.equal(errText({}), '요청에 실패했어요. 백엔드가 켜져 있는지 확인해 주세요.');
});
