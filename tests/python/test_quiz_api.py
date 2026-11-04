import asyncio
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

import httpx

from backend.quiz_api import create_app


PROJECT_ROOT = Path(__file__).resolve().parents[2]
QUIZ_BANK = PROJECT_ROOT / "data" / "quiz-bank.json"


class QuizApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory(prefix="reading-quiz-")
        self.database_path = Path(self.temporary_directory.name) / "quiz.sqlite"
        self.app = create_app(self.database_path, QUIZ_BANK)

    def tearDown(self) -> None:
        self.temporary_directory.cleanup()

    def request(self, method: str, path: str, *, app=None, **kwargs) -> httpx.Response:
        target_app = self.app if app is None else app

        async def send() -> httpx.Response:
            transport = httpx.ASGITransport(app=target_app)
            async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
                return await client.request(method, path, **kwargs)

        return asyncio.run(send())

    def test_catalog_and_quiz_filter_hide_answer_keys(self) -> None:
        catalog = self.request("GET", "/api/v1/quizzes/catalog")
        self.assertEqual(catalog.status_code, 200)
        self.assertEqual({item["document_id"] for item in catalog.json()["documents"]}, {
            "hci-the-human",
            "dsa-elementary-sorts",
        })
        self.assertEqual(len(catalog.json()["topics"]), 12)

        response = self.request(
            "GET",
            "/api/v1/quizzes",
            params={
                "document_id": "hci-the-human",
                "topic_id": "hci.visual-input-transduction",
                "source_id": "hci-p05-text",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual([item["id"] for item in response.json()["questions"]], ["QUIZ-HCI-01"])
        self.assertNotIn("answer", response.json()["questions"][0])
        self.assertNotIn("explanation", response.json()["questions"][0])
        self.assertEqual(response.json()["questions"][0]["source"]["page_number"], 5)

        unmatched = self.request(
            "GET",
            "/api/v1/quizzes",
            params={
                "document_id": "hci-reading-sample",
                "topic_id": "hci.visual-input-transduction",
            },
        )
        self.assertEqual(unmatched.status_code, 200)
        self.assertEqual(unmatched.json(), {"questions": []})

    def test_answer_key_grading_and_sqlite_history_survive_app_restart(self) -> None:
        payload = {
            "document_id": "hci-the-human",
            "topic_id": "hci.visual-input-transduction",
            "source_id": "hci-p05-text",
            "answers": [{"question_id": "QUIZ-HCI-01", "selected_option": "A"}],
        }
        correct = self.request("POST", "/api/v1/quiz-attempts", json=payload)
        self.assertEqual(correct.status_code, 201)
        self.assertEqual(correct.json()["score"], {"correct": 1, "total": 1, "percentage": 100.0})
        self.assertTrue(correct.json()["answers"][0]["is_correct"])
        self.assertEqual(correct.json()["answers"][0]["correct_option"], "A")
        self.assertIn("hội tụ", correct.json()["answers"][0]["explanation"])
        self.assertEqual(correct.json()["answers"][0]["source"]["source_id"], "hci-p05-text")

        wrong_payload = {**payload, "answers": [{"question_id": "QUIZ-HCI-01", "selected_option": "B"}]}
        incorrect = self.request("POST", "/api/v1/quiz-attempts", json=wrong_payload)
        self.assertEqual(incorrect.status_code, 201)
        self.assertEqual(incorrect.json()["score"]["percentage"], 0)
        self.assertFalse(incorrect.json()["answers"][0]["is_correct"])

        connection = sqlite3.connect(self.database_path)
        try:
            row = connection.execute(
                "SELECT document_id, topic_id, answers_json, score_json FROM quiz_attempts WHERE id = ?",
                (correct.json()["id"],),
            ).fetchone()
        finally:
            connection.close()
        self.assertEqual(row[0:2], ("hci-the-human", "hci.visual-input-transduction"))
        self.assertEqual(json.loads(row[2]), payload["answers"])
        self.assertEqual(json.loads(row[3])["percentage"], 100)

        restarted_app = create_app(self.database_path, QUIZ_BANK)
        history = self.request(
            "GET",
            "/api/v1/quiz-attempts",
            app=restarted_app,
            params={"document_id": "hci-the-human"},
        )
        self.assertEqual(history.status_code, 200)
        self.assertEqual(len(history.json()["attempts"]), 2)
        self.assertEqual(history.json()["attempts"][1]["id"], correct.json()["id"])

    def test_submissions_require_all_matching_questions_and_valid_options(self) -> None:
        base = {
            "document_id": "hci-the-human",
            "topic_id": "hci.visual-input-transduction",
            "answers": [{"question_id": "QUIZ-HCI-01", "selected_option": "Z"}],
        }
        invalid_option = self.request("POST", "/api/v1/quiz-attempts", json=base)
        self.assertEqual(invalid_option.status_code, 422)
        self.assertEqual(invalid_option.json()["error"]["code"], "VALIDATION_ERROR")

        incomplete = self.request(
            "POST",
            "/api/v1/quiz-attempts",
            json={
                "document_id": "hci-the-human",
                "topic_id": "hci.memory-storage-rehearsal",
                "answers": [],
            },
        )
        self.assertEqual(incomplete.status_code, 422)

        no_match = self.request(
            "POST",
            "/api/v1/quiz-attempts",
            json={
                "document_id": "hci-reading-sample",
                "topic_id": "hci.visual-input-transduction",
                "answers": [{"question_id": "QUIZ-HCI-01", "selected_option": "A"}],
            },
        )
        self.assertEqual(no_match.status_code, 404)


if __name__ == "__main__":
    unittest.main()
