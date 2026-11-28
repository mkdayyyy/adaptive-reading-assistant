"""Retest the shared T25 API through HTTP and a process restart; retain raw evidence."""
import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
from uuid import uuid4

import httpx
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("mock", "rag"), default="mock")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--env-file", type=Path, default=ROOT / ".env")
    parser.add_argument("--runtime", type=Path, help="Separate raw rehearsal logs and upload indexes from the app/research runtime")
    args = parser.parse_args()
    load_dotenv(args.env_file)
    if args.mode == "rag" and os.getenv("GEMINI_API_KEY", "") in ("", "YOUR_KEY_HERE"):
        raise SystemExit("Set GEMINI_API_KEY locally first. This runner never falls back to mock.")
    output = args.output or ROOT / "docs/t25/evidence" / args.mode
    output.mkdir(parents=True, exist_ok=True)
    runtime = (args.runtime or output / "runtime").resolve()
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    url = f"http://127.0.0.1:{port}"
    exchanges, checks = [], []
    sid = "retest-" + str(uuid4())
    user = "t25-retest"

    def envelope():
        return {"event_id": str(uuid4()), "occurred_at": datetime.now(timezone.utc).isoformat(),
                "versions": {"contract": "t18.v1", "app": "T25:retest"}}

    with httpx.Client(base_url=url + "/api/v1", headers={"X-User-ID": user}, timeout=30) as client, TemporaryDirectory(prefix="t25-http-") as temporary:
        def call(method, path, body=None, expected=200):
            response = client.request(method, path, **({"json": body} if body is not None else {}))
            value = response.json()
            exchanges.append({"method": method, "path": path, "request": body, "status": response.status_code, "response": value})
            if response.status_code != expected:
                raise AssertionError(f"{method} {path}: expected {expected}, got {response.status_code}: {value}")
            return value

        def check(condition, description):
            checks.append({"passed": bool(condition), "description": description})
            if not condition:
                raise AssertionError(description)
            print("PASS " + description, flush=True)

        @contextmanager
        def server():
            env = {**os.environ, "API_MODE": args.mode, "DATABASE_PATH": str(Path(temporary) / "app.sqlite"),
                   "UPLOAD_DIRECTORY": str(Path(temporary) / "uploads"), "RAG_RUNTIME_DIR": str(runtime),
                   "RESEARCH_DATASET": "rehearsal", "RESEARCH_RUN_ID": "t30-http-" + args.mode,
                   "PYTHONIOENCODING": "utf-8"}
            with (output / "server.txt").open("a", encoding="utf-8") as log:
                process = subprocess.Popen([sys.executable, "-m", "uvicorn", "backend.app:app", "--port", str(port),
                                            "--log-level", "info"], cwd=ROOT, env=env, stdout=log, stderr=log)
                try:
                    deadline = time.monotonic() + 30
                    while time.monotonic() < deadline:
                        if process.poll() is not None:
                            raise RuntimeError("Server startup failed; inspect server.txt")
                        try:
                            if client.get("/health").status_code == 200:
                                break
                        except httpx.TransportError:
                            pass
                        time.sleep(0.1)
                    else:
                        raise RuntimeError("Server startup timed out")
                    yield
                finally:
                    process.terminate()
                    process.wait(timeout=20)

        def event(event_type, payload):
            state = call("GET", f"/sessions/{sid}/adaptation")
            endpoint = "adaptation" if event_type.startswith("adaptation.") else "events"
            return call("POST", f"/sessions/{sid}/{endpoint}", {"expected_revision": state["revision"],
                        "event": {**envelope(), "event_type": event_type, "payload": payload}})

        def operation(kind, payload, body=None):
            body = body or {"operation_id": str(uuid4()), "kind": kind, "payload": payload}
            response = client.post(f"/pilot/sessions/{sid}/operations", json=body)
            if response.status_code not in (200, 202):
                raise AssertionError(response.text)
            value = response.json()
            exchanges.append({"method": "POST", "path": f"/pilot/sessions/{sid}/operations", "request": body,
                              "status": response.status_code, "response": value})
            deadline = time.monotonic() + 300
            while value["status"] != "completed" and time.monotonic() < deadline:
                time.sleep(0.5)
                value = call("GET", f"/pilot/operations/{body['operation_id']}")
            check(value["status"] == "completed", kind + " operation completed")
            return body, value

        success = False
        try:
            with server():
                check(call("GET", "/health")["mode"] == args.mode, "requested API mode; no fallback")
                documents = call("GET", "/documents")["documents"]
                document_id = "hci-reading-sample" if args.mode == "mock" else "hci-the-human"
                check(any(d["id"] == document_id for d in documents), "PDF is available")
                call("POST", "/sessions", {**envelope(), "session_id": sid, "document_id": document_id,
                     "current_level": "M1", "experimental_mode": "adaptive"}, expected=201)
                payload = {"question": "Giải thích khả năng quan sát trạng thái" if args.mode == "mock" else "Hai giai đoạn thị giác là gì?", "level": "M3"}
                body, first = operation("question", payload)
                check(first["http_status"] == 201 and first["result"]["status"] == "answered", "answered with evidence")
                citation = first["result"]["citations"][0]
                metadata = call("GET", f"/documents/{citation['document_id']}/sources")
                check(any(s["id"] == citation["id"] and s["page_number"] == citation["page_number"] for s in metadata["sources"]), "citation belongs to exact PDF page/source")
                _, duplicate = operation("question", payload, body)
                check(duplicate["result"]["id"] == first["result"]["id"] and len(duplicate["session"]["queries"]) == 1, "same operation does not generate another answer")
                _, feedback = operation("feedback", {"query_id": first["result"]["id"], "understood": False})
                proposal = feedback["adaptation"]["pending_proposal"]
                check(proposal and proposal["to_level"] == "M2" and feedback["adaptation"]["current_level"] == "M1", "proposal waits for consent")
                event("adaptation.decided", {"proposal_id": proposal["proposal_id"], "decision": "accept"})
                check(call("GET", f"/sessions/{sid}/adaptation")["current_level"] == "M2", "accept changes level")
                event("adaptation.settings_changed", {"mode": "baseline_m1"})
                _, baseline = operation("question", payload)
                check(baseline["result"]["level"] == "M1", "baseline overrides requested M3 with M1")
                event("adaptation.settings_changed", {"mode": "adaptive"})
                event("reading.progress", {"document_id": "hci-the-human", "page_number": 26})
                quiz = call("GET", "/quizzes?document_id=hci-the-human&topic_id=hci.recall-recognition")["questions"]
                bank = {q["id"]: q["answer"] for q in json.loads((ROOT / "data/quiz-bank.json").read_text(encoding="utf-8"))["questions"]}
                answers = [{"question_id": q["id"], "selected_option": next(o["id"] for o in q["options"] if o["id"] != bank[q["id"]])} for q in quiz]
                _, graded = operation("quiz", {"document_id": "hci-the-human", "topic_id": "hci.recall-recognition", "answers": answers})
                check(graded["http_status"] == 201 and graded["result"]["score"]["percentage"] == 0, "quiz grades and persists")
                proposal = graded["adaptation"]["pending_proposal"]
                check(bool(proposal), "quiz creates a proposal")
                event("adaptation.decided", {"proposal_id": proposal["proposal_id"], "decision": "reject"})
                event("adaptation.settings_changed", {"keep_level": True})
                if args.mode == "rag":
                    _, selected = operation("question", {"question": "Giải thích đoạn đã chọn", "level": "M3",
                        "source_id": citation["id"], "selected_text": citation["quote"]})
                    check(selected["http_status"] == 201 and bool(selected["result"]["citations"]), "selected text uses a real PDF source")
                    _, collection = operation("question", {"question": "Theo tài liệu Elementary Sorts, selection sort chọn phần tử tiếp theo như thế nào?",
                        "level": "M3", "scope": "collection", "document_ids": ["dsa-elementary-sorts"]})
                    check(collection["http_status"] == 201 and bool(collection["result"]["citations"]) and
                          all(c["document_id"] == "dsa-elementary-sorts" for c in collection["result"]["citations"]), "collection retrieves the other PDF")
                    _, insufficient = operation("question", {"question": "Chỉ dựa vào tài liệu này, hãy đưa kiến trúc và siêu tham số huấn luyện mạng neural phân loại cảm xúc từ EEG.", "level": "M1"})
                    check(insufficient["http_status"] == 201 and insufficient["result"]["status"] == "insufficient_evidence" and
                          not insufficient["result"]["citations"], "real model declines unsupported EEG details")
                    with (ROOT / "data/hci-reading-sample.pdf").open("rb") as pdf:
                        upload = client.post("/documents/upload", files={"file": ("hci-reading-sample.pdf", pdf, "application/pdf")},
                                             data={"subject": "T25 no-quiz retest"}, timeout=240)
                    check(upload.status_code in (200, 201), "a PDF uploads and is indexed with real embeddings")
                    uploaded_id = upload.json()["document_id"]
                    catalog = call("GET", f"/quizzes/catalog?document_id={uploaded_id}")
                    check(not catalog["has_quiz"], "uploaded PDF without quiz stays available without a borrowed quiz")
                before = call("GET", f"/sessions/{sid}")
                (output / "before-restart.json").write_text(json.dumps(before, ensure_ascii=False, indent=2), encoding="utf-8")
            with server():
                restored = call("POST", f"/sessions/{sid}/restore", envelope())["session"]
                fields = ("document_id", "page_number", "current_level", "experimental_mode", "queries", "feedback", "quizzes")
                check(all(restored[k] == before[k] for k in fields), "process restart restores document/page/level/history/feedback/quiz")
                check(call("GET", f"/sessions/{sid}/adaptation")["keep_level"], "keep-level setting survives restart")
                (output / "after-restart.json").write_text(json.dumps(restored, ensure_ascii=False, indent=2), encoding="utf-8")
                for format in ("csv", "jsonl"):
                    response = client.get(f"/pilot/sessions/{sid}/logs?format={format}")
                    check(response.status_code == 200, format + " logs export")
                    (output / f"logs.{format}").write_bytes(response.content)
            success = True
        finally:
            (output / "http-exchanges.json").write_text(json.dumps(exchanges, ensure_ascii=False, indent=2), encoding="utf-8")
            report = {"mode": args.mode, "provider": "real Gemini" if args.mode == "rag" else "mock; no AI claims",
                      "checks": checks, "passed": success and all(c["passed"] for c in checks)}
            (output / "verification.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
