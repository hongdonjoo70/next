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

const testDbPath = path.resolve(__dirname, '../backend/test_app.db');
const testServiceDbDir = path.resolve(__dirname, '../backend/test_service_dbs');

const backendVenvPython = path.resolve(__dirname, '../backend/.venv/Scripts/python.exe');
const rootVenvPython = path.resolve(__dirname, '../.venv/Scripts/python.exe');
const pythonExe = fs.existsSync(backendVenvPython) ? backendVenvPython : rootVenvPython;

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
      env: {
        ...process.env,
        DATABASE_URL: 'sqlite:///./test_app.db',
        SERVICE_DB_DIR: testServiceDbDir,
        CORS_ORIGINS: FRONTEND_URL,
        OPENAI_MOCK_MODE: 'true',
        // app-03(주식 정보 30초 체크): DART·시세를 부르지 않고 고정 샘플 사용
        EXTERNAL_DATA_MOCK_MODE: 'true',
      },
    },
    {
      command: `node ./node_modules/vite/bin/vite.js --port ${FRONTEND_PORT}`,
      cwd: path.resolve(__dirname, '../frontend'),
      url: FRONTEND_URL,
      reuseExistingServer: false,
      timeout: 30_000,
      env: {
        ...process.env,
        VITE_API_BASE_URL: BACKEND_URL,
      },
    },
  ],
});
