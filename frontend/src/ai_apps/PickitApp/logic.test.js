import test from 'node:test';
import assert from 'node:assert/strict';

import {
  ROUND_SIZE,
  TOPIC_KEYS,
  applyPick,
  calcResult,
  newGame,
  roundName,
  undoPick,
} from './logic.js';

test('Pickit tournament plays 31 picks to a champion, supports undo, and calculates results', () => {
  assert.equal(roundName(32), '32강');
  assert.equal(roundName(2), '결승');

  for (const topic of TOPIC_KEYS) {
    let game = newGame(topic);
    assert.equal(game.entrants.length, ROUND_SIZE);

    // Undo on fresh game is a no-op
    assert.equal(undoPick(game), game);

    // Pick once and undo restores exact state
    const afterOne = applyPick(game, 'A');
    assert.equal(afterOne.game.picks.length, 1);
    const undone = undoPick(afterOne.game);
    assert.equal(undone.picks.length, 0);
    assert.equal(undone.matchIndex, 0);

    // Play full 31-match tournament
    let finished = false;
    let steps = 0;
    while (!finished) {
      const step = applyPick(game, steps % 2 === 0 ? 'A' : 'B');
      game = step.game;
      finished = step.finished;
      steps += 1;
      assert.ok(steps <= ROUND_SIZE);
    }
    assert.equal(steps, ROUND_SIZE - 1);
    assert.equal(game.picks.length, ROUND_SIZE - 1);

    const res = calcResult(topic, game);
    assert.ok(res.champion && res.champion.id);
    assert.ok(res.runnerUp && res.runnerUp.id !== res.champion.id);
    assert.equal(res.semi.length, 2);
    assert.ok(Array.isArray(res.taste) && res.taste.length > 0);
    assert.equal(res.topTag, res.taste[0]);
    assert.ok(res.recs.every((r) => r.match <= 99));
  }
});
