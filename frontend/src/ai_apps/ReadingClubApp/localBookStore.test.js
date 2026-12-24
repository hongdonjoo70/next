import test from 'node:test';
import assert from 'node:assert/strict';

import {
  createBookInLocalDirectory,
  deleteBookFromLocalDirectory,
  extractRelevantExcerptFromText,
  listBooksFromLocalDirectory,
  loadDiscussionsFromLocalDirectory,
  normalizeBookObject,
  readChapterTextFromLocalDirectory,
  saveBookMetaToLocalDirectory,
  saveDiscussionsToLocalDirectory,
} from './localBookStore.js';

function createMemoryDir(name = 'root') {
  const dirs = new Map();
  const files = new Map();
  return {
    kind: 'directory',
    name,
    async *values() {
      for (const d of dirs.values()) yield d;
      for (const f of files.values()) yield f;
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
      let content = '';
      const handle = {
        kind: 'file',
        name: fileName,
        async getFile() {
          return { async text() { return content; } };
        },
        async createWritable() {
          return {
            async write(chunk) { content = String(chunk); },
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

test('localBookStore creates, reads, updates, discusses, and deletes books in memory dir', async () => {
  const root = createMemoryDir('bookclub');
  assert.deepEqual(await listBooksFromLocalDirectory(null), []);

  const book = await createBookInLocalDirectory(root, {
    title: 'The Great: Novel/1',
    author: 'Tester',
    chapters: [
      { chapter_index: 1, title: 'Chapter 1', text: 'First paragraph about ocean.\n\nSecond paragraph about mountain stars.' },
      { chapter_index: 2, title: 'Chapter 2', text: 'Closing thoughts on courage and friendship.' },
    ],
  });
  assert.equal(book.chapter_count, 2);
  assert.ok(!book.folder_name.includes(':'));

  const listed = await listBooksFromLocalDirectory(root);
  assert.equal(listed.length, 1);
  assert.equal(listed[0].book_id, book.book_id);

  const ch1Text = await readChapterTextFromLocalDirectory(root, book.folder_name, 1);
  assert.ok(ch1Text.includes('mountain stars'));
  assert.equal(await readChapterTextFromLocalDirectory(root, book.folder_name, 99), '');

  book.chapters[0].status = 'completed';
  const saved = await saveBookMetaToLocalDirectory(root, book);
  assert.equal(saved.completed_chapters, 1);

  await saveDiscussionsToLocalDirectory(root, book.folder_name, {
    book_id: book.book_id,
    messages: [{ role: 'user', text: 'hello' }],
    memories: [{ summary: 'mem1' }],
    chapter_states: { 1: 'done' },
  });
  const disc = await loadDiscussionsFromLocalDirectory(root, book.folder_name);
  assert.equal(disc.messages.length, 1);
  assert.equal(disc.memories.length, 1);

  await deleteBookFromLocalDirectory(root, book.folder_name);
  assert.deepEqual(await listBooksFromLocalDirectory(root), []);
});

test('extractRelevantExcerptFromText ranks matching paragraphs and handles empty inputs', () => {
  const text = 'Alpha beta gamma intro.\n\nQuantum mechanics explains electron spin.\n\nUnrelated cooking recipe.';
  const hit = extractRelevantExcerptFromText(text, 'electron quantum spin');
  assert.ok(hit.excerpt.includes('Quantum mechanics'));
  assert.equal(hit.matched_tokens, 3);

  assert.deepEqual(extractRelevantExcerptFromText('', 'query'), { excerpt: '', matched_tokens: 0 });
  assert.deepEqual(extractRelevantExcerptFromText(text, 'zzz_nomatch'), { excerpt: '', matched_tokens: 0 });

  const norm = normalizeBookObject({ title: '' }, 'f1', 2);
  assert.equal(norm.title, 'Untitled Book');
  assert.equal(norm.discussion_memory_count, 2);
});
