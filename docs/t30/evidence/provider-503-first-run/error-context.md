# Instructions

- Following Playwright test failed.
- Explain why, be concise, respect Playwright best practices.
- Provide a snippet of code with the fix, if possible.

# Test info

- Name: pilot-live.spec.mjs >> T25 real Gemini: source, quiz, consent M2/M3, reject, hold, baseline and restore
- Location: tests\live\pilot-live.spec.mjs:10:1

# Error details

```
Error: expect(locator).toHaveText(expected) failed

Locator:  getByTestId('answer-level')
Expected: "M2"
Received: "M1"
Timeout:  240000ms

Call log:
  - Expect "toHaveText" getByTestId('answer-level') with timeout 240000ms
  - waiting for getByTestId('answer-level')
    477 × locator resolved to <span id="answer-level" class="answer-level" data-testid="answer-level">M1</span>
        - unexpected value "M1"

```

```yaml
- text: M1
```

# Test source

```ts
  1  | import { test, expect } from '@playwright/test';
  2  | import { mkdirSync, readFileSync } from 'node:fs';
  3  | import { fileURLToPath } from 'node:url';
  4  | import { resolve } from 'node:path';
  5  | 
  6  | const evidence = resolve(process.env.T30_LIVE_EVIDENCE || fileURLToPath(new URL('../../docs/t25/evidence/live-browser/', import.meta.url))) + '/';
  7  | const bank = JSON.parse(readFileSync(new URL('../../data/quiz-bank.json', import.meta.url), 'utf8'));
  8  | const question = 'Theo slide The Human, tri giác thị giác gồm hai giai đoạn nào?';
  9  | 
  10 | test('T25 real Gemini: source, quiz, consent M2/M3, reject, hold, baseline and restore', async ({ page }) => {
  11 |   mkdirSync(evidence, { recursive: true });
  12 |   const errors = [];
  13 |   page.on('pageerror', (error) => errors.push(error.message));
  14 |   await page.goto('/');
  15 |   await expect(page.locator('#ask-button')).toBeEnabled();
  16 |   await expect(page.locator('#api-mode')).toContainText('RAG');
  17 |   await page.locator('#document-select').selectOption('hci-the-human');
  18 |   await expect(page.locator('#ask-button')).toBeEnabled();
  19 | 
  20 |   async function ask(level, text = question) {
  21 |     await page.locator('#question').fill(text);
  22 |     await page.locator('#ask-button').click();
  23 |     await expect(page.locator('#ask-button')).toBeEnabled();
> 24 |     await expect(page.getByTestId('answer-level')).toHaveText(level);
     |                                                    ^ Error: expect(locator).toHaveText(expected) failed
  25 |     await expect(page.locator('#global-status.error')).toBeHidden();
  26 |   }
  27 | 
  28 |   await ask('M1');
  29 |   await expect(page.getByTestId('citation-button').first()).toBeVisible();
  30 |   await page.getByTestId('citation-button').first().click();
  31 |   await expect(page.locator('.source-highlight.active').first()).toBeVisible();
  32 |   await page.screenshot({ path: evidence + 'm1-source.png', fullPage: true });
  33 | 
  34 |   await page.locator('#quiz-topic').selectOption('hci.recall-recognition');
  35 |   await page.locator('#quiz-load').click();
  36 |   await expect(page.locator('#quiz-form')).toBeVisible();
  37 |   const item = bank.questions.find((q) => q.topic_id === 'hci.recall-recognition');
  38 |   const wrong = item.options.find((o) => o.id !== item.answer).id;
  39 |   await page.locator(`.quiz-question input[value="${wrong}"]`).check();
  40 |   await page.locator('#quiz-submit').click();
  41 |   await expect(page.getByTestId('quiz-score')).toContainText('0/1');
  42 |   await expect(page.getByTestId('adaptation-prompt')).toBeVisible();
  43 |   await expect(page.locator('#level')).toHaveValue('M1');
  44 |   await page.getByTestId('confirm-level').click();
  45 |   await expect(page.locator('#level')).toHaveValue('M2');
  46 |   await ask('M2');
  47 |   await page.locator('#not-understood').click();
  48 |   await expect(page.getByTestId('adaptation-prompt')).toBeVisible();
  49 |   await page.getByTestId('confirm-level').click();
  50 |   await expect(page.locator('#level')).toHaveValue('M3');
  51 |   await ask('M3');
  52 |   await page.locator('#understood').click();
  53 |   await expect(page.getByTestId('adaptation-prompt')).toBeVisible();
  54 |   await page.getByTestId('dismiss-level').click();
  55 |   await expect(page.locator('#level')).toHaveValue('M3');
  56 |   await page.getByTestId('level-lock').click();
  57 |   await expect(page.getByTestId('level-lock')).toHaveAttribute('aria-pressed', 'true');
  58 |   await page.locator('#not-understood').click();
  59 |   await expect(page.locator('#not-understood')).toHaveAttribute('aria-pressed', 'true');
  60 |   await expect(page.getByTestId('adaptation-prompt')).toBeHidden();
  61 | 
  62 |   await page.locator('#experiment-mode').selectOption('baseline_m1');
  63 |   await expect(page.locator('#level')).toBeDisabled();
  64 |   await ask('M1');
  65 |   await expect(page.getByTestId('citation-button').first()).toBeVisible();
  66 |   await page.getByTestId('citation-button').first().click();
  67 |   await expect(page.locator('.source-highlight.active').first()).toBeVisible();
  68 |   await page.locator('#not-understood').click();
  69 |   await expect(page.locator('#not-understood')).toHaveAttribute('aria-pressed', 'true');
  70 |   await expect(page.getByTestId('adaptation-prompt')).toBeHidden();
  71 |   const storedPage = await page.getByTestId('page-number').textContent();
  72 |   await expect(page.locator('#session-status')).toContainText(`Trang ${storedPage}`);
  73 |   await page.reload();
  74 |   await expect(page.locator('#ask-button')).toBeEnabled();
  75 |   await expect(page.locator('#document-select')).toHaveValue('hci-the-human');
  76 |   await expect(page.getByTestId('page-number')).toHaveText(storedPage);
  77 |   await expect(page.locator('#experiment-mode')).toHaveValue('baseline_m1');
  78 |   await expect(page.locator('#level')).toBeDisabled();
  79 |   await expect(page.locator('#history-list .history-item')).toHaveCount(4);
  80 |   await expect(page.getByTestId('quiz-history-item')).toHaveCount(1);
  81 |   await page.screenshot({ path: evidence + 'baseline-restored.png', fullPage: true });
  82 |   await ask('M1', 'Chỉ dựa vào tài liệu này, hãy đưa kiến trúc và siêu tham số huấn luyện mạng neural phân loại cảm xúc từ EEG.');
  83 |   await expect(page.getByTestId('citation-button')).toHaveCount(0);
  84 |   await expect(page.locator('.citations-empty')).toBeVisible();
  85 | 
  86 |   for (const format of ['csv', 'jsonl']) {
  87 |     const downloaded = page.waitForEvent('download');
  88 |     await page.locator(`#export-${format}`).click();
  89 |     await (await downloaded).saveAs(evidence + `logs.${format}`);
  90 |   }
  91 |   const rows = readFileSync(evidence + 'logs.jsonl', 'utf8').trim().split('\n').map((line) => JSON.parse(line));
  92 |   const answers = rows.filter((row) => row.record_type === 'event' && row.event_type === 'query.completed');
  93 |   expect(answers.map((row) => row.answer_level)).toEqual(['M1', 'M2', 'M3', 'M1', 'M1']);
  94 |   expect(answers.slice(-2).every((row) => row.experimental_mode === 'baseline_m1')).toBe(true);
  95 |   expect(errors).toEqual([]);
  96 | });
  97 | 
```