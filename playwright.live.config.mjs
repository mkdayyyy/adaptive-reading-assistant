import base from './playwright.config.mjs';
import { defineConfig } from '@playwright/test';

process.env.T25_E2E_MODE = 'rag';
export default defineConfig({ ...base, testDir: './tests/live', timeout: 600_000,
  expect: { timeout: 240_000 }, outputDir: './tmp/playwright-live-results',
});
