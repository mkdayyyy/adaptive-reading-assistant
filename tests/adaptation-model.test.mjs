import assert from 'node:assert/strict';
import test from 'node:test';
import {
  buildRecommendation, isRecommendationActive, levelMismatchNote, parsePrefs, recommendationReason,
} from '../frontend/adaptation-model.mjs';

const base = { answerLevel: 'M1', selectedLevel: 'M1', locked: false, hasQuiz: true };

test('not understood proposes a higher level and never changes the selected level itself', () => {
  const result = buildRecommendation({ ...base, feedback: { understood: false, suggested_level: 'M2' } });
  assert.equal(result.kind, 'propose');
  assert.equal(result.to, 'M2');
  assert.equal(result.selectedLevel, 'M1');
  assert.match(result.reason, /chưa hiểu.*M1.*M2/);
});

test('understood proposes a shorter level with a reason', () => {
  const result = buildRecommendation({ ...base, answerLevel: 'M3', selectedLevel: 'M3', feedback: { understood: true, suggested_level: 'M2' } });
  assert.equal(result.kind, 'propose');
  assert.match(result.reason, /đã hiểu.*M3.*M2/);
});

test('lock suppresses the proposal but still explains it', () => {
  const result = buildRecommendation({ ...base, locked: true, feedback: { understood: false, suggested_level: 'M2' } });
  assert.equal(result.kind, 'locked');
  assert.equal(result.to, 'M2');
});

test('edge levels and already-selected targets produce no proposal', () => {
  assert.equal(buildRecommendation({ ...base, feedback: { understood: true, suggested_level: 'M1' } }).kind, 'keep');
  const top = buildRecommendation({ ...base, answerLevel: 'M3', selectedLevel: 'M3', feedback: { understood: false, suggested_level: 'M3' } });
  assert.equal(top.kind, 'keep');
  assert.match(top.reason, /chi tiết nhất/);
  assert.equal(buildRecommendation({ ...base, selectedLevel: 'M2', feedback: { understood: false, suggested_level: 'M2' } }).kind, 'keep');
});

test('levels the backend cannot serve (RAG supports only M1) are not proposed', () => {
  const result = buildRecommendation({ ...base, allowedLevels: ['M1'], feedback: { understood: false, suggested_level: 'M2' } });
  assert.equal(result.kind, 'keep');
  assert.equal(buildRecommendation({ ...base, feedback: { understood: false, suggested_level: 'M9' } }).kind, 'keep');
});

test('reason mentions the missing quiz only for documents without one', () => {
  const withQuiz = recommendationReason({ answerLevel: 'M1', target: 'M2', understood: false, hasQuiz: true });
  const without = recommendationReason({ answerLevel: 'M1', target: 'M2', understood: false, hasQuiz: false });
  assert.doesNotMatch(withQuiz, /chưa có quiz/);
  assert.match(without, /chưa có quiz/);
});

test('the reference level is the answer level, not the current selection (late answer)', () => {
  const result = buildRecommendation({ ...base, answerLevel: 'M1', selectedLevel: 'M3', feedback: { understood: false, suggested_level: 'M2' } });
  assert.equal(result.answerLevel, 'M1');
  assert.equal(result.selectedLevel, 'M3');
  assert.match(result.reason, /ở mức M1/);
});

test('level mismatch note appears only when the answer level differs from the selection', () => {
  assert.equal(levelMismatchNote('M1', 'M1'), '');
  assert.match(levelMismatchNote('M1', 'M3'), /mức M1.*mức bạn đang chọn là M3/i);
  assert.equal(levelMismatchNote('bad', 'M3'), '');
});

test('a recommendation is active only for its own answer and while the selection differs', () => {
  const recommendation = { kind: 'propose', to: 'M2' };
  assert.equal(isRecommendationActive(recommendation, { answerId: 'a', recommendationAnswerId: 'a', selectedLevel: 'M1' }), true);
  assert.equal(isRecommendationActive(recommendation, { answerId: 'b', recommendationAnswerId: 'a', selectedLevel: 'M1' }), false);
  assert.equal(isRecommendationActive(recommendation, { answerId: 'a', recommendationAnswerId: 'a', selectedLevel: 'M2' }), false);
  assert.equal(isRecommendationActive(null, { answerId: 'a', recommendationAnswerId: 'a', selectedLevel: 'M1' }), false);
});

test('stored preferences are validated', () => {
  assert.deepEqual(parsePrefs('{"level":"M3","locked":true}'), { level: 'M3', locked: true });
  assert.deepEqual(parsePrefs('{"level":"M7","locked":"yes"}'), { level: 'M1', locked: false });
  assert.deepEqual(parsePrefs('not json'), { level: 'M1', locked: false });
  assert.deepEqual(parsePrefs(null), { level: 'M1', locked: false });
});
