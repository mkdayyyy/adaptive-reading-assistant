import { createServer } from 'node:http';
import { createReadStream, readFileSync, statSync } from 'node:fs';
import { resolve, sep, extname } from 'node:path';
import { fileURLToPath } from 'node:url';
import { randomUUID } from 'node:crypto';
import { validate } from '../shared/contracts.mjs';
import { openDatabase, readMetadata } from './database.mjs';
import { findSource, mockAnswer, suggestedLevel } from './mock.mjs';

const projectRoot = fileURLToPath(new URL('../', import.meta.url));
const schemaVersion = '1.0.0';
const maxBodyBytes = 16 * 1024;
const types = {
  '.html': 'text/html; charset=utf-8', '.js': 'text/javascript; charset=utf-8',
  '.mjs': 'text/javascript; charset=utf-8', '.css': 'text/css; charset=utf-8',
  '.json': 'application/json; charset=utf-8', '.svg': 'image/svg+xml',
  '.png': 'image/png', '.ico': 'image/x-icon', '.pdf': 'application/pdf',
  '.bcmap': 'application/octet-stream', '.pfb': 'application/octet-stream',
  '.ttf': 'font/ttf', '.wasm': 'application/wasm', '.woff2': 'font/woff2',
};
const quizDocumentFiles = {
  'hci-the-human': 'the-human.pdf',
  'dsa-elementary-sorts': 'dsa-elementary-sorts.pdf',
};

class HttpError extends Error {
  constructor(status, code, message, details) {
    super(message);
    Object.assign(this, { status, code, details });
  }
}

function readJson(req) {
  if (!/^application\/json(?:\s*;|$)/i.test(req.headers['content-type'] ?? '')) {
    req.resume();
    throw new HttpError(415, 'UNSUPPORTED_MEDIA_TYPE', 'Yêu cầu cần Content-Type: application/json.');
  }
  if (Number(req.headers['content-length']) > maxBodyBytes) {
    req.resume();
    throw new HttpError(413, 'PAYLOAD_TOO_LARGE', 'Nội dung yêu cầu vượt quá 16 KiB.');
  }
  return new Promise((resolveBody, reject) => {
    const chunks = [];
    let bytes = 0;
    let finished = false;
    req.on('data', (chunk) => {
      if (finished) return;
      bytes += chunk.length;
      if (bytes > maxBodyBytes) {
        finished = true;
        chunks.length = 0;
        reject(new HttpError(413, 'PAYLOAD_TOO_LARGE', 'Nội dung yêu cầu vượt quá 16 KiB.'));
      } else chunks.push(chunk);
    });
    req.on('end', () => {
      if (finished) return;
      finished = true;
      try {
        resolveBody(JSON.parse(Buffer.concat(chunks).toString('utf8')));
      } catch {
        reject(new HttpError(400, 'INVALID_JSON', 'Nội dung JSON không hợp lệ.'));
      }
    });
    req.on('error', () => {
      if (!finished) reject(new HttpError(400, 'INVALID_REQUEST', 'Không đọc được yêu cầu.'));
      finished = true;
    });
  });
}

function checkedRequest(name, data) {
  try { return validate(name, data); }
  catch (error) { throw new HttpError(422, 'VALIDATION_ERROR', 'Dữ liệu yêu cầu không đúng schema.', error.issues ?? []); }
}

function json(res, status, schema, payload) {
  validate(schema, payload);
  res.writeHead(status, { 'Content-Type': 'application/json; charset=utf-8', 'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff' });
  res.end(JSON.stringify(payload));
}

function inside(directory, candidate) {
  const root = resolve(directory);
  const file = resolve(candidate);
  return file.startsWith(root + sep) && file !== root;
}

function staticFile(pathname) {
  if (pathname === '/files/hci-reading-sample.pdf') return resolve(projectRoot, 'data/hci-reading-sample.pdf');
  const quizDocument = /^\/files\/documents\/(hci-the-human|dsa-elementary-sorts)\.pdf$/.exec(pathname);
  if (quizDocument) return resolve(projectRoot, 'data/documents', quizDocumentFiles[quizDocument[1]]);
  if (pathname === '/api/v1/openapi.json') return resolve(projectRoot, 'contracts/openapi.json');
  let directory;
  let relative;
  if (pathname.startsWith('/vendor/pdfjs/')) {
    directory = resolve(projectRoot, 'node_modules/pdfjs-dist');
    relative = pathname.slice('/vendor/pdfjs/'.length);
    if (relative === 'pdf.mjs' || relative === 'pdf.worker.mjs') relative = `build/${relative}`;
    else if (!/^(?:standard_fonts|cmaps|wasm)\/[a-zA-Z0-9_.-]+$/.test(relative)) return undefined;
  } else if (pathname === '/shared/coordinates.mjs') {
    directory = resolve(projectRoot, 'shared');
    relative = pathname.slice('/shared/'.length);
  } else if (pathname.startsWith('/shared/') || pathname.startsWith('/contracts/')) {
    return undefined;
  } else {
    directory = resolve(projectRoot, 'frontend');
    relative = pathname === '/' ? 'index.html' : pathname.slice(1);
  }
  const candidate = resolve(directory, relative);
  return inside(directory, candidate) ? candidate : undefined;
}

function serveStatic(req, res, pathname) {
  const file = staticFile(pathname);
  let stats;
  try { stats = file && statSync(file); } catch { /* A missing static resource is a normal 404. */ }
  if (!stats?.isFile()) throw new HttpError(404, 'NOT_FOUND', 'Không tìm thấy tài nguyên.');
  res.writeHead(200, { 'Content-Type': types[extname(file)] ?? 'application/octet-stream', 'Content-Length': stats.size, 'X-Content-Type-Options': 'nosniff', 'Cache-Control': 'no-cache' });
  if (req.method === 'HEAD') res.end();
  else {
    const stream = createReadStream(file);
    stream.on('error', () => res.destroy());
    res.on('close', () => stream.destroy());
    stream.pipe(res);
  }
}

export function createApp({
  databasePath = process.env.DATABASE_PATH ? resolve(process.env.DATABASE_PATH) : resolve(projectRoot, 'data/app.sqlite'),
  metadataPath = resolve(projectRoot, 'data/source-metadata.json'),
  apiMode = process.env.API_MODE ?? 'mock',
  quizApiUrl = process.env.QUIZ_API_URL ?? 'http://127.0.0.1:8000',
} = {}) {
  if (apiMode !== 'mock') throw new Error('API_MODE hiện chỉ hỗ trợ mock.');
  const seed = validate('SourceMetadata', JSON.parse(readFileSync(metadataPath, 'utf8')));
  const db = openDatabase(databasePath, seed);
  let closed = false;
  const server = createServer(async (req, res) => {
    try {
      const url = new URL(req.url, 'http://localhost');
      let pathname;
      try { pathname = decodeURIComponent(url.pathname); }
      catch { throw new HttpError(400, 'INVALID_PATH', 'Đường dẫn không hợp lệ.'); }
      if (pathname.includes('\\') || pathname.includes('\0') || pathname.split('/').includes('..')) throw new HttpError(400, 'INVALID_PATH', 'Đường dẫn không hợp lệ.');
      const method = req.method;
      const quizRoute = method === 'GET' && [
        '/api/v1/quizzes/catalog',
        '/api/v1/quizzes',
        '/api/v1/quiz-attempts',
      ].includes(pathname);
      const quizSubmission = method === 'POST' && pathname === '/api/v1/quiz-attempts';
      if (quizRoute || quizSubmission) {
        const controller = new AbortController();
        const timeout = setTimeout(() => controller.abort(), 10_000);
        let upstream;
        try {
          upstream = await fetch(new URL(`${pathname}${url.search}`, quizApiUrl), {
            method,
            ...(quizSubmission ? {
              headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify(await readJson(req)),
            } : {}),
            signal: controller.signal,
          });
        } catch (error) {
          if (error.name === 'AbortError' || error instanceof TypeError) {
            throw new HttpError(503, 'QUIZ_SERVICE_UNAVAILABLE', 'Dịch vụ quiz chưa sẵn sàng; phần hỏi đáp vẫn hoạt động bình thường.');
          }
          throw error;
        } finally {
          clearTimeout(timeout);
        }
        let payload;
        try { payload = await upstream.json(); }
        catch { throw new HttpError(502, 'INVALID_QUIZ_RESPONSE', 'Dịch vụ quiz trả về dữ liệu không hợp lệ.'); }
        if (!upstream.ok) {
          try { validate('ErrorResponse', payload); }
          catch { throw new HttpError(502, 'INVALID_QUIZ_RESPONSE', 'Dịch vụ quiz trả về lỗi không đúng contract.'); }
          json(res, upstream.status, 'ErrorResponse', payload);
          return;
        }
        const responseSchema = quizSubmission ? 'QuizAttemptResult'
          : pathname.endsWith('/catalog') ? 'QuizCatalog'
            : pathname.endsWith('/quiz-attempts') ? 'QuizAttemptHistory' : 'QuizList';
        try { json(res, upstream.status, responseSchema, payload); }
        catch { throw new HttpError(502, 'INVALID_QUIZ_RESPONSE', 'Dịch vụ quiz trả về dữ liệu không đúng contract.'); }
        return;
      }
      if (method === 'GET' && pathname === '/api/v1/health') {
        json(res, 200, 'HealthResponse', { status: 'ok', mode: 'mock', database: 'sqlite', schema_version: schemaVersion });
        return;
      }
      if (method === 'GET' && pathname === '/api/v1/documents') {
        const rows = db.prepare('SELECT metadata_json FROM documents ORDER BY id').all();
        json(res, 200, 'DocumentList', { documents: rows.map((row) => JSON.parse(row.metadata_json)) });
        return;
      }
      const sourcesRoute = /^\/api\/v1\/documents\/([^/]+)\/sources$/.exec(pathname);
      if (method === 'GET' && sourcesRoute) {
        const metadata = readMetadata(db, sourcesRoute[1], schemaVersion);
        if (!metadata) throw new HttpError(404, 'DOCUMENT_NOT_FOUND', 'Không tìm thấy tài liệu.');
        json(res, 200, 'SourceMetadata', metadata);
        return;
      }
      if (method === 'POST' && pathname === '/api/v1/questions') {
        const input = checkedRequest('QuestionRequest', await readJson(req));
        const metadata = readMetadata(db, input.document_id, schemaVersion);
        if (!metadata) throw new HttpError(404, 'DOCUMENT_NOT_FOUND', 'Không tìm thấy tài liệu.');
        const source = input.source_id ? metadata.sources.find((candidate) => candidate.id === input.source_id) : findSource(input.question, metadata.sources);
        if (input.source_id && !source) throw new HttpError(400, 'SOURCE_NOT_FOUND', 'Đoạn nguồn không thuộc tài liệu đã chọn.');
        const response = validate('QuestionResponse', {
          id: randomUUID(), document_id: input.document_id, question: input.question,
          level: input.level, mode: 'mock', status: source ? 'answered' : 'insufficient_evidence',
          answer: source ? mockAnswer(source, input.level) : 'Tài liệu mẫu chưa có đủ bằng chứng để trả lời câu hỏi này. Hãy chọn một đoạn nguồn hoặc hỏi về hiển thị trạng thái, quyền kiểm soát, phản hồi hay giải thích thích ứng.',
          citations: source ? [source] : [], created_at: new Date().toISOString(),
        });
        db.prepare('INSERT INTO questions (id, document_id, question, level, response_json, created_at) VALUES (?, ?, ?, ?, ?, ?)').run(response.id, response.document_id, response.question, response.level, JSON.stringify(response), response.created_at);
        json(res, 201, 'QuestionResponse', response);
        return;
      }
      if (method === 'GET' && pathname === '/api/v1/questions') {
        const documentId = url.searchParams.get('document_id');
        if (!documentId) throw new HttpError(422, 'VALIDATION_ERROR', 'Cần query parameter document_id.');
        if (!db.prepare('SELECT id FROM documents WHERE id = ?').get(documentId)) throw new HttpError(404, 'DOCUMENT_NOT_FOUND', 'Không tìm thấy tài liệu.');
        const rows = db.prepare('SELECT response_json FROM questions WHERE document_id = ? ORDER BY created_at DESC, rowid DESC LIMIT 50').all(documentId);
        json(res, 200, 'HistoryResponse', { questions: rows.map((row) => JSON.parse(row.response_json)) });
        return;
      }
      const feedbackRoute = /^\/api\/v1\/questions\/([^/]+)\/feedback$/.exec(pathname);
      if (method === 'POST' && feedbackRoute) {
        const question = db.prepare('SELECT level FROM questions WHERE id = ?').get(feedbackRoute[1]);
        if (!question) throw new HttpError(404, 'QUESTION_NOT_FOUND', 'Không tìm thấy câu hỏi.');
        const input = checkedRequest('FeedbackRequest', await readJson(req));
        const response = validate('FeedbackResponse', { question_id: feedbackRoute[1], understood: input.understood, current_level: question.level, suggested_level: suggestedLevel(question.level, input.understood), requires_confirmation: true });
        db.prepare('INSERT INTO feedback (question_id, understood, current_level, suggested_level, created_at) VALUES (?, ?, ?, ?, ?)').run(response.question_id, Number(response.understood), response.current_level, response.suggested_level, new Date().toISOString());
        json(res, 200, 'FeedbackResponse', response);
        return;
      }
      if (pathname.startsWith('/api/') && pathname !== '/api/v1/openapi.json') throw new HttpError(404, 'NOT_FOUND', 'Không tìm thấy API.');
      if (method !== 'GET' && method !== 'HEAD') throw new HttpError(405, 'METHOD_NOT_ALLOWED', 'Phương thức không được hỗ trợ.');
      serveStatic(req, res, pathname);
    } catch (error) {
      if (res.headersSent) { res.destroy(); return; }
      const status = error instanceof HttpError ? error.status : 500;
      const payload = { error: { code: error instanceof HttpError ? error.code : 'INTERNAL_ERROR', message: error instanceof HttpError ? error.message : 'Lỗi xử lý trong hệ thống.' } };
      if (error instanceof HttpError && error.details) payload.error.details = error.details;
      json(res, status, 'ErrorResponse', payload);
    }
  });
  server.requestTimeout = 30_000;
  server.headersTimeout = 15_000;
  return {
    server, db,
    async close() {
      if (closed) return;
      closed = true;
      if (server.listening) await new Promise((resolveClose, reject) => {
        server.close((error) => error ? reject(error) : resolveClose());
        server.closeIdleConnections();
      });
      db.close();
    },
  };
}
