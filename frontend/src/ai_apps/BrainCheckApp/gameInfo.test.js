import test from 'node:test';
import assert from 'node:assert/strict';

import { GAME_INFO, NBACK_DEFAULT_LEVEL, NBACK_LEVELS, nbackTarget } from './gameInfo.js';

test('GAME_INFO exposes all 6 cognitive games and valid rule generators', () => {
  assert.deepEqual(NBACK_LEVELS, [1, 2, 3, 4, 5, 6]);
  assert.equal(NBACK_DEFAULT_LEVEL, 2);
  assert.equal(nbackTarget(1), '바로 전');
  assert.equal(nbackTarget(3), '3칸 전');

  const expectedGames = ['nback', 'rule', 'stroop', 'rotation', 'hanoi', 'digits'];
  assert.deepEqual(Object.keys(GAME_INFO), expectedGames);

  for (const key of expectedGames) {
    const info = GAME_INFO[key];
    assert.ok(info.title && info.skill && info.summary);
    const rules = key === 'nback' ? info.rules(2) : info.rules();
    assert.ok(Array.isArray(rules) && rules.length >= 4);
  }
  assert.ok(GAME_INFO.nback.rules(1)[0].includes('1.8'));
  assert.ok(GAME_INFO.nback.rules(3)[0].includes('2.2'));
  assert.ok(GAME_INFO.nback.rules(5)[0].includes('2.6'));
});
