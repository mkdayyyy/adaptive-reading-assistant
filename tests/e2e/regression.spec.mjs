import { test, expect } from '@playwright/test';
import { readFileSync } from 'node:fs';

// T26 gap-filling regression cases. Flow matrix and IDs: docs/T26-browser-regression.md.
// Tags in titles: [BLOCKING] = critical path, [MOCK] = verified against mock data only.
const metadata = JSON.parse(readFileSync(new URL('../../data/source-metadata.json', import.meta.url), 'utf8'));
const SAMPLE = 'hci-reading-sample'; // 2 pages
const DSA = 'dsa-elementary-sorts'; // 16 pages
const HCI = 'hci-the-human'; // 40 pages
const PREFS_KEY = 'reading-assistant.level-prefs.v1';

async function ready(page) {
  await page.goto('/');
  await expect(page.locator('#ask-button')).toBeEnabled();
  await expect(page.getByTestId('pdf-canvas')).toBeVisible();
}

async function selectDocument(page, id) {
  await page.locator('#document-select').selectOption(id);
  await expect(page.locator('#ask-button')).toBeEnabled();
  await expect(page.getByTestId('pdf-canvas')).toBeVisible();
}

const canvasWidth = (page) => page.getByTestId('pdf-canvas').evaluate((canvas) => canvas.getBoundingClientRect().width);

test('R1-1 [BLOCKING] PDF renders a non-blank canvas and a text layer with selectable text', async ({ page }) => {
  const errors = [];
  page.on('pageerror', (error) => errors.push(error.message));
  await ready(page);
  const ink = await page.getByTestId('pdf-canvas').evaluate((canvas) => {
    const data = canvas.getContext('2d').getImageData(0, 0, canvas.width, canvas.height).data;
    let dark = 0;
    for (let i = 0; i < data.length; i += 4) if (data[i] < 128 && data[i + 3] > 0) dark += 1;
    return dark;
  });
  expect(ink, 'canvas must contain rendered glyphs').toBeGreaterThan(200);
  await expect.poll(() => page.locator('#text-layer span').count()).toBeGreaterThan(0);
  await expect(page.getByTestId('text-layer')).toContainText('Visibility');
  expect(errors).toEqual([]);
});

test('R1-2 [BLOCKING] page navigation is bounded and updates the page readout', async ({ page }) => {
  await ready(page);
  await expect(page.locator('#page-total')).toHaveText('2');
  await expect(page.locator('#previous-page')).toBeDisabled();
  await page.locator('#next-page').click();
  await expect(page.getByTestId('page-number')).toHaveText('2');
  await expect(page.locator('#next-page')).toBeDisabled();
  await expect(page.locator('#previous-page')).toBeEnabled();
  await page.locator('#previous-page').click();
  await expect(page.getByTestId('page-number')).toHaveText('1');
});

test('R1-3 [BLOCKING] switching document resets to page 1 with the new page count and PDF', async ({ page }) => {
  await ready(page);
  await page.locator('#next-page').click();
  await expect(page.getByTestId('page-number')).toHaveText('2');
  await selectDocument(page, DSA);
  await expect(page.getByTestId('page-number')).toHaveText('1');
  await expect(page.locator('#page-total')).toHaveText('16');
  await expect(page.locator('#open-pdf')).toHaveAttribute('href', /dsa-elementary-sorts\.pdf/);
  await selectDocument(page, HCI);
  await expect(page.locator('#page-total')).toHaveText('40');
  await expect(page.locator('#open-pdf')).toHaveAttribute('href', /the-human\.pdf/);
});

test('R3-1 [BLOCKING] zoom out / in respect limits and fit page restores 100%', async ({ page }) => {
  await ready(page);
  const base = await canvasWidth(page);
  await page.locator('#zoom-out').click();
  await expect(page.locator('#zoom-value')).toHaveText('75%');
  await expect(page.locator('#zoom-out')).toBeDisabled();
  await expect.poll(() => canvasWidth(page)).toBeLessThan(base * 0.8);
  for (let i = 0; i < 6; i += 1) if (await page.locator('#zoom-in').isEnabled()) await page.locator('#zoom-in').click();
  await expect(page.locator('#zoom-value')).toHaveText('200%');
  await expect(page.locator('#zoom-in')).toBeDisabled();
  await page.locator('#fit-page').click();
  await expect(page.locator('#zoom-value')).toHaveText('100%');
  await expect.poll(() => canvasWidth(page)).toBeCloseTo(base, -1);
});

test('R3-2 [BLOCKING] mobile viewport has no horizontal overflow and the text layer matches the canvas', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await ready(page);
  await expect.poll(() => page.locator('#text-layer span').count()).toBeGreaterThan(0);
  const boxes = await page.evaluate(() => {
    const c = document.getElementById('pdf-canvas').getBoundingClientRect();
    const t = document.getElementById('text-layer').getBoundingClientRect();
    return { dw: Math.abs(c.width - t.width), dh: Math.abs(c.height - t.height), overflow: document.documentElement.scrollWidth - window.innerWidth };
  });
  expect(boxes.dw).toBeLessThan(2);
  expect(boxes.dh).toBeLessThan(2);
  expect(boxes.overflow).toBeLessThanOrEqual(0);
});

test('R2-1 [BLOCKING] a citation from another page returns to its page and marks one active source', async ({ page }) => {
  const source = metadata.sources.find((item) => item.id === 's4-adaptation');
  await ready(page);
  await page.locator('#question').fill('Giải thích thích ứng hỗ trợ người học như thế nào?');
  await page.locator('#ask-button').click();
  const citation = page.getByTestId('citation-button');
  await expect(citation).toHaveAttribute('data-source-id', source.id);
  await page.locator(source.page_number === 1 ? '#next-page' : '#previous-page').click();
  await expect(page.getByTestId('page-number')).not.toHaveText(String(source.page_number));
  await citation.click();
  await expect(page.getByTestId('page-number')).toHaveText(String(source.page_number));
  const ids = await page.locator('.source-highlight.active').evaluateAll((els) => [...new Set(els.map((el) => el.dataset.sourceId))]);
  expect(ids).toEqual([source.id]);
});
test('R2-2 [MOCK] an unsupported question shows the no-evidence message and clears old source highlights', async ({ page }) => {
  await ready(page);
  await page.locator('#question').fill('Thủ đô nước Pháp ở đâu?');
  await page.locator('#ask-button').click();
  await expect(page.getByTestId('answer')).toContainText('chưa có đủ bằng chứng');
  await expect(page.getByTestId('citation-button')).toHaveCount(0);
  await expect(page.locator('.source-highlight.active')).toHaveCount(0);
});

test('R4-1 [BLOCKING] quiz can be loaded by topic and score history survives a page reload', async ({ page }) => {
  await ready(page);
  await selectDocument(page, HCI);
  await page.locator('#quiz-topic').selectOption('hci.recall-recognition');
  await page.locator('#quiz-load').click();
  await expect(page.locator('.quiz-question')).toHaveCount(1);
  const before = await page.getByTestId('quiz-history-item').count(); // the e2e DB is shared by all specs
  const fieldset = page.locator('.quiz-question').first();
  await fieldset.locator('input[type="radio"]').first().check();
  await page.locator('#quiz-submit').click();
  await expect(page.getByTestId('quiz-score')).toBeVisible();
  await expect(page.getByTestId('quiz-history-item')).toHaveCount(before + 1);
  const score = await page.getByTestId('quiz-history-item').first().textContent();
  await page.reload();
  await expect(page.locator('#ask-button')).toBeEnabled();
  await selectDocument(page, HCI);
  await expect(page.getByTestId('quiz-history-item')).toHaveCount(before + 1);
  await expect(page.getByTestId('quiz-history-item').first()).toHaveText(score);
});

test('R5-1 [BLOCKING] chosen level and "Giữ mức" are restored after reload', async ({ page }) => {
  await page.goto('/');
  await page.evaluate((key) => localStorage.removeItem(key), PREFS_KEY);
  await page.reload();
  await expect(page.locator('#ask-button')).toBeEnabled();
  await page.locator('#level').selectOption('M3');
  await page.getByTestId('level-lock').click();
  await page.reload();
  await expect(page.locator('#ask-button')).toBeEnabled();
  await expect(page.locator('#level')).toHaveValue('M3');
  await expect(page.getByTestId('level-lock')).toHaveAttribute('aria-pressed', 'true');
  await page.getByTestId('level-lock').click();
  await page.reload();
  await expect(page.locator('#ask-button')).toBeEnabled();
  await expect(page.getByTestId('level-lock')).toHaveAttribute('aria-pressed', 'false');
  await page.evaluate((key) => localStorage.removeItem(key), PREFS_KEY);
});

test('R6-1 [BLOCKING] the level never changes without confirmation, even after feedback and reload', async ({ page }) => {
  await page.goto('/');
  await page.evaluate((key) => localStorage.removeItem(key), PREFS_KEY);
  await page.reload();
  await expect(page.locator('#ask-button')).toBeEnabled();
  await page.locator('#level').selectOption('M1');
  await page.locator('#question').fill('Giải thích thích ứng hỗ trợ người học như thế nào?');
  await page.locator('#ask-button').click();
  await expect(page.getByTestId('answer-level')).toHaveText('M1');
  await page.locator('#not-understood').click();
  await expect(page.getByTestId('adaptation-prompt')).toBeVisible();
  await expect(page.locator('#level')).toHaveValue('M1');
  await page.reload();
  await expect(page.locator('#ask-button')).toBeEnabled();
  await expect(page.locator('#level')).toHaveValue('M1');
  // T25 persists a pending proposal with the session; restoring it must not apply it.
  await expect(page.getByTestId('adaptation-prompt')).toBeVisible();
  await expect(page.getByTestId('answer-level')).toHaveText('M1');
  await page.getByTestId('dismiss-level').click();
  await expect(page.getByTestId('adaptation-prompt')).toBeHidden();
  await expect(page.locator('#level')).toHaveValue('M1');
  await page.evaluate((key) => localStorage.removeItem(key), PREFS_KEY);
});

test('R7-1 [MOCK] while an answer is pending the ask button is locked and the late answer keeps its own level', async ({ page }) => {
  await page.goto('/');
  await expect(page.locator('#ask-button')).toBeEnabled();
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
  await page.locator('#question').fill('Khả năng quan sát trạng thái hệ thống là gì?');
  await page.locator('#ask-button').click();
  await held;
  await expect(page.locator('#ask-button')).toBeDisabled(); // a second overlapping question cannot be sent
  await page.locator('#level').selectOption('M3');
  release();
  await expect(page.getByTestId('answer-level')).toHaveText('M1');
  await expect(page.locator('#answer-question')).toContainText('quan sát trạng thái');
  await expect(page.locator('#ask-button')).toBeEnabled();
});
