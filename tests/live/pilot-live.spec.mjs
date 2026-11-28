import { test, expect } from '@playwright/test';
import { mkdirSync, readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { resolve } from 'node:path';

const evidence = resolve(process.env.T30_LIVE_EVIDENCE || fileURLToPath(new URL('../../docs/t25/evidence/live-browser/', import.meta.url))) + '/';
const bank = JSON.parse(readFileSync(new URL('../../data/quiz-bank.json', import.meta.url), 'utf8'));
const question = 'Theo slide The Human, tri giác thị giác gồm hai giai đoạn nào?';

test('T25 real Gemini: source, quiz, consent M2/M3, reject, hold, baseline and restore', async ({ page }) => {
  mkdirSync(evidence, { recursive: true });
  const errors = [];
  page.on('pageerror', (error) => errors.push(error.message));
  await page.goto('/');
  await expect(page.locator('#ask-button')).toBeEnabled();
  await expect(page.locator('#api-mode')).toContainText('RAG');
  await page.locator('#document-select').selectOption('hci-the-human');
  await expect(page.locator('#ask-button')).toBeEnabled();

  async function ask(level, text = question) {
    await page.locator('#question').fill(text);
    await page.locator('#ask-button').click();
    await expect(page.locator('#ask-button')).toBeEnabled();
    await expect(page.getByTestId('answer-level')).toHaveText(level);
    await expect(page.locator('#global-status.error')).toBeHidden();
  }

  await ask('M1');
  await expect(page.getByTestId('citation-button').first()).toBeVisible();
  await page.getByTestId('citation-button').first().click();
  await expect(page.locator('.source-highlight.active').first()).toBeVisible();
  await page.screenshot({ path: evidence + 'm1-source.png', fullPage: true });

  await page.locator('#quiz-topic').selectOption('hci.recall-recognition');
  await page.locator('#quiz-load').click();
  await expect(page.locator('#quiz-form')).toBeVisible();
  const item = bank.questions.find((q) => q.topic_id === 'hci.recall-recognition');
  const wrong = item.options.find((o) => o.id !== item.answer).id;
  await page.locator(`.quiz-question input[value="${wrong}"]`).check();
  await page.locator('#quiz-submit').click();
  await expect(page.getByTestId('quiz-score')).toContainText('0/1');
  await expect(page.getByTestId('adaptation-prompt')).toBeVisible();
  await expect(page.locator('#level')).toHaveValue('M1');
  await page.getByTestId('confirm-level').click();
  await expect(page.locator('#level')).toHaveValue('M2');
  await ask('M2');
  await page.locator('#not-understood').click();
  await expect(page.getByTestId('adaptation-prompt')).toBeVisible();
  await page.getByTestId('confirm-level').click();
  await expect(page.locator('#level')).toHaveValue('M3');
  await ask('M3');
  await page.locator('#understood').click();
  await expect(page.getByTestId('adaptation-prompt')).toBeVisible();
  await page.getByTestId('dismiss-level').click();
  await expect(page.locator('#level')).toHaveValue('M3');
  await page.getByTestId('level-lock').click();
  await expect(page.getByTestId('level-lock')).toHaveAttribute('aria-pressed', 'true');
  await page.locator('#not-understood').click();
  await expect(page.locator('#not-understood')).toHaveAttribute('aria-pressed', 'true');
  await expect(page.getByTestId('adaptation-prompt')).toBeHidden();

  await page.locator('#experiment-mode').selectOption('baseline_m1');
  await expect(page.locator('#level')).toBeDisabled();
  await ask('M1');
  await expect(page.getByTestId('citation-button').first()).toBeVisible();
  await page.getByTestId('citation-button').first().click();
  await expect(page.locator('.source-highlight.active').first()).toBeVisible();
  await page.locator('#not-understood').click();
  await expect(page.locator('#not-understood')).toHaveAttribute('aria-pressed', 'true');
  await expect(page.getByTestId('adaptation-prompt')).toBeHidden();
  const storedPage = await page.getByTestId('page-number').textContent();
  await expect(page.locator('#session-status')).toContainText(`Trang ${storedPage}`);
  await page.reload();
  await expect(page.locator('#ask-button')).toBeEnabled();
  await expect(page.locator('#document-select')).toHaveValue('hci-the-human');
  await expect(page.getByTestId('page-number')).toHaveText(storedPage);
  await expect(page.locator('#experiment-mode')).toHaveValue('baseline_m1');
  await expect(page.locator('#level')).toBeDisabled();
  await expect(page.locator('#history-list .history-item')).toHaveCount(4);
  await expect(page.getByTestId('quiz-history-item')).toHaveCount(1);
  await page.screenshot({ path: evidence + 'baseline-restored.png', fullPage: true });
  await ask('M1', 'Chỉ dựa vào tài liệu này, hãy đưa kiến trúc và siêu tham số huấn luyện mạng neural phân loại cảm xúc từ EEG.');
  await expect(page.getByTestId('citation-button')).toHaveCount(0);
  await expect(page.locator('.citations-empty')).toBeVisible();

  for (const format of ['csv', 'jsonl']) {
    const downloaded = page.waitForEvent('download');
    await page.locator(`#export-${format}`).click();
    await (await downloaded).saveAs(evidence + `logs.${format}`);
  }
  const rows = readFileSync(evidence + 'logs.jsonl', 'utf8').trim().split('\n').map((line) => JSON.parse(line));
  const answers = rows.filter((row) => row.record_type === 'event' && row.event_type === 'query.completed');
  expect(answers.map((row) => row.answer_level)).toEqual(['M1', 'M2', 'M3', 'M1', 'M1']);
  expect(answers.slice(-2).every((row) => row.experimental_mode === 'baseline_m1')).toBe(true);
  expect(errors).toEqual([]);
});
