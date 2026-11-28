import { test, expect } from '@playwright/test';
import { mkdtempSync, readFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { removeDatabase, removeTestDirectory, startServer } from './server-control.mjs';

const bank = JSON.parse(readFileSync(new URL('../../data/quiz-bank.json', import.meta.url), 'utf8'));
const answerKey = new Map(bank.questions.map((question) => [question.id, question.answer]));
const HCI = 'hci-the-human';
const DSA = 'dsa-elementary-sorts';
const SAMPLE = 'hci-reading-sample';

async function openDocument(page, documentId) {
  await page.locator('#document-select').selectOption(documentId);
  await expect(page.locator('#ask-button')).toBeEnabled();
  await expect(page.getByTestId('pdf-canvas')).toBeVisible();
}

async function start(page) {
  await page.goto('/');
  await expect(page.locator('#ask-button')).toBeEnabled();
}

async function loadQuiz(page, topic = '') {
  await expect(page.locator('#quiz-controls')).toBeVisible();
  await page.locator('#quiz-topic').selectOption(topic);
  await page.locator('#quiz-load').click();
  await expect(page.locator('#quiz-form')).toBeVisible();
}

async function answerAll(page, { correct }) {
  for (const fieldset of await page.locator('.quiz-question').all()) {
    const id = await fieldset.getAttribute('data-question-id');
    const options = await fieldset.locator('input[type="radio"]').evaluateAll((inputs) => inputs.map((input) => input.value));
    const choice = correct ? answerKey.get(id) : options.find((option) => option !== answerKey.get(id));
    await fieldset.locator(`input[value="${choice}"]`).check();
  }
}

test('quiz opens and highlights the exact document, page and passage in the PDF viewer', async ({ page, request }) => {
  const errors = [];
  page.on('pageerror', (error) => errors.push(error.message));
  await start(page);
  await openDocument(page, DSA);
  await expect(page.getByTestId('quiz-status')).toContainText('4 câu hỏi');
  await loadQuiz(page);
  await expect(page.locator('.quiz-question')).toHaveCount(4);

  const questions = (await (await request.get(`/api/v1/quizzes?document_id=${DSA}`)).json()).questions;
  const sources = (await (await request.get(`/api/v1/documents/${DSA}/sources`)).json()).sources;
  const question = questions.find((item) => item.id === 'QUIZ-DSA-01');
  const passage = sources.find((source) => source.id === question.source.source_id);
  const pageSources = sources.filter((source) => source.page_number === 3);
  expect(pageSources.length).toBeGreaterThan(4); // page 3 has many passages; only one holds the evidence
  expect(passage.text).toContain('smallest i + 1 elements');

  await page.locator('[data-question-id="QUIZ-DSA-01"] [data-testid="quiz-open-source"]').click();
  await expect(page.getByTestId('page-number')).toHaveText('3');
  const active = page.locator('.source-highlight.active');
  await expect(active.first()).toBeVisible();
  const activeIds = await active.evaluateAll((elements) => [...new Set(elements.map((element) => element.dataset.sourceId))]);
  expect(activeIds).toEqual([passage.id]);
  expect(await active.first().getAttribute('data-page-number')).toBe('3');
  await expect(page.locator(`#source-list [data-source-id="${passage.id}"].active`)).toHaveCount(1);
  // The physical page is shown together with the original slide page.
  await expect(page.locator('[data-question-id="QUIZ-DSA-01"] [data-testid="quiz-open-source"]')).toContainText('trang PDF 3 (trang gốc 21)');

  // Another question on another page moves the viewer and the highlight with it.
  const second = questions.find((item) => item.id === 'QUIZ-DSA-04');
  await page.locator('[data-question-id="QUIZ-DSA-04"] [data-testid="quiz-open-source"]').click();
  await expect(page.getByTestId('page-number')).toHaveText('16');
  await expect(page.locator('.source-highlight.active').first()).toHaveAttribute('data-source-id', second.source.source_id);
  expect(errors).toEqual([]);
});

test('quiz follows the document that is open and a PDF without a quiz never shows another quiz', async ({ page }) => {
  await start(page);
  await openDocument(page, HCI);
  await loadQuiz(page);
  await expect(page.locator('.quiz-question')).toHaveCount(8);
  expect(await page.locator('.quiz-question').evaluateAll((items) => items.every((item) => item.dataset.questionId.startsWith('QUIZ-HCI-')))).toBe(true);

  await openDocument(page, SAMPLE);
  await expect(page.getByTestId('quiz-status')).toContainText('PDF này chưa có quiz');
  await expect(page.locator('#quiz-controls')).toBeHidden();
  await expect(page.locator('#quiz-form')).toBeHidden();
  await expect(page.locator('.quiz-question')).toHaveCount(0);
  await expect(page.locator('#quiz-history')).toBeHidden();
  // The reader and Q&A keep working for that PDF.
  await page.locator('#question').fill('Giải thích khả năng quan sát trạng thái');
  await page.locator('#ask-button').click();
  await expect(page.getByTestId('citation-button')).toHaveAttribute('data-source-id', 's1-visibility');

  await openDocument(page, DSA);
  await loadQuiz(page);
  await expect(page.locator('.quiz-question')).toHaveCount(4);
  expect(await page.locator('.quiz-question').evaluateAll((items) => items.every((item) => item.dataset.questionId.startsWith('QUIZ-DSA-')))).toBe(true);
});

test('submit grades, explains with a source link, saves the attempt and reports server errors', async ({ page }) => {
  await start(page);
  await openDocument(page, HCI);
  await loadQuiz(page, 'hci.recall-recognition');
  await expect(page.locator('.quiz-question')).toHaveCount(1);
  await page.locator('#quiz-submit').click();
  await expect(page.getByTestId('quiz-status')).toContainText('chọn một đáp án');

  await answerAll(page, { correct: false });
  await page.locator('#quiz-submit').click();
  await expect(page.getByTestId('quiz-score')).toContainText('0/1');
  await expect(page.locator('.quiz-answer-result.incorrect')).toHaveCount(1);
  await page.locator('.quiz-answer-result [data-testid="quiz-open-source"]').click();
  await expect(page.getByTestId('page-number')).toHaveText('26');
  await expect(page.locator('.source-highlight.active').first()).toBeVisible();
  await expect(page.getByTestId('quiz-history-item')).toHaveCount(1);

  await page.getByRole('button', { name: 'Làm lại quiz này' }).click();
  await answerAll(page, { correct: true });
  await page.locator('#quiz-submit').click();
  await expect(page.getByTestId('quiz-score')).toContainText('1/1');
  await expect(page.getByTestId('quiz-history-item')).toHaveCount(2);

  await page.getByRole('button', { name: 'Làm lại quiz này' }).click();
  await answerAll(page, { correct: true });
  await page.route('**/api/v1/pilot/sessions/*/operations', (route) => route.request().method() === 'POST'
    ? route.fulfill({ status: 404, contentType: 'application/json', body: JSON.stringify({ error: { code: 'QUIZ_NOT_AVAILABLE', message: 'PDF này chưa có quiz.' } }) })
    : route.continue());
  await page.locator('#quiz-submit').click();
  await expect(page.getByTestId('quiz-status')).toContainText('Chưa nộp được quiz: PDF này chưa có quiz.');
  await expect(page.getByTestId('quiz-history-item')).toHaveCount(2);
});

test('quiz scores stay after the server restarts', async ({ browser }) => {
  const directory = mkdtempSync(join(tmpdir(), 'nhom4-restart-'));
  const databasePath = join(directory, 'app.sqlite');
  let server;
  try {
    server = await startServer({ port: 4174, databasePath });
    let context = await browser.newContext({ baseURL: server.url, viewport: { width: 1440, height: 1000 } });
    let page = await context.newPage();
    await start(page);
    await openDocument(page, DSA);
    await loadQuiz(page);
    await answerAll(page, { correct: true });
    await page.locator('#quiz-submit').click();
    await expect(page.getByTestId('quiz-score')).toContainText('4/4');
    await expect(page.getByTestId('quiz-history-item')).toHaveCount(1);
    const storageState = await context.storageState();
    await context.close();
    await server.stop();

    server = await startServer({ port: 4174, databasePath });
    context = await browser.newContext({ baseURL: server.url, storageState, viewport: { width: 1440, height: 1000 } });
    page = await context.newPage();
    await start(page);
    await openDocument(page, DSA);
    await expect(page.getByTestId('quiz-history-item')).toHaveCount(1);
    await expect(page.getByTestId('quiz-history-item')).toContainText('4/4 · 100%');
    await openDocument(page, HCI);
    await expect(page.getByTestId('quiz-history-item')).toHaveCount(0);
    await context.close();
  } finally {
    await server?.stop();
    removeDatabase(databasePath);
    removeTestDirectory(directory);
  }
});
