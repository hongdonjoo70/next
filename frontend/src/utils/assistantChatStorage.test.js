import assert from 'node:assert/strict';
import { afterEach, beforeEach, describe, it } from 'node:test';
import {
  clearAssistantChatSessions,
  getLocalDateKey,
  getUtf8ByteLength,
  hasVisitedServiceInSession,
  loadAssistantChatSession,
  markServiceVisitedForSession,
  saveAssistantChatSession,
  trimMessagesToLimit,
} from './assistantChatStorage.js';

class MemoryStorage {
  #values = new Map();

  get length() {
    return this.#values.size;
  }

  getItem(key) {
    return this.#values.get(key) ?? null;
  }

  setItem(key, value) {
    this.#values.set(String(key), String(value));
  }

  removeItem(key) {
    this.#values.delete(key);
  }

  key(index) {
    return [...this.#values.keys()][index] ?? null;
  }
}

describe('assistant chat session storage', () => {
  beforeEach(() => {
    globalThis.sessionStorage = new MemoryStorage();
    globalThis.window = {};
  });

  afterEach(() => {
    delete globalThis.sessionStorage;
    delete globalThis.window;
  });

  it('counts UTF-8 bytes and removes oldest messages to meet limits', () => {
    assert.equal(getUtf8ByteLength('한😄'), 7);

    const result = trimMessagesToLimit(
      [
        { role: 'user', content: 'a'.repeat(200) },
        { role: 'assistant', content: '가'.repeat(100) },
        { role: 'user', content: 'keep' },
      ],
      { maxMessages: 3, maxBytes: 256 }
    );

    assert.deepEqual(result.messages, [{ role: 'user', content: 'keep' }]);
    assert.equal(result.removedCount, 2);
    assert.equal(result.totalBytes, 4);
  });

  it('keeps a single message even when it exceeds the byte limit', () => {
    const result = trimMessagesToLimit(
      [{ role: 'user', content: '가'.repeat(100) }],
      { maxBytes: 256 }
    );

    assert.equal(result.messages.length, 1);
    assert.equal(result.totalBytes, 300);
  });

  it('restores only the matching user and token session for today', () => {
    const messages = [{ role: 'user', content: 'hello' }];
    saveAssistantChatSession('user-1', 'token-1', {
      messages,
      meta: { service: 'assistant' },
    });

    assert.deepEqual(loadAssistantChatSession('user-1', 'token-1'), {
      token: 'token-1',
      dateKey: getLocalDateKey(),
      messages,
      meta: { service: 'assistant' },
      totalBytes: 5,
      maxMessages: 30,
      maxBytes: 16384,
    });
    assert.equal(loadAssistantChatSession('user-1', 'other-token'), null);
    assert.equal(loadAssistantChatSession('other-user', 'token-1'), null);
  });

  it('discards sessions from previous days', () => {
    const yesterday = new Date();
    yesterday.setDate(yesterday.getDate() - 1);
    sessionStorage.setItem(
      'assistant_chat_session_user-1',
      JSON.stringify({
        token: 'token-1',
        dateKey: `${yesterday.getFullYear()}-${String(
          yesterday.getMonth() + 1
        ).padStart(2, '0')}-${String(yesterday.getDate()).padStart(2, '0')}`,
        messages: [{ role: 'user', content: 'old' }],
      })
    );

    assert.equal(loadAssistantChatSession('user-1', 'token-1'), null);
    assert.equal(sessionStorage.getItem('assistant_chat_session_user-1'), null);
  });

  it('clears only chat sessions and keeps service-visit state token-scoped', () => {
    markServiceVisitedForSession('token-1');
    sessionStorage.setItem('assistant_chat_session_user-1', '{}');
    sessionStorage.setItem('other-setting', 'keep');

    assert.equal(hasVisitedServiceInSession('token-1'), true);
    assert.equal(hasVisitedServiceInSession('token-2'), false);

    clearAssistantChatSessions();

    assert.equal(sessionStorage.getItem('assistant_chat_session_user-1'), null);
    assert.equal(sessionStorage.getItem('other-setting'), 'keep');
  });
});
