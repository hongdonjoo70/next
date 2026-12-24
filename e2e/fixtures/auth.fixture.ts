import fs from 'node:fs';
import path from 'node:path';
import { execFileSync } from 'node:child_process';
import { expect, Page, APIRequestContext } from '@playwright/test';

export const BACKEND_URL = `http://localhost:${process.env.E2E_BACKEND_PORT || '8000'}`;

export function readBackendEnv(): Record<string, string> {
  const envPath = path.resolve(__dirname, '../../backend/.env');
  const result: Record<string, string> = {};
  if (!fs.existsSync(envPath)) {
    return result;
  }
  const content = fs.readFileSync(envPath, 'utf-8');
  for (const line of content.split(/\r?\n/)) {
    const trimmed = line.trim();
    if (!trimmed || trimmed.startsWith('#')) continue;
    const idx = trimmed.indexOf('=');
    if (idx > 0) {
      const key = trimmed.slice(0, idx).trim();
      const val = trimmed.slice(idx + 1).trim();
      result[key] = val;
    }
  }
  return result;
}

export function getAdminCredentials() {
  const env = readBackendEnv();
  return {
    username: process.env.ADMIN_USERNAME || env.ADMIN_USERNAME || 'admin',
    password: process.env.ADMIN_PASSWORD || env.ADMIN_PASSWORD || '',
  };
}

export function resolvePythonExe(): string {
  const backendDir = path.resolve(__dirname, '../../backend');
  const candidates = [
    process.env.E2E_PYTHON,
    path.join(backendDir, '.venv', 'Scripts', 'python.exe'),
    path.resolve(__dirname, '../../.venv/Scripts/python.exe'),
    path.join(backendDir, '.venv', 'bin', 'python'),
    path.resolve(__dirname, '../../.venv/bin/python'),
  ].filter((p): p is string => Boolean(p));
  return (
    candidates.find((p) => fs.existsSync(p)) ||
    (process.platform === 'win32' ? 'python' : 'python3')
  );
}

export function resetTestDb() {
  const backendDir = path.resolve(__dirname, '../../backend');
  const pythonExe = resolvePythonExe();
  const dbPath = path.join(backendDir, 'test_app.db');
  if (!fs.existsSync(dbPath)) return;

  execFileSync(
    pythonExe,
    [
      '-c',
      [
        'import sqlite3, sys, glob, os',
        'conn = sqlite3.connect(sys.argv[1], timeout=15.0)',
        'conn.execute("PRAGMA foreign_keys=ON")',
        'conn.execute("DELETE FROM service_usage_logs")',
        'conn.execute("DELETE FROM user_service_stats")',
        'conn.execute("DELETE FROM user_ai_settings")',
        'conn.execute("DELETE FROM blocked_emails")',
        'conn.execute("DELETE FROM announcements")',
        'conn.execute("DELETE FROM users WHERE role != \'ADMIN\'")',
        'conn.commit()',
        'conn.close()',
        'svc_dir = os.path.join(os.path.dirname(sys.argv[1]), "test_service_dbs")',
        'for sdb in glob.glob(os.path.join(svc_dir, "*.db")):',
        '    sc = sqlite3.connect(sdb, timeout=15.0)',
        '    sc.execute("PRAGMA foreign_keys=ON")',
        '    for (tbl,) in sc.execute("SELECT name FROM sqlite_master WHERE type=\'table\' AND name NOT LIKE \'sqlite_%\'").fetchall():',
        '        sc.execute(f"DELETE FROM \\"{tbl}\\"")',
        '    sc.commit()',
        '    sc.close()',
        'uc_dir = os.path.join(os.path.dirname(sys.argv[1]), "test_user_cache_dbs")',
        'for udb in glob.glob(os.path.join(uc_dir, "*.db")):',
        '    try:',
        '        uc = sqlite3.connect(udb, timeout=15.0)',
        '        for (tbl,) in uc.execute("SELECT name FROM sqlite_master WHERE type=\'table\' AND name NOT LIKE \'sqlite_%\'").fetchall():',
        '            uc.execute(f"DELETE FROM \\"{tbl}\\"")',
        '        uc.commit()',
        '        uc.close()',
        '    except sqlite3.Error:',
        '        pass',
      ].join('\n'),
      dbPath,
    ],
    { cwd: backendDir }
  );
}

export async function registerUserViaApi(
  request: APIRequestContext,
  user: { username: string; name: string; email: string; password: string }
) {
  const res = await request.post(`${BACKEND_URL}/api/auth/register`, {
    data: user,
  });
  if (res.status() !== 201) {
    const body = await res.text();
    throw new Error(`registerUserViaApi failed (${res.status()}): ${body}`);
  }
  return res.json();
}

export async function loginViaUI(
  page: Page,
  creds: { username: string; password: string },
  opts?: { dismissNotice?: boolean }
) {
  await page.goto('/login');
  await expect(page.getByTestId('login-form')).toBeVisible();
  await page.getByTestId('login-username').fill(creds.username);
  await page.getByTestId('login-password').fill(creds.password);
  await page.getByTestId('login-submit').click();
  await expect(page).toHaveURL(/\/(admin)?$/);
  if (opts?.dismissNotice !== false && !page.url().endsWith('/admin')) {
    const closeBtn = page.getByTestId('login-notice-close-btn');
    // Note: locator.isVisible({ timeout }) returns immediately in Playwright; use waitFor() to actually wait.
    try {
      await closeBtn.waitFor({ state: 'visible', timeout: 10000 });
      await closeBtn.click();
      await expect(page.getByTestId('login-notice-modal')).toHaveCount(0);
    } catch {
      // No login notice modal appeared (no active announcements and no restricted apps)
    }
  }
}

export async function registerViaUI(
  page: Page,
  user: {
    username: string;
    name: string;
    email: string;
    password: string;
    passwordConfirm?: string;
    nameEn?: string;
    gender?: 'male' | 'female';
  }
) {
  await page.goto('/register');
  await page.getByTestId('register-username').fill(user.username);
  await page.getByTestId('register-name').fill(user.name);
  await page.getByTestId('register-name-en').fill(user.nameEn || 'Test User');
  await page.getByTestId(`register-gender-${user.gender || 'male'}`).check();
  await page.getByTestId('register-email').fill(user.email);
  await page.getByTestId('register-password').fill(user.password);
  await page
    .getByTestId('register-password-confirm')
    .fill(user.passwordConfirm ?? user.password);
  await page.getByTestId('register-submit').click();
}
