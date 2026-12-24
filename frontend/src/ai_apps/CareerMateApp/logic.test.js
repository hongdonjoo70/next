import test from 'node:test';
import assert from 'node:assert/strict';

import { QUESTIONS, TYPE_ORDER } from './data.js';
import { buildResult, radarShape, scoreAnswers, shareText, whyText } from './logic.js';

test('scoreAnswers computes RIASEC percentages summing to exactly 100 and ranks top types', () => {
  // Give highest scores to 'I' and 'A' questions
  const answers = QUESTIONS.map((q) => (q.type === 'I' ? 5 : q.type === 'A' ? 4 : 2));
  const res = scoreAnswers(answers);

  const totalPct = TYPE_ORDER.reduce((sum, t) => sum + res.pct[t], 0);
  assert.equal(totalPct, 100);
  assert.equal(res.top1, 'I');
  assert.equal(res.top2, 'A');
  assert.ok(res.jobs.length > 0);
  assert.ok(res.jobs[0].match >= res.jobs[res.jobs.length - 1].match);
  assert.ok(res.jobs.every((j) => j.match <= 99));
});

test('buildResult, whyText, radarShape, and shareText stay consistent', () => {
  const res = buildResult({ R: 10, I: 30, A: 25, S: 15, E: 10, C: 10 }, 'IASERC');
  assert.equal(res.top1, 'I');
  assert.equal(res.top2, 'A');

  const topJob = res.jobs[0];
  assert.ok(whyText(res, topJob).includes('%'));

  const shape = radarShape(res.pct);
  assert.equal(shape.size, 320);
  assert.equal(shape.maxV, 30);
  assert.equal(shape.point(0, 100)[0], shape.cx);

  const text = shareText(res);
  assert.match(text, /\[CareerMate\]/);
  assert.match(text, /추천 직업:/);
});
