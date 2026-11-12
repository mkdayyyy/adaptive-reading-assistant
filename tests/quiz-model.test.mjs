import assert from 'node:assert/strict';
import test from 'node:test';
import {
  buildAnswers, buildAttemptRequest, findReaderSource, pageLabel, sourcesForTopic, topicLabel, unavailableMessage,
} from '../frontend/quiz-model.mjs';

const metadata = {
  sources: [
    { id: 'src-a', document_id: 'doc-1', page_number: 3 },
    { id: 'src-b', document_id: 'doc-1', page_number: 3 },
    { id: 'src-c', document_id: 'doc-1', page_number: 21 },
  ],
};
const quizSource = (overrides) => ({ document_id: 'doc-1', source_id: 'src-b', page_number: 3, original_page_number: 21, ...overrides });

test('a quiz source opens only the same document, passage ID and physical page', () => {
  assert.equal(findReaderSource(metadata, 'doc-1', quizSource()).id, 'src-b');
  // Another passage on the same page is not interchangeable.
  assert.equal(findReaderSource(metadata, 'doc-1', quizSource({ source_id: 'src-a' })).id, 'src-a');
  // A page number alone, the original page number, or another document never matches.
  assert.equal(findReaderSource(metadata, 'doc-1', quizSource({ source_id: 'missing' })), null);
  assert.equal(findReaderSource(metadata, 'doc-1', quizSource({ source_id: 'src-c', page_number: 3 })), null);
  assert.equal(findReaderSource(metadata, 'doc-1', quizSource({ source_id: 'src-c', page_number: 21 })).id, 'src-c');
  assert.equal(findReaderSource(metadata, 'doc-2', quizSource()), null);
  assert.equal(findReaderSource(metadata, 'doc-1', quizSource({ document_id: 'doc-2' })), null);
  assert.equal(findReaderSource(null, 'doc-1', quizSource()), null);
});

test('page labels keep the physical page first and show a different original page', () => {
  assert.equal(pageLabel({ page_number: 5, original_page_number: 5 }), 'trang 5');
  assert.equal(pageLabel({ page_number: 3, original_page_number: 21 }), 'trang PDF 3 (trang gốc 21)');
});

test('answers are built only for a complete set', () => {
  const questions = [{ id: 'Q1' }, { id: 'Q2' }];
  assert.equal(buildAnswers(questions, new Map([['Q1', 'A']])), null);
  assert.equal(buildAnswers([], new Map()), null);
  assert.deepEqual(buildAnswers(questions, new Map([['Q1', 'A'], ['Q2', 'C']])), [
    { question_id: 'Q1', selected_option: 'A' }, { question_id: 'Q2', selected_option: 'C' },
  ]);
});

test('attempt requests carry the document and omit unselected scope', () => {
  const answers = [{ question_id: 'Q1', selected_option: 'A' }];
  assert.deepEqual(buildAttemptRequest('doc-1', '', '', answers), { document_id: 'doc-1', answers });
  assert.deepEqual(buildAttemptRequest('doc-1', 't', 's', answers), { document_id: 'doc-1', answers, topic_id: 't', source_id: 's' });
});

test('source choices follow the chosen topic', () => {
  const catalog = { sources: [{ source_id: 'a', topic_ids: ['t1'] }, { source_id: 'b', topic_ids: ['t1', 't2'] }, { source_id: 'c', topic_ids: ['t2'] }] };
  assert.deepEqual(sourcesForTopic(catalog, '').map((s) => s.source_id), ['a', 'b', 'c']);
  assert.deepEqual(sourcesForTopic(catalog, 't1').map((s) => s.source_id), ['a', 'b']);
  assert.deepEqual(sourcesForTopic(catalog, 't2').map((s) => s.source_id), ['b', 'c']);
});

test('labels and messages are readable', () => {
  assert.equal(topicLabel('hci.recall-recognition'), 'recall recognition');
  assert.equal(topicLabel(null), 'Tất cả chủ đề');
  assert.match(unavailableMessage({ reason: 'no_quiz_for_document' }), /chưa có quiz/);
  assert.match(unavailableMessage({ reason: 'document_version_mismatch' }), /bản PDF khác/);
  assert.match(unavailableMessage({ reason: 'unknown' }), /Chưa có quiz/);
});
