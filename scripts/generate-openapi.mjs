import { readFileSync, writeFileSync } from 'node:fs';

const schemas = JSON.parse(readFileSync(new URL('../contracts/schemas.json', import.meta.url), 'utf8'));
const ref = (name) => ({ $ref: `#/components/schemas/${name}` });
const response = (name, description = 'Success') => ({ description, content: { 'application/json': { schema: ref(name) } } });
const errors = Object.fromEntries([400, 404, 409, 413, 415, 422, 429, 500, 502, 503, 504].map((code) => [code, response('ErrorResponse', `HTTP ${code}`)]));
const documentParam = { name: 'documentId', in: 'path', required: true, schema: { type: 'string' } };
const quizDocumentParam = { name: 'document_id', in: 'query', required: true, schema: { type: 'string', minLength: 1, maxLength: 100 } };
const quizTopicParam = { name: 'topic_id', in: 'query', required: false, schema: { type: 'string', minLength: 1, maxLength: 200 } };
const quizSourceParam = { name: 'source_id', in: 'query', required: false, schema: { type: 'string', minLength: 1, maxLength: 150 } };
const request = (name) => ({ required: true, content: { 'application/json': { schema: ref(name) } } });
export const openapi = {
  openapi: '3.1.0',
  info: { title: 'Nhóm 4 - Course Reading Assistant', version: '1.0.0', description: 'Mock or real RAG API with PDF upload, source metadata and traceable citations. Page numbers are 1-based. Coordinates use unrotated PDF points, top-left origin.' },
  servers: [{ url: '/api/v1' }],
  paths: {
    '/health': { get: { operationId: 'getHealth', responses: { 200: response('HealthResponse'), 500: errors[500] } } },
    '/documents': { get: { operationId: 'listDocuments', responses: { 200: response('DocumentList'), 500: errors[500] } } },
    '/documents/upload': { post: { operationId: 'uploadDocument', requestBody: { required: true, content: { 'multipart/form-data': { schema: { type: 'object', required: ['file', 'subject'], properties: { file: { type: 'string', format: 'binary' }, subject: { type: 'string', minLength: 1, maxLength: 200 } } } } } }, responses: { 200: response('UploadResponse', 'Duplicate upload'), 201: response('UploadResponse', 'Uploaded'), ...errors } } },
    '/documents/{documentId}/status': { get: { operationId: 'getDocumentStatus', parameters: [documentParam], responses: { 200: response('DocumentStatus'), 404: errors[404], 500: errors[500] } } },
    '/documents/{documentId}/content': { get: { operationId: 'getReaderContent', parameters: [documentParam], responses: { 200: { description: 'PDF bytes for the reader', content: { 'application/octet-stream': { schema: { type: 'string', format: 'binary' } } } }, 404: errors[404], 409: errors[409] } } },
    '/documents/{documentId}/sources': { get: { operationId: 'getDocumentSources', parameters: [documentParam], responses: { 200: response('SourceMetadata'), 404: errors[404], 409: errors[409], 500: errors[500] } } },
    '/questions': {
      get: { operationId: 'listQuestions', description: 'Latest 50 questions, newest first.', parameters: [{ name: 'document_id', in: 'query', required: false, schema: { type: 'string', minLength: 1 } }, { name: 'scope', in: 'query', required: false, schema: { type: 'string', enum: ['document', 'collection'] } }], responses: { 200: response('HistoryResponse'), 404: errors[404], 409: errors[409], 422: errors[422], 500: errors[500] } },
      post: { operationId: 'askQuestion', requestBody: request('QuestionRequest'), responses: { 201: response('QuestionResponse'), ...errors } }
    },
    '/questions/{questionId}/feedback': { post: { operationId: 'submitFeedback', parameters: [{ name: 'questionId', in: 'path', required: true, schema: { type: 'string' } }], requestBody: request('FeedbackRequest'), responses: { 200: response('FeedbackResponse'), ...errors } } },
    '/quizzes/catalog': { get: { operationId: 'getQuizCatalog', description: 'Quiz availability for one opened document. A PDF without a quiz returns 200 with has_quiz=false and a reason.', parameters: [quizDocumentParam], responses: { 200: response('QuizCatalog'), 404: errors[404], 409: errors[409], 422: errors[422], 500: errors[500] } } },
    '/quizzes': { get: { operationId: 'listQuizzes', description: 'Questions bound to real source passages of the document. Omit topic_id for every topic. Unknown source or topic and PDFs without a quiz are errors, never another document quiz.', parameters: [quizDocumentParam, quizTopicParam, quizSourceParam], responses: { 200: response('QuizList'), 400: errors[400], 404: errors[404], 409: errors[409], 422: errors[422], 500: errors[500] } } },
    '/quiz-attempts': {
      get: { operationId: 'listQuizAttempts', description: 'Latest 50 saved attempts for the document, newest first.', parameters: [quizDocumentParam], responses: { 200: response('QuizAttemptHistory'), 404: errors[404], 409: errors[409], 422: errors[422], 500: errors[500] } },
      post: { operationId: 'submitQuiz', description: 'Grade and save one answer for every question of the selected document, topic and source scope.', requestBody: request('QuizAttemptRequest'), responses: { 201: response('QuizAttemptResult'), ...errors } }
    }
  },
  components: { schemas: JSON.parse(JSON.stringify(schemas.$defs).replaceAll('#/$defs/', '#/components/schemas/')) }
};
const pilot = JSON.parse(readFileSync(new URL('../contracts/pilot-openapi.json', import.meta.url), 'utf8'));
Object.assign(openapi.paths, pilot.paths);
Object.assign(openapi.components.schemas, pilot.components.schemas);
const output = `${JSON.stringify(openapi, null, 2)}\n`;
const target = new URL('../contracts/openapi.json', import.meta.url);
if (process.argv.includes('--check')) {
  if (readFileSync(target, 'utf8') !== output) throw new Error('OpenAPI is stale. Run npm run contract:build.');
  console.log('OpenAPI matches shared JSON schemas.');
} else {
  writeFileSync(target, output);
  console.log('Generated contracts/openapi.json from contracts/schemas.json.');
}
