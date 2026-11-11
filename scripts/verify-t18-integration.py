"""Verify T18 with the pinned T16 API/pipeline and T11 quiz API, offline.

Uses the real PDF processor, retrieval index and T13 wheel. Only embedding and
model HTTP transports are test doubles. Source snapshots can be Git checkouts.
"""

import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4
import zipfile


ROOT = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--t16-source", type=Path, default=ROOT / "tmp/t18-t16-source")
parser.add_argument("--t11-source", type=Path, default=ROOT / "tmp/t18-t11-source")
parser.add_argument("--out", type=Path, default=ROOT / "docs/t18/evidence")


def dump(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


class OfflineEmbedder:
    model, dimensions = "gemini-embedding-2", 3072

    def embed(self, text):
        return [1.0] + [0.0] * 3071


class OfflineModel:
    def __init__(self):
        self.mode, self.calls = "answered", 0

    def call(self, body):
        self.calls += 1
        if self.mode == "error":
            return {"http_status": 503, "transport_error": "HTTP_503", "raw_response_text": '{"error":{"code":503}}',
                    "response_json": {"error": {"code": 503}}, "latency_ms": 1.0}
        payload = json.loads(body["contents"][0]["parts"][0]["text"])
        payload = payload.get("original_input", payload)
        source = payload["sources"][0]
        answer = {"status": "answered", "answer": "Đây là nội dung kiểm thử lưu phiên. Đoạn trích được đối chiếu với PDF.",
                  "citations": [{"source_id": source["source_id"], "quote": source["text"]}]}
        if self.mode == "insufficient":
            answer = {"status": "insufficient_evidence", "answer": "Chưa đủ căn cứ trong tài liệu.", "citations": []}
        value = {"candidates": [{"content": {"parts": [{"text": json.dumps(answer, ensure_ascii=False)}]}, "finishReason": "STOP"}],
                 "modelVersion": "offline-t18"}
        return {"http_status": 200, "transport_error": None, "raw_response_text": json.dumps(value),
                "response_json": value, "latency_ms": 1.0}


def main(args):
    manifest = json.loads((ROOT / "contracts/t18/upstream/manifest.json").read_text(encoding="utf-8"))
    for task, directory in (("t16", args.t16_source), ("t11", args.t11_source)):
        for file, digest in manifest[task]["integration_files"].items():
            if hashlib.sha256((directory / file).read_bytes()).hexdigest() != digest:
                raise RuntimeError(f"Input differs from pinned {task}: {file}")

    with TemporaryDirectory(prefix="t18-integration-") as directory:
        temp = Path(directory)
        dependencies = temp / "dependencies"
        with zipfile.ZipFile(next((args.t16_source / "vendor").glob("*.whl"))) as archive:
            for member in archive.namelist():
                if not (dependencies / member).resolve().is_relative_to(dependencies.resolve()):
                    raise ValueError("Unsafe dependency path")
            archive.extractall(dependencies)
        # T16 owns the backend namespace in this fresh process; T18 has its own package.
        sys.path[:0] = [str(args.t16_source.resolve()), str(args.t16_source.resolve() / "retrieval"), str(dependencies), str(ROOT)]
        os.environ["API_MODE"] = "mock"
        os.environ["DATABASE_PATH"] = str(temp / "shared.sqlite")
        from fastapi.testclient import TestClient
        from backend.app import create_app as t16_app
        from backend.pipeline import Pipeline
        from pdf_processing.core import process_pdf, to_source_metadata
        from rag_generation import GenerationConfig
        from rag_retrieval import build_index
        from reading_sessions.api import create_app as t18_app
        from reading_sessions.adapters import t16_event, t11_event
        from reading_sessions.store import now

        assert Path(sys.modules["backend.app"].__file__).resolve() == (args.t16_source / "backend/app.py").resolve()
        sample = ROOT / "data/hci-reading-sample.pdf"
        result = process_pdf(sample, document_id="t18-pdf", title="T18 verification PDF")
        assert result.status == "processed", result.error
        provenance = json.loads((ROOT / "data/source-metadata.json").read_text(encoding="utf-8"))["document"]["provenance"]
        metadata = to_source_metadata(result, provenance)
        bundle = temp / "documents/t18-pdf"
        dump(bundle / "chunks.json", result.chunks)
        dump(bundle / "source-metadata.json", metadata)
        shutil.copyfile(sample, bundle / metadata["document"]["file_name"])
        embedder, model = OfflineEmbedder(), OfflineModel()
        build_index(bundle, temp / "index", embedder)
        pipeline = Pipeline(temp / "index", temp / "documents", temp / "runtime",
                            GenerationConfig(model="offline-t18", min_interval_seconds=0.0), embedder=embedder, client=model)
        versions = {"app": "T18:1.0.0", "pipeline": "T16:" + manifest["t16"]["commit"],
                    "model": "offline-t18", "prompt": "T13:0.1.0"}
        user = {"X-User-ID": "participant-t18-demo"}
        base = "/api/v1/sessions/integration-session"
        checks, exchanges = [], []

        def envelope():
            return {"event_id": str(uuid4()), "occurred_at": now(), "versions": versions}

        with patch("socket.create_connection", side_effect=AssertionError("Verification must remain offline")):
            with TestClient(t16_app(database_path=temp / "shared.sqlite", api_mode="rag", pipeline=pipeline,
                                    upload_directory=temp / "uploads")) as qa, TestClient(t18_app(temp / "shared.sqlite")) as sessions:
                created = sessions.post("/api/v1/sessions", headers=user, json={**envelope(), "session_id": "integration-session",
                    "document_id": "t18-pdf", "experimental_mode": "adaptive"})
                assert created.status_code == 201, created.text

                def send(event_type, payload):
                    state = sessions.get(base, headers=user).json()
                    body = {"expected_revision": state["revision"], "event": {**envelope(), "event_type": event_type, "payload": payload}}
                    sent = sessions.post(base + "/events", headers=user, json=body)
                    assert sent.status_code == 200, sent.text
                    return body

                def ask(request, expected_status):
                    response = qa.post("/api/v1/questions", json=request)
                    assert response.status_code == expected_status, response.text
                    event = t16_event(**envelope(), experimental_mode="adaptive", request=request,
                                      status_code=response.status_code, response=response.json())
                    state = sessions.get(base, headers=user).json()
                    body = {"expected_revision": state["revision"], "event": event.model_dump()}
                    receipt = sessions.post(base + "/events", headers=user, json=body)
                    assert receipt.status_code == 200, receipt.text
                    exchanges.append({"request": request, "status": response.status_code, "response": response.json(), "event": body})
                    return response.json(), body

                question = {"document_id": "t18-pdf", "question": "Phản hồi của hệ thống giúp ích gì?", "level": "M1"}
                answer, retry_body = ask(question, 201)
                citation = answer["citations"][0]
                assert citation["text"][citation["quote_start"]:citation["quote_end"]] == citation["quote"]
                assert (temp / "runtime/queries" / answer["id"] / "response.json").exists()
                checks.append("T16 RAG route + real pipeline + verified citation + T18 query_id")

                calls = model.calls
                duplicate = sessions.post(base + "/events", headers=user, json=retry_body)
                assert duplicate.status_code == 200 and duplicate.json()["replayed"]
                assert model.calls == calls
                checks.append("Lost T18 acknowledgement replayed without invoking generation again")

                feedback = qa.post(f"/api/v1/questions/{answer['id']}/feedback", json={"understood": False})
                assert feedback.status_code == 200, feedback.text
                send("feedback.submitted", {"feedback_id": "feedback-integration", "query_id": answer["id"],
                     "understood": feedback.json()["understood"], "suggested_level": feedback.json()["suggested_level"]})
                send("level.changed", {"level": "M2"})
                checks.append("T16 feedback saved; confirmed session level does not rewrite answer level")

                model.mode = "insufficient"
                insufficient, _ = ask(question, 201)
                assert insufficient["status"] == "insufficient_evidence"
                checks.append("T16 insufficient evidence retained as a completed response")

                model.mode = "answered"
                collection, _ = ask({"scope": "collection", "document_ids": ["t18-pdf"], "question": question["question"], "level": "M1"}, 201)
                assert collection["document_id"] is None
                checks.append("T16 collection query keeps nullable document_id and requested document_ids")

                model.mode = "error"
                error, _ = ask(question, 503)
                failed_id = error["error"]["details"][0]["query_id"]
                assert any(q["query_id"] == failed_id and q["status"] == "failed" for q in sessions.get(base, headers=user).json()["queries"])
                checks.append("T16 provider 503 correlated to its failed query and retained")

                ask({**question, "level": "M2"}, 422)
                checks.append("T16 unsupported M2 saved as a failed query, without claiming generated M2")

                model.mode = "answered"
                uploaded = qa.post("/api/v1/documents/upload", files={"file": ("notes.pdf", sample.read_bytes(), "application/pdf")}, data={"subject": "HCI"})
                assert uploaded.status_code == 201, uploaded.text
                document_id = uploaded.json()["document_id"]
                ask({**question, "document_id": document_id}, 201)
                send("reading.progress", {"document_id": document_id, "page_number": 2})
                checks.append("T06/T16 upload -> processing -> index -> answer -> saved document/page")

                # Exercise the real T11 endpoint with a tiny bank pointing into our registered PDF.
                source = metadata["sources"][0]
                bank = {"schema_version": "t03.quiz.v1", "questions": [{"id": "quiz-item", "subject": "HCI", "topic_id": "feedback",
                    "source": {"document_id": "t18-pdf", "source_id": source["id"], "page_number": source["page_number"], "original_page_number": 1},
                    "type": "single_choice", "difficulty": "easy", "stem": "Phản hồi giúp biết điều gì?", "tags": [],
                    "options": [{"id": "A", "text": "Trạng thái hệ thống"}, {"id": "B", "text": "Không có gì"}],
                    "answer": "A", "explanation": "Phản hồi cung cấp thông tin trạng thái."}]}
                bank_path = temp / "quiz-bank.json"
                dump(bank_path, bank)
                os.environ["QUIZ_BANK_PATH"] = str(bank_path)
                spec = importlib.util.spec_from_file_location("t11_upstream", args.t11_source / "backend/quiz_api.py")
                module = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(module)
                with TestClient(module.create_app(database_path=temp / "shared.sqlite", quiz_bank_path=bank_path)) as quizzes:
                    quiz = quizzes.post("/api/v1/quiz-attempts", json={"document_id": "t18-pdf", "topic_id": "feedback",
                        "answers": [{"question_id": "quiz-item", "selected_option": "A"}]})
                    assert quiz.status_code == 201, quiz.text
                event = t11_event(**envelope(), result=quiz.json())
                send(event.event_type, event.payload.model_dump())
                checks.append("Real T11 grading response validated and stored in T18")

                expected = sessions.get(base, headers=user).json()
                dump(args.out / "before-restart.json", expected)

            # Both application lifespans have ended; reopen with new application and DB connections.
            with TestClient(t18_app(temp / "shared.sqlite")) as reopened:
                restored = reopened.post(base + "/restore", headers=user, json=envelope())
                assert restored.status_code == 200, restored.text
                state = restored.json()["session"]
                assert state == expected
                assert (state["document_id"], state["page_number"], state["current_level"]) == (document_id, 2, "M2")
                assert state["queries"][0]["answer_level"] == "M1"
                assert len(state["quizzes"]) == 1 and len(state["feedback"]) == 1
                dump(args.out / "after-restart.json", state)
                checks.append("New T18 application restores exact full session after T16/T18 shutdown")
                for format in ("csv", "jsonl"):
                    export = reopened.get("/api/v1/session-logs", params={"format": format}, headers=user)
                    assert export.status_code == 200, export.text
                    (args.out / f"logs.{format}").write_text(export.text, encoding="utf-8")
                records = [json.loads(line) for line in (args.out / "logs.jsonl").read_text(encoding="utf-8").splitlines()]
                assert any(r.get("outcome") == "replayed" for r in records)
                assert all(r["user_id"] == user["X-User-ID"] for r in records)
                checks.append("CSV and JSONL include stable identity, immutable events and retry attempts")

        dump(args.out / "t16-exchanges.json", exchanges)
        report = {"task": "T18", "verified_at": now(), "mode": "offline integration, real T16/T13/T11 code; embedding/model transport doubles",
                  "upstream": manifest, "passed": len(checks), "checks": [{"name": name, "status": "passed"} for name in checks],
                  "model_double_calls": model.calls, "snapshot_equal_after_restart": True,
                  "queries": len(state["queries"]), "feedback": len(state["feedback"]), "quizzes": len(state["quizzes"]),
                  "log_events": sum(r["record_type"] == "event" for r in records), "log_requests": sum(r["record_type"] == "request" for r in records)}
        dump(args.out / "integration.json", report)
        print(json.dumps({"passed": len(checks), "snapshot_equal_after_restart": True, "output": str(args.out)}))


if __name__ == "__main__":
    main(parser.parse_args())
