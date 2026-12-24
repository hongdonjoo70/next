import test from 'node:test';
import assert from 'node:assert/strict';

import { DROPPED } from './dropped.js';

test('DROPPED sentinel is frozen and carries dropped: true', () => {
  assert.equal(DROPPED.dropped, true);
  assert.equal(Object.isFrozen(DROPPED), true);
});
