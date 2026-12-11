"""T19: quiz, reader and RAG metadata in one FastAPI app with one SQLite database."""

import copy
import json
import re
import sqlite3
import unittest
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi.testclient import TestClient

from backend.app import create_app
from backend.contracts import PROJECT_ROOT, validate
from backend.database import _seed_database
from backend.pipeline import public_source
from backend.quiz import (
    NO_QUIZ, NO_SOURCES, UNRESOLVED, VERSION_MISMATCH, QuizBankError, grade, load_quiz_bank, normalize_text,
    resolve_document_quiz,
)
from pdf_processing import process_pdf

BASE = "/api/v1"
BANK_PATH = PROJECT_ROOT / "data/quiz-bank.json"
BANK = load_quiz_bank(BANK_PATH)
DOCUMENTS = PROJECT_ROOT / "data/documents"
HCI_PDF, DSA_PDF = DOCUMENTS / "the-human.pdf", DOCUMENTS / "dsa-elementary-sorts.pdf"
HCI, DSA, SAMPLE = "hci-the-human", "dsa-elementary-sorts", "hci-reading-sample"
_PROCESSED = {}


def processed(path, document_id, original_start):
    """T04 output for a bundled PDF, computed once. This is what a RAG index publishes."""
    key = (path, document_id, original_start)
    if key not in _PROCESSED:
        result = process_pdf(path, document_id=document_id, title=document_id, original_start=original_start)
        assert result.status == "processed", result.error
        _PROCESSED[key] = result
    return _PROCESSED[key]


def rag_metadata(result, document):
    metadata = {
        "schema_version": "1.0.0", "document": document,
        "pages": [{k: p[k] for k in ("page_number", "width", "height", "rotation")} for p in result.pages],
        "sources": [public_source(c) for c in result.chunks],
    }
    return validate("SourceMetadata", metadata)


class PdfPipeline:
    """The T09/T13 runtime without embeddings or Gemini: real T04 processing and source metadata."""

    def __init__(self):
        self.indexes, self.metadata, self.pdf_files = {}, {}, {}

    def add(self, metadata, pdf):
        document_id = metadata["document"]["id"]
        self.indexes[document_id], self.metadata[document_id], self.pdf_files[document_id] = object(), metadata, Path(pdf)

    def add_bundled(self, pdf, document_id, original_start, subject):
        result = processed(pdf, document_id, original_start)
        document = {
            "id": document_id, "title": document_id, "file_name": pdf.name, "page_count": result.document["page_count"],
            "pdf_url": f"/files/{document_id}.pdf", "sha256": result.document["sha256"], "subject": subject,
            "provenance": {"kind": "licensed_source", "author": "test", "license": "test", "description": "test"},
        }
        self.add(rag_metadata(result, document), pdf)

    def ingest(self, pdf_path, document, *, max_bytes, max_pages):
        result = process_pdf(pdf_path, document_id=document["id"], title=document["title"])
        metadata = rag_metadata(result, document)
        self.add(metadata, pdf_path)
        return metadata


@contextmanager
def running(root, **options):
    options.setdefault("database_path", Path(root) / "app.sqlite")
    options.setdefault("upload_directory", Path(root) / "uploads")
    with TestClient(create_app(**options)) as client:
        yield client


def get(client, path, **params):
    return client.get(f"{BASE}{path}", params=params)


def answers_for(questions, correct=True):
    bank = {q["id"]: q for q in BANK.questions}
    def pick(question):
        right = bank[question["id"]]["answer"]
        return right if correct else next(o["id"] for o in question["options"] if o["id"] != right)
    return [{"question_id": q["id"], "selected_option": pick(q)} for q in questions]


def sql(database, statement, *parameters):
    """Read the SQLite file directly, as another process would, and always close it."""
    connection = sqlite3.connect(database)
    try:
        return connection.execute(statement, parameters).fetchall()
    finally:
        connection.close()


def error_code(response):
    return validate("ErrorResponse", response.json())["error"]["code"]


class BankTests(unittest.TestCase):
    def test_bank_pins_documents_by_sha_and_distinguishes_physical_from_original_pages(self):
        self.assertEqual({d.document_id for d in BANK.documents}, {HCI, DSA})
        self.assertEqual(len(BANK.questions), 12)
        for document, pdf in ((HCI, HCI_PDF), (DSA, DSA_PDF)):
            self.assertEqual(sha256(pdf.read_bytes()).hexdigest(), next(d.sha256 for d in BANK.documents if d.document_id == document))
        dsa_question = next(q for q in BANK.questions if q["id"] == "QUIZ-DSA-01")["source"]
        self.assertEqual((dsa_question["page_number"], dsa_question["original_page_number"]), (3, 21))

    def test_bank_rejects_unsafe_or_inconsistent_items(self):
        raw = json.loads(BANK_PATH.read_text(encoding="utf-8"))
        def mutate(change):
            value = copy.deepcopy(raw)
            change(value)
            return value
        cases = {
            "original page does not follow the document offset": lambda b: b["questions"][8]["source"].update(original_page_number=3),
            "page beyond the PDF": lambda b: b["questions"][0]["source"].update(page_number=41, original_page_number=41),
            "quote too short to identify a passage": lambda b: b["questions"][0]["source"].update(evidence_quote="eye"),
            "missing quote": lambda b: b["questions"][0]["source"].pop("evidence_quote"),
            "unknown document": lambda b: b["questions"][0]["source"].update(document_id="other"),
            "duplicate question": lambda b: b["questions"][1].update(id=b["questions"][0]["id"]),
            "answer not among options": lambda b: b["questions"][0].update(answer="Z"),
            "duplicate sha": lambda b: b["documents"][1].update(sha256=b["documents"][0]["sha256"]),
            "old schema": lambda b: b.update(schema_version="t03.quiz.v1"),
        }
        with TemporaryDirectory() as directory:
            for name, change in cases.items():
                with self.subTest(name):
                    path = Path(directory) / "bank.json"
                    path.write_text(json.dumps(mutate(change)), encoding="utf-8")
                    with self.assertRaises(QuizBankError):
                        load_quiz_bank(path)

    def test_every_question_resolves_to_exactly_one_chunk_with_matching_physical_and_original_page(self):
        for document, pdf, start in ((HCI, HCI_PDF, 1), (DSA, DSA_PDF, 19)):
            result = processed(pdf, document, start)
            chunks = {c["source_id"]: c for c in result.chunks}
            metadata = rag_metadata(result, {
                "id": document, "title": document, "file_name": pdf.name, "page_count": result.document["page_count"],
                "pdf_url": f"/files/{document}.pdf", "sha256": result.document["sha256"],
                "provenance": {"kind": "licensed_source", "author": "a", "license": "l", "description": "d"},
            })
            quiz = resolve_document_quiz(BANK, metadata)
            expected = [q for q in BANK.questions if q["source"]["document_id"] == document]
            self.assertEqual((len(quiz.questions), len(quiz.unresolved), quiz.reason), (len(expected), 0, None))
            for question in quiz.questions:
                chunk = chunks[question["source"]["source_id"]]
                self.assertEqual(chunk["page_number"], question["source"]["page_number"])
                self.assertEqual(chunk["original_page_number"], question["source"]["original_page_number"])
                self.assertIn(normalize_text(question["source"]["evidence_quote"]), normalize_text(chunk["text"]))

    def test_committed_library_metadata_is_what_the_bundled_pdfs_produce(self):
        for document, pdf, start in ((HCI, HCI_PDF, 1), (DSA, DSA_PDF, 19)):
            stored = json.loads((PROJECT_ROOT / f"data/library/{document}.source-metadata.json").read_text(encoding="utf-8"))
            self.assertEqual([s["text"] for s in stored["sources"]], [c["text"] for c in processed(pdf, document, start).chunks])


def synthetic_bank(directory, quote, page=3, offset=18, page_count=30):
    digest = sha256(b"synthetic").hexdigest()
    question = {
        "id": "Q1", "subject": "S", "topic_id": "s.topic", "difficulty": "easy", "type": "single_choice", "stem": "Stem?",
        "options": [{"id": "A", "text": "yes"}, {"id": "B", "text": "no"}], "answer": "A", "explanation": "Because.", "tags": [],
        "source": {"document_id": "syn", "bank_source_id": "syn-p", "page_number": page, "original_page_number": page + offset, "evidence_quote": quote},
    }
    path = Path(directory) / "synthetic-bank.json"
    path.write_text(json.dumps({
        "schema_version": "t19.quiz.v2", "documents": [{"document_id": "syn", "sha256": digest, "title": "Syn", "subject": "S", "page_count": page_count, "original_page_offset": offset}],
        "questions": [question],
    }), encoding="utf-8")
    return load_quiz_bank(path), digest


def synthetic_metadata(digest, sources, document_id="doc", page_count=30):
    return {
        "document": {"id": document_id, "sha256": digest, "page_count": page_count},
        "sources": [{"id": sid, "document_id": document_id, "page_number": page, "text": text, "section": "Section", **extra}
                    for sid, page, text, extra in sources],
    }


class ResolverTests(unittest.TestCase):
    """Matching is by document, page and passage; a coinciding page number never links anything."""

    def setUp(self):
        self.directory = TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)

    def resolve(self, sources, quote="the key sentence", **bank_options):
        bank, digest = synthetic_bank(self.directory.name, quote, **bank_options)
        return resolve_document_quiz(bank, synthetic_metadata(digest, sources))

    def test_picks_the_passage_that_holds_the_quote_when_the_page_has_several(self):
        quiz = self.resolve([("a", 3, "Intro paragraph.", {}), ("b", 3, "Text before.\nThe KEY\n sentence here.", {}), ("c", 3, "Other.", {})])
        self.assertEqual([q["source"]["source_id"] for q in quiz.questions], ["b"])

    def test_quote_in_two_passages_of_the_page_is_ambiguous_and_never_guessed(self):
        quiz = self.resolve([("a", 3, "The key sentence one.", {}), ("b", 3, "The key sentence two.", {})])
        self.assertEqual((quiz.questions, len(quiz.unresolved), quiz.reason), ([], 1, UNRESOLVED))

    def test_original_page_number_is_not_used_as_the_physical_page(self):
        # The bank says physical page 3 = original page 21; only physical 21 holds the quote here.
        quiz = self.resolve([("a", 3, "Unrelated text.", {}), ("b", 21, "The key sentence.", {})])
        self.assertEqual((quiz.questions, quiz.reason), ([], UNRESOLVED))

    def test_same_page_without_the_evidence_does_not_match(self):
        quiz = self.resolve([("a", 3, "Completely different content.", {})])
        self.assertEqual((quiz.questions, len(quiz.unresolved)), ([], 1))

    def test_a_source_that_reports_another_original_page_is_rejected(self):
        quiz = self.resolve([("a", 3, "The key sentence.", {"original_page_number": 3})])
        self.assertEqual(quiz.questions, [])
        quiz = self.resolve([("a", 3, "The key sentence.", {"original_page_number": 21})])
        self.assertEqual(len(quiz.questions), 1)

    def test_other_sha_with_the_same_document_id_or_page_count_gets_no_quiz(self):
        bank, digest = synthetic_bank(self.directory.name, "the key sentence")
        other = synthetic_metadata("0" * 64, [("a", 3, "The key sentence.", {})], document_id="syn")
        self.assertEqual(resolve_document_quiz(bank, other).reason, VERSION_MISMATCH)
        unrelated = synthetic_metadata("1" * 64, [("a", 3, "The key sentence.", {})])
        self.assertEqual(resolve_document_quiz(bank, unrelated).reason, NO_QUIZ)
        wrong_pages = synthetic_metadata(digest, [("a", 3, "The key sentence.", {})], page_count=29)
        self.assertEqual(resolve_document_quiz(bank, wrong_pages).reason, VERSION_MISMATCH)

    def test_same_bytes_without_sources_report_sources_unavailable(self):
        self.assertEqual(self.resolve([]).reason, NO_SOURCES)

    def test_sources_of_another_document_are_ignored(self):
        bank, digest = synthetic_bank(self.directory.name, "the key sentence")
        metadata = synthetic_metadata(digest, [("a", 3, "The key sentence.", {})])
        metadata["sources"][0]["document_id"] = "someone-else"
        self.assertEqual(resolve_document_quiz(bank, metadata).questions, [])

    def test_grading_requires_a_valid_option(self):
        questions = [{"id": "Q1", "options": [{"id": "A"}, {"id": "B"}], "answer": "A", "explanation": "e", "source": {}}]
        self.assertEqual(grade(questions, {"Q1": "B"})[0], {"correct": 0, "total": 1, "percentage": 0})
        with self.assertRaises(ValueError):
            grade(questions, {"Q1": "Z"})


class UnifiedAppTests(unittest.TestCase):
    def setUp(self):
        self.directory = TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)

    def test_one_app_serves_reader_qa_and_quiz_from_one_openapi_and_one_database(self):
        with running(self.root) as client:
            spec = client.get(f"{BASE}/openapi.json").json()
            for path in ("/questions", "/documents/{documentId}/sources", "/quizzes", "/quizzes/catalog", "/quiz-attempts"):
                self.assertIn(path, spec["paths"])
            self.assertEqual(client.get("/docs").status_code, 200)
            documents = [d["id"] for d in validate("DocumentList", get(client, "/documents").json())["documents"]]
            self.assertEqual(documents, [SAMPLE, DSA, HCI])
            for document in documents:
                self.assertEqual(client.get(f"/files/{document}.pdf").headers["content-type"], "application/pdf")
                self.assertEqual(get(client, f"/documents/{document}/content").status_code, 200)
            answer = client.post(f"{BASE}/questions", json={"document_id": SAMPLE, "question": "Giải thích khả năng quan sát trạng thái", "level": "M1"})
            self.assertEqual(answer.status_code, 201, answer.text)
            attempt = client.post(f"{BASE}/quiz-attempts", json={"document_id": HCI, "answers": answers_for(get(client, "/quizzes", document_id=HCI).json()["questions"])})
            self.assertEqual(attempt.status_code, 201, attempt.text)
        tables = {row[0] for row in sql(self.root / "app.sqlite", "SELECT name FROM sqlite_master WHERE type = 'table'")}
        self.assertTrue({"questions", "quiz_attempts", "document_uploads", "sources", "schema_migrations"} <= tables)
        versions = [row[0] for row in sql(self.root / "app.sqlite", "SELECT version FROM schema_migrations ORDER BY version")]
        self.assertEqual(versions, ["001_initial.sql", "002_uploads.sql", "003_quiz_attempts.sql", "004_upload_page_reservation.sql"])

    def test_every_documented_operation_is_routed_and_every_api_route_is_documented(self):
        spec = json.loads((PROJECT_ROOT / "contracts/openapi.json").read_text(encoding="utf-8"))
        documented = {(method.upper(), re.sub(r"\{[^}]+\}", "{}", f"/api/v1{path}")) for path, item in spec["paths"].items() for method in item}
        with running(self.root) as client:
            routed = {(method, re.sub(r"\{[^}]+\}", "{}", route.path)) for route in client.app.routes if route.path.startswith("/api/v1/")
                      for method in getattr(route, "methods", ()) if method != "HEAD"}
        routed.discard(("GET", "/api/v1/openapi.json"))
        self.assertEqual(routed, documented)

    def test_quiz_questions_open_the_exact_document_page_and_passage(self):
        with running(self.root) as client:
            for document, count in ((HCI, 8), (DSA, 4)):
                catalog = validate("QuizCatalog", get(client, "/quizzes/catalog", document_id=document).json())
                self.assertEqual((catalog["has_quiz"], catalog["question_count"], catalog["unresolved_count"]), (True, count, 0))
                metadata = validate("SourceMetadata", get(client, f"/documents/{document}/sources").json())
                sources = {s["id"]: s for s in metadata["sources"]}
                questions = validate("QuizList", get(client, "/quizzes", document_id=document).json())["questions"]
                self.assertEqual(len(questions), count)
                for question in questions:
                    reference = question["source"]
                    source = sources[reference["source_id"]]  # a real passage of this very document
                    self.assertEqual((reference["document_id"], source["document_id"]), (document, document))
                    self.assertEqual(reference["page_number"], source["page_number"])
                    self.assertIn(normalize_text(reference["evidence_quote"]), normalize_text(source["text"]))

    def test_pages_with_many_passages_resolve_to_the_passage_with_the_evidence(self):
        with running(self.root) as client:
            sources = get(client, f"/documents/{DSA}/sources").json()["sources"]
            on_page_3 = [s for s in sources if s["page_number"] == 3]
            self.assertGreater(len(on_page_3), 4)
            question = next(q for q in get(client, "/quizzes", document_id=DSA).json()["questions"] if q["id"] == "QUIZ-DSA-01")
            reference = question["source"]
            self.assertEqual((reference["page_number"], reference["original_page_number"]), (3, 21))
            chosen = next(s for s in on_page_3 if s["id"] == reference["source_id"])
            self.assertIn("smallest i + 1 elements", chosen["text"])
            self.assertNotEqual(chosen["id"], on_page_3[0]["id"])
            self.assertEqual([s["id"] for s in on_page_3 if "smallest i + 1 elements" in s["text"]], [chosen["id"]])
            # Two questions on one HCI page that share its single passage still point at that passage.
            hci = {q["id"]: q["source"] for q in get(client, "/quizzes", document_id=HCI).json()["questions"]}
            self.assertEqual(hci["QUIZ-HCI-04"]["source_id"], hci["QUIZ-HCI-05"]["source_id"])
            self.assertEqual(hci["QUIZ-HCI-04"]["page_number"], 24)

    def test_topic_and_source_filters_select_only_matching_questions(self):
        with running(self.root) as client:
            question = next(q for q in get(client, "/quizzes", document_id=DSA).json()["questions"] if q["id"] == "QUIZ-DSA-02")
            by_topic = get(client, "/quizzes", document_id=DSA, topic_id=question["topic_id"]).json()
            self.assertEqual([q["id"] for q in by_topic["questions"]], ["QUIZ-DSA-02"])
            by_source = get(client, "/quizzes", document_id=DSA, source_id=question["source"]["source_id"]).json()
            self.assertEqual([q["id"] for q in by_source["questions"]], ["QUIZ-DSA-02"])
            both = get(client, "/quizzes", document_id=DSA, topic_id=question["topic_id"], source_id=question["source"]["source_id"])
            self.assertEqual(both.status_code, 200)

    def test_wrong_source_is_rejected_for_loading_and_for_grading(self):
        with running(self.root) as client:
            dsa_source = get(client, "/quizzes", document_id=DSA).json()["questions"][0]["source"]["source_id"]
            hci_questions = get(client, "/quizzes", document_id=HCI).json()["questions"]
            hci_topic = hci_questions[0]["topic_id"]
            hci_sources = {s["id"] for s in get(client, f"/documents/{HCI}/sources").json()["sources"]}
            quiz_sources = {q["source"]["source_id"] for q in hci_questions}
            without_quiz = next(iter(hci_sources - quiz_sources))
            cases = [
                ("source of another document", dict(document_id=HCI, source_id=dsa_source), 400, "SOURCE_NOT_FOUND"),
                ("invented source", dict(document_id=HCI, source_id="hci-p05-text"), 400, "SOURCE_NOT_FOUND"),
                ("real passage that has no question", dict(document_id=HCI, source_id=without_quiz), 404, "QUIZ_NOT_FOUND"),
                ("source of a different topic", dict(document_id=HCI, topic_id=hci_topic, source_id=hci_questions[1]["source"]["source_id"]), 404, "QUIZ_NOT_FOUND"),
                ("topic of another document", dict(document_id=HCI, topic_id="dsa.selection-cost"), 404, "QUIZ_TOPIC_NOT_FOUND"),
            ]
            for name, params, status, code in cases:
                with self.subTest(name):
                    response = get(client, "/quizzes", **params)
                    self.assertEqual((response.status_code, error_code(response)), (status, code), response.text)
                    body = {"document_id": params["document_id"], "answers": answers_for(hci_questions[:1])}
                    body.update({k: v for k, v in params.items() if k != "document_id"})
                    response = client.post(f"{BASE}/quiz-attempts", json=body)
                    self.assertEqual((response.status_code, error_code(response)), (status, code), response.text)
            self.assertEqual(get(client, "/quiz-attempts", document_id=HCI).json()["attempts"], [])

    def test_pdf_without_a_quiz_never_borrows_another_documents_quiz(self):
        with running(self.root) as client:
            catalog = validate("QuizCatalog", get(client, "/quizzes/catalog", document_id=SAMPLE).json())
            self.assertEqual((catalog["has_quiz"], catalog["reason"], catalog["question_count"], catalog["topics"], catalog["sources"]),
                             (False, NO_QUIZ, 0, [], []))
            response = get(client, "/quizzes", document_id=SAMPLE)
            self.assertEqual((response.status_code, error_code(response)), (404, "QUIZ_NOT_AVAILABLE"))
            borrowed = get(client, "/quizzes", document_id=HCI).json()["questions"]
            response = client.post(f"{BASE}/quiz-attempts", json={"document_id": SAMPLE, "answers": answers_for(borrowed)})
            self.assertEqual((response.status_code, error_code(response)), (404, "QUIZ_NOT_AVAILABLE"))
            self.assertEqual(get(client, "/quiz-attempts", document_id=SAMPLE).json(), {"document_id": SAMPLE, "attempts": []})
            self.assertEqual(client.app.state.db.execute("SELECT COUNT(*) FROM quiz_attempts").fetchone()[0], 0)

    def test_unknown_document_missing_parameter_and_bad_answers(self):
        with running(self.root) as client:
            self.assertEqual(get(client, "/quizzes/catalog", document_id="nope").status_code, 404)
            self.assertEqual(error_code(get(client, "/quizzes/catalog")), "VALIDATION_ERROR")
            self.assertEqual(get(client, "/quizzes/catalog").status_code, 422)
            self.assertEqual(get(client, "/quizzes", document_id="x" * 101).status_code, 422)
            questions = get(client, "/quizzes", document_id=HCI).json()["questions"]
            good = answers_for(questions)
            cases = {
                "missing answer": ({"answers": good[1:]}, 422, "ANSWERS_MISMATCH"),
                "duplicate answer": ({"answers": good + good[:1]}, 422, "ANSWERS_MISMATCH"),
                "answers from another document": ({"answers": answers_for(get(client, "/quizzes", document_id=DSA).json()["questions"])}, 422, "ANSWERS_MISMATCH"),
                "invalid option": ({"answers": [{**good[0], "selected_option": "Z"}] + good[1:]}, 422, "INVALID_OPTION"),
                "empty answers": ({"answers": []}, 422, "VALIDATION_ERROR"),
                "extra field": ({"answers": good, "score": 100}, 422, "VALIDATION_ERROR"),
            }
            for name, (body, status, code) in cases.items():
                with self.subTest(name):
                    response = client.post(f"{BASE}/quiz-attempts", json={"document_id": HCI, **body})
                    self.assertEqual((response.status_code, error_code(response)), (status, code), response.text)
            self.assertEqual(client.post(f"{BASE}/quiz-attempts", content=b"{", headers={"content-type": "application/json"}).status_code, 400)
            self.assertEqual(get(client, "/quiz-attempts", document_id=HCI).json()["attempts"], [])

    def test_scores_and_history_survive_restarts_and_stay_per_document(self):
        saved = {}
        with running(self.root) as client:
            hci = get(client, "/quizzes", document_id=HCI).json()["questions"]
            dsa = get(client, "/quizzes", document_id=DSA).json()["questions"]
            perfect = client.post(f"{BASE}/quiz-attempts", json={"document_id": HCI, "answers": answers_for(hci)})
            topic = hci[0]["topic_id"]
            partial = client.post(f"{BASE}/quiz-attempts", json={
                "document_id": HCI, "topic_id": topic, "source_id": hci[0]["source"]["source_id"],
                "answers": answers_for(hci[:1], correct=False)})
            other = client.post(f"{BASE}/quiz-attempts", json={"document_id": DSA, "answers": answers_for(dsa)})
            for name, response in (("perfect", perfect), ("partial", partial), ("other", other)):
                self.assertEqual(response.status_code, 201, response.text)
                saved[name] = validate("QuizAttemptResult", response.json())
            self.assertEqual(saved["perfect"]["score"], {"correct": 8, "total": 8, "percentage": 100})
            self.assertEqual((saved["perfect"]["topic_id"], saved["perfect"]["source_id"]), (None, None))
            self.assertEqual(saved["partial"]["score"], {"correct": 0, "total": 1, "percentage": 0})
        for _ in range(2):  # Each restart reads the same SQLite file.
            with running(self.root) as client:
                history = validate("QuizAttemptHistory", get(client, "/quiz-attempts", document_id=HCI).json())["attempts"]
                self.assertEqual([a["id"] for a in history], [saved["partial"]["id"], saved["perfect"]["id"]])
                self.assertEqual(history[0], saved["partial"])
                self.assertEqual(history[1]["answers"][0]["source"], saved["perfect"]["answers"][0]["source"])
                dsa_history = get(client, "/quiz-attempts", document_id=DSA).json()["attempts"]
                self.assertEqual([a["id"] for a in dsa_history], [saved["other"]["id"]])

    def test_history_is_limited_to_fifty_and_legacy_rows_are_skipped(self):
        with running(self.root) as client:
            questions = get(client, "/quizzes", document_id=DSA).json()["questions"][:1]
            topic = questions[0]["topic_id"]
            for _ in range(51):
                client.post(f"{BASE}/quiz-attempts", json={"document_id": DSA, "topic_id": topic, "answers": answers_for(questions)})
            client.app.state.db.execute(
                "INSERT INTO quiz_attempts VALUES ('legacy', ?, ?, NULL, '[]', '{}', ?, '2999-01-01T00:00:00.000Z')",
                (DSA, topic, json.dumps({"id": "legacy", "document_id": DSA, "source": {"source_id": "dsa-p03-text"}})))
            history = get(client, "/quiz-attempts", document_id=DSA).json()["attempts"]
            self.assertEqual(len(history), 50)
            self.assertNotIn("legacy", [a["id"] for a in history])

    def test_database_created_by_the_t11_branch_upgrades_without_losing_scores(self):
        database = self.root / "app.sqlite"
        with running(self.root):
            pass
        connection = sqlite3.connect(database)
        connection.execute("DELETE FROM schema_migrations WHERE version = '003_quiz_attempts.sql'")
        connection.execute("INSERT INTO schema_migrations VALUES ('002_quiz_attempts.sql', '2026-11-01T00:00:00.000Z')")
        connection.execute("INSERT INTO quiz_attempts VALUES ('kept', 'hci-the-human', 'hci.x', NULL, '[]', '{}', '{}', '2026-11-01T00:00:00.000Z')")
        connection.commit()
        connection.close()
        with running(self.root) as client:
            self.assertEqual(client.app.state.db.execute("SELECT COUNT(*) FROM quiz_attempts WHERE id = 'kept'").fetchone()[0], 1)
            self.assertEqual(get(client, "/quiz-attempts", document_id=HCI).status_code, 200)

    def test_bank_that_cannot_be_matched_hides_the_quiz_instead_of_guessing(self):
        raw = json.loads(BANK_PATH.read_text(encoding="utf-8"))
        # Evidence from physical page 7 claimed for page 3: same document, wrong page.
        for question in raw["questions"]:
            if question["source"]["document_id"] == DSA:
                question["source"]["evidence_quote"] = "even if input array is sorted" if question["id"] == "QUIZ-DSA-01" else question["source"]["evidence_quote"]
        path = self.root / "bank.json"
        path.write_text(json.dumps(raw), encoding="utf-8")
        with running(self.root, quiz_bank_path=path) as client:
            catalog = get(client, "/quizzes/catalog", document_id=DSA).json()
            self.assertEqual((catalog["question_count"], catalog["unresolved_count"]), (3, 1))
            self.assertNotIn("QUIZ-DSA-01", [q["id"] for q in get(client, "/quizzes", document_id=DSA).json()["questions"]])
            # The valid HCI questions are untouched.
            self.assertEqual(get(client, "/quizzes/catalog", document_id=HCI).json()["question_count"], 8)

    def test_library_documents_do_not_exist_without_their_pdf(self):
        with running(self.root, enable_library=False) as client:
            self.assertEqual([d["id"] for d in get(client, "/documents").json()["documents"]], [SAMPLE])
            self.assertEqual(client.get(f"/files/{HCI}.pdf").status_code, 404)
            self.assertEqual(get(client, "/quizzes/catalog", document_id=HCI).status_code, 404)

    def test_reseeding_replaces_sources_instead_of_listing_a_passage_twice(self):
        with running(self.root, enable_library=False) as client:
            db = client.app.state.db
            metadata = json.loads((PROJECT_ROOT / f"data/library/{HCI}.source-metadata.json").read_text(encoding="utf-8"))
            _seed_database(db, metadata)
            replaced = copy.deepcopy(metadata)
            for index, source in enumerate(replaced["sources"]):
                source["id"] = f"rag-{index}"
            _seed_database(db, replaced)
            ids = [row[0] for row in db.execute("SELECT id FROM sources WHERE document_id = ?", (HCI,))]
            self.assertEqual(sorted(ids), sorted(f"rag-{i}" for i in range(len(metadata["sources"]))))


class UploadedAndPreloadedTests(unittest.TestCase):
    """Preloaded RAG documents and uploads of the same bytes: different source IDs, same quiz by SHA-256."""

    def setUp(self):
        self.directory = TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)

    def rag_app(self):
        pipeline = PdfPipeline()
        # Original pages and chunk IDs differ from the committed mock library on purpose.
        pipeline.add_bundled(HCI_PDF, HCI, 1, "HCI")
        pipeline.add_bundled(DSA_PDF, DSA, 1, "DSA")
        return running(self.root, api_mode="rag", pipeline=pipeline, enable_library=False)

    def upload(self, client, pdf=HCI_PDF, subject="HCI"):
        response = client.post(f"{BASE}/documents/upload", files={"file": (pdf.name, pdf.read_bytes(), "application/pdf")}, data={"subject": subject})
        self.assertIn(response.status_code, (200, 201), response.text)
        return validate("UploadResponse", response.json())["document_id"]

    def test_preloaded_document_matches_even_though_its_source_ids_are_not_the_banks(self):
        with self.rag_app() as client:
            catalog = get(client, "/quizzes/catalog", document_id=DSA).json()
            self.assertEqual((catalog["has_quiz"], catalog["question_count"]), (True, 4))
            sources = get(client, f"/documents/{DSA}/sources").json()["sources"]
            ids = {s["id"] for s in sources}
            questions = get(client, "/quizzes", document_id=DSA).json()["questions"]
            for question in questions:
                self.assertIn(question["source"]["source_id"], ids)
                self.assertNotEqual(question["source"]["source_id"], question["source"]["bank_source_id"])
            library = json.loads((PROJECT_ROOT / f"data/library/{DSA}.source-metadata.json").read_text(encoding="utf-8"))
            self.assertTrue(ids.isdisjoint(s["id"] for s in library["sources"]))

    def test_uploaded_copy_gets_its_own_matched_quiz_and_preloaded_ids_are_wrong_for_it(self):
        with self.rag_app() as client:
            upload_id = self.upload(client)
            self.assertEqual(upload_id, sha256(HCI_PDF.read_bytes()).hexdigest())
            self.assertNotEqual(upload_id, HCI)
            catalog = validate("QuizCatalog", get(client, "/quizzes/catalog", document_id=upload_id).json())
            self.assertEqual((catalog["has_quiz"], catalog["question_count"], catalog["unresolved_count"]), (True, 8, 0))
            uploaded = get(client, "/quizzes", document_id=upload_id).json()["questions"]
            preloaded = get(client, "/quizzes", document_id=HCI).json()["questions"]
            uploaded_ids = {s["id"] for s in get(client, f"/documents/{upload_id}/sources").json()["sources"]}
            for question in uploaded:
                self.assertEqual(question["source"]["document_id"], upload_id)
                self.assertIn(question["source"]["source_id"], uploaded_ids)
            self.assertTrue({q["source"]["source_id"] for q in uploaded}.isdisjoint(q["source"]["source_id"] for q in preloaded))
            wrong = get(client, "/quizzes", document_id=upload_id, source_id=preloaded[0]["source"]["source_id"])
            self.assertEqual((wrong.status_code, error_code(wrong)), (400, "SOURCE_NOT_FOUND"))
            # Answers for the preloaded copy are not accepted for the upload.
            response = client.post(f"{BASE}/quiz-attempts", json={"document_id": upload_id, "answers": answers_for(preloaded[:3])})
            self.assertEqual((response.status_code, error_code(response)), (422, "ANSWERS_MISMATCH"))
            ok = client.post(f"{BASE}/quiz-attempts", json={"document_id": upload_id, "answers": answers_for(uploaded)})
            self.assertEqual(ok.status_code, 201, ok.text)
            self.assertEqual(get(client, "/quiz-attempts", document_id=HCI).json()["attempts"], [])

    def test_uploaded_pdf_without_a_bank_entry_has_no_quiz(self):
        sample = (PROJECT_ROOT / "data/hci-reading-sample.pdf")
        with self.rag_app() as client:
            upload_id = self.upload(client, sample, "HCI sample")
            catalog = validate("QuizCatalog", get(client, "/quizzes/catalog", document_id=upload_id).json())
            self.assertEqual((catalog["has_quiz"], catalog["reason"]), (False, NO_QUIZ))
            response = get(client, "/quizzes", document_id=upload_id)
            self.assertEqual((response.status_code, error_code(response)), (404, "QUIZ_NOT_AVAILABLE"))

    def test_changed_bytes_with_a_preloaded_id_are_not_the_banked_pdf(self):
        pipeline = PdfPipeline()
        pipeline.add_bundled(HCI_PDF, HCI, 1, "HCI")
        metadata = copy.deepcopy(pipeline.metadata[HCI])
        metadata["document"]["sha256"] = "a" * 64  # same ID and page count, different file
        pipeline.metadata[HCI] = metadata
        with running(self.root, api_mode="rag", pipeline=pipeline, enable_library=False) as client:
            catalog = get(client, "/quizzes/catalog", document_id=HCI).json()
            self.assertEqual((catalog["has_quiz"], catalog["reason"]), (False, VERSION_MISMATCH))
            self.assertEqual(error_code(get(client, "/quizzes", document_id=HCI)), "QUIZ_NOT_AVAILABLE")

    def test_mock_upload_has_the_sha_but_no_sources_to_match(self):
        with running(self.root) as client:
            upload_id = self.upload(client)
            catalog = get(client, "/quizzes/catalog", document_id=upload_id).json()
            self.assertEqual((catalog["has_quiz"], catalog["reason"]), (False, NO_SOURCES))

    def test_rag_mode_hides_documents_that_have_no_index(self):
        with self.rag_app() as client:
            self.assertEqual({d["id"] for d in get(client, "/documents").json()["documents"]}, {HCI, DSA})
            self.assertEqual(get(client, "/quizzes/catalog", document_id=SAMPLE).status_code, 404)

    def test_upload_in_rag_mode_keeps_scores_after_restart(self):
        with self.rag_app() as client:
            upload_id = self.upload(client)
            questions = get(client, "/quizzes", document_id=upload_id).json()["questions"]
            created = client.post(f"{BASE}/quiz-attempts", json={"document_id": upload_id, "answers": answers_for(questions, correct=False)}).json()
        pipeline = PdfPipeline()
        pipeline.add_bundled(HCI_PDF, HCI, 1, "HCI")
        pipeline.add_bundled(DSA_PDF, DSA, 1, "DSA")
        result = process_pdf(self.root / "uploads" / f"{upload_id}.pdf", document_id=upload_id, title=HCI_PDF.stem)
        document = json.loads(sql(self.root / "app.sqlite", "SELECT metadata_json FROM documents WHERE id = ?", upload_id)[0][0])
        pipeline.add(rag_metadata(result, document), self.root / "uploads" / f"{upload_id}.pdf")
        with running(self.root, api_mode="rag", pipeline=pipeline, enable_library=False) as client:
            history = get(client, "/quiz-attempts", document_id=upload_id).json()["attempts"]
            self.assertEqual([a["id"] for a in history], [created["id"]])
            self.assertEqual(history[0]["score"]["correct"], 0)


if __name__ == "__main__":
    unittest.main()
