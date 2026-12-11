"""T25 shared-app acceptance; test doubles are explicit and never call Gemini."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import csv
import importlib.util
import io
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import time
import unittest
from uuid import uuid4

from fastapi.testclient import TestClient
from backend.app import create_app
from backend.contracts import PROJECT_ROOT
from backend.pipeline import Pipeline
from rag_generation import GenerationConfig
from test_pipeline import OfflineClient
from test_sessions import creation, envelope

BASE = "/api/v1"
DOC = "hci-reading-sample"


class PilotTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory(prefix="t25-")
        self.addCleanup(self.temp.cleanup)
        self.db = Path(self.temp.name) / "app.sqlite"
        self.app = create_app(database_path=self.db, api_mode="mock")
        self.client = TestClient(self.app)
        self.client.__enter__()
        self.addCleanup(lambda: self.client.__exit__(None, None, None))
        self.headers = {"X-User-ID": "pilot-alice"}
        self.sid = "pilot-session"
        result = self.client.post(BASE + "/sessions", json=creation(self.sid), headers=self.headers)
        self.assertEqual(result.status_code, 201, result.text)

    def state(self):
        return self.client.get(f"{BASE}/sessions/{self.sid}/adaptation", headers=self.headers).json()

    def event(self, kind, payload, status=200):
        body = {"expected_revision": self.state()["revision"], "event": {**envelope(), "event_type": kind, "payload": payload}}
        endpoint = "adaptation" if kind.startswith("adaptation.") else "events"
        response = self.client.post(f"{BASE}/sessions/{self.sid}/{endpoint}", headers=self.headers, json=body)
        self.assertEqual(response.status_code, status, response.text)
        return response.json()

    def submit(self, body):
        return self.client.post(f"{BASE}/pilot/sessions/{self.sid}/operations", headers=self.headers, json=body)

    def finish(self, body):
        response = self.submit(body)
        self.assertIn(response.status_code, (200, 202), response.text)
        deadline = time.monotonic() + 10
        while response.json()["status"] != "completed" and time.monotonic() < deadline:
            time.sleep(0.01)
            response = self.client.get(f"{BASE}/pilot/operations/{body['operation_id']}", headers=self.headers)
            self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["status"], "completed", response.text)
        return response.json()

    def operation(self, kind="question", payload=None):
        return self.finish({"operation_id": str(uuid4()), "kind": kind, "payload": payload or {
            "document_id": DOC, "question": "Phản hồi trạng thái là gì?", "level": "M3"}})

    def test_actual_question_feedback_proposal_accept_restore_and_logs(self):
        answer = self.operation()
        self.assertEqual((answer["http_status"], answer["result"]["level"]), (201, "M1"))
        self.assertTrue(answer["result"]["citations"])
        feedback = self.operation("feedback", {"query_id": answer["result"]["id"], "understood": False})
        proposal = feedback["adaptation"]["pending_proposal"]
        self.assertEqual((proposal["to_level"], self.state()["current_level"]), ("M2", "M1"))
        self.assertTrue(proposal["reason"])
        self.event("adaptation.decided", {"proposal_id": proposal["proposal_id"], "decision": "accept"})
        self.assertEqual(self.operation()["result"]["level"], "M2")
        self.event("reading.progress", {"document_id": DOC, "page_number": 2})
        restored = self.client.post(f"{BASE}/sessions/{self.sid}/restore", headers=self.headers, json=envelope()).json()["session"]
        self.assertEqual((restored["document_id"], restored["page_number"], restored["current_level"]), (DOC, 2, "M2"))
        self.assertEqual((len(restored["queries"]), len(restored["feedback"])), (2, 1))
        for fmt in ("csv", "jsonl"):
            response = self.client.get(f"{BASE}/pilot/sessions/{self.sid}/logs?format={fmt}", headers=self.headers)
            rows = list(csv.DictReader(io.StringIO(response.text))) if fmt == "csv" else [json.loads(line) for line in response.text.splitlines()]
            self.assertTrue(any(row["record_type"] == "operation_request" for row in rows))
            self.assertTrue(all(row["user_id"] == "pilot-alice" for row in rows))

    def test_duplicate_concurrent_request_only_runs_once_and_conflict_is_rejected(self):
        body = {"operation_id": "question-retry", "kind": "question", "payload": {"question": "Phản hồi là gì?", "level": "M3"}}
        with ThreadPoolExecutor(max_workers=4) as pool:
            responses = list(pool.map(lambda _: self.submit(body), range(4)))
        self.assertTrue(all(r.status_code in (200, 202) for r in responses), [r.text for r in responses])
        first = self.finish(body)
        self.assertEqual(self.finish(body)["result"]["id"], first["result"]["id"])
        with closing(sqlite3.connect(self.db)) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM questions").fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM reading_queries").fetchone()[0], 1)
            outcomes = [r[0] for r in db.execute("SELECT outcome FROM pilot_deliveries")]
            self.assertEqual(outcomes.count("started"), 1)
            self.assertIn("replayed", outcomes)
        body["payload"]["question"] = "Một câu khác"
        self.assertEqual(self.submit(body).status_code, 409)

    def test_baseline_forces_m1_and_suppresses_adaptation_even_with_quiz(self):
        self.event("level.changed", {"level": "M3"})
        self.event("adaptation.settings_changed", {"mode": "baseline_m1"})
        self.event("level.changed", {"level": "M2"}, status=409)
        answer = self.operation()
        self.assertEqual(answer["result"]["level"], "M1")
        feedback = self.operation("feedback", {"query_id": answer["result"]["id"], "understood": False})
        self.assertIsNone(feedback["adaptation"]["pending_proposal"])
        self.assertEqual(feedback["session"]["queries"][0]["experimental_mode"], "baseline_m1")

    def test_reject_hold_and_old_confirmation(self):
        answer = self.operation()["result"]
        feedback = self.operation("feedback", {"query_id": answer["id"], "understood": False})
        proposal = feedback["adaptation"]["pending_proposal"]["proposal_id"]
        self.event("adaptation.decided", {"proposal_id": proposal, "decision": "reject"})
        self.assertEqual(self.state()["current_level"], "M1")
        self.event("adaptation.decided", {"proposal_id": proposal, "decision": "accept"}, status=409)
        self.event("adaptation.settings_changed", {"keep_level": True})
        answer = self.operation()["result"]
        feedback = self.operation("feedback", {"query_id": answer["id"], "understood": False})
        self.assertIsNone(feedback["adaptation"]["pending_proposal"])
        self.assertEqual(self.state()["current_level"], "M1")

    def test_real_quiz_grading_records_history_and_proposes_without_question(self):
        self.event("reading.progress", {"document_id": "hci-the-human", "page_number": 1})
        questions = self.client.get(BASE + "/quizzes?document_id=hci-the-human&topic_id=hci.recall-recognition").json()["questions"]
        payload = {"document_id": "hci-the-human", "topic_id": "hci.recall-recognition", "answers": [
            {"question_id": q["id"], "selected_option": next(o["id"] for o in q["options"] if o["id"] != "A")} for q in questions]}
        # Pick a deliberately wrong option from the committed answer key.
        bank = json.loads((PROJECT_ROOT / "data/quiz-bank.json").read_text(encoding="utf-8"))
        key = {q["id"]: q["answer"] for q in bank["questions"]}
        for answer, question in zip(payload["answers"], questions):
            answer["selected_option"] = next(o["id"] for o in question["options"] if o["id"] != key[answer["question_id"]])
        result = self.operation("quiz", payload)
        self.assertEqual(result["http_status"], 201, result)
        self.assertEqual(result["result"]["score"]["percentage"], 0)
        self.assertEqual(len(result["session"]["quizzes"]), 1)
        self.assertEqual(result["adaptation"]["pending_proposal"]["to_level"], "M2")

    def test_missing_quiz_and_foreign_user_do_not_leak_session_data(self):
        result = self.operation("quiz", {"document_id": DOC, "answers": [{"question_id": "none", "selected_option": "A"}]})
        self.assertEqual(result["http_status"], 404)
        self.assertEqual(result["session"]["quizzes"], [])
        for path in (f"/sessions/{self.sid}", f"/pilot/operations/{result['operation_id']}", f"/pilot/sessions/{self.sid}/logs"):
            self.assertEqual(self.client.get(BASE + path, headers={"X-User-ID": "bob"}).status_code, 404)

    def test_cached_response_recovered_after_save_failure_without_another_generation(self):
        body = {"operation_id": "save-retry", "kind": "question", "payload": {"question": "Phản hồi là gì?", "level": "M1"}}
        service = self.app.state.pilot
        self.assertTrue(service.claim("pilot-alice", self.sid, __import__("backend.pilot", fromlist=["OperationInput"]).OperationInput(**body)))
        raw = self.client.post(BASE + "/questions", json={**body["payload"], "document_id": DOC})
        service.save_result("pilot-alice", body["operation_id"], raw.status_code, raw.json())
        # Simulates restart at result_ready; startup finalizes durable data only.
        service.initialize()
        recovered = self.finish(body)
        self.assertEqual(recovered["result"]["id"], raw.json()["id"])
        with closing(sqlite3.connect(self.db)) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM questions").fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM reading_queries").fetchone()[0], 1)

    def test_timeout_is_logged_and_replayed(self):
        self.app.state.pilot.timeout = 0.000001
        body = {"operation_id": "timeout", "kind": "question", "payload": {"question": "Phản hồi là gì?", "level": "M1"}}
        result = self.finish(body)
        self.assertEqual(result["http_status"], 504, result)
        self.assertEqual(result["session"]["queries"][0]["status"], "failed")
        self.assertEqual(self.finish(body)["result"], result["result"])

    def test_invalid_question_does_not_create_an_unfinishable_operation(self):
        result = self.submit({"operation_id": "invalid", "kind": "question", "payload": {"question": "x"}})
        self.assertEqual(result.status_code, 422)

    def test_timeout_with_maximum_operation_id_is_persisted_and_replayable(self):
        self.app.state.pilot.timeout = 0.000001
        body = {"operation_id": "a" * 128, "kind": "question", "payload": {"question": "Phản hồi là gì?", "level": "M1"}}
        result = self.finish(body)
        self.assertEqual(result["http_status"], 504)
        self.assertEqual(len(result["session"]["queries"]), 1)
        self.assertEqual(self.finish(body)["result"], result["result"])

    def test_malformed_feedback_is_rejected_before_claiming_operation(self):
        response = self.submit({"operation_id": "bad-feedback", "kind": "feedback",
                                "payload": {"query_id": {"invalid": "type"}, "understood": False}})
        self.assertEqual(response.status_code, 422)

    def test_export_identifies_rehearsal_run_and_release_in_jsonl_and_csv(self):
        self.app.state.pilot.run_context = {"dataset": "rehearsal", "run_id": "t30-check", "release_id": "frozen-fixture"}
        self.operation()
        for format in ("csv", "jsonl"):
            response = self.client.get(f"{BASE}/pilot/sessions/{self.sid}/logs?format={format}", headers=self.headers)
            rows = list(csv.DictReader(io.StringIO(response.text))) if format == "csv" else [json.loads(line) for line in response.text.splitlines()]
            self.assertTrue(rows)
            for row in rows:
                self.assertEqual((row["dataset"], row["run_id"], row["release_id"]), ("rehearsal", "t30-check", "frozen-fixture"))


class TestEmbedder:
    model, dimensions = "gemini-embedding-2", 3072
    def embed(self, text):
        return [1.0] + [0.0] * 3071


class PilotRagTests(unittest.TestCase):
    """Same normal API, real T04/T09/T17 pipeline with controlled model responses."""
    state, event, submit, finish, operation = (PilotTests.state, PilotTests.event, PilotTests.submit, PilotTests.finish, PilotTests.operation)
    def setUp(self):
        self.temp = TemporaryDirectory(prefix="t25-rag-")
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        spec = importlib.util.spec_from_file_location("prepare_pilot", PROJECT_ROOT / "scripts/prepare-pilot.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        embedder = TestEmbedder()
        module.prepare(root / "data", root / "index", embedder)
        self.transport = OfflineClient()
        pipeline = Pipeline(root / "index", root / "data", root / "runtime", GenerationConfig(model="offline-test"), embedder=embedder, client=self.transport)
        self.db = root / "app.sqlite"
        self.app = create_app(database_path=self.db, api_mode="rag", pipeline=pipeline)
        self.client = TestClient(self.app)
        self.client.__enter__()
        self.addCleanup(lambda: self.client.__exit__(None, None, None))
        self.headers, self.sid = {"X-User-ID": "pilot-alice"}, "pilot-session"
        result = self.client.post(BASE + "/sessions", json=creation(self.sid, "hci-the-human"), headers=self.headers)
        self.assertEqual(result.status_code, 201, result.text)

    def test_followup_retrieves_with_context_only_for_the_same_document_scope_and_session(self):
        first = "Hai giai đoạn thị giác là gì?"
        followup = "Giai đoạn đó hoạt động thế nào?"
        self.assertEqual(self.operation(payload={"question": first})["http_status"], 201)
        self.assertNotIn("previous_turn", self.transport.inputs[-1])
        response = self.operation(payload={"question": followup})["result"]
        self.assertEqual(self.transport.inputs[-1]["previous_turn"]["question"], first)
        audit = self.app.state.pipeline.runtime / "queries" / response["id"] / "retrieval.json"
        self.assertIn(first, json.loads(audit.read_text(encoding="utf-8"))["retrieval_question"])
        self.assertEqual(response["question"], followup)

        self.event("reading.progress", {"document_id": "dsa-elementary-sorts", "page_number": 1})
        dsa = "Thuật toán sắp xếp chọn hoạt động thế nào?"
        self.assertEqual(self.operation(payload={"question": dsa})["http_status"], 201)
        self.assertNotIn("previous_turn", self.transport.inputs[-1])
        self.assertEqual(self.operation(payload={"question": "Nó chọn phần tử nào?"})["http_status"], 201)
        self.assertEqual(self.transport.inputs[-1]["previous_turn"]["question"], dsa)
        self.assertEqual(self.operation(payload={"question": followup, "scope": "collection"})["http_status"], 201)
        self.assertNotIn("previous_turn", self.transport.inputs[-1])

        self.sid = "separate-session"
        self.assertEqual(self.client.post(BASE + "/sessions", json=creation(self.sid, "dsa-elementary-sorts"),
                                          headers=self.headers).status_code, 201)
        self.assertEqual(self.operation(payload={"question": followup, "scope": "collection"})["http_status"], 201)
        self.assertNotIn("previous_turn", self.transport.inputs[-1])

    def test_clarification_is_saved_without_citations_and_the_next_reply_uses_it(self):
        for mode, expected in (("answered", "answered"), ("clarify", "needs_clarification"),
                               ("insufficient", "insufficient_evidence")):
            self.transport.mode = mode
            response = self.operation(payload={"question": "Bạn giải thích phần đó giúp mình?"})
            self.assertEqual((response["http_status"], response["result"]["status"]), (201, expected))
            self.assertEqual(bool(response["result"]["citations"]), expected == "answered")
            self.assertEqual(response["session"]["queries"][-1]["status"], expected)
        self.assertEqual(self.transport.inputs[-1]["previous_turn"]["status"], "needs_clarification")
        self.transport.mode = "clarify_with_citation"
        response = self.operation(payload={"question": "Mình đang nói đến mục nào?"})
        self.assertEqual((response["http_status"], response["result"]["error"]["code"]), (502, "INVALID_MODEL_OUTPUT"))
        logs = self.client.get(f"{BASE}/pilot/sessions/{self.sid}/logs?format=jsonl", headers=self.headers)
        self.assertEqual(logs.status_code, 200)
        self.assertIn("needs_clarification", logs.text)

    def test_t04_t09_t17_levels_sources_selection_collection_and_insufficient(self):
        for level in ("M1", "M2", "M3"):
            self.event("level.changed", {"level": level})
            result = self.operation(payload={"question": "Hai giai đoạn thị giác là gì?", "level": "M1"})
            self.assertEqual((result["http_status"], result["result"]["level"]), (201, level), result)
            self.assertTrue(result["result"]["citations"])
            self.assertEqual(self.transport.inputs[-1]["level"], level)
        citation = result["result"]["citations"][0]
        selected = self.operation(payload={"question": "Giải thích đoạn này", "level": "M1", "source_id": citation["id"], "selected_text": citation["quote"]})
        self.assertEqual(selected["http_status"], 201, selected)
        collection = self.operation(payload={"question": "Selection sort làm gì?", "level": "M1", "scope": "collection", "document_ids": ["dsa-elementary-sorts"]})
        self.assertEqual(collection["http_status"], 201, collection)
        self.assertTrue(all(c["document_id"] == "dsa-elementary-sorts" for c in collection["result"]["citations"]))
        self.transport.mode = "insufficient"
        insufficient = self.operation()
        self.assertEqual(insufficient["result"]["status"], "insufficient_evidence")
        self.assertEqual(insufficient["result"]["citations"], [])
