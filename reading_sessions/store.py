"""Atomic session projections, immutable events, and per-delivery audit records."""

from contextlib import contextmanager
import csv
from datetime import datetime, timezone
from functools import lru_cache
import hashlib
import io
import json
from pathlib import Path
import sqlite3
from uuid import uuid4

from jsonschema import Draft7Validator, FormatChecker

ROOT = Path(__file__).resolve().parents[1]


def now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


class SessionError(Exception):
    def __init__(self, status, code, message):
        super().__init__(message)
        self.status, self.code = status, code


@lru_cache(maxsize=None)
def upstream_validator(task, name):
    schema = json.loads((ROOT / f"contracts/t18/upstream/{task}-schemas.json").read_text(encoding="utf-8"))
    return Draft7Validator({**schema, "$ref": f"#/$defs/{name}"}, format_checker=FormatChecker())


def validate_upstream(task, name, value):
    if not upstream_validator(task, name).is_valid(value):
        raise SessionError(422, "UPSTREAM_CONTRACT_INVALID", f"Payload does not match {task}/{name}.")


def validate_quiz_result(value):
    if not any(upstream_validator(task, "QuizAttemptResult").is_valid(value) for task in ("t11", "t19")):
        raise SessionError(422, "UPSTREAM_CONTRACT_INVALID", "Quiz result does not match T11 or T19.")


class SessionStore:
    def __init__(self, database_path, adaptation_policy=None):
        from .adaptation import AdaptationPolicy, load_policy

        self.path = Path(database_path)
        self.adaptation_policy = (
            load_policy() if adaptation_policy is None else AdaptationPolicy.model_validate(adaptation_policy)
        )
        if str(database_path) == ":memory:":
            raise ValueError("T18 requires a file database for restart-safe storage.")

    def initialize(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connection() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("BEGIN IMMEDIATE")
            # Apply the owner's SQL with its existing migration marker. Unlike the
            # demo bootstrap, never reseed a populated T06/T16 document catalog.
            for folder, marker in ((ROOT / "backend/migrations", "schema_migrations"),
                                   (Path(__file__).parent / "migrations", "t18_migrations")):
                db.execute(f"CREATE TABLE IF NOT EXISTS {marker} (version TEXT PRIMARY KEY, applied_at TEXT NOT NULL)")
                for file in sorted(folder.glob("*.sql")):
                    if db.execute(f"SELECT 1 FROM {marker} WHERE version=?", (file.name,)).fetchone():
                        continue
                    statement = ""
                    for character in file.read_text(encoding="utf-8"):
                        statement += character
                        if character == ";" and sqlite3.complete_statement(statement):
                            db.execute(statement)
                            statement = ""
                    if statement.strip():
                        db.execute(statement)
                    db.execute(f"INSERT INTO {marker} VALUES (?,?)", (file.name, now()))
            if not db.execute("SELECT 1 FROM documents LIMIT 1").fetchone():
                metadata = json.loads((ROOT / "data/source-metadata.json").read_text(encoding="utf-8"))
                document_id = metadata["document"]["id"]
                db.execute("INSERT INTO documents VALUES (?,?,?)", (document_id, encode(metadata["document"]), now()))
                db.executemany("INSERT INTO pages VALUES (?,?,?,?,?)", [
                    (document_id, p["page_number"], p["width"], p["height"], p["rotation"]) for p in metadata["pages"]])
                db.executemany("INSERT INTO sources VALUES (?,?,?,?)", [
                    (s["id"], document_id, s["page_number"], encode(s)) for s in metadata["sources"]])

    @contextmanager
    def connection(self, *, write=False):
        # Each operation owns a connection. StreamingResponse may resume an export
        # on another worker thread; its iterator still consumes rows sequentially.
        db = sqlite3.connect(self.path, timeout=10, isolation_level=None, check_same_thread=False)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        try:
            if write:
                db.execute("BEGIN IMMEDIATE")
            yield db
            if db.in_transaction:
                db.commit()
        except Exception:
            if db.in_transaction:
                db.rollback()
            raise
        finally:
            db.close()

    @staticmethod
    def owned(db, user_id, session_id):
        row = db.execute("SELECT * FROM reading_sessions WHERE session_id=? AND user_id=?",
                         (session_id, user_id)).fetchone()
        if row is None:
            raise SessionError(404, "SESSION_NOT_FOUND", "Session not found for this user.")
        return row

    @staticmethod
    def document(db, document_id, page_number):
        row = db.execute("SELECT metadata_json FROM documents WHERE id=?", (document_id,)).fetchone()
        if row is None:
            raise SessionError(404, "DOCUMENT_NOT_FOUND", "Document is not registered by T06/T16.")
        status = db.execute("SELECT status FROM document_uploads WHERE document_id=?", (document_id,)).fetchone()
        if status is not None and status["status"] != "ready":
            raise SessionError(409, "DOCUMENT_NOT_READY", "Document is not ready.")
        if not db.execute("SELECT 1 FROM pages WHERE document_id=? AND page_number=?", (document_id, page_number)).fetchone():
            raise SessionError(422, "PAGE_OUT_OF_RANGE", "Page does not exist in the document.")
        return json.loads(row["metadata_json"])

    def create(self, user_id, value, request_id):
        data = value.model_dump()
        payload = {key: data[key] for key in ("document_id", "page_number", "current_level", "experimental_mode")}
        return self.mutate(user_id, data["session_id"], data, "session.created", payload, request_id)

    def event(self, user_id, session_id, value, request_id):
        data = value.event.model_dump()
        return self.mutate(user_id, session_id, data, data["event_type"], data["payload"],
                           request_id, value.expected_revision)

    def restore(self, user_id, session_id, value, request_id):
        return self.mutate(user_id, session_id, value.model_dump(), "session.restored", {}, request_id)

    def mutate(self, user_id, session_id, envelope, event_type, payload, request_id, expected_revision=None):
        event_id = envelope["event_id"]
        canonical = {"session_id": session_id, "event_type": event_type, "payload": payload,
                     "occurred_at": envelope["occurred_at"], "versions": envelope["versions"]}
        try:
            fingerprint = hashlib.sha256(encode(canonical).encode("utf-8")).hexdigest()
        except (ValueError, TypeError) as exc:
            raise SessionError(422, "INVALID_JSON_VALUE", "Event must contain finite JSON values.") from exc
        caught, result = None, None
        with self.connection(write=True) as db:
            # Failed business validation is logged, but its partial changes are rolled back.
            db.execute("SAVEPOINT operation")
            try:
                if event_type != "session.created":
                    self.owned(db, user_id, session_id)
                prior = db.execute("SELECT * FROM reading_events WHERE event_id=?", (event_id,)).fetchone()
                if prior is not None:
                    if prior["user_id"] != user_id or prior["fingerprint"] != fingerprint:
                        raise SessionError(409, "EVENT_ID_CONFLICT", "event_id was already used for a different operation.")
                    result = {"session_id": session_id, "event_id": event_id, "revision": prior["revision"], "replayed": True}
                else:
                    result = self.apply(db, user_id, session_id, envelope, event_type, payload, fingerprint, expected_revision)
                db.execute("RELEASE operation")
            except SessionError as exc:
                db.execute("ROLLBACK TO operation")
                db.execute("RELEASE operation")
                caught = exc
            state = db.execute("SELECT * FROM reading_sessions WHERE session_id=? AND user_id=?", (session_id, user_id)).fetchone()
            saved = db.execute("SELECT * FROM reading_events WHERE event_id=? AND user_id=? AND session_id=?",
                               (event_id, user_id, session_id)).fetchone()
            attempt_number = db.execute("SELECT COUNT(*)+1 FROM reading_requests WHERE user_id=? AND event_id=?",
                                        (user_id, event_id)).fetchone()[0]
            attempt_id = str(uuid4())
            http_status = caught.status if caught else (201 if event_type == "session.created" and not result["replayed"] else 200)
            db.execute("""INSERT INTO reading_requests
                (attempt_id,request_id,user_id,session_id,event_id,query_id,event_type,attempt_number,
                 recorded_at,outcome,http_status,detail,experimental_mode,current_level,answer_level,versions_json)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (attempt_id, request_id, user_id, session_id, event_id,
                 saved["query_id"] if saved else self.query_id(event_type, payload), event_type,
                 attempt_number, now(), "rejected" if caught else "replayed" if result["replayed"] else "applied",
                 http_status, caught.code if caught else None,
                 saved["experimental_mode"] if saved else state["experimental_mode"] if state else None,
                 state["current_level"] if state else None,
                 saved["answer_level"] if saved else None, encode(envelope["versions"])))
            if result is not None:
                result.update(attempt_id=attempt_id, attempt_number=attempt_number, request_id=request_id)
        if caught:
            raise caught
        return result

    @staticmethod
    def query_id(event_type, payload):
        if event_type == "query.completed":
            value = payload.get("response", {}).get("id")
        else:
            value = payload.get("query_id")
        return value if isinstance(value, str) else None

    def apply(self, db, user_id, session_id, envelope, event_type, payload, fingerprint, expected_revision):
        timestamp = now()
        if event_type == "session.created":
            if db.execute("SELECT 1 FROM reading_sessions WHERE session_id=?", (session_id,)).fetchone():
                raise SessionError(409, "SESSION_ID_CONFLICT", "session_id is already in use.")
            self.document(db, payload["document_id"], payload["page_number"])
            db.execute("""INSERT INTO reading_sessions
                       (session_id,user_id,document_id,page_number,current_level,experimental_mode,
                        versions_json,revision,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?)""",
                       (session_id, user_id, payload["document_id"], payload["page_number"], payload["current_level"],
                        payload["experimental_mode"], encode(envelope["versions"]), 1, timestamp, timestamp))
            state = dict(self.owned(db, user_id, session_id))
        else:
            state = dict(self.owned(db, user_id, session_id))
            if expected_revision is not None and state["revision"] != expected_revision:
                raise SessionError(409, "REVISION_CONFLICT", "Read the latest session before applying this event.")
            if event_type != "session.restored":
                state["revision"] += 1
                state["versions_json"] = encode(envelope["versions"])
                state["updated_at"] = timestamp

        previous = dict(state)
        query_id, answer_level = self.query_id(event_type, payload), None
        if event_type == "reading.progress":
            self.document(db, payload["document_id"], payload["page_number"])
            state.update(payload)
        elif event_type == "level.changed":
            state["current_level"] = payload["level"]
        elif event_type == "experiment.changed":
            state["experimental_mode"] = payload["experimental_mode"]
        elif event_type in ("query.completed", "query.failed"):
            if event_type == "query.completed":
                request, response = payload["request"], payload["response"]
                validate_upstream("t16", "QuestionRequest", request)
                if response.get("status") == "needs_clarification":
                    from backend.contracts import ContractError, validate
                    try:
                        validate("QuestionResponse", response)
                    except ContractError as exc:
                        raise SessionError(422, "UPSTREAM_CONTRACT_INVALID", "Invalid clarification response.") from exc
                else:
                    validate_upstream("t16", "QuestionResponse", response)
                if response["mode"] == "rag" and any(not envelope["versions"][key] for key in ("pipeline", "model", "prompt")):
                    raise SessionError(422, "GENERATION_VERSION_REQUIRED", "RAG events require pipeline, model and prompt versions.")
                if (request["question"] != response["question"] or request.get("document_id") != response["document_id"]
                        or request.get("scope", "document") != response.get("scope", "document")):
                    raise SessionError(422, "QUERY_MISMATCH", "Question response does not match its request.")
                answer_level = response["level"]
            else:
                validate_upstream("t16", "ErrorResponse", {"error": payload["error"]})
                if payload["request"].get("level") not in ("M1", "M2", "M3"):
                    raise SessionError(422, "QUERY_LEVEL_REQUIRED", "A failed query must retain its requested level.")
            if db.execute("SELECT 1 FROM reading_queries WHERE query_id=?", (query_id,)).fetchone():
                raise SessionError(409, "QUERY_ID_CONFLICT", "Query already recorded; retry with the original event_id.")
        elif event_type == "feedback.submitted":
            query = db.execute("SELECT answer_level FROM reading_queries WHERE query_id=? AND session_id=? AND status!='failed'",
                               (query_id, session_id)).fetchone()
            if query is None:
                raise SessionError(404, "QUERY_NOT_FOUND", "Feedback requires a completed query in this session.")
            answer_level = query["answer_level"]
            if db.execute("SELECT 1 FROM reading_feedback WHERE feedback_id=?", (payload["feedback_id"],)).fetchone():
                raise SessionError(409, "FEEDBACK_ID_CONFLICT", "Feedback already recorded.")
        elif event_type == "quiz.completed":
            result = payload["result"]
            validate_quiz_result(result)
            self.document(db, result["document_id"], 1)
            answers, score = result["answers"], result["score"]
            correct = sum(a["is_correct"] for a in answers)
            if (not answers or len({a["question_id"] for a in answers}) != len(answers)
                    or score != {"correct": correct, "total": len(answers), "percentage": round(100 * correct / len(answers), 2)}
                    or any(a["is_correct"] != (a["selected_option"] == a["correct_option"]) for a in answers)
                    or any(a["source"]["document_id"] != result["document_id"] for a in answers)):
                raise SessionError(422, "QUIZ_SCORE_MISMATCH", "Quiz result has inconsistent scores or sources.")
            if db.execute("SELECT 1 FROM reading_quizzes WHERE attempt_id=?", (result["id"],)).fetchone():
                raise SessionError(409, "QUIZ_ID_CONFLICT", "Quiz attempt already recorded.")

        from .adaptation import apply_adaptation
        apply_adaptation(db, state, previous, event_type, payload, envelope, self.adaptation_policy)

        db.execute("""UPDATE reading_sessions SET document_id=?,page_number=?,current_level=?,experimental_mode=?,
                      versions_json=?,revision=?,updated_at=? WHERE session_id=?""",
                   tuple(state[k] for k in ("document_id", "page_number", "current_level", "experimental_mode",
                                           "versions_json", "revision", "updated_at")) + (session_id,))
        db.execute("""INSERT INTO reading_events
            (event_id,session_id,user_id,query_id,event_type,revision,occurred_at,recorded_at,
             experimental_mode,current_level,answer_level,versions_json,payload_json,fingerprint)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (envelope["event_id"], session_id, user_id, query_id, event_type, state["revision"],
             envelope["occurred_at"], timestamp, payload.get("experimental_mode", state["experimental_mode"]), state["current_level"], answer_level,
             encode(envelope["versions"]), encode(payload), fingerprint))
        if event_type in ("query.completed", "query.failed"):
            response = payload.get("response")
            db.execute("INSERT INTO reading_queries VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                       (query_id, session_id, envelope["event_id"], response["status"] if response else "failed",
                        payload["request"]["level"], answer_level, encode(payload["request"]),
                        encode(response) if response else None, encode(payload["error"]) if "error" in payload else None,
                        payload.get("http_status", 201), timestamp))
        elif event_type == "feedback.submitted":
            db.execute("INSERT INTO reading_feedback VALUES (?,?,?,?,?,?,?)",
                       (payload["feedback_id"], session_id, query_id, envelope["event_id"],
                        int(payload["understood"]), payload["suggested_level"], timestamp))
        elif event_type == "quiz.completed":
            db.execute("INSERT INTO reading_quizzes VALUES (?,?,?,?,?)",
                       (payload["result"]["id"], session_id, envelope["event_id"], encode(payload["result"]), timestamp))
        return {"session_id": session_id, "event_id": envelope["event_id"], "revision": state["revision"], "replayed": False}

    def adaptation(self, user_id, session_id, event_id=None):
        from .adaptation import adaptation_state

        with self.connection() as db:
            db.execute("BEGIN")
            state = dict(self.owned(db, user_id, session_id))
            return adaptation_state(db, state, self.adaptation_policy, event_id)

    def snapshot(self, user_id, session_id):
        with self.connection() as db:
            db.execute("BEGIN")  # All projections come from the same SQLite snapshot.
            state = dict(self.owned(db, user_id, session_id))
            state["versions"] = json.loads(state.pop("versions_json"))
            row = db.execute("SELECT metadata_json FROM documents WHERE id=?", (state["document_id"],)).fetchone()
            state["document"] = json.loads(row["metadata_json"])
            status = db.execute("SELECT status FROM document_uploads WHERE document_id=?", (state["document_id"],)).fetchone()
            state["document_status"] = status["status"] if status else "ready"
            state["page"] = dict(db.execute("SELECT * FROM pages WHERE document_id=? AND page_number=?",
                                            (state["document_id"], state["page_number"])).fetchone())
            state["queries"] = []
            for row in db.execute("""SELECT q.*,e.experimental_mode,e.versions_json,e.occurred_at FROM reading_queries q
                                     JOIN reading_events e USING(event_id) WHERE q.session_id=? ORDER BY e.sequence""", (session_id,)):
                item = dict(row)
                for key in ("request", "response", "error", "versions"):
                    value = item.pop(key + "_json")
                    item[key] = json.loads(value) if value else None
                state["queries"].append(item)
            state["feedback"] = []
            for row in db.execute("""SELECT f.*,e.answer_level,e.experimental_mode,e.versions_json,e.occurred_at
                                     FROM reading_feedback f JOIN reading_events e USING(event_id)
                                     WHERE f.session_id=? ORDER BY e.sequence""", (session_id,)):
                item = dict(row)
                item["understood"] = bool(item["understood"])
                item["versions"] = json.loads(item.pop("versions_json"))
                state["feedback"].append(item)
            state["quizzes"] = []
            for row in db.execute("""SELECT q.*,e.experimental_mode,e.current_level,e.versions_json,e.occurred_at
                                     FROM reading_quizzes q JOIN reading_events e USING(event_id)
                                     WHERE q.session_id=? ORDER BY e.sequence""", (session_id,)):
                item = dict(row)
                item["result"] = json.loads(item.pop("result_json"))
                item["versions"] = json.loads(item.pop("versions_json"))
                state["quizzes"].append(item)
            return state

    def list_sessions(self, user_id, limit, offset):
        with self.connection() as db:
            rows = db.execute("""SELECT session_id,document_id,page_number,current_level,experimental_mode,revision,created_at,updated_at
                                 FROM reading_sessions WHERE user_id=? ORDER BY created_at DESC,session_id LIMIT ? OFFSET ?""",
                              (user_id, limit, offset)).fetchall()
            return {"sessions": [dict(row) for row in rows], "limit": limit, "offset": offset}

    def export_rows(self, user_id, session_id=None):
        # Read transaction also keeps events and delivery attempts mutually consistent.
        with self.connection() as db:
            db.execute("BEGIN")
            if session_id:
                self.owned(db, user_id, session_id)
            for table, record_type in (("reading_events", "event"), ("reading_requests", "request")):
                if record_type == "event":
                    sql = ("SELECT reading_events.*,reading_adaptation_evaluations.result_json AS adaptation_result_json "
                           "FROM reading_events LEFT JOIN reading_adaptation_evaluations USING(event_id) "
                           "WHERE reading_events.user_id=?")
                else:
                    sql = "SELECT * FROM reading_requests WHERE user_id=?"
                params = [user_id]
                if session_id:
                    sql += f" AND {table}.session_id=?"
                    params.append(session_id)
                for row in db.execute(sql + f" ORDER BY {table}.sequence", params):
                    item = dict(row)
                    item.pop("fingerprint", None)
                    item["record_type"] = record_type
                    yield item


EXPORT_FIELDS = ["record_type", "sequence", "user_id", "session_id", "event_id", "query_id", "request_id",
                 "attempt_id", "attempt_number", "event_type", "revision", "occurred_at", "recorded_at",
                 "experimental_mode", "current_level", "answer_level", "versions_json", "payload_json",
                 "outcome", "http_status", "detail", "adaptation_result_json", "dataset", "run_id", "release_id"]


def export_lines(rows, format):
    if format == "jsonl":
        for row in rows:
            yield encode(row) + "\n"
    else:
        buffer = io.StringIO(newline="")
        writer = csv.DictWriter(buffer, fieldnames=EXPORT_FIELDS, extrasaction="raise", lineterminator="\n")
        writer.writeheader()
        yield buffer.getvalue()
        for row in rows:
            buffer.seek(0)
            buffer.truncate()
            # Prevent spreadsheet formula evaluation; JSONL preserves exact values.
            safe = {k: "'" + v if isinstance(v, str) and v.lstrip().startswith(("=", "+", "-", "@")) else v for k, v in row.items()}
            writer.writerow(safe)
            yield buffer.getvalue()
