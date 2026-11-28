import unittest
from backend.log_review import summarize


class LogReviewTests(unittest.TestCase):
    def test_delivery_retries_are_separate_from_answer_counts(self):
        common = {"user_id": "rehearsal-user", "session_id": "session-1"}
        answer = {**common, "record_type": "event", "event_id": "answer-1", "event_type": "query.completed",
                  "answer_level": "M1", "experimental_mode": "baseline_m1", "payload_json": {"response": {"status": "answered"}}}
        rows = [answer] + [{**common, "record_type": "operation_request", "outcome": outcome} for outcome in ("started", "pending", "replayed")]
        result = summarize(rows)["sessions"][0]
        self.assertEqual((result["completed_queries"], result["operation_deliveries"], result["repeat_deliveries"]), (1, 3, 2))
        with self.assertRaises(ValueError):
            summarize(rows + [answer])
        with self.assertRaises(ValueError):
            summarize([{**answer, "answer_level": "M3"}])
