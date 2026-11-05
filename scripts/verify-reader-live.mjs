// Real local UI -> API -> Gemini flow. Run against API_MODE=rag on port 3016.
import { chromium, expect } from '@playwright/test';
import { existsSync, mkdirSync, writeFileSync, readFileSync } from 'node:fs';
import { join } from 'node:path';

const out = process.argv[2] || 'output/verification/reader-live-v1';
mkdirSync(out, { recursive: false });
const executablePath = [process.env.PLAYWRIGHT_EXECUTABLE_PATH,
  'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',
  'C:/Program Files/Google/Chrome/Application/chrome.exe',
].find((path) => path && existsSync(path));
const browser = await chromium.launch({ headless: true, ...(executablePath ? { executablePath } : {}) });
const context = await browser.newContext({ baseURL: 'http://127.0.0.1:3016', viewport: { width: 1440, height: 1000 } });
await context.tracing.start({ screenshots: true, snapshots: true });
const page = await context.newPage();
const errors = [];
const requests = [];
page.on('pageerror', (error) => errors.push(error.message));
page.on('response', async (response) => {
  if (response.url().endsWith('/api/v1/questions') && response.request().method() === 'POST') {
    requests.push({ request: response.request().postDataJSON(), http_status: response.status(), response: await response.json() });
  }
});
const results = [];
const replay = process.argv.includes('--replay');
if (replay) {
  await page.route('**/api/v1/questions', async (route) => {
    const input = route.request().postDataJSON();
    const name = input.scope === 'collection' ? 'collection-cross-file' : input.document_id === 'dsa-elementary-sorts' ? 'dsa-selected' : 'hci';
    const saved = JSON.parse(readFileSync(`output/verification/t16-live-v1/${name}.json`, 'utf8'));
    await route.fulfill({ status: saved.http_status, contentType: 'application/json', body: JSON.stringify(saved.response) });
  });
}
try {
  await page.goto('http://127.0.0.1:3016/');
  await expect(page.locator('#ask-button')).toBeEnabled({ timeout: 30000 });
  await expect(page.locator('#api-mode')).toHaveText('RAG · M1');
  await page.locator('#document-select').selectOption('hci-the-human');
  await expect(page.locator('#document-title')).toHaveText('The Human');
  await expect(page.locator('#ask-button')).toBeEnabled();
  await page.locator('#question').fill('Theo slide, tri giác thị giác gồm hai giai đoạn nào?');
  let responsePromise = page.waitForResponse((r) => r.url().endsWith('/api/v1/questions') && r.request().method() === 'POST', { timeout: 120000 });
  await page.locator('#ask-button').click();
  let response = await responsePromise;
  expect(response.status(), await response.text()).toBe(201);
  const hci = await response.json();
  expect(hci.status).toBe('answered');
  await expect(page.getByTestId('citation-button').first()).toBeVisible();
  await page.getByTestId('citation-button').first().click();
  await expect(page.locator('#page-number')).toHaveText(String(hci.citations[0].page_number));
  const active = page.locator(`.source-highlight.active[data-source-id="${hci.citations[0].id}"]`).first();
  await expect(active).toBeVisible();
  await page.screenshot({ path: join(out, 'hci-answer.png'), fullPage: true });
  results.push({ case: 'PDF-question-real-LLM-citation-page', passed: true, query_id: hci.id });

  const width = await page.locator('#pdf-canvas').evaluate((canvas) => canvas.getBoundingClientRect().width);
  await page.locator('#zoom-in').click();
  await expect(page.locator('#zoom-value')).toHaveText('125%');
  await expect.poll(() => page.locator('#pdf-canvas').evaluate((c) => c.getBoundingClientRect().width)).toBeGreaterThan(width * 1.2);
  await expect(active).toBeVisible();
  await page.setViewportSize({ width: 1180, height: 900 });
  await expect.poll(() => page.locator('#pdf-canvas').evaluate((c) => c.getBoundingClientRect().width)).toBeLessThan(width * 1.2);
  await expect(active).toBeVisible();
  const geometry = await active.evaluate((element) => {
    const c = document.getElementById('pdf-canvas').getBoundingClientRect();
    const r = element.getBoundingClientRect();
    return { x: r.x-c.x, y: r.y-c.y, width: r.width, height: r.height, canvasWidth: c.width };
  });
  const metadataResponse = await page.request.get('/api/v1/documents/hci-the-human/sources');
  const metadata = await metadataResponse.json();
  const sourceBox = hci.citations[0].bounding_boxes[0];
  const sourcePage = metadata.pages.find((p) => p.page_number === hci.citations[0].page_number);
  const scale = geometry.canvasWidth / sourcePage.width;
  for (const k of ['x','y','width','height']) expect(Math.abs(geometry[k] - sourceBox[k] * scale)).toBeLessThan(2);
  await page.screenshot({ path: join(out, 'zoom-resize.png'), fullPage: true });
  results.push({ case: 'highlight-after-zoom-and-resize', passed: true, geometry });

  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.locator('#document-select').selectOption('dsa-elementary-sorts');
  await expect(page.locator('#ask-button')).toBeEnabled();
  await page.locator('#query-scope').selectOption('collection');
  await page.locator('#question').fill('Theo tài liệu The Human, tri giác thị giác gồm hai giai đoạn nào?');
  responsePromise = page.waitForResponse((r) => r.url().endsWith('/api/v1/questions') && r.request().method() === 'POST', { timeout: 120000 });
  await page.locator('#ask-button').click();
  response = await responsePromise;
  expect(response.status()).toBe(201);
  const collection = await response.json();
  await expect(page.locator('#document-select')).toHaveValue('hci-the-human', { timeout: 30000 });
  await expect(page.locator('#page-number')).toHaveText(String(collection.citations[0].page_number));
  await page.screenshot({ path: join(out, 'collection-cross-file.png'), fullPage: true });
  results.push({ case: 'collection-citation-opens-another-PDF', passed: true, query_id: collection.id });

  await expect(page.locator('#document-select')).toBeEnabled();
  await page.locator('#document-select').selectOption('dsa-elementary-sorts');
  await expect(page.locator('#ask-button')).toBeEnabled();
  await page.locator('#query-scope').selectOption('document');
  const dsaMeta = await (await page.request.get('/api/v1/documents/dsa-elementary-sorts/sources')).json();
  const selected = dsaMeta.sources.find((s) => s.page_number === 9 && s.text.includes('Repeatedly exchange'));
  await page.locator(`#source-list [data-source-id="${selected.id}"]`).click();
  await expect(page.locator('#page-number')).toHaveText('9');
  await expect(page.locator('#text-layer')).toHaveAttribute('data-page-number', '9');
  await page.locator('#text-layer').evaluate((layer) => {
    const spans = [...layer.querySelectorAll('span')];
    const start = spans.findIndex((s) => s.textContent.trim() === 'Let');
    const end = spans.findIndex((s, i) => i > start && s.textContent.trim() === '.');
    if (start < 0 || end < 0) throw new Error('Expected insertion-sort text on PDF page 9');
    const range = document.createRange(); range.setStartBefore(spans[start]); range.setEndAfter(spans[end]);
    const selection = window.getSelection(); selection.removeAllRanges(); selection.addRange(range);
    layer.dispatchEvent(new MouseEvent('mouseup', { bubbles: true }));
  });
  await expect(page.locator('#passage-location')).toContainText('ĐOẠN BÔI ĐEN');
  await page.locator('#question').fill('Insertion sort xử lý phần tử x thế nào?');
  responsePromise = page.waitForResponse((r) => r.url().endsWith('/api/v1/questions') && r.request().method() === 'POST', { timeout: 120000 });
  await page.locator('#ask-button').click();
  response = await responsePromise;
  expect(response.status()).toBe(201);
  expect(response.request().postDataJSON().selected_text).toContain('Let x');
  const dsaAnswer = await response.json();
  await page.screenshot({ path: join(out, 'dsa-text-selection.png'), fullPage: true });
  results.push({ case: 'PDF-text-selection-sent-to-real-generation', passed: true, query_id: dsaAnswer.id });
  expect(errors).toEqual([]);
  writeFileSync(join(out, 'summary.json'), JSON.stringify({ passed: results.length, total: results.length, results, page_errors: errors,
    real_api: !replay, replay_source: replay ? 'saved real HTTP responses from t16-live-v1; PDF/metadata still loaded from actual server' : null }, null, 2));
  console.log(JSON.stringify({ passed: results.length, out }));
} finally {
  writeFileSync(join(out, 'http-responses.json'), JSON.stringify(requests, null, 2));
  await context.tracing.stop({ path: join(out, 'trace.zip') });
  await browser.close();
}
