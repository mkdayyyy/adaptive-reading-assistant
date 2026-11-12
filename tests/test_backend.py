"""HTTP and SQLite regression tests for the FastAPI backend.

Run from the repository root with ``python -m unittest discover -s tests``.
"""

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest

from fastapi.testclient import TestClient

from backend.app import create_app
from backend.contracts import validate


DOCUMENT_ID = "hci-reading-sample"
API_PREFIX = "/api/v1"
MAX_BODY_BYTES = 16 * 1024


@contextmanager
def running_app(**options):
    options.setdefault("database_path", ":memory:")
    # These T16 tests describe the single bundled sample; the preloaded library has its own tests.
    options.setdefault("enable_library", False)
    app = create_app(**options)
    with TestClient(app) as client:
        yield client, app


def ask(client, *, question="Phản hồi là gì?", level="M1", **fields):
    return client.post(
        f"{API_PREFIX}/questions",
        json={"document_id": DOCUMENT_ID, "question": question, "level": level, **fields},
    )


class BackendTests(unittest.TestCase):
    def assert_contract(self, name, response, status=200):
        self.assertEqual(response.status_code, status, response.text)
        payload = response.json()
        validate(name, payload)
        return payload

    def assert_error(self, response, status):
        return self.assert_contract("ErrorResponse", response, status)

    def test_answers_keep_exact_citation_metadata_and_match_vietnamese(self):
        with running_app() as (client, app):
            self.assert_contract("HealthResponse", client.get(f"{API_PREFIX}/health"))
            documents = self.assert_contract(
                "DocumentList", client.get(f"{API_PREFIX}/documents")
            )
            self.assertEqual(documents["documents"][0]["id"], DOCUMENT_ID)
            metadata = self.assert_contract(
                "SourceMetadata",
                client.get(f"{API_PREFIX}/documents/{DOCUMENT_ID}/sources"),
            )
            self.assertEqual(len(metadata["pages"]), 2)
            cases = [
                ("Hiển thị trạng thái hệ thống là gì?", "s1-visibility"),
                ("Người học có quyền kiểm soát ra sao?", "s2-control"),
                ("Phản hồi có vai trò gì?", "s3-feedback"),
                ("Giải thích thích ứng hoạt động thế nào?", "s4-adaptation"),
            ]
            for question, source_id in cases:
                with self.subTest(source_id=source_id):
                    answer = self.assert_contract(
                        "QuestionResponse", ask(client, question=question, level="M2"), 201
                    )
                    self.assertEqual(answer["status"], "answered")
                    self.assertEqual(
                        answer["citations"],
                        [source for source in metadata["sources"] if source["id"] == source_id],
                    )
                    self.assertEqual(len(answer["citations"]), 1)
                    self.assertTrue(answer["answer"])
                    self.assertNotIn(answer["citations"][0]["text"], answer["answer"])
            count = app.state.db.execute("SELECT COUNT(*) FROM questions").fetchone()[0]
            self.assertEqual(count, len(cases))

    def test_explanation_levels_keep_citations_and_increase_detail(self):
        with running_app() as (client, _):
            answers = [
                self.assert_contract(
                    "QuestionResponse",
                    ask(
                        client,
                        question="Giải thích đoạn đã chọn",
                        source_id="s4-adaptation",
                        level=level,
                    ),
                    201,
                )
                for level in ("M1", "M2", "M3")
            ]
            self.assertEqual(answers[0]["citations"], answers[1]["citations"])
            self.assertEqual(answers[1]["citations"], answers[2]["citations"])
            self.assertGreater(len(answers[1]["answer"]), len(answers[0]["answer"]))
            self.assertIn("Ví dụ:", answers[1]["answer"])
            steps = answers[2]["answer"].splitlines()
            self.assertGreaterEqual(len(steps), 3)
            self.assertLessEqual(len(steps), 5)
            self.assertTrue(all(step.startswith(f"{index}. ") for index, step in enumerate(steps, 1)))

    def test_unknown_questions_refuse_unsupported_answers(self):
        with running_app() as (client, _):
            answer = self.assert_contract(
                "QuestionResponse", ask(client, question="Thủ đô nước Pháp ở đâu?"), 201
            )
            self.assertEqual(answer["status"], "insufficient_evidence")
            self.assertEqual(answer["citations"], [])

    def test_explicit_source_selection_stays_in_the_chosen_document(self):
        with running_app() as (client, _):
            selected = self.assert_contract(
                "QuestionResponse",
                ask(client, question="Giải thích đoạn đã chọn", source_id="s2-control", level="M3"),
                201,
            )
            self.assertEqual(selected["citations"][0]["id"], "s2-control")
            self.assert_error(ask(client, source_id="other-document-source"), 400)
            self.assert_error(ask(client, document_id="missing"), 404)
            self.assert_error(client.get(f"{API_PREFIX}/documents/missing/sources"), 404)
            self.assert_error(client.get(f"{API_PREFIX}/questions?document_id=missing"), 404)

    def test_http_validation_rejects_malformed_or_invalid_inputs(self):
        with running_app() as (client, _):
            cases = [
                {"level": "M4"},
                {"question": "  "},
                {"unexpected": True},
                {"question": "x" * 1001},
                {"question": 123},
                {"source_id": ""},
            ]
            for fields in cases:
                with self.subTest(fields=fields):
                    self.assert_error(ask(client, **fields), 422)
            self.assert_error(
                client.post(
                    f"{API_PREFIX}/questions",
                    content="{invalid",
                    headers={"Content-Type": "application/json"},
                ),
                400,
            )
            for content_type in (None, "text/plain"):
                with self.subTest(content_type=content_type):
                    headers = {} if content_type is None else {"Content-Type": content_type}
                    self.assert_error(
                        client.post(f"{API_PREFIX}/questions", content="{}", headers=headers), 415
                    )
            self.assert_error(client.get(f"{API_PREFIX}/questions"), 422)
            self.assert_error(client.get(f"{API_PREFIX}/does-not-exist"), 404)

    def test_body_size_limit_accepts_boundary_and_rejects_oversize(self):
        with running_app() as (client, _):
            payload = json.dumps(
                {"document_id": DOCUMENT_ID, "question": "feedback?", "level": "M1"}
            ).encode("utf-8")
            boundary = payload + b" " * (MAX_BODY_BYTES - len(payload))
            self.assert_contract(
                "QuestionResponse",
                client.post(
                    f"{API_PREFIX}/questions",
                    content=boundary,
                    headers={"Content-Type": "application/json"},
                ),
                201,
            )
            self.assert_error(
                client.post(
                    f"{API_PREFIX}/questions",
                    content=boundary + b" ",
                    headers={"Content-Type": "application/json"},
                ),
                413,
            )
            self.assert_error(ask(client, question="đ" * 8500), 413)

    def test_body_size_limit_counts_streams_without_content_length(self):
        with running_app() as (client, _):
            chunks = iter([b'{"question":"', b"x" * 8192, b"x" * 8192, b'"}'])
            request = client.build_request(
                "POST",
                f"{API_PREFIX}/questions",
                content=chunks,
                headers={"Content-Type": "application/json"},
            )
            self.assertNotIn("content-length", request.headers)
            self.assert_error(client.send(request), 413)

    def test_feedback_requires_actual_boolean_and_never_changes_answer_level(self):
        with running_app() as (client, app):
            question = self.assert_contract("QuestionResponse", ask(client, level="M2"), 201)
            route = f"{API_PREFIX}/questions/{question['id']}/feedback"
            for invalid in ("false", "true", 0, 1, None, [], {}):
                with self.subTest(understood=invalid):
                    self.assert_error(client.post(route, json={"understood": invalid}), 422)
            for understood, suggested in ((False, "M3"), (True, "M1")):
                feedback = self.assert_contract(
                    "FeedbackResponse", client.post(route, json={"understood": understood})
                )
                self.assertEqual(
                    feedback,
                    {
                        "question_id": question["id"],
                        "understood": understood,
                        "current_level": "M2",
                        "suggested_level": suggested,
                        "requires_confirmation": True,
                    },
                )
            self.assert_error(client.post(route, json={"understood": False, "extra": 1}), 422)
            self.assert_error(
                client.post(f"{API_PREFIX}/questions/missing/feedback", json={"understood": False}),
                404,
            )
            history = self.assert_contract(
                "HistoryResponse", client.get(f"{API_PREFIX}/questions?document_id={DOCUMENT_ID}")
            )
            self.assertEqual(history["questions"], [question])
            count = app.state.db.execute("SELECT COUNT(*) FROM feedback").fetchone()[0]
            self.assertEqual(count, 2)

    def test_feedback_suggestions_stay_at_level_boundaries(self):
        with running_app() as (client, _):
            for level, understood in (("M1", True), ("M3", False)):
                with self.subTest(level=level):
                    question = self.assert_contract("QuestionResponse", ask(client, level=level), 201)
                    response = client.post(
                        f"{API_PREFIX}/questions/{question['id']}/feedback",
                        json={"understood": understood},
                    )
                    feedback = self.assert_contract("FeedbackResponse", response)
                    self.assertEqual(feedback["suggested_level"], level)

    def test_sqlite_history_feedback_and_migration_survive_restart_and_reseeding(self):
        with TemporaryDirectory(prefix="nhom4-backend-test-") as directory:
            database_path = str(Path(directory) / "nested" / "app.sqlite")
            with running_app(database_path=database_path) as (client, _):
                question = self.assert_contract(
                    "QuestionResponse", ask(client, question="Giải thích thích ứng là gì?", level="M2"), 201
                )
                feedback = client.post(
                    f"{API_PREFIX}/questions/{question['id']}/feedback", json={"understood": False}
                )
                self.assert_contract("FeedbackResponse", feedback)

            with running_app(database_path=database_path) as (client, app):
                history = self.assert_contract(
                    "HistoryResponse", client.get(f"{API_PREFIX}/questions?document_id={DOCUMENT_ID}")
                )
                self.assertEqual(history["questions"], [question])
                for table, expected in (("feedback", 1), ("sources", 4), ("schema_migrations", 3)):
                    with self.subTest(table=table):
                        count = app.state.db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                        self.assertEqual(count, expected)

    def test_database_connection_closes_after_lifespan(self):
        with running_app() as (client, app):
            connection = app.state.db
            self.assertEqual(client.get(f"{API_PREFIX}/health").status_code, 200)
            self.assertEqual(connection.execute("SELECT 1").fetchone()[0], 1)
        with self.assertRaises(sqlite3.ProgrammingError):
            connection.execute("SELECT 1")

    def test_history_returns_latest_fifty_answers_in_descending_order(self):
        with running_app() as (client, app):
            question = self.assert_contract("QuestionResponse", ask(client), 201)
            start = datetime.now(timezone.utc) + timedelta(seconds=1)
            for index in range(52):
                response = {
                    **question,
                    "id": f"00000000-0000-4000-8000-{index:012d}",
                    "created_at": (start + timedelta(seconds=index)).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
                }
                app.state.db.execute(
                    "INSERT INTO questions (id, document_id, question, level, response_json, created_at) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    (
                        response["id"], response["document_id"], response["question"],
                        response["level"], json.dumps(response, ensure_ascii=False), response["created_at"],
                    ),
                )
            app.state.db.commit()
            history = self.assert_contract(
                "HistoryResponse", client.get(f"{API_PREFIX}/questions?document_id={DOCUMENT_ID}")
            )["questions"]
            self.assertEqual(len(history), 50)
            self.assertEqual(history[0]["id"], "00000000-0000-4000-8000-000000000051")
            self.assertEqual(history[-1]["id"], "00000000-0000-4000-8000-000000000002")
            self.assertEqual(
                [item["created_at"] for item in history],
                sorted((item["created_at"] for item in history), reverse=True),
            )

    def test_static_routes_serve_pdf_frontend_and_pdfjs_with_head(self):
        with running_app() as (client, _):
            pdf = client.get("/files/hci-reading-sample.pdf")
            self.assertEqual(pdf.status_code, 200)
            self.assertEqual(pdf.headers["content-type"], "application/pdf")
            self.assertTrue(pdf.content.startswith(b"%PDF-"))
            for route, content_type in (
                ("/", "text/html"),
                ("/vendor/pdfjs/pdf.mjs", "text/javascript"),
                ("/vendor/pdfjs/pdf.worker.mjs", "text/javascript"),
                ("/shared/coordinates.mjs", "text/javascript"),
                ("/files/hci-reading-sample.pdf", "application/pdf"),
                (f"{API_PREFIX}/openapi.json", "application/json"),
            ):
                with self.subTest(route=route):
                    get = client.get(route)
                    self.assertEqual(get.status_code, 200, get.text[:200])
                    self.assertTrue(get.headers["content-type"].startswith(content_type))
                    self.assertEqual(get.headers["x-content-type-options"], "nosniff")
                    head = client.head(route)
                    self.assertEqual(head.status_code, 200)
                    self.assertEqual(head.content, b"")
                    self.assertEqual(head.headers["content-length"], str(len(get.content)))

    def test_static_routes_hide_private_files_and_reject_traversal(self):
        with running_app() as (client, _):
            paths = (
                "/.env", "/data/app.sqlite", "/backend/app.py", "/backend/app.mjs",
                "/shared/contracts.mjs", "/contracts/schemas.json",
                "/vendor/pdfjs/package.json", "/vendor/pdfjs/../package.json",
                "/%2e%2e%2fdata%2fapp.sqlite", "/..%5cdata%5capp.sqlite",
                "/%2e%2e%2fbackend%2fapp.py", "/%00",
            )
            for route in paths:
                with self.subTest(route=route):
                    response = client.get(route)
                    self.assertIn(response.status_code, (400, 404), response.text[:200])
                    validate("ErrorResponse", response.json())


if __name__ == "__main__":
    unittest.main()
