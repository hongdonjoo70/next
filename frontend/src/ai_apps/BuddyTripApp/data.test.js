import test from 'node:test';
import assert from 'node:assert/strict';

import { ICON, PACKS, REGIONS, SIZES, TYPES } from './data.js';

test('BuddyTrip data exports all 17 Korean regions, place types, pet sizes, and packing lists', () => {
  assert.equal(REGIONS.length, 17);
  assert.equal(new Set(REGIONS.map((r) => r.code)).size, 17);
  assert.ok(TYPES.some((t) => t.id === '' && t.name === '전체'));
  for (const t of TYPES.filter((x) => x.id)) {
    assert.ok(ICON[t.id], `missing icon for type ${t.id}`);
  }
  assert.deepEqual(SIZES, ['소형견', '중형견', '대형견', '고양이']);
  assert.deepEqual(Object.keys(PACKS), ['기본', '숙박', '여름', '겨울']);
});
