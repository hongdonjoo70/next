import assert from 'node:assert/strict';
import { afterEach, beforeEach, describe, it } from 'node:test';
import {
  clearStoredToken,
  getStoredToken,
  markPageExit,
  restoreOrClearSessionOnBoot,
  setStoredToken,
} from './authStorage.js';

class MemoryStorage {
  #values = new Map();
  get length() { return this.#values.size; }
  getItem(k) { return this.#values.get(k) ?? null; }
  setItem(k, v) { this.#values.set(String(k), String(v)); }
  removeItem(k) { this.#values.delete(k); }
  key(i) { return Array.from(this.#values.keys())[i] ?? null; }
  clear() { this.#values.clear(); }
}

describe('authStorage session lifecycle', () => {
  let prevLocal;
  let prevSession;
  let prevWindow;
  let prevDoc;
  let prevPerf;

  beforeEach(() => {
    prevLocal = globalThis.localStorage;
    prevSession = globalThis.sessionStorage;
    prevWindow = globalThis.window;
    prevDoc = globalThis.document;
    prevPerf = globalThis.performance;

    globalThis.localStorage = new MemoryStorage();
    globalThis.sessionStorage = new MemoryStorage();
    globalThis.window = { location: { origin: 'http://localhost:5173' }, history: { length: 3 } };
    globalThis.document = { referrer: '' };
    globalThis.performance = { getEntriesByType: () => [{ type: 'navigate' }] };
  });

  afterEach(() => {
    globalThis.localStorage = prevLocal;
    globalThis.sessionStorage = prevSession;
    globalThis.window = prevWindow;
    globalThis.document = prevDoc;
    globalThis.performance = prevPerf;
  });

  it('stores, retrieves, and clears tokens across sessionStorage and localStorage', () => {
    setStoredToken('tok-123');
    assert.equal(getStoredToken(), 'tok-123');
    assert.equal(globalThis.localStorage.getItem('access_token'), 'tok-123');

    clearStoredToken();
    assert.equal(getStoredToken(), null);
    assert.equal(globalThis.localStorage.getItem('access_token'), null);
  });

  it('preserves session on same-page reload after markPageExit', () => {
    setStoredToken('tok-reload');
    markPageExit();
    assert.equal(globalThis.localStorage.getItem('access_token'), null);

    globalThis.performance = { getEntriesByType: () => [{ type: 'reload' }] };
    assert.equal(restoreOrClearSessionOnBoot(), 'tok-reload');
    assert.equal(globalThis.localStorage.getItem('access_token'), 'tok-reload');
  });

  it('auto-logs out on back_forward navigation or external origin referrer', () => {
    setStoredToken('tok-bf');
    markPageExit();
    globalThis.performance = { getEntriesByType: () => [{ type: 'back_forward' }] };
    assert.equal(restoreOrClearSessionOnBoot(), null);
    assert.equal(getStoredToken(), null);

    setStoredToken('tok-ext');
    markPageExit();
    globalThis.performance = { getEntriesByType: () => [{ type: 'navigate' }] };
    globalThis.document = { referrer: 'https://evil.example.com/page' };
    assert.equal(restoreOrClearSessionOnBoot(), null);
    assert.equal(getStoredToken(), null);
  });

  it('auto-logs out when history jumps or grace period expires', () => {
    setStoredToken('tok-hist');
    markPageExit();
    globalThis.window.history.length = 6;
    assert.equal(restoreOrClearSessionOnBoot(), null);

    setStoredToken('tok-fresh-tab');
    globalThis.sessionStorage.clear();
    assert.equal(restoreOrClearSessionOnBoot(), null);
    assert.equal(globalThis.localStorage.getItem('access_token'), null);
  });
});
