"""FastAPI integration with real indexes and controlled Gemini responses."""

import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from fastapi.testclient import TestClient
from reportlab.pdfgen import canvas

from backend.app import create_app
from backend.contracts import PROJECT_ROOT, validate
from backend.pipeline import Pipeline
from rag_generation import GenerationConfig


class OfflineEmbedder:
    model, dimensions = "gemini-embedding-2", 3072

    def __init__(self):
        self.calls = 0
        self.vector = json.loads((PROJECT_ROOT / "retrieval/index/hci-dsa-v1/hci-the-human/vectors.json").read_text())[0]["values"]

    def embed(self, text):
        self.calls += 1
        return self.vector


class OfflineClient:
    answers = {
        "M1": "Tiếp nhận kích thích là giai đoạn đầu. Sau đó hệ thị giác xử lý và diễn giải kích thích.",
        "M2": (
            "Hệ thị giác nhận kích thích từ bên ngoài. Sau đó hệ thị giác xử lý tín hiệu đã nhận. "
            "Việc diễn giải giúp nhận ra ý nghĩa của tín hiệu. Ví dụ giả định: mắt tiếp nhận ánh sáng từ một biển báo."
        ),
        "M3": "1. Tiếp nhận kích thích từ bên ngoài.\n2. Xử lý tín hiệu đã nhận.\n3. Diễn giải kích thích.",
    }

    def __init__(self):
        self.calls = 0
        self.mode = "answered"
        self.inputs = []

    def call(self, body):
        self.calls += 1
        message = json.loads(body["contents"][0]["parts"][0]["text"])
        payload = message.get("original_input", message)
        self.inputs.append(payload)
        source = payload["sources"][0]
        answer = {"status": "answered", "answer": self.answers[payload["level"]],
                  "citations": [{"source_id": source["source_id"], "quote": source["text"]}]}
        if self.mode == "insufficient":
            answer = {"status": "insufficient_evidence", "answer": "Chưa đủ nguồn. Hãy bổ sung tài liệu phù hợp.", "citations": []}
        elif self.mode == "clarify":
            answer = {"status": "needs_clarification", "answer": "Bạn muốn hỏi về giai đoạn nào?", "citations": []}
        elif self.mode == "clarify_with_citation":
            answer.update(status="needs_clarification", answer="Bạn muốn hỏi về giai đoạn nào?")
        elif self.mode == "bad_quote":
            answer["citations"][0]["quote"] = "A fabricated quote which is not in the PDF."
        elif self.mode == "bad_id":
            answer["citations"][0]["source_id"] = "source-not-sent-to-gemini"
        elif self.mode == "bad_format_once" and "original_input" not in message:
            answer["answer"] = self.answers["M1"]
        elif self.mode == "http429":
            return {"http_status": 429, "transport_error": "HTTP_429", "raw_response_text": '{"error":{"code":429}}',
                    "response_json": {"error": {"code": 429}}, "latency_ms": 1.0}
        elif self.mode == "http503" or (self.mode == "http503_once" and self.calls == 1):
            return {"http_status": 503, "transport_error": "HTTP_503", "raw_response_text": '{"error":{"code":503}}',
                    "response_json": {"error": {"code": 503}}, "latency_ms": 1.0}
        value = {"candidates": [{"content": {"parts": [{"text": json.dumps(answer, ensure_ascii=False)}]}, "finishReason": "STOP"}], "modelVersion": "offline-test-double"}
        return {"http_status": 200, "transport_error": None, "raw_response_text": json.dumps(value), "response_json": value, "latency_ms": 1.0}


def pdf_bytes(text):
    stream = io.BytesIO()
    pdf = canvas.Canvas(stream)
    pdf.drawString(60, 700, text)
    pdf.save()
    return stream.getvalue()


RUNTIME_INDEX = PROJECT_ROOT / "retrieval/index/hci-dsa-v1/hci-the-human/vectors.json"


@unittest.skipUnless(RUNTIME_INDEX.is_file(), "cần runtime T09.b (retrieval/index và retrieval/data, không nằm trong git); xem README")
class PipelineTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.embedder, self.transport = OfflineEmbedder(), OfflineClient()
        self.pipeline = Pipeline(PROJECT_ROOT / "retrieval/index/hci-dsa-v1", PROJECT_ROOT / "retrieval/data",
                                 self.root / "rag", GenerationConfig(model="offline-test", max_unavailable_retries=1),
                                 embedder=self.embedder, client=self.transport)
        self.app = create_app(database_path=self.root / "app.sqlite", api_mode="rag", pipeline=self.pipeline,
                              upload_directory=self.root / "uploads")
        self.client = TestClient(self.app)
        self.client.__enter__()
        self.addCleanup(self.client.__exit__, None, None, None)

    def ask(self, **changes):
        value = {"document_id": "hci-the-human", "question": "Hai giai đoạn thị giác là gì?", "level": "M1"}
        value.update(changes)
        return self.client.post("/api/v1/questions", json=value)

    def test_real_mode_and_multiple_pdf_metadata_are_available(self):
        self.assertEqual(self.client.get("/api/v1/health").json()["mode"], "rag")
        docs = self.client.get("/api/v1/documents").json()["documents"]
        self.assertEqual({d["id"] for d in docs}, {"hci-the-human", "dsa-elementary-sorts"})
        for doc in docs:
            self.assertEqual(self.client.get(doc["pdf_url"]).content[:4], b"%PDF")
            self.assertEqual(self.client.get(f"/api/v1/documents/{doc['id']}/status").json()["status"], "ready")

    def test_question_uses_pipeline_and_persists_verified_citations(self):
        response = self.ask()
        self.assertEqual(response.status_code, 201, response.text)
        value = validate("QuestionResponse", response.json())
        self.assertEqual(value["mode"], "rag")
        c = value["citations"][0]
        self.assertEqual(c["text"][c["quote_start"]:c["quote_end"]], c["quote"])
        saved = self.client.get("/api/v1/questions?document_id=hci-the-human").json()["questions"]
        self.assertEqual(saved, [value])
        self.assertTrue((self.root / "rag/queries" / value["id"] / "retrieval.json").exists())

    def test_selected_text_is_sent_and_wrong_selection_makes_no_api_calls(self):
        s = next(s for s in self.pipeline.metadata["hci-the-human"]["sources"] if len(s["text"]) > 50)
        selected = " ".join(s["text"].split())
        response = self.ask(source_id=s["id"], selected_text=selected)
        self.assertEqual(response.status_code, 201, response.text)
        self.assertEqual(self.transport.inputs[-1]["selected_text"], selected)
        calls = self.embedder.calls
        bad = self.ask(source_id=s["id"], selected_text="This is not in the selected source")
        self.assertEqual(bad.status_code, 422)
        self.assertEqual(self.embedder.calls, calls)
        wrong_doc = self.ask(document_id="dsa-elementary-sorts", source_id=s["id"])
        self.assertEqual(wrong_doc.status_code, 400)
        self.assertEqual(self.embedder.calls, calls)

    def test_collection_without_anchor_and_subset_filter(self):
        response = self.client.post("/api/v1/questions", json={"scope": "collection", "document_ids": ["dsa-elementary-sorts"],
                                    "question": "Selection sort làm gì?", "level": "M1"})
        self.assertEqual(response.status_code, 201, response.text)
        value = response.json()
        self.assertIsNone(value["document_id"])
        self.assertEqual(value["scope"], "collection")
        self.assertTrue(all(c["document_id"] == "dsa-elementary-sorts" for c in value["citations"]))
        self.assertEqual(self.client.get("/api/v1/questions?scope=collection").json()["questions"], [value])

    def test_rag_answers_all_three_levels(self):
        for level, answer in self.transport.answers.items():
            with self.subTest(level=level):
                response = self.ask(level=level)
                self.assertEqual(response.status_code, 201, response.text)
                value = validate("QuestionResponse", response.json())
                self.assertEqual((value["level"], value["status"], value["answer"]), (level, "answered", answer))
                self.assertEqual(self.transport.inputs[-1]["level"], level)
                self.assertTrue(value["citations"])

    def test_unknown_level_and_scope_errors_do_not_call_api(self):
        for fields, status in [({"level": "M4"}, 422),
                               ({"scope": "collection", "document_ids": ["unknown"]}, 404),
                               ({"document_ids": ["hci-the-human"]}, 422),
                               ({"selected_text": "some text"}, 422)]:
            with self.subTest(fields=fields):
                response = self.ask(**fields)
                self.assertEqual(response.status_code, status, response.text)
        self.assertEqual(self.embedder.calls, 0)
        self.assertEqual(self.transport.calls, 0)

    def test_insufficient_evidence_has_no_citations(self):
        self.transport.mode = "insufficient"
        for level in self.transport.answers:
            with self.subTest(level=level):
                response = self.ask(level=level)
                self.assertEqual(response.status_code, 201)
                self.assertEqual(response.json()["citations"], [])
                self.assertEqual(response.json()["level"], level)
                self.assertEqual(response.json()["status"], "insufficient_evidence")

    def test_m2_repair_keeps_level_and_sources_and_logs_original(self):
        self.transport.mode = "bad_format_once"
        response = self.ask(level="M2")
        self.assertEqual(response.status_code, 201, response.text)
        value = response.json()
        self.assertEqual(value["answer"], self.transport.answers["M2"])
        self.assertEqual(self.transport.calls, 2)
        self.assertEqual(self.transport.inputs[0], self.transport.inputs[1])
        audit = self.root / "rag/queries" / value["id"] / "generation" / value["generation_id"]
        self.assertFalse(json.loads((audit / "attempt-0-validation.json").read_text(encoding="utf-8"))["valid"])
        self.assertTrue(json.loads((audit / "attempt-1-validation.json").read_text(encoding="utf-8"))["valid"])

    def test_source_id_outside_context_is_rejected(self):
        self.transport.mode = "bad_id"
        response = self.ask(level="M3")
        self.assertEqual(response.status_code, 502, response.text)
        self.assertEqual(response.json()["error"]["code"], "INVALID_MODEL_OUTPUT")
        self.assertEqual(self.transport.calls, 2)

    def test_invalid_quote_fails_after_exactly_one_repair_and_is_not_saved(self):
        self.transport.mode = "bad_quote"
        response = self.ask()
        self.assertEqual(response.status_code, 502, response.text)
        self.assertEqual(response.json()["error"]["code"], "INVALID_MODEL_OUTPUT")
        self.assertEqual(self.transport.calls, 2)
        self.assertEqual(self.client.get("/api/v1/questions?document_id=hci-the-human").json()["questions"], [])

    def test_rate_limit_is_not_changed_into_insufficient_evidence(self):
        self.transport.mode = "http429"
        response = self.ask()
        self.assertEqual(response.status_code, 429)
        self.assertEqual(self.transport.calls, 1)
        self.assertIn("query_id", response.json()["error"]["details"][0])

    def test_temporary_generation_503_recovers_with_same_input_and_logs_both_calls(self):
        self.transport.mode = "http503_once"
        response = self.ask()
        self.assertEqual(response.status_code, 201, response.text)
        value = validate("QuestionResponse", response.json())
        self.assertEqual(value["status"], "answered")
        self.assertEqual(self.embedder.calls, 1)
        self.assertEqual(self.transport.inputs, [self.transport.inputs[0]] * 2)
        audit = self.root / "rag/queries" / value["id"] / "generation" / value["generation_id"]
        summary = json.loads((audit / "summary.json").read_text(encoding="utf-8"))
        self.assertEqual((summary["network_calls"], summary["unavailable_retries"], summary["repair_count"]), (2, 1, 0))
        for filename, status in (("attempt-0-response.json", 503), ("attempt-0-retry-response.json", 200)):
            self.assertEqual(json.loads((audit / filename).read_text(encoding="utf-8"))["http_status"], status)
        saved = self.client.get("/api/v1/questions?document_id=hci-the-human").json()["questions"]
        self.assertEqual(saved, [value])

    def test_persistent_generation_503_stops_after_one_retry(self):
        self.transport.mode = "http503"
        response = self.ask()
        self.assertEqual(response.status_code, 503, response.text)
        self.assertEqual(response.json()["error"]["code"], "PROVIDER_ERROR")
        self.assertEqual(self.transport.calls, 2)
        self.assertEqual(self.client.get("/api/v1/questions?document_id=hci-the-human").json()["questions"], [])

    def test_uploaded_pdf_is_processed_indexed_and_survives_restart(self):
        contents = pdf_bytes("Recognition is less complex than recall. Memory supports learning.")
        response = self.client.post("/api/v1/documents/upload", files={"file": ("notes.pdf", contents, "application/pdf")}, data={"subject": "HCI"})
        self.assertEqual(response.status_code, 201, response.text)
        doc = response.json()["document_id"]
        metadata = self.client.get(f"/api/v1/documents/{doc}/sources").json()
        self.assertTrue(metadata["sources"])
        self.assertEqual(self.ask(document_id=doc).status_code, 201)
        duplicate = self.client.post("/api/v1/documents/upload", files={"file": ("notes.pdf", contents, "application/pdf")}, data={"subject": "HCI"})
        self.assertTrue(duplicate.json()["duplicate"])
        other = self.client.post("/api/v1/documents/upload", files={"file": ("notes.pdf", pdf_bytes("Insertion sort repeatedly exchanges larger elements on the left."), "application/pdf")}, data={"subject": "DSA"})
        self.assertNotEqual(other.json()["document_id"], doc)
        reloaded = Pipeline(PROJECT_ROOT / "retrieval/index/hci-dsa-v1", PROJECT_ROOT / "retrieval/data", self.root / "rag",
                            GenerationConfig(model="offline-test"), embedder=OfflineEmbedder(), client=self.transport)
        self.assertIn(doc, reloaded.indexes)
        self.assertIn(other.json()["document_id"], reloaded.indexes)

    def test_scan_upload_is_failed_and_never_indexed(self):
        content = io.BytesIO()
        c = canvas.Canvas(content)
        c.rect(40, 40, 100, 100, fill=1)
        c.save()
        response = self.client.post("/api/v1/documents/upload", files={"file": ("scan.pdf", content.getvalue(), "application/pdf")}, data={"subject": "HCI"})
        self.assertEqual(response.status_code, 422, response.text)
        import hashlib
        doc = hashlib.sha256(content.getvalue()).hexdigest()
        status = self.client.get(f"/api/v1/documents/{doc}/status").json()
        self.assertEqual(status["status"], "failed")
        self.assertNotIn(doc, self.pipeline.indexes)


if __name__ == "__main__":
    unittest.main()
