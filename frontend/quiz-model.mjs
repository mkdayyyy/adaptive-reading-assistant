// Pure helpers for the quiz panel. They hold the rules that keep a quiz bound to the
// document, page and passage that are open in the reader, so they can be tested without a DOM.

export const UNAVAILABLE_MESSAGES = {
  no_quiz_for_document: 'PDF này chưa có quiz. Bạn vẫn có thể đọc và hỏi đáp; quiz của tài liệu khác không được dùng thay.',
  document_version_mismatch: 'Quiz hiện có dành cho một bản PDF khác (SHA-256 hoặc số trang không khớp), nên không dùng cho tệp này.',
  sources_unavailable: 'PDF này chưa có metadata đoạn nguồn để đối chiếu quiz. Hãy chạy chế độ rag hoặc dùng tài liệu đã lập chỉ mục.',
  evidence_unresolved: 'Không đối chiếu được câu quiz nào với đúng tài liệu, trang và đoạn của PDF này.',
};

export function unavailableMessage(catalog) {
  return UNAVAILABLE_MESSAGES[catalog.reason] ?? 'Chưa có quiz cho tài liệu này.';
}

export function topicLabel(topicId) {
  if (!topicId) return 'Tất cả chủ đề';
  const [, ...rest] = topicId.split('.');
  return (rest.length ? rest.join(' ') : topicId).replaceAll('-', ' ');
}

// Physical PDF page first; the original (slide or book) page only when it differs.
export function pageLabel(source) {
  return source.original_page_number === source.page_number
    ? `trang ${source.page_number}`
    : `trang PDF ${source.page_number} (trang gốc ${source.original_page_number})`;
}

export function sourcesForTopic(catalog, topicId) {
  return catalog.sources.filter((source) => !topicId || source.topic_ids.includes(topicId));
}

// One answer per question or nothing: the API grades a complete set only.
export function buildAnswers(questions, selected) {
  if (!questions.length || questions.some((question) => !selected.get(question.id))) return null;
  return questions.map((question) => ({ question_id: question.id, selected_option: selected.get(question.id) }));
}

export function buildAttemptRequest(documentId, topicId, sourceId, answers) {
  const request = { document_id: documentId, answers };
  if (topicId) request.topic_id = topicId;
  if (sourceId) request.source_id = sourceId;
  return request;
}

// Resolve a quiz source to the passage the reader already has. Refuse anything that is not the
// same document, the same passage ID and the same physical page, rather than navigating by page alone.
export function findReaderSource(metadata, documentId, quizSource) {
  if (!metadata || !quizSource || quizSource.document_id !== documentId) return null;
  const source = metadata.sources.find((item) => item.id === quizSource.source_id);
  if (!source || source.document_id !== documentId || source.page_number !== quizSource.page_number) return null;
  return source;
}
