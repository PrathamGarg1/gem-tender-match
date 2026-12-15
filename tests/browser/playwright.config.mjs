import { defineConfig } from '@playwright/test';
import { fileURLToPath } from 'node:url';

const root = fileURLToPath(new URL('../../', import.meta.url));
const port = '8127';
const baseURL = 'http://127.0.0.1:' + port;
export default defineConfig({
  testDir: '.',
  testMatch: '*.spec.mjs',
  timeout: 90000,
  expect: { timeout: 10000 },
  workers: 1,
  retries: 0,
  reporter: 'line',
  outputDir: root + '.local/browser-results',
  use: {
    baseURL,
    browserName: 'chromium',
    launchOptions: { executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE || undefined },
    viewport: { width: 390, height: 844 },
    locale: 'en-IN',
    timezoneId: 'Asia/Kolkata',
    screenshot: 'only-on-failure',
    reducedMotion: 'reduce',
  },
  webServer: {
    cwd: root,
    // Keep sanitized server errors visible when a publication or job fails.
    stdout: 'pipe',
    command: 'bash scripts/local/run_local.sh',
    env: {
      API_PORT: port,
      API_HOST: '127.0.0.1',
      GEM_PORT: '8191',
      SELLER_PREVIEW: '1',
      PLAYWRIGHT_FIXTURES: '1',
      LOG_LEVEL: 'WARNING',
      DEMO_PER_FAMILY: '9',
      CI: '1',
      EXPO_NO_TELEMETRY: '1',
      AI_PROVIDER: 'disabled',
      PUSH_PROVIDER: 'disabled',
      GEM_BIDPLUS_RPS: '50',
      GEM_HOST_RPS: '50',
      WORKER_POLL_INTERVAL_S: '0.15',
    },
    url: baseURL + '/v1/health/live',
    timeout: 180000,
    reuseExistingServer: false,
    gracefulShutdown: { signal: 'SIGTERM', timeout: 6000 },
  },
});
