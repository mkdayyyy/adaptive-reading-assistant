CREATE TABLE reading_adaptation (
    session_id TEXT PRIMARY KEY REFERENCES reading_sessions(session_id),
    keep_level INTEGER NOT NULL DEFAULT 0 CHECK (keep_level IN (0, 1)),
    context_version INTEGER NOT NULL DEFAULT 1,
    evidence_cutoff INTEGER NOT NULL DEFAULT 0
);
INSERT INTO reading_adaptation (session_id) SELECT session_id FROM reading_sessions;

CREATE TABLE reading_level_proposals (
    proposal_id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL REFERENCES reading_sessions(session_id),
    event_id TEXT NOT NULL UNIQUE,
    from_level TEXT NOT NULL,
    to_level TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('pending', 'accepted', 'rejected', 'stale')),
    context_version INTEGER NOT NULL,
    evidence_key TEXT NOT NULL,
    reason TEXT NOT NULL,
    policy_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    decided_at TEXT,
    UNIQUE (session_id, evidence_key)
);
CREATE UNIQUE INDEX reading_one_pending_proposal ON reading_level_proposals(session_id)
    WHERE status = 'pending';

CREATE TABLE reading_adaptation_evaluations (
    event_id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL REFERENCES reading_sessions(session_id),
    result_json TEXT NOT NULL
);

UPDATE reading_sessions SET current_level = 'M1', revision = revision + 1,
    updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
    WHERE experimental_mode = 'baseline_m1' AND current_level != 'M1';
