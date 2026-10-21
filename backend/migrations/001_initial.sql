CREATE TABLE documents (
  id TEXT PRIMARY KEY,
  metadata_json TEXT NOT NULL,
  seeded_at TEXT NOT NULL
);

CREATE TABLE pages (
  document_id TEXT NOT NULL REFERENCES documents(id),
  page_number INTEGER NOT NULL CHECK (page_number >= 1),
  width REAL NOT NULL CHECK (width > 0),
  height REAL NOT NULL CHECK (height > 0),
  rotation INTEGER NOT NULL,
  PRIMARY KEY (document_id, page_number)
);

CREATE TABLE sources (
  id TEXT PRIMARY KEY,
  document_id TEXT NOT NULL,
  page_number INTEGER NOT NULL,
  metadata_json TEXT NOT NULL,
  FOREIGN KEY (document_id, page_number) REFERENCES pages(document_id, page_number)
);

CREATE TABLE questions (
  id TEXT PRIMARY KEY,
  document_id TEXT NOT NULL REFERENCES documents(id),
  question TEXT NOT NULL,
  level TEXT NOT NULL CHECK (level IN ('M1', 'M2', 'M3')),
  response_json TEXT NOT NULL,
  created_at TEXT NOT NULL
);

CREATE INDEX questions_document_created ON questions(document_id, created_at DESC);

CREATE TABLE feedback (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  question_id TEXT NOT NULL REFERENCES questions(id),
  understood INTEGER NOT NULL CHECK (understood IN (0, 1)),
  current_level TEXT NOT NULL CHECK (current_level IN ('M1', 'M2', 'M3')),
  suggested_level TEXT NOT NULL CHECK (suggested_level IN ('M1', 'M2', 'M3')),
  created_at TEXT NOT NULL
);
