CREATE TABLE reading_queries_v2 (
    query_id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL REFERENCES reading_sessions(session_id),
    event_id TEXT NOT NULL UNIQUE REFERENCES reading_events(event_id),
    status TEXT NOT NULL CHECK(status IN ('answered','insufficient_evidence','needs_clarification','failed')),
    requested_level TEXT NOT NULL,
    answer_level TEXT,
    request_json TEXT NOT NULL,
    response_json TEXT,
    error_json TEXT,
    http_status INTEGER,
    created_at TEXT NOT NULL
);
INSERT INTO reading_queries_v2 SELECT * FROM reading_queries;

CREATE TABLE reading_feedback_v2 (
    feedback_id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL REFERENCES reading_sessions(session_id),
    query_id TEXT NOT NULL REFERENCES reading_queries_v2(query_id),
    event_id TEXT NOT NULL UNIQUE REFERENCES reading_events(event_id),
    understood INTEGER NOT NULL CHECK(understood IN (0,1)),
    suggested_level TEXT,
    created_at TEXT NOT NULL
);
INSERT INTO reading_feedback_v2 SELECT * FROM reading_feedback;

DROP TABLE reading_feedback;
DROP TABLE reading_queries;
ALTER TABLE reading_queries_v2 RENAME TO reading_queries;
ALTER TABLE reading_feedback_v2 RENAME TO reading_feedback;
CREATE INDEX reading_queries_session ON reading_queries(session_id, created_at);
