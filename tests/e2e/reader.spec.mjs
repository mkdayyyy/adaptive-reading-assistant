import { test, expect } from '@playwright/test';
import { readFileSync } from 'node:fs';

const metadata = JSON.parse(readFileSync(new URL('../../data/source-metadata.json', import.meta.url), 'utf8'));

async function ready(page) {
  await page.goto('/');
  await expect(page.locator('#ask-button')).toBeEnabled();
  await expect(page.getByTestId('pdf-canvas')).toBeVisible();
}

async function expectGeometry(page, source) {
  const overlay = page.locator(`.source-highlight[data-source-id="${source.id}"]`);
  await expect(overlay).toBeVisible();
  await expect(overlay).toHaveAttribute('data-page-number', String(source.page_number));
  const geometry = await overlay.evaluate((el) => {
    const canvas = document.getElementById('pdf-canvas').getBoundingClientRect();
    const box = el.getBoundingClientRect();
    return { x: box.x - canvas.x, y: box.y - canvas.y, width: box.width, height: box.height, canvasWidth: canvas.width };
  });
  const pageSize = metadata.pages.find((item) => item.page_number === source.page_number);
  const scale = geometry.canvasWidth / pageSize.width;
  for (const [field, value] of Object.entries(source.bbox)) {
    expect(Math.abs(geometry[field] - value * scale), `${source.id} ${field} must follow PDF viewport`).toBeLessThan(1);
  }
}

test('all four citations open the correct actual PDF page and scale their source box', async ({ page }) => {
  const errors = [];
  page.on('pageerror', (error) => errors.push(error.message));
  await ready(page);
  for (const source of metadata.sources) {
    await page.locator(`#source-list [data-source-id="${source.id}"]`).click();
    await page.locator('#question').fill('Giải thích đoạn đã chọn giúp tôi');
    const responsePromise = page.waitForResponse((response) => response.url().endsWith('/api/v1/questions') && response.request().method() === 'POST');
    await page.locator('#ask-button').click();
    const response = await responsePromise;
    expect(response.status()).toBe(201);
    const body = await response.json();
    expect(body.citations).toEqual([source]);
    await expect(page.getByTestId('answer')).not.toBeEmpty();
    // Navigate away, then use the returned citation to recover the source page.
    await page.locator(source.page_number === 1 ? '#next-page' : '#previous-page').click();
    await page.locator(`.citation-button[data-source-id="${source.id}"]`).click();
    await expect(page.getByTestId('page-number')).toHaveText(String(source.page_number));
    await expectGeometry(page, source);
    const initialWidth = await page.getByTestId('pdf-canvas').evaluate((canvas) => canvas.getBoundingClientRect().width);
    await page.locator('#zoom-in').click();
    await expect(page.locator('#zoom-value')).toHaveText('125%');
    await expect.poll(() => page.getByTestId('pdf-canvas').evaluate((canvas) => canvas.getBoundingClientRect().width)).toBeGreaterThan(initialWidth * 1.2);
    await expectGeometry(page, source);
    await page.locator('#fit-page').click();
    await expect(page.locator('#zoom-value')).toHaveText('100%');
  }
  expect(errors).toEqual([]);
  await page.screenshot({ path: 'tmp/reader-desktop.png', fullPage: true });
});

test('feedback requires confirmation, unsupported questions have no citations, history persists on reload', async ({ page }) => {
  await ready(page);
  await page.locator('#question').fill('Giải thích thích ứng hoạt động thế nào?');
  await page.locator('#ask-button').click();
  await expect(page.getByTestId('citation-button')).toHaveAttribute('data-source-id', 's4-adaptation');
  await page.locator('#not-understood').click();
  await expect(page.locator('#adaptation-prompt')).toBeVisible();
  await expect(page.locator('#level')).toHaveValue('M1');
  await page.locator('#confirm-level').click();
  await expect(page.locator('#level')).toHaveValue('M2');
  await page.locator('#question').fill('Thủ đô nước Pháp ở đâu?');
  await page.locator('#ask-button').click();
  await expect(page.getByTestId('answer')).toContainText('chưa có đủ bằng chứng');
  await expect(page.getByTestId('citation-button')).toHaveCount(0);
  await page.reload();
  await expect(page.locator('#ask-button')).toBeEnabled();
  await expect(page.locator('#history-list')).toContainText('Thủ đô nước Pháp ở đâu?');
});

test('quiz is filtered by study context, graded from the answer key, saved, and leaves Q&A available', async ({ page }) => {
  await ready(page);
  await expect(page.locator('#quiz-status')).toContainText('Chưa có quiz phù hợp');
  await expect(page.locator('#ask-button')).toBeEnabled();
  await expect(page.locator('#level')).toBeEnabled();

  await page.locator('#quiz-document').selectOption('hci-the-human');
  await page.locator('#quiz-topic').selectOption('hci.visual-input-transduction');
  await page.locator('#quiz-load').click();
  await expect(page.locator('#quiz-list')).toContainText('chuỗi nào diễn tả đúng việc mắt tiếp nhận thông tin thị giác');

  await page.locator('input[name="answer-QUIZ-HCI-01"][value="A"]').check();
  await page.locator('#quiz-submit').click();
  await expect(page.locator('#quiz-result')).toContainText('Kết quả: 1/1 câu đúng');
  await expect(page.locator('#quiz-result')).toContainText('Đáp án đúng: A');
  await expect(page.locator('#quiz-result')).toContainText('ánh sáng phản xạ');

  await page.reload();
  await expect(page.locator('#ask-button')).toBeEnabled();
  await page.locator('#quiz-document').selectOption('hci-the-human');
  await expect(page.locator('#quiz-history')).toContainText('1/1');
  await page.locator('#level').selectOption('M3');
  await page.locator('#question').fill('Giải thích thích ứng hoạt động thế nào?');
  await page.locator('#ask-button').click();
  await expect(page.getByTestId('answer')).not.toBeEmpty();
});

test('selecting a library PDF replaces the current reader without opening another tab', async ({ page, context }) => {
  await ready(page);
  const library = page.getByRole('navigation', { name: 'Thư viện tài liệu' });
  await expect(library.locator('.library-item')).toHaveCount(3);
  await expect(library).toContainText('HCI Reading Notes');
  await expect(library).toContainText('HCI · The Human');
  await expect(library).toContainText('DSA · Elementary Sorts');

  await library.locator('[data-document-id="hci-the-human"]').click();
  await expect(page.locator('#document-title')).toHaveText('HCI · The Human');
  await expect(library.locator('[aria-current="page"]')).toHaveAttribute('data-document-id', 'hci-the-human');
  await expect(page.locator('#pdf-canvas')).toHaveAttribute('aria-label', 'Trang 1 của tài liệu HCI · The Human');
  await expect(page.locator('#ask-button')).toBeDisabled();

  await library.locator('[data-document-id="dsa-elementary-sorts"]').click();
  await expect(page.locator('#document-title')).toHaveText('DSA · Elementary Sorts');
  await expect(library.locator('[aria-current="page"]')).toHaveAttribute('data-document-id', 'dsa-elementary-sorts');
  await expect(page.locator('#pdf-canvas')).toHaveAttribute('aria-label', 'Trang 1 của tài liệu DSA · Elementary Sorts');
  await expect(page.locator('#quiz-document')).toHaveValue('dsa-elementary-sorts');
  await expect(page.locator('#ask-button')).toBeDisabled();

  await library.locator('[data-document-id="hci-reading-sample"]').click();
  await expect(page.locator('#document-title')).toHaveText('HCI Reading Notes');
  await expect(page.locator('#ask-button')).toBeEnabled();
  expect(context.pages()).toHaveLength(1);
});

test('source rectangles remain aligned on a narrow mobile viewport', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await ready(page);
  for (const source of metadata.sources.filter((source) => source.page_number === 1)) await expectGeometry(page, source);
  await page.locator('#next-page').click();
  for (const source of metadata.sources.filter((source) => source.page_number === 2)) await expectGeometry(page, source);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  await page.screenshot({ path: 'tmp/reader-mobile.png', fullPage: true });
});
