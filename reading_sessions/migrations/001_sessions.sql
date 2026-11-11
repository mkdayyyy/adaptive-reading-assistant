CREATE TABLE reading_sessions (
    session_id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    document_id TEXT NOT NULL REFERENCES documents(id),
    page_number INTEGER NOT NULL CHECK(page_number >= 1),
    current_level TEXT NOT NULL CHECK(current_level IN ('M1','M2','M3')),
    experimental_mode TEXT NOT NULL,
    versions_json TEXT NOT NULL,
    revision INTEGER NOT NULL CHECK(revision >= 1),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX reading_sessions_user ON reading_sessions(user_id, created_at, session_id);

CREATE TABLE reading_events (
    sequence INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id TEXT NOT NULL UNIQUE,
    session_id TEXT NOT NULL REFERENCES reading_sessions(session_id),
    user_id TEXT NOT NULL,
    query_id TEXT,
    event_type TEXT NOT NULL,
    revision INTEGER NOT NULL,
    occurred_at TEXT NOT NULL,
    recorded_at TEXT NOT NULL,
    experimental_mode TEXT NOT NULL,
    current_level TEXT NOT NULL,
    answer_level TEXT,
    versions_json TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    fingerprint TEXT NOT NULL
);
CREATE INDEX reading_events_session ON reading_events(session_id, sequence);

CREATE TABLE reading_queries (
    query_id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL REFERENCES reading_sessions(session_id),
    event_id TEXT NOT NULL UNIQUE REFERENCES reading_events(event_id),
    status TEXT NOT NULL CHECK(status IN ('answered','insufficient_evidence','failed')),
    requested_level TEXT NOT NULL,
    answer_level TEXT,
    request_json TEXT NOT NULL,
    response_json TEXT,
    error_json TEXT,
    http_status INTEGER,
    created_at TEXT NOT NULL
);
CREATE INDEX reading_queries_session ON reading_queries(session_id, created_at);

CREATE TABLE reading_feedback (
    feedback_id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL REFERENCES reading_sessions(session_id),
    query_id TEXT NOT NULL REFERENCES reading_queries(query_id),
    event_id TEXT NOT NULL UNIQUE REFERENCES reading_events(event_id),
    understood INTEGER NOT NULL CHECK(understood IN (0,1)),
    suggested_level TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE reading_quizzes (
    attempt_id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL REFERENCES reading_sessions(session_id),
    event_id TEXT NOT NULL UNIQUE REFERENCES reading_events(event_id),
    result_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE reading_requests (
    sequence INTEGER PRIMARY KEY AUTOINCREMENT,
    attempt_id TEXT NOT NULL UNIQUE,
    request_id TEXT NOT NULL,
    user_id TEXT NOT NULL,
    session_id TEXT NOT NULL,
    event_id TEXT NOT NULL,
    query_id TEXT,
    event_type TEXT NOT NULL,
    attempt_number INTEGER NOT NULL,
    recorded_at TEXT NOT NULL,
    outcome TEXT NOT NULL,
    http_status INTEGER NOT NULL,
    detail TEXT,
    experimental_mode TEXT,
    current_level TEXT,
    answer_level TEXT,
    versions_json TEXT NOT NULL
);
CREATE INDEX reading_requests_session ON reading_requests(user_id, session_id, sequence);
CREATE INDEX reading_requests_event ON reading_requests(user_id, event_id);
