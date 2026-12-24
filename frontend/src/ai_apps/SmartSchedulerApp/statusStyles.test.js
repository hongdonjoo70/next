import test from 'node:test';
import assert from 'node:assert/strict';

import { STATUS_ORDER, STATUS_STYLES, getStatusStyle } from './statusStyles.js';

test('STATUS_ORDER covers every status key and getStatusStyle falls back safely', () => {
  assert.deepEqual(STATUS_ORDER, [
    '시작전',
    '진행중',
    '시작예정',
    '지연중',
    '미완료종료',
    '완료',
  ]);
  for (const status of STATUS_ORDER) {
    const st = getStatusStyle(status);
    assert.equal(st, STATUS_STYLES[status]);
    assert.ok(st.badgeClass && st.cardClass && st.dotClass && st.label);
  }
  assert.equal(getStatusStyle('알수없음'), STATUS_STYLES['시작전']);
  assert.equal(getStatusStyle(null), STATUS_STYLES['시작전']);
});
