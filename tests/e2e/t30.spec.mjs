import { test, expect } from '@playwright/test';

test('T30 page navigation survives immediate reload before any debounce fires', async ({ page }) => {
  await page.goto('/');
  await expect(page.locator('#ask-button')).toBeEnabled();
  await page.evaluate(() => {
    const original = window.setTimeout.bind(window);
    window.setTimeout = (callback, delay, ...args) => original(callback, delay === 200 ? 60000 : delay, ...args);
    document.getElementById('next-page').click();
  });
  await page.reload();
  await expect(page.locator('#ask-button')).toBeEnabled();
  await expect(page.getByTestId('page-number')).toHaveText('2');
});

test('T30 repeated quiz retakes wait for loaded questions and persist every attempt once', async ({ page }) => {
  await page.goto('/');
  await expect(page.locator('#ask-button')).toBeEnabled();
  await page.locator('#document-select').selectOption('hci-the-human');
  await expect(page.locator('#ask-button')).toBeEnabled();
  await page.locator('#quiz-topic').selectOption('hci.recall-recognition');
  await page.locator('#quiz-load').click();
  for (let index = 1; index <= 3; index += 1) {
    await expect(page.locator('.quiz-question')).toHaveCount(1);
    await page.locator('.quiz-question input[value="A"]').check();
    await page.locator('#quiz-submit').click();
    await expect(page.getByTestId('quiz-score')).toBeVisible();
    await expect(page.getByTestId('quiz-history-item')).toHaveCount(index);
    if (index < 3) await page.getByRole('button', { name: 'Làm lại quiz này' }).click();
  }
  await page.reload();
  await expect(page.locator('#ask-button')).toBeEnabled();
  await expect(page.getByTestId('quiz-history-item')).toHaveCount(3);
});
