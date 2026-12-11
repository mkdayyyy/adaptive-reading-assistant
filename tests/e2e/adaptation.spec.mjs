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
  await expect(page.locator('#ask-button')).toBeEnabled();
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
  await expect(page.locator('#feedback-status')).toContainText('giới hạn mức hỗ trợ');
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
  await page.locator('#source-list .source-link').first().click();
  await ask(page, 'M1', 'Câu hỏi thử');
  await page.locator('#not-understood').click();
  await expect(page.getByTestId('adaptation-reason')).toContainText('M2');
  await expect(page.getByTestId('adaptation-reason')).not.toContainText('chưa có quiz');
});

test('T23-5a late answer keeps the level it was generated with although the user changed the dropdown', async ({ page }) => {
  await start(page);
  let release;
  const gate = new Promise((resolve) => { release = resolve; });
  let arrived;
  const held = new Promise((resolve) => { arrived = resolve; });
  await page.route('**/api/v1/pilot/**/operations**', async (route) => {
    const response = await route.fetch();
    const body = await response.json();
    if (body.kind === 'question' && body.status === 'completed') { arrived(); await gate; }
    return route.fulfill({ response });
  });
  await page.locator('#level').selectOption('M1');
  await page.locator('#question').fill('Giải thích thích ứng hỗ trợ người học như thế nào?');
  await page.locator('#ask-button').click();
  await held;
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

test('T25 lost operation response resumes after reload with one saved question and replay log', async ({ page }) => {
  await start(page);
  await page.route('**/api/v1/pilot/sessions/*/operations', async (route) => {
    await route.fetch(); // The server receives the operation; its response is lost.
    return route.abort('connectionreset');
  });
  await page.locator('#question').fill('Phản hồi trạng thái là gì?');
  await page.locator('#ask-button').click();
  await expect(page.locator('#global-status')).toContainText('Không kết nối được API');
  await page.unroute('**/api/v1/pilot/sessions/*/operations');
  await page.reload();
  await expect(page.locator('#global-status')).toContainText('Đã khôi phục kết quả');
  await expect(page.locator('#history-list .history-item')).toHaveCount(1);
  const log = await page.evaluate(async () => {
    const user = localStorage.getItem('reading-assistant.participant.v1');
    const saved = JSON.parse(localStorage.getItem('reading-assistant.pilot.v1:' + user));
    return (await (await fetch(`/api/v1/pilot/sessions/${saved.session_id}/logs`, { headers: { 'X-User-ID': user } })).text())
      .trim().split('\n').map((line) => JSON.parse(line));
  });
  expect(log.filter((row) => row.event_type === 'query.completed' && row.record_type === 'event')).toHaveLength(1);
  expect(log.some((row) => row.record_type === 'operation_request' && ['replayed', 'pending'].includes(row.outcome))).toBe(true);
});

test('a clarification prompts a reply without displaying citations or adaptation feedback', async ({ page }) => {
  await start(page);
  await ask(page, 'M1');
  await expect(page.getByTestId('citation-button').first()).toBeVisible();
  await page.route('**/api/v1/pilot/**/operations**', async (route) => {
    const response = await route.fetch();
    const body = await response.json();
    if (body.kind === 'question' && body.status === 'completed' && body.http_status === 201) {
      body.result = { ...body.result, status: 'needs_clarification', citations: [],
        answer: 'Bạn muốn hỏi về đoạn nào?' };
      return route.fulfill({ response, json: body });
    }
    return route.fulfill({ response });
  });
  await ask(page, 'M1', 'Bạn giải thích phần đó giúp mình?');
  await expect(page.getByTestId('answer')).toHaveText('Bạn muốn hỏi về đoạn nào?');
  await expect(page.locator('#citations')).toContainText('Cần làm rõ câu hỏi.');
  await expect(page.getByTestId('citation-button')).toHaveCount(0);
  await expect(page.locator('#feedback-area')).toBeHidden();
});
