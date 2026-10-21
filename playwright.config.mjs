import { defineConfig } from '@playwright/test';
import { existsSync } from 'node:fs';

const installedBrowser = [
  process.env.PLAYWRIGHT_EXECUTABLE_PATH,
  'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',
  'C:/Program Files/Microsoft/Edge/Application/msedge.exe',
  'C:/Program Files/Google/Chrome/Application/chrome.exe',
  '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
  '/usr/bin/google-chrome',
].find((candidate) => candidate && existsSync(candidate));

export default defineConfig({
  testDir: './tests/e2e',
  globalSetup: './tests/e2e/server-setup.mjs',
  fullyParallel: false,
  workers: 1,
  timeout: 30_000,
  expect: { timeout: 10_000 },
  outputDir: './tmp/playwright-results',
  reporter: 'list',
  use: {
    baseURL: 'http://127.0.0.1:4173',
    viewport: { width: 1440, height: 1000 },
    launchOptions: installedBrowser ? { executablePath: installedBrowser } : {},
    screenshot: 'only-on-failure',
    trace: 'retain-on-failure',
  },
});
