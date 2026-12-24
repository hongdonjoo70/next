import test from 'node:test';
import assert from 'node:assert/strict';

import {
  cosineSimilarity,
  listDiaryRecords,
  rankSimilarDiaries,
  removeDiaryFiles,
  saveDiaryFiles,
  splitDiaryParagraphs,
  toDiaryDetail,
  toEntrySummary,
  tryDecryptRecord,
  unlockRecords,
} from './diaryLocalStore.js';

function createMemoryDir(name = 'diary') {
  const dirs = new Map();
  const files = new Map();
  let tick = 1000;
  return {
    kind: 'directory',
    name,
    async *entries() {
      for (const [k, d] of dirs.entries()) yield [k, d];
      for (const [k, f] of files.entries()) yield [k, f];
    },
    async getDirectoryHandle(childName, { create = false } = {}) {
      if (dirs.has(childName)) return dirs.get(childName);
      if (!create) throw new Error('NotFoundError');
      const sub = createMemoryDir(childName);
      dirs.set(childName, sub);
      return sub;
    },
    async getFileHandle(fileName, { create = false } = {}) {
      if (files.has(fileName)) return files.get(fileName);
      if (!create) throw new Error('NotFoundError');
      let buf = new Uint8Array(0);
      let mtime = ++tick;
      const handle = {
        kind: 'file',
        name: fileName,
        async getFile() {
          return {
            lastModified: mtime,
            size: buf.byteLength,
            async text() {
              return new TextDecoder().decode(buf);
            },
            async arrayBuffer() {
              return buf.buffer.slice(buf.byteOffset, buf.byteOffset + buf.byteLength);
            },
          };
        },
        async createWritable() {
          return {
            async write(data) {
              buf = data instanceof Uint8Array ? new Uint8Array(data) : new TextEncoder().encode(String(data));
              mtime = ++tick;
            },
            async close() {},
          };
        },
      };
      files.set(fileName, handle);
      return handle;
    },
    async removeEntry(entryName) {
      dirs.delete(entryName);
      files.delete(entryName);
    },
  };
}

test('splitDiaryParagraphs and cosineSimilarity handle edge cases accurately', () => {
  assert.deepEqual(splitDiaryParagraphs(''), []);
  assert.deepEqual(splitDiaryParagraphs('첫 문단\n\n둘째 문단'), ['첫 문단', '둘째 문단']);
  assert.deepEqual(splitDiaryParagraphs('줄1\n줄2'), ['줄1', '줄2']);

  assert.equal(cosineSimilarity([1, 0], [1, 0]), 1);
  assert.equal(cosineSimilarity([1, 0], [0, 1]), 0);
  assert.equal(cosineSimilarity([0, 0], [1, 0]), 0);
  assert.equal(cosineSimilarity([1], [1, 2]), 0);
});

test('diaryLocalStore saves, lists, decrypts, ranks similar diaries, and removes files', async () => {
  const root = createMemoryDir('diary');
  const pwA = 'secret-a';
  const pwB = 'secret-b';

  await saveDiaryFiles(root, {
    diaryPayload: {
      entry_id: '2026-08-10_aaa',
      entry_date: '2026-08-10',
      weather: '맑음',
      title: '바다 산책',
      content: '부산 해운대 바다를 걸었다.\n\n저녁에 회를 먹었다.',
      image_url: 'data:image/svg+xml;base64,AA==',
    },
    embeddingsPayload: {
      entry_id: '2026-08-10_aaa',
      entry_date: '2026-08-10',
      weather: '맑음',
      embedding_provider: 'openai',
      embedding_model: 'text-embedding-3-small',
      paragraphs: [
        { index: 0, vector: [1, 0, 0] },
        { index: 1, vector: [0, 1, 0] },
      ],
    },
    password: pwA,
  });

  await saveDiaryFiles(root, {
    diaryPayload: {
      entry_id: '2026-08-12_bbb',
      entry_date: '2026-08-12',
      weather: '비',
      title: '다른 암호 일기',
      content: '비 오는 날 도서관에서 책을 읽었다.',
      image_url: 'data:image/svg+xml;base64,BB==',
    },
    embeddingsPayload: {
      entry_id: '2026-08-12_bbb',
      entry_date: '2026-08-12',
      weather: '비',
      paragraphs: [{ index: 0, vector: [0, 0, 1] }],
    },
    password: pwB,
  });

  const records = await listDiaryRecords(root);
  assert.equal(records.length, 2);
  assert.equal(records[0].entry_id, '2026-08-12_bbb'); // newest first

  const { unlocked, hiddenCount } = await unlockRecords(records, pwA);
  assert.equal(unlocked.length, 1);
  assert.equal(hiddenCount, 1);
  assert.equal(await tryDecryptRecord(records[0], ''), null);

  const [rec, dec] = unlocked[0];
  const summary = toEntrySummary(rec, dec);
  assert.equal(summary.title, '바다 산책');
  assert.equal(summary.paragraph_count, 2);
  const detail = toDiaryDetail(rec, dec);
  assert.equal(detail.embedding_dims, 3);
  assert.equal(detail.encrypted_file_path, '2026/08/2026-08-10_aaa.diary.enc');

  const ranked = rankSimilarDiaries({
    queryVectors: [[0.9, 0.1, 0]],
    queryParagraphs: ['해운대 산책'],
    unlocked,
  });
  assert.equal(ranked.length, 1);
  assert.equal(ranked[0].entry_id, '2026-08-10_aaa');
  assert.ok(ranked[0].similarity > 0.9);
  assert.equal(
    rankSimilarDiaries({ queryVectors: [[1, 0, 0]], queryParagraphs: ['q'], unlocked, excludeEntryId: '2026-08-10_aaa' }).length,
    0
  );

  await removeDiaryFiles(rec);
  const remaining = await listDiaryRecords(root);
  assert.equal(remaining.length, 1);
});
