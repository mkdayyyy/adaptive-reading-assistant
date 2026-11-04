import { readFileSync, writeFileSync } from 'node:fs';

const schemas = JSON.parse(readFileSync(new URL('../contracts/schemas.json', import.meta.url), 'utf8'));
const ref = (name) => ({ $ref: `#/components/schemas/${name}` });
const response = (name, description = 'Success') => ({ description, content: { 'application/json': { schema: ref(name) } } });
const errors = Object.fromEntries([400, 404, 413, 415, 422, 500].map((code) => [code, response('ErrorResponse', `HTTP ${code}`)]));
const quizErrors = {
  ...errors,
  502: response('ErrorResponse', 'Quiz service returned an invalid response'),
  503: response('ErrorResponse', 'Quiz service is unavailable'),
};
const documentParam = { name: 'documentId', in: 'path', required: true, schema: { type: 'string' } };
const quizDocumentParam = { name: 'document_id', in: 'query', required: true, schema: { type: 'string', minLength: 1 } };
const quizTopicParam = { name: 'topic_id', in: 'query', required: true, schema: { type: 'string', minLength: 1 } };
const quizSourceParam = { name: 'source_id', in: 'query', required: false, schema: { type: 'string', minLength: 1 } };
const request = (name) => ({ required: true, content: { 'application/json': { schema: ref(name) } } });
export const openapi = {
  openapi: '3.1.0',
  info: { title: 'Nhóm 4 - Course Reading Assistant', version: '1.0.0', description: 'Mock API with real SQLite persistence and two-page PDF source metadata. Page numbers are 1-based. Coordinates use unrotated PDF points, top-left origin.' },
  servers: [{ url: '/api/v1' }],
  paths: {
    '/health': { get: { operationId: 'getHealth', responses: { 200: response('HealthResponse'), 500: errors[500] } } },
    '/documents': { get: { operationId: 'listDocuments', responses: { 200: response('DocumentList'), 500: errors[500] } } },
    '/documents/{documentId}/sources': { get: { operationId: 'getDocumentSources', parameters: [documentParam], responses: { 200: response('SourceMetadata'), 404: errors[404], 500: errors[500] } } },
    '/questions': {
      get: { operationId: 'listQuestions', description: 'Latest 50 questions, newest first.', parameters: [{ name: 'document_id', in: 'query', required: true, schema: { type: 'string', minLength: 1 } }], responses: { 200: response('HistoryResponse'), 404: errors[404], 422: errors[422], 500: errors[500] } },
      post: { operationId: 'askQuestion', requestBody: request('QuestionRequest'), responses: { 201: response('QuestionResponse'), ...errors } }
    },
    '/questions/{questionId}/feedback': { post: { operationId: 'submitFeedback', parameters: [{ name: 'questionId', in: 'path', required: true, schema: { type: 'string' } }], requestBody: request('FeedbackRequest'), responses: { 200: response('FeedbackResponse'), ...errors } } },
    '/quizzes/catalog': { get: { operationId: 'getQuizCatalog', responses: { 200: response('QuizCatalog'), ...quizErrors } } },
    '/quizzes': { get: { operationId: 'listQuizzes', parameters: [quizDocumentParam, quizTopicParam, quizSourceParam], responses: { 200: response('QuizList'), ...quizErrors } } },
    '/quiz-attempts': {
      get: { operationId: 'listQuizAttempts', parameters: [quizDocumentParam], responses: { 200: response('QuizAttemptHistory'), ...quizErrors } },
      post: { operationId: 'submitQuiz', requestBody: request('QuizAttemptRequest'), responses: { 201: response('QuizAttemptResult'), ...quizErrors } }
    }
  },
  components: { schemas: JSON.parse(JSON.stringify(schemas.$defs).replaceAll('#/$defs/', '#/components/schemas/')) }
};
const output = `${JSON.stringify(openapi, null, 2)}\n`;
const target = new URL('../contracts/openapi.json', import.meta.url);
if (process.argv.includes('--check')) {
  if (readFileSync(target, 'utf8') !== output) throw new Error('OpenAPI is stale. Run npm run contract:build.');
  console.log('OpenAPI matches shared JSON schemas.');
} else {
  writeFileSync(target, output);
  console.log('Generated contracts/openapi.json from contracts/schemas.json.');
}
