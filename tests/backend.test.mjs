import test from 'node:test';
import assert from 'node:assert/strict';
import { mkdtempSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { createServer } from 'node:http';
import { createApp } from '../backend/app.mjs';
import { validate } from '../shared/contracts.mjs';

const documentId = 'hci-reading-sample';

async function listen(app) {
  await new Promise((resolve, reject) => {
    app.server.once('error', reject);
    app.server.listen(0, '127.0.0.1', resolve);
  });
  return `http://127.0.0.1:${app.server.address().port}`;
}

async function request(base, path, body, options = {}) {
  const response = await fetch(`${base}/api/v1${path}`, {
    method: body === undefined ? 'GET' : 'POST',
    ...(body === undefined ? {} : { headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) }),
    ...options,
  });
  return { status: response.status, body: await response.json() };
}

async function withApp(run) {
  const app = createApp({ databasePath: ':memory:' });
  try { await run(await listen(app), app); }
  finally { await app.close(); }
}

test('HTTP answers contain exact database citation metadata and recognize Vietnamese concepts', async () => {
  await withApp(async (base, app) => {
    const health = await request(base, '/health');
    assert.equal(health.status, 200);
    validate('HealthResponse', health.body);
    const documents = await request(base, '/documents');
    validate('DocumentList', documents.body);
    assert.equal(documents.body.documents[0].id, documentId);
    const metadata = await request(base, `/documents/${documentId}/sources`);
    validate('SourceMetadata', metadata.body);
    assert.equal(metadata.body.pages.length, 2);
    for (const [question, sourceId] of [
      ['Hiển thị trạng thái hệ thống là gì?', 's1-visibility'],
      ['Người học có quyền kiểm soát ra sao?', 's2-control'],
      ['Phản hồi có vai trò gì?', 's3-feedback'],
      ['Giải thích thích ứng hoạt động thế nào?', 's4-adaptation'],
    ]) {
      const response = await request(base, '/questions', { document_id: documentId, question, level: 'M2' });
      assert.equal(response.status, 201);
      validate('QuestionResponse', response.body);
      assert.equal(response.body.status, 'answered');
      assert.deepEqual(response.body.citations, metadata.body.sources.filter((source) => source.id === sourceId));
      assert.equal(response.body.citations.length, 1);
      assert.ok(response.body.answer.length > 0);
      assert.ok(!response.body.answer.includes(response.body.citations[0].text));
    }
    assert.equal(app.db.prepare('SELECT COUNT(*) AS count FROM questions').get().count, 4);
  });
});

test('explanation levels have increasing detail while retaining the same citation', async () => {
  await withApp(async (base) => {
    const answers = [];
    for (const level of ['M1', 'M2', 'M3']) {
      const response = await request(base, '/questions', { document_id: documentId, question: 'Giải thích đoạn đã chọn', source_id: 's4-adaptation', level });
      assert.equal(response.status, 201);
      answers.push(response.body);
    }
    assert.deepEqual(answers[0].citations, answers[1].citations);
    assert.deepEqual(answers[1].citations, answers[2].citations);
    assert.ok(answers[1].answer.length > answers[0].answer.length);
    assert.match(answers[1].answer, /Ví dụ:/);
    const steps = answers[2].answer.split('\n');
    assert.ok(steps.length >= 3 && steps.length <= 5);
    assert.ok(steps.every((step, index) => step.startsWith(`${index + 1}. `)));
  });
});

test('unknown questions refuse unsupported answers and explicit selections stay in the chosen document', async () => {
  await withApp(async (base) => {
    const unknown = await request(base, '/questions', { document_id: documentId, question: 'Thủ đô nước Pháp ở đâu?', level: 'M1' });
    assert.equal(unknown.status, 201);
    assert.equal(unknown.body.status, 'insufficient_evidence');
    assert.deepEqual(unknown.body.citations, []);
    const selected = await request(base, '/questions', { document_id: documentId, question: 'Giải thích đoạn đã chọn', level: 'M3', source_id: 's2-control' });
    assert.equal(selected.status, 201);
    assert.equal(selected.body.citations[0].id, 's2-control');
    const invalidSource = await request(base, '/questions', { document_id: documentId, question: 'Giải thích đoạn đã chọn', level: 'M3', source_id: 'other-document-source' });
    assert.equal(invalidSource.status, 400);
    validate('ErrorResponse', invalidSource.body);
    const invalidDocument = await request(base, '/questions', { document_id: 'missing', question: 'Giải thích đoạn đã chọn', level: 'M3' });
    assert.equal(invalidDocument.status, 404);
  });
});

test('HTTP validation rejects malformed JSON, oversized bodies, extra fields, and invalid levels', async () => {
  await withApp(async (base) => {
    const cases = [
      [{ document_id: documentId, question: 'Trạng thái?', level: 'M4' }, 422],
      [{ document_id: documentId, question: '  ', level: 'M1' }, 422],
      [{ document_id: documentId, question: 'Trạng thái?', level: 'M1', unexpected: true }, 422],
      [{ document_id: documentId, question: 'x'.repeat(17_000), level: 'M1' }, 413],
    ];
    for (const [body, status] of cases) {
      const response = await request(base, '/questions', body);
      assert.equal(response.status, status);
      validate('ErrorResponse', response.body);
    }
    const malformed = await request(base, '/questions', {}, { body: '{invalid' });
    assert.equal(malformed.status, 400);
    const missingContentType = await request(base, '/questions', {}, { headers: { 'Content-Type': 'text/plain' } });
    assert.equal(missingContentType.status, 415);
    const missingQuery = await request(base, '/questions');
    assert.equal(missingQuery.status, 422);
    const unknown = await request(base, '/does-not-exist');
    assert.equal(unknown.status, 404);
  });
});

test('feedback remains a suggestion; SQLite history and feedback survive restart and reseeding', async () => {
  const directory = mkdtempSync(join(tmpdir(), 'nhom4-backend-test-'));
  const databasePath = join(directory, 'app.sqlite');
  let app = createApp({ databasePath });
  try {
    let base = await listen(app);
    const question = await request(base, '/questions', { document_id: documentId, question: 'Giải thích thích ứng là gì?', level: 'M2' });
    const feedback = await request(base, `/questions/${question.body.id}/feedback`, { understood: false });
    assert.equal(feedback.status, 200);
    validate('FeedbackResponse', feedback.body);
    assert.deepEqual(feedback.body, { question_id: question.body.id, understood: false, current_level: 'M2', suggested_level: 'M3', requires_confirmation: true });
    const badFeedback = await request(base, `/questions/${question.body.id}/feedback`, { understood: 'false' });
    assert.equal(badFeedback.status, 422);
    const missingQuestion = await request(base, '/questions/missing/feedback', { understood: false });
    assert.equal(missingQuestion.status, 404);
    await app.close();
    app = createApp({ databasePath });
    base = await listen(app);
    const history = await request(base, `/questions?document_id=${documentId}`);
    validate('HistoryResponse', history.body);
    assert.deepEqual(history.body.questions, [question.body]);
    assert.equal(history.body.questions[0].level, 'M2');
    assert.equal(app.db.prepare('SELECT COUNT(*) AS count FROM feedback').get().count, 1);
    assert.equal(app.db.prepare('SELECT COUNT(*) AS count FROM sources').get().count, 4);
    assert.equal(app.db.prepare('SELECT COUNT(*) AS count FROM schema_migrations').get().count, 2);
  } finally {
    await app.close();
    assert.ok(directory.startsWith(join(tmpdir(), 'nhom4-backend-test-')));
    rmSync(directory, { recursive: true });
  }
});

test('quiz API proxy preserves catalog, filters, submissions, and saved results contracts', async () => {
  const source = {
    document_id: 'hci-the-human',
    source_id: 'hci-p05-text',
    page_number: 5,
    original_page_number: 5,
  };
  const question = {
    id: 'QUIZ-HCI-01',
    document_id: 'hci-the-human',
    subject: 'HCI',
    topic_id: 'hci.visual-input-transduction',
    source,
    difficulty: 'easy',
    type: 'single_choice',
    stem: 'Chuỗi nào đúng?',
    options: [{ id: 'A', text: 'Đáp án A' }, { id: 'B', text: 'Đáp án B' }],
    tags: ['vision'],
  };
  const attempt = {
    id: 'attempt-1',
    document_id: 'hci-the-human',
    topic_id: 'hci.visual-input-transduction',
    source_id: 'hci-p05-text',
    score: { correct: 1, total: 1, percentage: 100 },
    answers: [{
      question_id: 'QUIZ-HCI-01',
      selected_option: 'A',
      correct_option: 'A',
      is_correct: true,
      explanation: 'Đáp án được đối chiếu.',
      source,
    }],
    created_at: '2026-11-04T10:00:00.000Z',
  };
  const forwarded = [];
  const quizServer = createServer(async (req, res) => {
    const chunks = [];
    for await (const chunk of req) chunks.push(chunk);
    const body = chunks.length ? JSON.parse(Buffer.concat(chunks).toString('utf8')) : undefined;
    forwarded.push({ method: req.method, url: req.url, body });
    const payload = req.url === '/api/v1/quizzes/catalog'
      ? { documents: [{ document_id: 'hci-the-human', subject: 'HCI', question_count: 1 }], topics: [{ document_id: 'hci-the-human', topic_id: question.topic_id, subject: 'HCI', question_count: 1 }], sources: [{ ...source, topic_id: question.topic_id }] }
      : req.url.startsWith('/api/v1/quizzes?') ? { questions: [question] }
        : req.method === 'POST' ? attempt
          : { attempts: [attempt] };
    res.writeHead(req.method === 'POST' ? 201 : 200, { 'Content-Type': 'application/json' });
    res.end(JSON.stringify(payload));
  });
  await new Promise((resolve, reject) => {
    quizServer.once('error', reject);
    quizServer.listen(0, '127.0.0.1', resolve);
  });
  const quizApiUrl = `http://127.0.0.1:${quizServer.address().port}`;
  const app = createApp({ databasePath: ':memory:', quizApiUrl });
  try {
    const base = await listen(app);
    const catalog = await request(base, '/quizzes/catalog');
    assert.equal(catalog.status, 200);
    validate('QuizCatalog', catalog.body);
    const quizzes = await request(base, `/quizzes?document_id=hci-the-human&topic_id=${encodeURIComponent(question.topic_id)}&source_id=hci-p05-text`);
    assert.equal(quizzes.status, 200);
    validate('QuizList', quizzes.body);
    const submission = { document_id: 'hci-the-human', topic_id: question.topic_id, source_id: source.source_id, answers: [{ question_id: question.id, selected_option: 'A' }] };
    const submitted = await request(base, '/quiz-attempts', submission);
    assert.equal(submitted.status, 201);
    validate('QuizAttemptResult', submitted.body);
    const history = await request(base, '/quiz-attempts?document_id=hci-the-human');
    validate('QuizAttemptHistory', history.body);
    assert.equal(history.body.attempts[0].id, attempt.id);
    assert.ok(forwarded.some((entry) => entry.url.includes(`topic_id=${encodeURIComponent(question.topic_id)}`)));
    assert.deepEqual(forwarded.find((entry) => entry.method === 'POST').body, submission);
  } finally {
    await app.close();
    await new Promise((resolve, reject) => quizServer.close((error) => error ? reject(error) : resolve()));
  }
});

test('quiz API reports an unavailable grader without blocking the existing app', async () => {
  const app = createApp({ databasePath: ':memory:', quizApiUrl: 'http://127.0.0.1:1' });
  try {
    const base = await listen(app);
    const quiz = await request(base, '/quizzes/catalog');
    assert.equal(quiz.status, 503);
    validate('ErrorResponse', quiz.body);
    const health = await request(base, '/health');
    assert.equal(health.status, 200);
    validate('HealthResponse', health.body);
  } finally {
    await app.close();
  }
});

test('history is limited to the most recent 50 answers', async () => {
  await withApp(async (base, app) => {
    const question = await request(base, '/questions', { document_id: documentId, question: 'Phản hồi là gì?', level: 'M1' });
    const insert = app.db.prepare('INSERT INTO questions (id, document_id, question, level, response_json, created_at) VALUES (?, ?, ?, ?, ?, ?)');
    for (let index = 0; index < 52; index++) {
      const response = { ...question.body, id: `00000000-0000-4000-8000-${String(index).padStart(12, '0')}`, created_at: new Date(Date.now() + index * 1000).toISOString() };
      insert.run(response.id, response.document_id, response.question, response.level, JSON.stringify(response), response.created_at);
    }
    const history = await request(base, `/questions?document_id=${documentId}`);
    assert.equal(history.body.questions.length, 50);
    assert.ok(history.body.questions[0].created_at >= history.body.questions.at(-1).created_at);
  });
});

test('static routing exposes sample PDF and PDF.js but hides private files and traversals', async () => {
  await withApp(async (base) => {
    const pdf = await fetch(`${base}/files/hci-reading-sample.pdf`);
    assert.equal(pdf.status, 200);
    assert.equal(pdf.headers.get('content-type'), 'application/pdf');
    assert.ok(Buffer.from(await pdf.arrayBuffer()).subarray(0, 5).equals(Buffer.from('%PDF-')));
    for (const documentId of ['hci-the-human', 'dsa-elementary-sorts']) {
      const sourcePdf = await fetch(`${base}/files/documents/${documentId}.pdf`);
      assert.equal(sourcePdf.status, 200);
      assert.equal(sourcePdf.headers.get('content-type'), 'application/pdf');
    }
    for (const path of ['/.env', '/data/app.sqlite', '/backend/app.mjs', '/shared/contracts.mjs', '/vendor/pdfjs/package.json', '/%2e%2e%2fdata%2fapp.sqlite', '/..%5cdata%5capp.sqlite']) {
      const response = await fetch(`${base}${path}`);
      assert.ok(response.status === 400 || response.status === 404, `${path}: ${response.status}`);
    }
    const worker = await fetch(`${base}/vendor/pdfjs/pdf.worker.mjs`, { method: 'HEAD' });
    assert.equal(worker.status, 200);
    assert.equal(await worker.text(), '');
    assert.ok(worker.headers.get('content-type').startsWith('text/javascript'));
  });
});
