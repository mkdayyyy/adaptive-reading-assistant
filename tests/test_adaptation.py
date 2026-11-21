"""T22 acceptance cases through the T18 API and SQLite lifecycle."""

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest

from fastapi.testclient import TestClient

from reading_sessions.api import create_app
from test_sessions import creation, envelope, question_pair, quiz_result


class AdaptationTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory(prefix="t22-")
        self.addCleanup(self.temp.cleanup)
        self.database = Path(self.temp.name) / "sessions.sqlite"
        self.app = create_app(self.database)
        self.client = TestClient(self.app)
        self.client.__enter__()
        self.addCleanup(lambda: self.client.__exit__(None, None, None))
        self.headers = {"X-User-ID": "t22-user"}
        self.url = "/api/v1/sessions/session-a"
        value = creation()
        value["current_level"] = "M2"
        self.assertEqual(self.client.post("/api/v1/sessions", headers=self.headers, json=value).status_code, 201)

    def state(self):
        response = self.client.get(self.url + "/adaptation", headers=self.headers)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def body(self, event_type, payload):
        return {"expected_revision": self.state()["revision"],
                "event": {**envelope(), "event_type": event_type, "payload": payload}}

    def send(self, event_type, payload, expected=200):
        endpoint = "/adaptation" if event_type.startswith("adaptation.") else "/events"
        response = self.client.post(self.url + endpoint, headers=self.headers, json=self.body(event_type, payload))
        self.assertEqual(response.status_code, expected, response.text)
        return response.json()

    def feedback(self, understood=False, query_id="query-1", feedback_id="feedback-1", level=None):
        level = level or self.state()["current_level"]
        self.send("query.completed", question_pair(query_id, level))
        self.send("feedback.submitted", {"feedback_id": feedback_id, "query_id": query_id,
                                         "understood": understood})
        return {"feedback_id": feedback_id}

    def quiz(self, correct, total=5, attempt_id="quiz-1"):
        result = quiz_result(attempt_id)
        template = result["answers"][0]
        result["answers"] = []
        for index in range(total):
            answer = deepcopy(template)
            answer.update(question_id=f"item-{index}", selected_option="A" if index < correct else "B",
                          is_correct=index < correct)
            result["answers"].append(answer)
        result["score"] = {"correct": correct, "total": total, "percentage": round(100*correct/total, 2)}
        self.send("quiz.completed", {"result": result})
        return {"quiz_attempt_id": attempt_id}

    def evaluate(self, evidence):
        return self.send("adaptation.evaluated", evidence)["adaptation"]["evaluation"]

    def test_feedback_proposes_one_step_and_only_acceptance_changes_level(self):
        evaluation = self.evaluate(self.feedback(False))
        self.assertEqual((evaluation["outcome"], evaluation["to_level"]), ("proposed", "M3"))
        self.assertTrue(evaluation["reason"])
        self.assertEqual(self.state()["current_level"], "M2")
        self.send("adaptation.decided", {"proposal_id": evaluation["proposal_id"], "decision": "accept"})
        self.assertEqual(self.state()["current_level"], "M3")
        query = self.client.get(self.url, headers=self.headers).json()["queries"][0]
        self.assertEqual(query["answer_level"], "M2")

    def test_reject_keeps_level_and_same_evidence_does_not_propose_again(self):
        evidence = self.feedback(True)
        proposal = self.evaluate(evidence)
        self.send("adaptation.decided", {"proposal_id": proposal["proposal_id"], "decision": "reject"})
        self.assertEqual(self.state()["current_level"], "M2")
        self.assertIsNone(self.state()["pending_proposal"])
        self.assertEqual(self.evaluate(evidence)["reason_code"], "evidence_used")

    def test_feedback_level_boundaries(self):
        for level, understood in (("M1", True), ("M3", False)):
            with self.subTest(level=level):
                self.send("level.changed", {"level": level})
                result = self.evaluate(self.feedback(understood, f"q-{level}", f"f-{level}"))
                self.assertEqual(result["reason_code"], "level_boundary")
                self.assertEqual(self.state()["current_level"], level)

    def test_quiz_thresholds_and_neutral_band(self):
        for correct, outcome, target in ((2, "proposed", "M3"), (3, "keep", "M2"), (4, "proposed", "M1")):
            with self.subTest(correct=correct):
                result = self.evaluate(self.quiz(correct, attempt_id=f"quiz-{correct}"))
                self.assertEqual((result["outcome"], result["to_level"]), (outcome, target))
                self.assertIn(f"{correct*20}%", result["reason"])

    def test_conflicting_signals_keep_level(self):
        evidence = {**self.feedback(False), **self.quiz(5)}
        result = self.evaluate(evidence)
        self.assertEqual(result["reason_code"], "conflicting_signals")
        self.assertIsNone(self.state()["pending_proposal"])

    def test_t19_quiz_contract_preserves_source_evidence_and_drives_rules(self):
        result = quiz_result("t19-quiz")
        result.update(topic_id=None, source_id=None)
        result["answers"][0]["source"].update(section="Feedback", bank_source_id="bank-source-1",
                                               evidence_quote="A system should keep learners informed")
        self.send("quiz.completed", {"result": result})
        saved = self.client.get(self.url, headers=self.headers).json()["quizzes"][0]["result"]
        self.assertEqual(saved, result)
        evaluation = self.evaluate({"quiz_attempt_id": "t19-quiz"})
        self.assertEqual(evaluation["to_level"], "M1")

    def test_latest_feedback_for_same_answer_supersedes_earlier_feedback(self):
        old = self.feedback(False)
        self.send("feedback.submitted", {"feedback_id": "corrected-feedback", "query_id": "query-1", "understood": True})
        self.send("adaptation.evaluated", old, 409)
        self.assertEqual(self.evaluate({"feedback_id": "corrected-feedback"})["to_level"], "M1")

    def test_quiz_boundaries_and_baseline_preexisting_database(self):
        for level, correct in (("M1", 5), ("M3", 0)):
            self.send("level.changed", {"level": level})
            result = self.evaluate(self.quiz(correct, attempt_id=f"boundary-{level}"))
            self.assertEqual(result["reason_code"], "level_boundary")
        with self.app.state.store.connection(write=True) as db:
            db.execute("UPDATE reading_sessions SET experimental_mode='baseline_m1',current_level='M3' WHERE session_id='session-a'")
            db.execute("DELETE FROM t18_migrations WHERE version='002_adaptation.sql'")
            db.execute("DROP TABLE reading_adaptation_evaluations")
            db.execute("DROP TABLE reading_level_proposals")
            db.execute("DROP TABLE reading_adaptation")
        with TestClient(create_app(self.database)) as reopened:
            state = reopened.get(self.url + "/adaptation", headers=self.headers).json()
            self.assertEqual(state["current_level"], "M1")

    def test_keep_level_suppresses_proposals_and_invalidates_pending_confirmation(self):
        proposal = self.evaluate(self.feedback(False))
        self.send("adaptation.settings_changed", {"keep_level": True})
        self.send("adaptation.decided", {"proposal_id": proposal["proposal_id"], "decision": "accept"}, 409)
        evidence = self.feedback(False, "new-query", "new-feedback")
        self.assertEqual(self.evaluate(evidence)["reason_code"], "level_held")
        self.assertEqual(self.state()["current_level"], "M2")
        self.send("adaptation.settings_changed", {"keep_level": False})
        self.assertEqual(self.evaluate(evidence)["outcome"], "proposed")

    def test_baseline_sets_m1_and_guards_all_level_write_entry_points(self):
        self.send("adaptation.settings_changed", {"mode": "baseline_m1"})
        self.assertEqual((self.state()["current_level"], self.state()["effective_level"]), ("M1", "M1"))
        self.send("level.changed", {"level": "M3"}, 409)
        self.assertEqual(self.evaluate(self.feedback(False))["reason_code"], "baseline")
        bad = question_pair("bad-baseline", "M2")
        bad["experimental_mode"] = "baseline_m1"
        self.send("query.completed", bad, 422)
        self.send("adaptation.settings_changed", {"mode": "adaptive"})
        self.assertEqual(self.state()["current_level"], "M1")

    def test_baseline_created_through_t18_and_old_adaptive_answer_keeps_its_history(self):
        value = creation("baseline-session")
        value.update(current_level="M3", experimental_mode="baseline_m1")
        self.assertEqual(self.client.post("/api/v1/sessions", headers=self.headers, json=value).status_code, 201)
        self.assertEqual(self.client.get("/api/v1/sessions/baseline-session", headers=self.headers).json()["current_level"], "M1")
        self.send("experiment.changed", {"experimental_mode": "baseline_m1"})
        self.send("query.completed", question_pair("late-adaptive", "M2"))
        self.assertEqual(self.state()["current_level"], "M1")

    def test_duplicate_evaluation_and_concurrent_acceptance_are_idempotent(self):
        body = self.body("adaptation.evaluated", self.feedback(False))
        first = self.client.post(self.url + "/adaptation", headers=self.headers, json=body).json()
        second = self.client.post(self.url + "/adaptation", headers=self.headers, json=body).json()
        self.assertTrue(second["receipt"]["replayed"])
        self.assertEqual(first["adaptation"]["evaluation"], second["adaptation"]["evaluation"])
        proposal = first["adaptation"]["evaluation"]["proposal_id"]
        decision = self.body("adaptation.decided", {"proposal_id": proposal, "decision": "accept"})
        def accept(_):
            return self.client.post(self.url + "/adaptation", headers=self.headers, json=decision)
        with ThreadPoolExecutor(max_workers=4) as pool:
            responses = list(pool.map(accept, range(4)))
        self.assertTrue(all(response.status_code == 200 for response in responses))
        self.assertEqual(sum(not response.json()["receipt"]["replayed"] for response in responses), 1)
        self.assertEqual(self.state()["current_level"], "M3")

    def test_changed_duplicate_payload_and_stale_revision_are_rejected(self):
        body = self.body("adaptation.settings_changed", {"keep_level": True})
        self.assertEqual(self.client.post(self.url + "/adaptation", headers=self.headers, json=body).status_code, 200)
        changed = deepcopy(body)
        changed["event"]["payload"]["keep_level"] = False
        response = self.client.post(self.url + "/adaptation", headers=self.headers, json=changed)
        self.assertEqual(response.json()["error"]["code"], "EVENT_ID_CONFLICT")
        stale = self.body("adaptation.settings_changed", {"keep_level": False})
        stale["expected_revision"] = 1
        self.assertEqual(self.client.post(self.url + "/adaptation", headers=self.headers, json=stale).status_code, 409)

    def test_old_confirmation_is_rejected_after_new_evidence_or_manual_level(self):
        proposal = self.evaluate(self.feedback(False))
        self.quiz(5)
        result = self.send("adaptation.decided", {"proposal_id": proposal["proposal_id"], "decision": "accept"}, 409)
        self.assertEqual(result["error"]["code"], "STALE_PROPOSAL")
        proposal = self.evaluate({"quiz_attempt_id": "quiz-1"})
        self.send("level.changed", {"level": "M3"})
        self.send("adaptation.decided", {"proposal_id": proposal["proposal_id"], "decision": "accept"}, 409)

    def test_page_progress_does_not_expire_valid_proposal(self):
        proposal = self.evaluate(self.feedback(False))
        self.send("reading.progress", {"document_id": "hci-reading-sample", "page_number": 2})
        self.send("adaptation.decided", {"proposal_id": proposal["proposal_id"], "decision": "accept"})
        self.assertEqual(self.state()["current_level"], "M3")

    def test_missing_old_or_other_user_evidence_is_rejected(self):
        self.send("adaptation.evaluated", {"feedback_id": "missing"}, 404)
        old = self.feedback(False)
        self.feedback(True, "q2", "f2")
        self.send("adaptation.evaluated", old, 409)
        response = self.client.get(self.url + "/adaptation", headers={"X-User-ID": "another-user"})
        self.assertEqual(response.status_code, 404)
        self.send("level.changed", {"level": "M3"})
        self.send("level.changed", {"level": "M2"})
        self.send("adaptation.evaluated", {"feedback_id": "f2"}, 409)

    def test_restart_restores_lock_pending_proposal_and_decision_history(self):
        proposal = self.evaluate(self.feedback(False))
        with TestClient(create_app(self.database)) as reopened:
            state = reopened.get(self.url + "/adaptation", headers=self.headers).json()
            self.assertEqual(state["pending_proposal"]["proposal_id"], proposal["proposal_id"])
        self.send("adaptation.settings_changed", {"keep_level": True})
        with TestClient(create_app(self.database)) as reopened:
            state = reopened.get(self.url + "/adaptation", headers=self.headers).json()
            self.assertTrue(state["keep_level"])
            self.assertIsNone(state["pending_proposal"])
        logs = self.client.get("/api/v1/session-logs", headers=self.headers).text
        self.assertIn("adaptation.evaluated", logs)
        self.assertIn("t22.rules.v1", logs)

    def test_changed_policy_rejects_old_confirmation(self):
        proposal = self.evaluate(self.quiz(0))
        policy = {"version": "t22.test.v2", "quiz_increase_below": 50, "quiz_decrease_at_least": 90}
        with TestClient(create_app(self.database, adaptation_policy=policy)) as other:
            body = self.body("adaptation.decided", {"proposal_id": proposal["proposal_id"], "decision": "accept"})
            response = other.post(self.url + "/adaptation", headers=self.headers, json=body)
            self.assertEqual(response.status_code, 409)

    def test_transaction_rolls_back_acceptance_when_event_write_fails(self):
        proposal = self.evaluate(self.feedback(False))
        with self.app.state.store.connection(write=True) as db:
            db.execute("""CREATE TRIGGER reject_decision BEFORE INSERT ON reading_events
                WHEN NEW.event_type='adaptation.decided' BEGIN SELECT RAISE(ABORT,'injected'); END""")
        with self.assertRaises(sqlite3.IntegrityError):
            self.send("adaptation.decided", {"proposal_id": proposal["proposal_id"], "decision": "accept"})
        self.assertEqual(self.state()["current_level"], "M2")
        self.assertEqual(self.state()["pending_proposal"]["proposal_id"], proposal["proposal_id"])

    def test_invalid_inputs_are_rejected(self):
        for payload in ({}, {"keep_level": "yes"}, {"mode": "unknown"}):
            response = self.client.post(self.url + "/adaptation", headers=self.headers,
                json=self.body("adaptation.settings_changed", payload))
            self.assertEqual(response.status_code, 422)
        response = self.client.post(self.url + "/adaptation", headers=self.headers,
            json=self.body("adaptation.evaluated", {}))
        self.assertEqual(response.status_code, 422)


if __name__ == "__main__":
    unittest.main()
