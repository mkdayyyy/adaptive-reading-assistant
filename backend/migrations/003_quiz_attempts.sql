-- T11 shipped this table as 002_quiz_attempts.sql; T16 already owns 002 for uploads.
-- IF NOT EXISTS keeps a database created by either branch valid without losing scores.
CREATE TABLE IF NOT EXISTS quiz_attempts (
  id TEXT PRIMARY KEY,
  document_id TEXT NOT NULL,
  topic_id TEXT NOT NULL, -- empty string means every topic of the document
  source_id TEXT,
  answers_json TEXT NOT NULL,
  score_json TEXT NOT NULL,
  result_json TEXT NOT NULL,
  created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS quiz_attempts_document_created
  ON quiz_attempts(document_id, created_at DESC);
