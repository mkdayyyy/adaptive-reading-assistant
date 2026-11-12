"""Real HTTP run of the T19 flow against uvicorn, restarting the process between runs.

    python scripts/verify-t19-live.py [--mode mock] > docs/t19-live-run.txt

Uses a temporary database and upload directory. Mock mode needs no key; with
--mode rag the server needs the RAG runtime described in the README.
"""

import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PORT = 4175
BASE = f"http://127.0.0.1:{PORT}/api/v1"
BANK = {q["id"]: q["answer"] for q in json.loads((ROOT / "data/quiz-bank.json").read_text(encoding="utf-8"))["questions"]}
HCI, DSA, SAMPLE = "hci-the-human", "dsa-elementary-sorts", "hci-reading-sample"


def call(method, path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(BASE + path, data=data, method=method, headers={"Content-Type": "application/json"} if data else {})
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return response.status, json.loads(response.read())
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read())


def log(message):
    print(message, flush=True)


def check(condition, message):
    log(f"  [{'PASS' if condition else 'FAIL'}] {message}")
    if not condition:
        raise SystemExit(1)


class Server:
    def __init__(self, directory, mode):
        self.env = {**os.environ, "DATABASE_PATH": str(Path(directory) / "app.sqlite"), "API_MODE": mode, "PORT": str(PORT), "PYTHONIOENCODING": "utf-8"}

    def __enter__(self):
        self.process = subprocess.Popen([sys.executable, "-m", "uvicorn", "backend.app:app", "--port", str(PORT), "--log-level", "warning"],
                                        cwd=ROOT, env=self.env)
        for _ in range(300):
            try:
                if call("GET", "/health")[0] == 200:
                    return self
            except OSError:
                time.sleep(0.2)
        raise SystemExit("server did not start")

    def __exit__(self, *exc):
        self.process.terminate()  # no graceful shutdown on purpose: committed rows must survive
        self.process.wait(timeout=20)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", default="mock", choices=["mock", "rag"])
    mode = parser.parse_args().mode
    with tempfile.TemporaryDirectory() as directory:
        log(f"== T19 live run ({mode} mode), database in a temporary directory")
        with Server(directory, mode):
            log("1. One app: reader documents, Q&A and quiz share one API")
            status, documents = call("GET", "/documents")
            ids = [d["id"] for d in documents["documents"]]
            check(status == 200 and HCI in ids and DSA in ids, f"documents: {ids}")
            question_id = None
            if mode == "mock":
                status, answer = call("POST", "/questions", {"document_id": SAMPLE, "question": "Giải thích khả năng quan sát trạng thái", "level": "M1"})
                check(status == 201 and answer["citations"][0]["id"] == "s1-visibility", "Q&A cites s1-visibility and opens its page")
            log("2. Quiz matches the right document, page and passage")
            status, catalog = call("GET", f"/quizzes/catalog?document_id={DSA}")
            check(status == 200 and catalog["question_count"] == 4 and catalog["unresolved_count"] == 0, f"DSA catalog: {catalog['question_count']} questions, 0 unresolved")
            status, quiz = call("GET", f"/quizzes?document_id={DSA}")
            _, meta = call("GET", f"/documents/{DSA}/sources")
            sources = {s["id"]: s for s in meta["sources"]}
            first = next(q for q in quiz["questions"] if q["id"] == "QUIZ-DSA-01")["source"]
            on_page = [s for s in meta["sources"] if s["page_number"] == first["page_number"]]
            check(first["page_number"] == 3 and first["original_page_number"] == 21, "QUIZ-DSA-01 = PDF page 3 / original page 21")
            check(len(on_page) > 4 and "smallest i + 1 elements" in sources[first["source_id"]]["text"], f"page 3 has {len(on_page)} passages; resolved passage {first['source_id'][-26:]} holds the evidence")
            log("3. Wrong source and a PDF without a quiz")
            status, error = call("GET", f"/quizzes?document_id={HCI}&source_id={first['source_id']}")
            check(status == 400 and error["error"]["code"] == "SOURCE_NOT_FOUND", f"DSA passage on the HCI quiz -> {status} {error['error']['code']}")
            status, error = call("GET", f"/quizzes?document_id={SAMPLE}")
            check(status == 404 and error["error"]["code"] == "QUIZ_NOT_AVAILABLE", f"no-quiz PDF -> {status} {error['error']['code']}")
            log("4. Submit and save a score")
            answers = [{"question_id": q["id"], "selected_option": BANK[q["id"]]} for q in quiz["questions"]]
            status, attempt = call("POST", "/quiz-attempts", {"document_id": DSA, "answers": answers})
            check(status == 201 and attempt["score"] == {"correct": 4, "total": 4, "percentage": 100}, f"score {attempt['score']}")
            attempt_id = attempt["id"]
        log("5. Server process killed and started again")
        with Server(directory, mode):
            status, history = call("GET", f"/quiz-attempts?document_id={DSA}")
            check(status == 200 and [a["id"] for a in history["attempts"]] == [attempt_id], "score still stored after restart")
            check(call("GET", f"/quiz-attempts?document_id={HCI}")[1]["attempts"] == [], "HCI history is separate")
        log("== all checks passed")


if __name__ == "__main__":
    main()
