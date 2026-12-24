import test from 'node:test';
import assert from 'node:assert/strict';

import { JONGJU, KR_MAP, SIDO_CENTER, THEMES, fallbackImg, hashNum, krXY, sidoCenter } from './data.js';

test('GreenWays data helpers compute deterministic images, Mercator coords, and sido centers', () => {
  assert.equal(THEMES.length, 5);
  assert.equal(JONGJU.bike.items.length, 13);
  assert.equal(JONGJU.walk.items.length, 4);

  assert.equal(hashNum('course-1', 2), hashNum('course-1', 2));
  assert.ok(fallbackImg({ id: 'w1', themes: ['sea'] }).startsWith('/greenways/sea'));
  assert.ok(fallbackImg({ id: 'w2', themes: ['unknown'] }).startsWith('/greenways/mountain'));

  const [x, y] = krXY([37.57, 126.98]);
  assert.ok(Number(x) > 0 && Number(x) < KR_MAP.w);
  assert.ok(Number(y) > 0 && Number(y) < KR_MAP.h);

  assert.deepEqual(sidoCenter({ sigun: '충청북도 충주시' }), SIDO_CENTER['충북']);
  assert.deepEqual(sidoCenter({ region: '경상남도 통영시 → 거제시' }), SIDO_CENTER['경남']);
  assert.deepEqual(sidoCenter({ region: '부산광역시' }), SIDO_CENTER['부산']);
  assert.equal(sidoCenter({ region: '알수없음' }), null);
});
