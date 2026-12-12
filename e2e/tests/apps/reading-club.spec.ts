import { test, expect } from '@playwright/test';
import {
  loginViaUI,
  registerUserViaApi,
  resetTestDb,
} from '../../fixtures/auth.fixture';

test.describe('Standalone Reading Club App Spec (app-10)', () => {
  test.beforeEach(() => {
    resetTestDb();
  });

  test('stores all books, chapters, discussions, and embeddings strictly in visitor local PC folder (zero host storage)', async ({
    page,
    request,
  }) => {
    // Provide a faithful in-memory File System Access API implementation for headless Chromium
    // so Playwright exercises the exact window.showDirectoryPicker / FileSystemDirectoryHandle code path.
    await page.addInitScript(() => {
      const rootTree = { kind: 'directory', name: 'VisitorReadingNotes', children: {} };
      (window as unknown as Record<string, unknown>).__VISITOR_LOCAL_FS__ = rootTree;

      function makeFileHandle(node: { kind: string; name: string; content: string }) {
        return {
          kind: 'file',
          name: node.name,
          async getFile() {
            return {
              async text() {
                return node.content || '';
              },
            };
          },
          async createWritable() {
            let buf = '';
            return {
              async write(chunk: string) {
                buf += String(chunk ?? '');
              },
              async close() {
                node.content = buf;
              },
            };
          },
        };
      }

      function makeDirHandle(node: {
        kind: string;
        name: string;
        children: Record<string, any>;
      }): any {
        return {
          kind: 'directory',
          name: node.name,
          async queryPermission() {
            return 'granted';
          },
          async requestPermission() {
            return 'granted';
          },
          async getDirectoryHandle(name: string, opts?: { create?: boolean }) {
            if (!node.children[name]) {
              if (!opts?.create) throw new DOMException('Not found', 'NotFoundError');
              node.children[name] = { kind: 'directory', name, children: {} };
            }
            return makeDirHandle(node.children[name]);
          },
          async getFileHandle(name: string, opts?: { create?: boolean }) {
            if (!node.children[name]) {
              if (!opts?.create) throw new DOMException('Not found', 'NotFoundError');
              node.children[name] = { kind: 'file', name, content: '' };
            }
            return makeFileHandle(node.children[name]);
          },
          async removeEntry(name: string) {
            delete node.children[name];
          },
          async *values() {
            for (const child of Object.values(node.children)) {
              if (child.kind === 'directory') {
                yield makeDirHandle(child);
              } else {
                yield makeFileHandle(child);
              }
            }
          },
        };
      }

      (window as unknown as Record<string, unknown>).showDirectoryPicker = async () =>
        makeDirHandle(rootTree);
    });

    const user = {
      username: 'reading_e2e_user',
      name: '독서클럽유저',
      email: 'reading_e2e@example.com',
      password: 'Password!123',
    };
    await registerUserViaApi(request, user);
    await loginViaUI(page, { username: user.username, password: user.password });

    // Dashboard shows 독서 토론 in 역량강화 (and hides 기타 when no uncategorized services exist)
    await expect(page.getByTestId('service-category-section-역량강화')).toContainText('독서 토론');
    await expect(page.getByTestId('service-category-section-기타')).toHaveCount(0);
    await page.getByTestId('service-icon-app-10').click();
    await expect(page).toHaveURL(/\/apps\/app-10/);
    await expect(page.getByTestId('reading-club-title')).toHaveText('독서 토론');
    await expect(page.getByTestId('reading-local-only-badge')).toContainText('호스트 미저장');

    // 0) Visitor must select their own PC local folder via File Explorer first
    await expect(page.getByTestId('reading-folder-required-card')).toBeVisible();
    await page.getByTestId('reading-pick-client-dir-btn').click();
    await expect(page.getByTestId('reading-client-folder-status')).toContainText(
      'VisitorReadingNotes'
    );

    // 1) Upload a .txt book WITHOUT typing a title -> filename auto-fills title + deterministic TOC split excludes Preface
    const sampleTxt = [
      'Lantern Harbor',
      '',
      'CONTENTS',
      'Preface',
      'Chapter 1: Silver Lighthouse',
      'Chapter 2: Midnight Letter',
      'Chapter 3: Dawn Voyage',
      '',
      '',
      'Preface',
      'This preface must be excluded from discussions.',
      '',
      'Chapter 1: Silver Lighthouse',
      'Elena stood beside the silver lighthouse holding a warm turquoise lantern in the autumn fog.',
      '',
      'Chapter 2: Midnight Letter',
      'Opening the letter at midnight reminded Elena of the silver lighthouse and turquoise lantern.',
      '',
      'Chapter 3: Dawn Voyage',
      'Morning light filled the bay as the boat set sail peacefully.',
    ].join('\n');

    await page.getByTestId('reading-book-author-input').fill('Test Author');
    await page.getByTestId('reading-txt-file-input').setInputFiles({
      name: 'lantern_harbor.txt',
      mimeType: 'text/plain',
      buffer: Buffer.from(sampleTxt, 'utf-8'),
    });
    await expect(page.getByTestId('reading-book-title-input')).toHaveValue('lantern_harbor');
    await page.getByTestId('reading-create-book-btn').click();

    await expect(page.getByTestId('reading-source-mode-badge')).toContainText('목차');
    await expect(page.getByTestId('reading-excluded-sections')).toContainText('Preface');
    await expect(page.getByTestId('reading-open-chapter-modal-btn')).toBeVisible();

    // Verify files were actually written directly into the visitor's local folder handle!
    const createdLocalFiles = await page.evaluate(() => {
      const root = (window as unknown as Record<string, any>).__VISITOR_LOCAL_FS__;
      const bookFolders = Object.keys(root.children);
      const firstBook = root.children[bookFolders[0]];
      return {
        bookFolderCount: bookFolders.length,
        hasBookMeta: Boolean(firstBook?.children?.['book_meta.json']),
        hasDiscussions: Boolean(firstBook?.children?.['discussions.json']),
        chapterFiles: Object.keys(firstBook?.children?.chapters?.children || {}),
      };
    });
    expect(createdLocalFiles.bookFolderCount).toBe(1);
    expect(createdLocalFiles.hasBookMeta).toBe(true);
    expect(createdLocalFiles.hasDiscussions).toBe(true);
    expect(createdLocalFiles.chapterFiles).toEqual(['ch_001.txt', 'ch_002.txt', 'ch_003.txt']);

    // 2) Open Chapter Picker modal & select Chapter 1 -> modal closes and starts discussion with spoiler guard
    await page.getByTestId('reading-open-chapter-modal-btn').click();
    await expect(page.getByTestId('reading-chapter-modal')).toBeVisible();
    await expect(page.getByTestId('reading-chapter-btn-1')).toBeVisible();
    await expect(page.getByTestId('reading-chapter-btn-2')).toBeVisible();
    await expect(page.getByTestId('reading-chapter-btn-3')).toBeVisible();
    await page.getByTestId('reading-chapter-btn-1').click();
    await expect(page.getByTestId('reading-chapter-modal')).toBeHidden();
    await expect(page.getByTestId('reading-active-chapter-title')).toContainText('Silver Lighthouse');
    await expect(page.getByTestId('reading-spoiler-badge')).toContainText('2개 챕터 언급 차단');

    // 3) Send a Korean message in default English mode -> auto-translated to English, AI replies in English
    await page.getByTestId('reading-lens-memorable').click();
    await page
      .getByTestId('reading-message-input')
      .fill('은빛 등대와 청록색 등불의 고요한 분위기가 마음에 깊이 남았어요.');
    await page.getByTestId('reading-send-btn').click();

    await expect(page.locator('[data-testid^="reading-auto-en-"]').first()).toBeVisible({
      timeout: 8000,
    });

    // 4) Click Korean translation button -> caches translation inside visitor's local discussions.json
    const translateBtn = page.locator('[data-testid^="reading-translate-btn-"]').last();
    await translateBtn.click();
    await expect(page.locator('[data-testid^="reading-ko-translation-"]').last()).toBeVisible({
      timeout: 8000,
    });

    // 5) Continue through the remaining 3 core lenses (1 topic at a time) -> wrap-up auto-completes Chapter 1
    for (const reply of [
      'I wondered why Elena kept the lantern lit during the daytime.',
      'I really related to how she held onto memories of her grandfather.',
      'I felt calm and gently nostalgic after reading this chapter.',
    ]) {
      await page.getByTestId('reading-message-input').fill(reply);
      await page.getByTestId('reading-send-btn').click();
      await expect(page.getByTestId('reading-messages-list')).toContainText(reply, {
        timeout: 8000,
      });
      await expect(page.getByTestId('reading-message-input')).toHaveValue('');
    }

    await expect(page.getByTestId('reading-wrapup-bar')).toBeVisible({ timeout: 8000 });
    await page.getByTestId('reading-wrapup-btn').click();
    await expect(page.getByTestId('reading-sidebar-active-status')).toContainText('완료', {
      timeout: 8000,
    });

    // 6) Open Chapter Picker modal -> Ch.1 shows 완료, click Ch.2 -> summary & local excerpt & embedding recalled!
    await page.getByTestId('reading-open-chapter-modal-btn').click();
    await expect(page.getByTestId('reading-chapter-modal')).toBeVisible();
    await expect(page.getByTestId('reading-chapter-btn-1')).toContainText('완료');
    await page.getByTestId('reading-chapter-btn-2').click();
    await expect(page.getByTestId('reading-chapter-modal')).toBeHidden();
    await expect(page.getByTestId('reading-toggle-prev-summaries-btn')).toBeVisible();
    await page.getByTestId('reading-toggle-prev-summaries-btn').click();
    await expect(page.getByTestId('reading-prev-summaries-panel')).toContainText('Ch.1');

    await page
      .getByTestId('reading-message-input')
      .fill('The silver lighthouse and turquoise lantern scene from earlier feels very resonant here.');
    await page.getByTestId('reading-send-btn').click();

    await expect(page.locator('[data-testid^="reading-retrieved-prev-"]').last()).toContainText(
      'Ch.1',
      { timeout: 8000 }
    );
    await expect(page.getByTestId('reading-memory-card-0')).toContainText('Ch.1');
  });
});
