import assert from 'node:assert/strict';
import { afterEach, beforeEach, describe, it } from 'node:test';
import {
  DATA_SUBDIRS,
  ensureSubdirectories,
  hasReadWritePermission,
  isDirectoryPickerSupported,
  pickRootDirectory,
} from './dataDirectory.js';

describe('local data directory helpers', () => {
  beforeEach(() => {
    globalThis.window = {};
  });

  afterEach(() => {
    delete globalThis.window;
  });

  it('detects directory picker support and returns the selected handle', async () => {
    const handle = { kind: 'directory' };
    window.showDirectoryPicker = async () => handle;

    assert.equal(isDirectoryPickerSupported(), true);
    assert.equal(await pickRootDirectory(), handle);
  });

  it('treats user cancellation as no selection but propagates unexpected errors', async () => {
    window.showDirectoryPicker = async () => {
      throw new DOMException('cancelled', 'AbortError');
    };
    assert.equal(await pickRootDirectory(), null);

    const failure = new Error('picker failed');
    window.showDirectoryPicker = async () => {
      throw failure;
    };
    await assert.rejects(pickRootDirectory(), failure);
  });

  it('requests permission only when requested and creates every app subdirectory', async () => {
    const calls = [];
    const handle = {
      queryPermission: async () => 'prompt',
      requestPermission: async (options) => {
        calls.push(options.mode);
        return 'granted';
      },
    };
    assert.equal(await hasReadWritePermission(handle), false);
    assert.equal(await hasReadWritePermission(handle, true), true);
    assert.deepEqual(calls, ['readwrite']);

    const created = [];
    await ensureSubdirectories({
      getDirectoryHandle: async (name, options) => {
        created.push([name, options.create]);
      },
    });
    assert.deepEqual(
      created,
      DATA_SUBDIRS.map((name) => [name, true])
    );
  });
});
