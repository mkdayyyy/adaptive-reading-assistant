import { test, expect } from '@playwright/test';
import { readFileSync } from 'node:fs';

const bank = JSON.parse(readFileSync(new URL('../../data/quiz-bank.json', import.meta.url), 'utf8'));

async function start(page) {
  await page.goto('/');
  await expect(page.locator('#ask-button')).toBeEnabled();
}

async function ask(page, question = 'Giải thích thích ứng hỗ trợ người học như thế nào?') {
  await page.locator('#question').fill(question);
  await page.locator('#ask-button').click();
  await expect(page.locator('#ask-button')).toBeEnabled();
  await expect(page.getByTestId('answer')).not.toBeEmpty();
}

test('T25 baseline enforces M1, saves feedback and restores mode, document, page and history', async ({ page }) => {
  const errors = [];
  page.on('pageerror', (error) => errors.push(error.message));
  await start(page);
  await page.locator('#level').selectOption('M3');
  await page.locator('#experiment-mode').selectOption('baseline_m1');
  await expect(page.locator('#level')).toBeDisabled();
  await expect(page.locator('#level')).toHaveValue('M1');
  await ask(page);
  await expect(page.getByTestId('answer-level')).toHaveText('M1');
  await page.getByTestId('citation-button').click();
  await expect(page.getByTestId('page-number')).toHaveText('2');
  await expect(page.locator('.source-highlight.active')).toBeVisible();
  await page.locator('#not-understood').click();
  await expect(page.locator('#not-understood')).toHaveAttribute('aria-pressed', 'true');
  await expect(page.getByTestId('adaptation-prompt')).toBeHidden();
  await expect(page.locator('#session-status')).toContainText('Trang 2');
  const sid = await page.locator('#session-status').textContent();
  await page.reload();
  await expect(page.locator('#ask-button')).toBeEnabled();
  await expect(page.locator('#experiment-mode')).toHaveValue('baseline_m1');
  await expect(page.locator('#level')).toBeDisabled();
  await expect(page.locator('#session-status')).toHaveText(sid);
  await expect(page.getByTestId('page-number')).toHaveText('2');
  await expect(page.locator('#history-list .history-item')).toHaveCount(1);
  await expect(page.locator('#not-understood')).toHaveAttribute('aria-pressed', 'true');
  const downloadEvent = page.waitForEvent('download');
  await page.locator('#export-jsonl').click();
  const download = await downloadEvent;
  const rows = readFileSync(await download.path(), 'utf8').trim().split('\n').map((line) => JSON.parse(line));
  const query = rows.find((row) => row.record_type === 'event' && row.event_type === 'query.completed');
  expect(query.experimental_mode).toBe('baseline_m1');
  expect(query.answer_level).toBe('M1');
  expect(errors).toEqual([]);
  await page.screenshot({ path: 'tmp/t25-baseline-restored.png', fullPage: true });
});

test('T25 quiz without a preceding question proposes M2 and acceptance controls the next answer', async ({ page }) => {
  await start(page);
  await page.locator('#document-select').selectOption('hci-the-human');
  await expect(page.locator('#ask-button')).toBeEnabled();
  await page.locator('#quiz-topic').selectOption('hci.recall-recognition');
  await page.locator('#quiz-load').click();
  await expect(page.locator('#quiz-form')).toBeVisible();
  const question = bank.questions.find((item) => item.topic_id === 'hci.recall-recognition');
  const wrong = question.options.find((option) => option.id !== question.answer).id;
  await page.locator(`.quiz-question input[value="${wrong}"]`).check();
  await page.locator('#quiz-submit').click();
  await expect(page.getByTestId('quiz-score')).toContainText('0/1');
  await expect(page.getByTestId('adaptation-prompt')).toBeVisible();
  await expect(page.locator('#level')).toHaveValue('M1');
  await page.getByTestId('confirm-level').click();
  await expect(page.locator('#level')).toHaveValue('M2');
  await page.locator('.quiz-answer-result [data-testid="quiz-open-source"]').click();
  await expect(page.getByTestId('page-number')).toHaveText('26');
  await expect(page.locator('.source-highlight.active').first()).toBeVisible();
  await page.locator('#source-list .source-link.active').click();
  await ask(page, 'Giải thích giúp tôi đoạn đã chọn');
  await expect(page.getByTestId('answer-level')).toHaveText('M2');
  await expect(page.getByTestId('citation-button')).toHaveCount(1);
  await page.reload();
  await expect(page.locator('#ask-button')).toBeEnabled();
  await expect(page.locator('#document-select')).toHaveValue('hci-the-human');
  await expect(page.getByTestId('page-number')).toHaveText('26');
  await expect(page.locator('#level')).toHaveValue('M2');
  await expect(page.getByTestId('quiz-history-item')).toHaveCount(1);
  await page.screenshot({ path: 'tmp/t25-adaptive-restored.png', fullPage: true });
});

test('T25 a different participant has separate history and can return to the previous session', async ({ page }) => {
  await start(page);
  const first = await page.locator('#participant-id').inputValue();
  await ask(page);
  await page.locator('#participant-id').fill(`participant-${Date.now()}`);
  await page.locator('#participant-form button').click();
  await expect(page.locator('#ask-button')).toBeEnabled();
  await expect(page.locator('#history-list .history-item')).toHaveCount(0);
  await page.locator('#participant-id').fill(first);
  await page.locator('#participant-form button').click();
  await expect(page.locator('#ask-button')).toBeEnabled();
  await expect(page.locator('#history-list .history-item')).toHaveCount(1);
});

test('T25 losing the refresh after a completed answer still retains the same operation for reload', async ({ page }) => {
  await start(page);
  await page.route(/\/api\/v1\/sessions\/[^/?]+$/, (route) => route.abort('connectionreset'));
  await page.locator('#question').fill('Phản hồi trạng thái là gì?');
  await page.locator('#ask-button').click();
  await expect(page.locator('#global-status')).toContainText('Không kết nối được API');
  await page.unroute(/\/api\/v1\/sessions\/[^/?]+$/);
  await page.reload();
  await expect(page.locator('#global-status')).toContainText('Đã khôi phục kết quả');
  await expect(page.locator('#history-list .history-item')).toHaveCount(1);
});
