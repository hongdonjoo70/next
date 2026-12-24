import { defineConfig, devices } from '@playwright/test';
import path from 'node:path';
import fs from 'node:fs';

// Ensure local E2E health checks and browser requests bypass any host HTTP proxy
delete process.env.http_proxy;
delete process.env.https_proxy;
delete process.env.HTTP_PROXY;
delete process.env.HTTPS_PROXY;
process.env.NO_PROXY = 'localhost,127.0.0.1';
process.env.no_proxy = 'localhost,127.0.0.1';

const BACKEND_PORT = process.env.E2E_BACKEND_PORT || '8000';
const FRONTEND_PORT = process.env.E2E_FRONTEND_PORT || '5173';
const BACKEND_URL = `http://localhost:${BACKEND_PORT}`;
const FRONTEND_URL = `http://localhost:${FRONTEND_PORT}`;

process.env.OPENAI_API_KEY ||= 'sk-pytest-mock-key-123456';
process.env.JWT_SECRET_KEY ||= 'pytest-jwt-secret-key-0123456789abcdef';
process.env.ADMIN_USERNAME ||= 'admin';
process.env.ADMIN_PASSWORD ||= 'PytestAdmin!123';

const testDbPath = path.resolve(__dirname, '../backend/test_app.db');
const testServiceDbDir = path.resolve(__dirname, '../backend/test_service_dbs');
const testUserCacheDbDir = path.resolve(__dirname, '../backend/test_user_cache_dbs');

const pythonCandidates = [
  process.env.E2E_PYTHON,
  path.resolve(__dirname, '../backend/.venv/Scripts/python.exe'),
  path.resolve(__dirname, '../.venv/Scripts/python.exe'),
  path.resolve(__dirname, '../backend/.venv/bin/python'),
  path.resolve(__dirname, '../.venv/bin/python'),
].filter((p): p is string => Boolean(p));
const pythonExe =
  pythonCandidates.find((p) => fs.existsSync(p)) ||
  (process.platform === 'win32' ? 'python' : 'python3');

// Only clean up stale test DBs in the main Playwright process (NOT in worker processes).
// On Linux, unlinking an SQLite file while uvicorn has it open leaves a readonly unlinked fd.
const isPlaywrightWorker =
  process.env.TEST_WORKER_INDEX !== undefined ||
  process.env.TEST_PARALLEL_INDEX !== undefined;

if (!isPlaywrightWorker) {
  for (const suffix of ['', '-journal', '-wal', '-shm']) {
    const target = `${testDbPath}${suffix}`;
    if (fs.existsSync(target)) {
      try {
        fs.unlinkSync(target);
      } catch {
        // ignore if locked
      }
    }
  }

  if (fs.existsSync(testServiceDbDir)) {
    try {
      fs.rmSync(testServiceDbDir, { recursive: true, force: true });
    } catch {
      // ignore if locked
    }
  }

  if (fs.existsSync(testUserCacheDbDir)) {
    try {
      fs.rmSync(testUserCacheDbDir, { recursive: true, force: true });
    } catch {
      // ignore if locked
    }
  }
}

export default defineConfig({
  testDir: './tests',
  fullyParallel: false,
  workers: 1,
  retries: 0,
  timeout: 45_000,
  reporter: [['list']],
  use: {
    baseURL: FRONTEND_URL,
    trace: 'on-first-retry',
  },
  projects: [
    {
      name: 'chromium',
      use: { ...devices['Desktop Chrome'] },
    },
  ],
  webServer: [
    {
      command: `"${pythonExe}" -m uvicorn app.main:app --port ${BACKEND_PORT} --timeout-graceful-shutdown 1`,
      cwd: path.resolve(__dirname, '../backend'),
      url: `${BACKEND_URL}/api/health`,
      reuseExistingServer: false,
      timeout: 30_000,
      stderr: 'pipe',
      env: {
        ...process.env,
        DATABASE_URL: 'sqlite:///./test_app.db',
        SERVICE_DB_DIR: testServiceDbDir,
        USER_CACHE_DB_DIR: testUserCacheDbDir,
        CORS_ORIGINS: FRONTEND_URL,
        OPENAI_MOCK_MODE: 'true',
        // app-03(주식 정보 30초 체크): DART·시세를 부르지 않고 고정 샘플 사용
        EXTERNAL_DATA_MOCK_MODE: 'true',
        // next-buddytrip / next-greenways: 로컬 backend/.env의 실키로 외부 공공데이터 API를 호출하지 않도록 비움 (CI와 동일)
        PUBLIC_DATA_API_KEY: '',
        DATA_GO_KR_API_KEY: '',
        WEATHER_DEFAULT_CITY: '수원',
      },
    },
    {
      command: `node ./node_modules/vite/bin/vite.js --port ${FRONTEND_PORT}`,
      cwd: path.resolve(__dirname, '../frontend'),
      url: FRONTEND_URL,
      reuseExistingServer: false,
      timeout: 30_000,
      stderr: 'pipe',
      env: {
        ...process.env,
        VITE_API_BASE_URL: BACKEND_URL,
      },
    },
  ],
});
