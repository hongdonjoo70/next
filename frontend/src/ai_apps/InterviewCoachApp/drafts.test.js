import assert from 'node:assert/strict';
import { afterEach, beforeEach, describe, it } from 'node:test';
import { draftKey, drafts } from './drafts.js';

describe('InterviewCoach drafts storage', () => {
  let prevWindow;
  let backing;

  beforeEach(() => {
    prevWindow = globalThis.window;
    backing = {};
    const sessionStorage = new Proxy(backing, {
      get(target, prop) {
        if (prop === 'getItem') return (k) => (k in target ? target[k] : null);
        if (prop === 'setItem') return (k, v) => { target[k] = String(v); };
        if (prop === 'removeItem') return (k) => { delete target[k]; };
        return target[prop];
      },
    });
    globalThis.window = { sessionStorage };
  });

  afterEach(() => {
    globalThis.window = prevWindow;
  });

  it('stores, trims-to-remove, and clears only matching session drafts', () => {
    const k1 = draftKey('sess-1', 0, 'answer');
    const k2 = draftKey('sess-1', 0, 'followup');
    const other = draftKey('sess-2', 0, 'answer');

    drafts.set(k1, '첫 번째 답변 초안');
    drafts.set(k2, '꼬리질문 초안');
    drafts.set(other, '다른 세션 초안');

    assert.equal(drafts.get(k1), '첫 번째 답변 초안');
    drafts.set(k2, '   ');
    assert.equal(drafts.get(k2), '');

    drafts.clearSession('sess-1');
    assert.equal(drafts.get(k1), '');
    assert.equal(drafts.get(other), '다른 세션 초안');
  });

  it('degrades gracefully when sessionStorage throws', () => {
    globalThis.window = {
      get sessionStorage() {
        throw new Error('blocked');
      },
    };
    assert.equal(drafts.get('any'), '');
    assert.doesNotThrow(() => drafts.set('any', 'value'));
    assert.doesNotThrow(() => drafts.remove('any'));
    assert.doesNotThrow(() => drafts.clearSession('sess-1'));
  });
});
