import { test, expect } from '@playwright/test';
import { readFileSync } from 'node:fs';

test('a stored upload reports reader failure and can reopen without another upload', async ({ page }) => {
  // Expose the upload controls while exercising real mock-mode storage locally.
  await page.route('**/api/v1/health', async (route) => {
    const response = await route.fetch();
    await route.fulfill({ response, json: { ...(await response.json()), mode: 'rag' } });
  });
  let blockSources = true;
  await page.route(/\/api\/v1\/documents\/[a-f0-9]{64}\/sources$/, (route) => blockSources
    ? route.fulfill({ status: 500, json: { error: { message: 'Không mở được nguồn tài liệu.' } } })
    : route.continue());
  let uploads = 0;
  page.on('request', (request) => {
    if (request.url().endsWith('/api/v1/documents/upload')) uploads += 1;
  });
  const sample = readFileSync(new URL('../../data/hci-reading-sample.pdf', import.meta.url));
  await page.goto('/');
  await expect(page.locator('#ask-button')).toBeEnabled();
  await page.locator('#upload-file').setInputFiles({
    name: 'audit-reader.pdf', mimeType: 'application/pdf',
    buffer: Buffer.concat([sample, Buffer.from('\n% upload reader recovery test\n')]),
  });
  await page.locator('#upload-subject').fill('Môn thử');
  await page.locator('#upload-button').click();
  await expect(page.locator('#global-status')).toContainText('Không mở được nguồn tài liệu.');
  await expect(page.locator('#ask-button')).toBeDisabled();
  blockSources = false;
  await page.locator('#retry-button').click();
  await expect(page.getByTestId('pdf-canvas')).toBeVisible();
  await expect(page.locator('#ask-button')).toBeEnabled();
  await expect(page.locator('#global-status')).toContainText('PDF sẵn sàng để hỏi đáp.');
  expect(uploads).toBe(1);
});
