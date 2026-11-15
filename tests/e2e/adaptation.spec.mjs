import { test, expect } from '@playwright/test';

const SAMPLE = 'hci-reading-sample';
const HCI = 'hci-the-human';

async function start(page, documentId = SAMPLE) {
  await page.addInitScript(() => localStorage.removeItem('reading-assistant.level-prefs.v1'));
  await page.goto('/');
  await expect(page.locator('#ask-button')).toBeEnabled();
  if (documentId !== SAMPLE) {
    await page.locator('#document-select').selectOption(documentId);
    await expect(page.locator('#ask-button')).toBeEnabled();
  }
}

async function ask(page, level, question = 'Giải thích thích ứng hỗ trợ người học như thế nào?') {
  await page.locator('#level').selectOption(level);
  await page.locator('#question').fill(question);
  await page.locator('#ask-button').click();
  await expect(page.getByTestId('answer-level')).toHaveText(level);
}

test('T23-1 choose M1/M2/M3: answer carries the chosen level and description follows', async ({ page }) => {
  await start(page);
  for (const [level, text] of [['M1', 'Ngắn gọn'], ['M2', 'diễn giải'], ['M3', 'từng bước']]) {
    await page.locator('#level').selectOption(level);
    await expect(page.locator('#level-description')).toContainText(text);
    await ask(page, level);
    await expect(page.getByTestId('answer')).not.toBeEmpty();
  }
});

test('T23-2 lock / unlock level suppresses and restores recommendations and is persisted', async ({ page }) => {
  await start(page);
  await page.locator('#level').selectOption('M2');
  await page.getByTestId('level-lock').click();
  await expect(page.getByTestId('level-lock')).toHaveAttribute('aria-pressed', 'true');
  await ask(page, 'M2');
  await page.locator('#not-understood').click();
  await expect(page.locator('#feedback-status')).toContainText('đang giữ mức M2');
  await expect(page.getByTestId('adaptation-prompt')).toBeHidden();
  await expect(page.locator('#level')).toHaveValue('M2');

  // The preference is persisted.
  const stored = await page.evaluate(() => localStorage.getItem('reading-assistant.level-prefs.v1'));
  expect(JSON.parse(stored)).toEqual({ level: 'M2', locked: true });

  await page.getByTestId('level-lock').click();
  await expect(page.getByTestId('level-lock')).toHaveAttribute('aria-pressed', 'false');
  await ask(page, 'M2');
  await page.locator('#not-understood').click();
  await expect(page.getByTestId('adaptation-prompt')).toBeVisible();
});

test('T23-3a recommendation shows a reason and leaves the selected level unchanged until accepted', async ({ page }) => {
  await start(page);
  await ask(page, 'M1');
  await page.locator('#not-understood').click();
  await expect(page.getByTestId('adaptation-prompt')).toBeVisible();
  await expect(page.getByTestId('adaptation-reason')).toContainText('chưa hiểu');
  await expect(page.getByTestId('adaptation-reason')).toContainText('M2');
  // HCI principle: nothing changed yet.
  await expect(page.locator('#level')).toHaveValue('M1');
  await expect(page.getByTestId('answer-level')).toHaveText('M1');
  await page.getByTestId('confirm-level').click();
  await expect(page.locator('#level')).toHaveValue('M2');
  await expect(page.getByTestId('adaptation-prompt')).toBeHidden();
  // The answer already on screen keeps its own level.
  await expect(page.getByTestId('answer-level')).toHaveText('M1');
  await expect(page.getByTestId('answer-level-note')).toContainText('mức M1');
});

test('T23-3b rejecting a recommendation keeps the level and hides the proposal', async ({ page }) => {
  await start(page);
  await ask(page, 'M1');
  await page.locator('#not-understood').click();
  await page.getByTestId('dismiss-level').click();
  await expect(page.getByTestId('adaptation-prompt')).toBeHidden();
  await expect(page.locator('#level')).toHaveValue('M1');
  await expect(page.locator('#feedback-status')).toContainText('Đã giữ nguyên mức M1');
});

test('T23-3c understood at M3 proposes a shorter level; M1 + understood proposes nothing', async ({ page }) => {
  await start(page);
  await ask(page, 'M3');
  await page.locator('#understood').click();
  await expect(page.getByTestId('adaptation-reason')).toContainText('M2');
  await ask(page, 'M1');
  await page.locator('#understood').click();
  await expect(page.getByTestId('adaptation-prompt')).toBeHidden();
  await expect(page.locator('#feedback-status')).toContainText('ngắn gọn nhất');
});

test('T23-4 document without quiz still adapts and says so in the reason', async ({ page }) => {
  await start(page);
  await expect(page.getByTestId('quiz-status')).toContainText('chưa có quiz');
  await ask(page, 'M1');
  await page.locator('#not-understood').click();
  await expect(page.getByTestId('adaptation-reason')).toContainText('chưa có quiz');
});

test('T23-4b document with quiz does not mention a missing quiz', async ({ page }) => {
  await start(page, HCI);
  await expect(page.locator('#quiz-controls')).toBeVisible();
  // The mock answers only cover the sample document, so stub an answered response for this one.
  await page.route('**/api/v1/questions', (route) => route.request().method() === 'POST'
    ? route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({
      id: 'stub-q1', document_id: HCI, question: 'Câu hỏi thử', level: 'M1', mode: 'mock', status: 'answered',
      answer: 'Câu trả lời thử.', citations: [], created_at: new Date().toISOString(),
    }) })
    : route.continue());
  await page.route('**/api/v1/questions/stub-q1/feedback', (route) => route.fulfill({
    status: 200, contentType: 'application/json',
    body: JSON.stringify({ question_id: 'stub-q1', understood: false, current_level: 'M1', suggested_level: 'M2', requires_confirmation: true }),
  }));
  await ask(page, 'M1', 'Câu hỏi thử');
  await page.locator('#not-understood').click();
  await expect(page.getByTestId('adaptation-reason')).toContainText('M2');
  await expect(page.getByTestId('adaptation-reason')).not.toContainText('chưa có quiz');
});

test('T23-5a late answer keeps the level it was generated with although the user changed the dropdown', async ({ page }) => {
  await start(page);
  let release;
  const gate = new Promise((resolve) => { release = resolve; });
  await page.route('**/api/v1/questions', async (route) => {
    if (route.request().method() !== 'POST') return route.continue();
    await gate;
    return route.continue();
  });
  await page.locator('#level').selectOption('M1');
  await page.locator('#question').fill('Giải thích thích ứng hỗ trợ người học như thế nào?');
  await page.locator('#ask-button').click();
  // While waiting, the user picks another level.
  await page.locator('#level').selectOption('M3');
  release();
  await expect(page.getByTestId('answer-level')).toHaveText('M1');
  await expect(page.locator('#level')).toHaveValue('M3');
  await expect(page.getByTestId('answer-level-note')).toContainText('mức M1');
  await expect(page.getByTestId('answer-level-note')).toContainText('M3');
  // Changing the dropdown back removes the note.
  await page.locator('#level').selectOption('M1');
  await expect(page.getByTestId('answer-level-note')).toBeHidden();
});

test('T23-5b late feedback response for an older answer does not touch the newer answer', async ({ page }) => {
  await start(page);
  await ask(page, 'M1');
  let release;
  const gate = new Promise((resolve) => { release = resolve; });
  await page.route('**/api/v1/questions/*/feedback', async (route) => { await gate; return route.continue(); });
  await page.locator('#not-understood').click();
  // Open an older item from history is not possible with one answer, so ask a new one at M3.
  await ask(page, 'M3', 'Tại sao người dùng cần quyền kiểm soát?');
  release();
  await page.waitForTimeout(500);
  await expect(page.getByTestId('adaptation-prompt')).toBeHidden();
  await expect(page.getByTestId('answer-level')).toHaveText('M3');
  await expect(page.locator('#level')).toHaveValue('M3');
});
