"""T18 acceptance tests: persistence, replay, ownership and audit integrity."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from copy import deepcopy
import csv
import io
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from uuid import uuid4

from fastapi.testclient import TestClient

from backend.app import create_app as create_upstream
from reading_sessions.api import create_app
from reading_sessions.adapters import t16_event
from reading_sessions.models import EventRequest, SessionCreate
from reading_sessions.store import ROOT, SessionStore


BASE = "/api/v1/sessions"
VERSIONS = {"contract": "t18.v1", "app": "t18-test-v1", "pipeline": "T16:6dc8790", "model": "offline", "prompt": "T13:0.1.0"}
TIME = "2026-11-09T08:00:00.000Z"
DOC = "hci-reading-sample"


def envelope(event_id=None):
    return {"event_id": event_id or str(uuid4()), "occurred_at": TIME, "versions": dict(VERSIONS)}


def creation(session_id="session-a", document_id=DOC):
    return {**envelope(), "session_id": session_id, "document_id": document_id,
            "page_number": 1, "current_level": "M1", "experimental_mode": "adaptive"}


def question_pair(query_id="query-1", level="M1", **response_fields):
    source = json.loads((ROOT / "data/source-metadata.json").read_text(encoding="utf-8"))["sources"][0]
    request = {"document_id": DOC, "question": "Phản hồi là gì?", "level": level}
    response = {"id": query_id, **request, "mode": "mock", "status": "answered",
                "answer": "Đây là phản hồi được lưu.", "citations": [source], "created_at": TIME, **response_fields}
    return {"experimental_mode": "adaptive", "request": request, "response": response}


def quiz_result(attempt_id="quiz-1"):
    return {"id": attempt_id, "document_id": DOC, "topic_id": "feedback", "source_id": "s1-visibility",
            "score": {"correct": 1, "total": 1, "percentage": 100.0}, "created_at": TIME,
            "answers": [{"question_id": "item-1", "selected_option": "A", "correct_option": "A", "is_correct": True,
                         "explanation": "Phản hồi giúp người đọc biết trạng thái.",
                         "source": {"document_id": DOC, "source_id": "s1-visibility", "page_number": 1, "original_page_number": 1}}]}


class SessionTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory(prefix="t18-test-")
        self.addCleanup(self.temp.cleanup)
        self.database = Path(self.temp.name) / "app.sqlite"
        self.app = create_app(self.database)
        self.client = TestClient(self.app)
        self.client.__enter__()
        self.addCleanup(lambda: self.client.__exit__(None, None, None))
        self.user = {"X-User-ID": "user-a"}

    def create(self, value=None, user=None):
        response = self.client.post(BASE, json=value or creation(), headers=user or self.user)
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    def snapshot(self, session_id="session-a"):
        response = self.client.get(f"{BASE}/{session_id}", headers=self.user)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def body(self, event_type, payload, revision=None, session_id="session-a", event_id=None):
        if revision is None:
            revision = self.snapshot(session_id)["revision"]
        return {"expected_revision": revision, "event": {**envelope(event_id), "event_type": event_type, "payload": payload}}

    def send(self, event_type, payload, session_id="session-a", **kwargs):
        body = self.body(event_type, payload, session_id=session_id, **kwargs)
        response = self.client.post(f"{BASE}/{session_id}/events", headers=self.user, json=body)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def logs(self, **params):
        response = self.client.get("/api/v1/session-logs", headers=self.user, params=params)
        self.assertEqual(response.status_code, 200, response.text)
        return [json.loads(line) for line in response.text.splitlines()]

    def test_reopen_restores_document_page_history_feedback_quiz_levels_and_mode(self):
        self.create()
        self.send("query.completed", question_pair(level="M1"))
        self.send("feedback.submitted", {"feedback_id": "feedback-1", "query_id": "query-1", "understood": False, "suggested_level": "M2"})
        self.assertEqual(self.snapshot()["current_level"], "M1")
        self.send("level.changed", {"level": "M2"})
        self.send("quiz.completed", {"result": quiz_result()})
        self.send("experiment.changed", {"experimental_mode": "fixed"})
        with TestClient(create_upstream(database_path=self.database, upload_directory=Path(self.temp.name) / "uploads")) as upload:
            content = (ROOT / "data/hci-reading-sample.pdf").read_bytes()
            response = upload.post("/api/v1/documents/upload", files={"file": ("chapter.pdf", content, "application/pdf")}, data={"subject": "HCI"})
            self.assertEqual(response.status_code, 201, response.text)
            doc_id = response.json()["document_id"]
        self.send("reading.progress", {"document_id": doc_id, "page_number": 2})
        expected = self.snapshot()
        self.client.__exit__(None, None, None)
        self.client = TestClient(create_app(self.database))
        self.client.__enter__()
        restored = self.client.post(f"{BASE}/session-a/restore", headers=self.user, json=envelope())
        self.assertEqual(restored.status_code, 200, restored.text)
        self.assertEqual(restored.json()["session"], expected)
        state = restored.json()["session"]
        self.assertEqual((state["document_id"], state["page_number"], state["current_level"], state["experimental_mode"]),
                         (doc_id, 2, "M2", "fixed"))
        self.assertEqual(state["queries"][0]["answer_level"], "M1")
        self.assertEqual(state["queries"][0]["experimental_mode"], "adaptive")
        self.assertEqual(state["feedback"][0]["answer_level"], "M1")
        self.assertEqual(state["quizzes"][0]["current_level"], "M2")
        self.assertEqual(state["quizzes"][0]["result"], quiz_result())

    def test_separate_process_reopens_the_same_database(self):
        self.create()
        self.send("reading.progress", {"document_id": DOC, "page_number": 2})
        self.send("level.changed", {"level": "M3"})
        script = ("import json,sys; from reading_sessions.store import SessionStore; "
                  "s=SessionStore(sys.argv[1]); s.initialize(); print(json.dumps(s.snapshot('user-a','session-a')))")
        result = subprocess.run([sys.executable, "-c", script, str(self.database)], cwd=ROOT, capture_output=True, text=True, check=True)
        state = json.loads(result.stdout)
        self.assertEqual((state["page_number"], state["current_level"]), (2, "M3"))

    def test_lost_response_retry_keeps_one_event_and_two_request_attempts(self):
        self.create()
        body = self.body("query.completed", question_pair())
        headers = {**self.user, "X-Request-ID": "network-request"}
        first = self.client.post(f"{BASE}/session-a/events", headers=headers, json=body)
        second = self.client.post(f"{BASE}/session-a/events", headers=headers, json=body)
        self.assertEqual((first.status_code, second.status_code), (200, 200))
        self.assertTrue(second.json()["replayed"])
        self.assertNotEqual(first.json()["attempt_id"], second.json()["attempt_id"])
        self.assertEqual(second.json()["attempt_number"], 2)
        self.assertEqual(len(self.snapshot()["queries"]), 1)
        rows = [r for r in self.logs() if r["event_id"] == body["event"]["event_id"]]
        self.assertEqual(sum(r["record_type"] == "event" for r in rows), 1)
        self.assertEqual([r["outcome"] for r in rows if r["record_type"] == "request"], ["applied", "replayed"])

    def test_create_retry_is_idempotent_even_after_later_progress(self):
        body = creation()
        self.create(body)
        self.send("reading.progress", {"document_id": DOC, "page_number": 2})
        again = self.client.post(BASE, headers=self.user, json=body)
        self.assertEqual(again.status_code, 200)
        self.assertTrue(again.json()["replayed"])
        self.assertEqual(self.snapshot()["page_number"], 2)

    def test_old_event_retry_does_not_restore_obsolete_level(self):
        self.create()
        body = self.body("level.changed", {"level": "M2"})
        self.client.post(f"{BASE}/session-a/events", headers=self.user, json=body)
        self.send("level.changed", {"level": "M3"})
        retry = self.client.post(f"{BASE}/session-a/events", headers=self.user, json=body)
        self.assertTrue(retry.json()["replayed"])
        self.assertEqual(self.snapshot()["current_level"], "M3")

    def test_changed_payload_and_stale_revision_are_rejected_atomically(self):
        self.create()
        body = self.body("level.changed", {"level": "M2"})
        self.client.post(f"{BASE}/session-a/events", headers=self.user, json=body)
        changed = deepcopy(body)
        changed["event"]["payload"]["level"] = "M3"
        conflict = self.client.post(f"{BASE}/session-a/events", headers=self.user, json=changed)
        self.assertEqual(conflict.status_code, 409)
        self.assertEqual(conflict.json()["error"]["code"], "EVENT_ID_CONFLICT")
        changed["event"]["event_id"] = "late-event"
        stale = self.client.post(f"{BASE}/session-a/events", headers=self.user, json=changed)
        self.assertEqual(stale.json()["error"]["code"], "REVISION_CONFLICT")
        self.assertEqual(self.snapshot()["current_level"], "M2")
        self.assertEqual(len([r for r in self.logs() if r["record_type"] == "request" and r["outcome"] == "rejected"]), 2)

    def test_concurrent_retries_are_serialized_across_database_connections(self):
        self.create()
        value = EventRequest.model_validate(self.body("query.completed", question_pair()))
        with ThreadPoolExecutor(max_workers=8) as pool:
            receipts = list(pool.map(lambda n: self.app.state.store.event("user-a", "session-a", value, f"req-{n}"), range(8)))
        self.assertEqual(sum(not r["replayed"] for r in receipts), 1)
        self.assertEqual(sorted(r["attempt_number"] for r in receipts), list(range(1, 9)))
        self.assertEqual(len(self.snapshot()["queries"]), 1)

    def test_users_and_sessions_do_not_share_history_or_exports(self):
        self.create()
        self.create(creation("session-b"))
        self.create(creation("session-other"), {"X-User-ID": "user-b"})
        self.send("query.completed", question_pair())
        self.assertEqual(self.snapshot("session-b")["queries"], [])
        other = {"X-User-ID": "user-b"}
        for method, path, body in [
            ("GET", f"{BASE}/session-a", None),
            ("POST", f"{BASE}/session-a/restore", envelope()),
            ("POST", f"{BASE}/session-a/events", self.body("level.changed", {"level": "M3"})),
            ("GET", "/api/v1/session-logs?session_id=session-a", None),
        ]:
            response = self.client.request(method, path, headers=other, json=body)
            self.assertEqual(response.status_code, 404, response.text)
        listed = self.client.get(BASE, headers=other).json()["sessions"]
        self.assertEqual([s["session_id"] for s in listed], ["session-other"])
        self.assertTrue(all(r["user_id"] == "user-a" for r in self.logs()))
        wrong_feedback = self.body("feedback.submitted", {"feedback_id": "fb", "query_id": "query-1", "understood": True}, session_id="session-b")
        response = self.client.post(f"{BASE}/session-b/events", headers=self.user, json=wrong_feedback)
        self.assertEqual(response.status_code, 404)

    def test_no_fifty_question_truncation(self):
        self.create()
        for n in range(55):
            self.send("query.completed", question_pair(query_id=f"query-{n}"))
        self.assertEqual(len(self.snapshot()["queries"]), 55)
        self.assertEqual(self.snapshot()["queries"][0]["query_id"], "query-0")

    def test_bad_page_unknown_document_and_invalid_quiz_roll_back(self):
        self.create()
        bad_quiz = quiz_result()
        bad_quiz["score"]["correct"] = 0
        cases = [("reading.progress", {"document_id": DOC, "page_number": 999}, 422),
                 ("reading.progress", {"document_id": "unknown", "page_number": 1}, 404),
                 ("quiz.completed", {"result": bad_quiz}, 422)]
        for kind, payload, status in cases:
            body = self.body(kind, payload)
            response = self.client.post(f"{BASE}/session-a/events", headers=self.user, json=body)
            self.assertEqual(response.status_code, status, response.text)
        self.assertEqual(self.snapshot()["revision"], 1)
        self.assertEqual(self.snapshot()["quizzes"], [])
        self.assertEqual(len([r for r in self.logs() if r["record_type"] == "event"]), 1)

    def test_feedback_and_quiz_ids_cannot_be_reused_as_new_events(self):
        self.create()
        self.send("query.completed", question_pair())
        for kind, payload in [("query.completed", question_pair()),
                              ("feedback.submitted", {"feedback_id": "fb-1", "query_id": "query-1", "understood": True}),
                              ("quiz.completed", {"result": quiz_result()})]:
            if kind != "query.completed":
                self.send(kind, payload)
            response = self.client.post(f"{BASE}/session-a/events", headers=self.user, json=self.body(kind, payload))
            self.assertEqual(response.status_code, 409, response.text)

    def test_strict_contract_and_timestamp_validation(self):
        self.create()
        base = self.body("level.changed", {"level": "M2"})
        for mutate in [lambda b: b["event"].update(occurred_at="yesterday"),
                       lambda b: b["event"].update(occurred_at="2026-11-09T08:00:00"),
                       lambda b: b["event"]["versions"].update(contract="t18.v2"),
                       lambda b: b["event"]["payload"].update(level="M4"),
                       lambda b: b.update(expected_revision="1"),
                       lambda b: b["event"].update(unknown=True)]:
            body = deepcopy(base)
            mutate(body)
            self.assertEqual(self.client.post(f"{BASE}/session-a/events", headers=self.user, json=body).status_code, 422)
        self.assertEqual(self.client.get(BASE).status_code, 422)
        self.assertEqual(self.client.post(BASE, headers=self.user, content=b"x" * (256 * 1024 + 1)).status_code, 413)

    def test_query_errors_and_collection_scope_preserve_correlation(self):
        self.create()
        request = {"scope": "collection", "document_ids": [DOC], "question": "Tài liệu nói gì?", "level": "M1"}
        response = {"id": "collection-1", "document_id": None, "question": request["question"], "level": "M1", "scope": "collection",
                    "mode": "rag", "generation_id": "generation-1", "status": "insufficient_evidence", "answer": "Chưa đủ căn cứ.",
                    "citations": [], "created_at": TIME}
        self.send("query.completed", {"experimental_mode": "adaptive", "request": request, "response": response})
        failure = t16_event(**envelope(), experimental_mode="adaptive", request=request, status_code=503,
                            response={"error": {"code": "PROVIDER_ERROR", "message": "Retry later", "details": [{"query_id": "failed-1"}]}})
        self.send(failure.event_type, failure.payload.model_dump())
        queries = self.snapshot()["queries"]
        self.assertIsNone(queries[0]["response"]["document_id"])
        self.assertEqual(queries[0]["request"]["document_ids"], [DOC])
        self.assertEqual((queries[1]["query_id"], queries[1]["status"], queries[1]["http_status"]), ("failed-1", "failed", 503))

    def test_jsonl_csv_include_ids_versions_retry_and_unicode(self):
        self.create()
        self.send("query.completed", question_pair())
        self.send("experiment.changed", {"experimental_mode": "=SUM(1,2)"})
        rows = self.logs()
        self.assertTrue(all(r["user_id"] == "user-a" and r["session_id"] == "session-a" for r in rows))
        self.assertTrue(all(json.loads(r["versions_json"])["contract"] == "t18.v1" for r in rows))
        response = self.client.get("/api/v1/session-logs?format=csv", headers=self.user)
        self.assertEqual(response.status_code, 200, response.text)
        csv_rows = list(csv.DictReader(io.StringIO(response.text)))
        self.assertEqual(len(csv_rows), len(rows))
        self.assertTrue(any("Đây là phản hồi" in r.get("payload_json", "") for r in csv_rows))
        self.assertTrue(any(r["experimental_mode"] == "'=SUM(1,2)" for r in csv_rows))
        self.assertTrue(any(r["experimental_mode"] == "=SUM(1,2)" for r in rows))

    def test_legacy_history_is_preserved_and_not_assigned_to_an_arbitrary_user(self):
        with TestClient(create_upstream(database_path=self.database)) as upstream:
            result = upstream.post("/api/v1/questions", json=question_pair()["request"])
            self.assertEqual(result.status_code, 201)
        self.app.state.store.initialize()
        self.create()
        self.assertEqual(self.snapshot()["queries"], [])
        with closing(sqlite3.connect(self.database)) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM questions").fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM t18_migrations").fetchone()[0], 3)

    def test_generation_context_survives_a_mode_change_while_answer_is_in_flight(self):
        self.create()
        pending = question_pair(level="M1")
        pending["response"]["level"] = "M2"
        self.send("experiment.changed", {"experimental_mode": "fixed"})
        self.send("level.changed", {"level": "M3"})
        self.send("query.completed", pending)
        query = self.snapshot()["queries"][0]
        self.assertEqual((query["requested_level"], query["answer_level"], query["experimental_mode"]), ("M1", "M2", "adaptive"))
        self.assertEqual(self.snapshot()["experimental_mode"], "fixed")
        self.assertEqual(self.snapshot()["current_level"], "M3")
        query_events = [r for r in self.logs() if r["query_id"] == "query-1"]
        self.assertTrue(all(r["experimental_mode"] == "adaptive" for r in query_events))

    def test_invalid_upstream_shape_and_missing_generation_versions_are_rejected(self):
        self.create()
        bad = question_pair()
        bad["response"]["answer"] = 123
        response = self.client.post(f"{BASE}/session-a/events", headers=self.user, json=self.body("query.completed", bad))
        self.assertEqual(response.status_code, 422)
        rag = question_pair(mode="rag", generation_id="g1", scope="document", status="insufficient_evidence", citations=[])
        body = self.body("query.completed", rag)
        body["event"]["versions"] = {"app": "test"}
        response = self.client.post(f"{BASE}/session-a/events", headers=self.user, json=body)
        self.assertEqual(response.status_code, 422, response.text)
        self.assertEqual(response.json()["error"]["code"], "GENERATION_VERSION_REQUIRED")
        self.assertEqual(self.snapshot()["queries"], [])

    def test_failed_upload_status_is_reported_without_losing_saved_progress(self):
        self.create()
        with self.app.state.store.connection(write=True) as db:
            db.execute("INSERT INTO document_uploads (document_id, subject, size_bytes, status, error, created_at, updated_at) "
                       "VALUES (?,?,?,'failed',?,?,?)", (DOC, "HCI", 1, "missing file", TIME, TIME))
        response = self.client.post(f"{BASE}/session-a/restore", headers=self.user, json=envelope())
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["session"]["document_status"], "failed")
        self.assertEqual(response.json()["session"]["document_id"], DOC)
        invalid = self.client.post(f"{BASE}/session-a/events", headers=self.user,
                                   json=self.body("reading.progress", {"document_id": DOC, "page_number": 2}))
        self.assertEqual(invalid.status_code, 409)

    def test_published_sample_events_restore_exact_state(self):
        fixture = json.loads((ROOT / "contracts/t18/examples/session-flow.json").read_text(encoding="utf-8"))
        headers = {"X-User-ID": fixture["user_id"]}
        response = self.client.post(BASE, headers=headers, json=fixture["create"])
        self.assertEqual(response.status_code, 201, response.text)
        sid = fixture["create"]["session_id"]
        for body in fixture["events"]:
            response = self.client.post(f"{BASE}/{sid}/events", headers=headers, json=body)
            self.assertEqual(response.status_code, 200, response.text)
        response = self.client.post(f"{BASE}/{sid}/restore", headers=headers, json=fixture["restore"])
        self.assertEqual(response.status_code, 200, response.text)
        state = response.json()["session"]
        self.assertEqual((state["page_number"], state["current_level"], state["experimental_mode"]), (2, "M2", "fixed"))
        self.assertEqual((len(state["queries"]), len(state["feedback"]), len(state["quizzes"])), (1, 1, 1))

    def test_database_write_failure_rolls_back_event_and_projection_together(self):
        self.create()
        value = EventRequest.model_validate(self.body("query.completed", question_pair()))
        with self.app.state.store.connection(write=True) as db:
            db.execute("CREATE TRIGGER fail_query BEFORE INSERT ON reading_queries BEGIN SELECT RAISE(ABORT,'simulated write failure'); END")
        with self.assertRaises(sqlite3.IntegrityError):
            self.app.state.store.event("user-a", "session-a", value, "request-failed")
        state = self.snapshot()
        self.assertEqual(state["revision"], 1)
        self.assertEqual(state["queries"], [])
        self.assertEqual(len([row for row in self.logs() if row["record_type"] == "event"]), 1)
        with self.app.state.store.connection(write=True) as db:
            db.execute("DROP TRIGGER fail_query")
        receipt = self.app.state.store.event("user-a", "session-a", value, "request-retry")
        self.assertFalse(receipt["replayed"])
        self.assertEqual(len(self.snapshot()["queries"]), 1)

    def test_streamed_export_can_resume_on_another_worker_thread(self):
        self.create()
        rows = self.app.state.store.export_rows("user-a")
        with ThreadPoolExecutor(max_workers=1) as pool:
            first = pool.submit(next, rows).result()
            second = next(rows)
            rows.close()
        self.assertEqual(first["record_type"], "event")
        self.assertEqual(second["record_type"], "request")

    def test_startup_preserves_existing_t16_document_and_source_metadata(self):
        self.create()
        with self.app.state.store.connection(write=True) as db:
            db.execute("UPDATE documents SET metadata_json=json_set(metadata_json,'$.title',?) WHERE id=?", ("T16 processed document", DOC))
            db.execute("UPDATE sources SET metadata_json=json_set(metadata_json,'$.text',?) WHERE id=?", ("T16 processed source", "s1-visibility"))
        self.app.state.store.initialize()
        self.assertEqual(self.snapshot()["document"]["title"], "T16 processed document")
        with self.app.state.store.connection() as db:
            source = json.loads(db.execute("SELECT metadata_json FROM sources WHERE id='s1-visibility'").fetchone()[0])
        self.assertEqual(source["text"], "T16 processed source")


if __name__ == "__main__":
    unittest.main()
