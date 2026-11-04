CREATE TABLE IF NOT EXISTS quiz_attempts (
  id TEXT PRIMARY KEY,
  document_id TEXT NOT NULL,
  topic_id TEXT NOT NULL,
  source_id TEXT,
  answers_json TEXT NOT NULL,
  score_json TEXT NOT NULL,
  result_json TEXT NOT NULL,
  created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS quiz_attempts_document_created
  ON quiz_attempts(document_id, created_at DESC);
