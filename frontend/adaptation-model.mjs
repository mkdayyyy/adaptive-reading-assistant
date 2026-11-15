// Pure rules for T23 (explanation-level adaptation). No DOM here so every rule is unit-testable.
// Core principle: a recommendation never changes the level the user selected. Only an explicit
// "accept" does, and an answer always keeps the level that was used to generate it.

export const LEVELS = ['M1', 'M2', 'M3'];
export const LEVEL_NAMES = { M1: 'Ngắn gọn', M2: 'Giải thích rõ hơn', M3: 'Từng bước, có ví dụ' };
export const LEVEL_DESCRIPTIONS = { M1: 'Ngắn gọn, vào ý chính', M2: 'Có diễn giải và ví dụ', M3: 'Chia nhỏ theo từng bước' };
export const PREFS_KEY = 'reading-assistant.level-prefs.v1';

export const isLevel = (value) => LEVELS.includes(value);
export const levelLabel = (level) => `${level} · ${LEVEL_NAMES[level] ?? ''}`.trim();

// Stored preference: { level, locked }. Anything malformed falls back to the defaults.
export function parsePrefs(raw) {
  try {
    const value = JSON.parse(raw);
    return { level: isLevel(value?.level) ? value.level : 'M1', locked: value?.locked === true };
  } catch {
    return { level: 'M1', locked: false };
  }
}

// Decide what to show after the user sends feedback on an answer.
//   answerLevel: level the answer was generated with (not the current dropdown value)
//   selectedLevel: level currently chosen in the dropdown
//   feedback: { understood, suggested_level } from the API
// Result kinds: 'propose' (ask the user), 'locked' (suppressed by the lock), 'keep' (already right).
export function buildRecommendation({ answerLevel, selectedLevel, locked, feedback, hasQuiz, allowedLevels = LEVELS }) {
  const understood = feedback.understood;
  const target = feedback.suggested_level;
  const base = { answerLevel, selectedLevel, understood };
  if (!isLevel(target) || !allowedLevels.includes(target) || target === selectedLevel) {
    return { ...base, kind: 'keep', to: selectedLevel, reason: keepReason(understood, answerLevel, selectedLevel, target) };
  }
  const reason = recommendationReason({ answerLevel, target, understood, hasQuiz });
  if (locked) return { ...base, kind: 'locked', to: target, reason };
  return { ...base, kind: 'propose', to: target, reason };
}

function keepReason(understood, answerLevel, selectedLevel, target) {
  if (target === answerLevel && !understood) return `Bạn chưa hiểu nhưng ${answerLevel} đã là mức chi tiết nhất. Hãy thử đặt lại câu hỏi hẹp hơn hoặc chọn một đoạn nguồn.`;
  if (target === answerLevel) return `Bạn đã hiểu và ${answerLevel} đã là mức ngắn gọn nhất. Hệ thống giữ nguyên mức ${selectedLevel}.`;
  return `Mức ${selectedLevel} đang chọn đã trùng gợi ý, không cần đổi.`;
}

export function recommendationReason({ answerLevel, target, understood, hasQuiz }) {
  const evidence = hasQuiz ? 'phản hồi của bạn' : 'phản hồi của bạn (tài liệu này chưa có quiz nên chưa có điểm quiz để tham khảo)';
  return understood
    ? `Bạn báo đã hiểu câu trả lời ở mức ${answerLevel}. Dựa trên ${evidence}, hệ thống đề nghị thử ${target} (${LEVEL_NAMES[target]}) cho gọn hơn.`
    : `Bạn báo chưa hiểu câu trả lời ở mức ${answerLevel}. Dựa trên ${evidence}, hệ thống đề nghị ${target} (${LEVEL_NAMES[target]}) để dễ theo dõi hơn.`;
}

// A recommendation only stays valid for the answer it was made for and while the user's current
// selection still differs from the target.
export function isRecommendationActive(recommendation, { answerId, recommendationAnswerId, selectedLevel }) {
  return Boolean(recommendation) && recommendation.kind === 'propose'
    && answerId === recommendationAnswerId && selectedLevel !== recommendation.to;
}

// Shown on an answer whose level differs from what the dropdown says now (late answer, or the
// user changed their mind while waiting). The badge always shows the answer's own level.
export function levelMismatchNote(answerLevel, selectedLevel) {
  if (!isLevel(answerLevel) || !isLevel(selectedLevel) || answerLevel === selectedLevel) return '';
  return `Câu trả lời này được tạo ở mức ${answerLevel}. Mức bạn đang chọn là ${selectedLevel} và sẽ áp dụng cho câu hỏi tiếp theo.`;
}

// Late/out-of-order guard for feedback: apply a response only if its answer is still on screen.
export const isCurrentAnswer = (shownAnswerId, responseAnswerId) => shownAnswerId === responseAnswerId;
