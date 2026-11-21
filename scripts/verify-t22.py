"""Verify T22 rules, T18 regression cases and runnable HTTP examples."""

from copy import deepcopy
import io
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient
from reading_sessions.api import create_app
from reading_sessions.store import now


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def verify_examples():
    fixture = json.loads((ROOT / "contracts/t18/examples/session-flow.json").read_text(encoding="utf-8"))
    query = deepcopy(next(item["event"]["payload"] for item in fixture["events"] if item["event"]["event_type"] == "query.completed"))
    quiz = deepcopy(next(item["event"]["payload"] for item in fixture["events"] if item["event"]["event_type"] == "quiz.completed"))
    headers = {"X-User-ID": "participant-t22-demo"}
    base = "/api/v1/sessions/t22-demo"
    versions = {"app": "t22-demo", "pipeline": "sample-mock", "model": "sample-mock", "prompt": "sample-mock"}
    exchanges = []

    def envelope():
        return {"event_id": str(uuid4()), "occurred_at": now(), "versions": versions}

    with TemporaryDirectory(prefix="t22-demo-") as directory:
        database = Path(directory) / "sessions.sqlite"
        with TestClient(create_app(database)) as client:
            def post(path, body, expected=200, label=""):
                response = client.post(path, headers=headers, json=body)
                assert response.status_code == expected, response.text
                exchanges.append({"label": label, "method": "POST", "path": path,
                                  "headers": headers, "request": body, "status": response.status_code,
                                  "response": response.json()})
                return response.json()

            def state():
                response = client.get(base + "/adaptation", headers=headers)
                assert response.status_code == 200, response.text
                return response.json()

            def event(kind, payload, expected=200):
                body = {"expected_revision": state()["revision"], "event": {**envelope(), "event_type": kind, "payload": payload}}
                path = base + ("/adaptation" if kind.startswith("adaptation.") else "/events")
                return post(path, body, expected, kind)

            def feedback(number, understood):
                value = deepcopy(query)
                value["request"]["level"] = state()["effective_level"]
                value["response"].update(level=value["request"]["level"], id=f"t22-query-{number}")
                value["experimental_mode"] = state()["experimental_mode"]
                event("query.completed", value)
                event("feedback.submitted", {"feedback_id": f"t22-feedback-{number}",
                      "query_id": value["response"]["id"], "understood": understood})
                return {"feedback_id": f"t22-feedback-{number}"}

            post("/api/v1/sessions", {**envelope(), "session_id": "t22-demo", "document_id": "hci-reading-sample",
                 "current_level": "M2", "experimental_mode": "adaptive"}, 201, "create")
            evidence = feedback(1, False)
            proposed = event("adaptation.evaluated", evidence)
            assert proposed["adaptation"]["current_level"] == "M2"
            proposal_id = proposed["adaptation"]["evaluation"]["proposal_id"]
            retry_body = deepcopy(exchanges[-1]["request"])
            retry = post(base + "/adaptation", retry_body, label="network_retry")
            assert retry["receipt"]["replayed"]
            event("adaptation.decided", {"proposal_id": proposal_id, "decision": "accept"})
            assert state()["current_level"] == "M3"
            event("adaptation.decided", {"proposal_id": proposal_id, "decision": "accept"}, 409)

            second = event("adaptation.evaluated", feedback(2, True))
            event("adaptation.decided", {"proposal_id": second["adaptation"]["evaluation"]["proposal_id"], "decision": "reject"})
            assert state()["current_level"] == "M3"
            event("adaptation.settings_changed", {"keep_level": True})
            locked = event("adaptation.evaluated", feedback(3, False))
            assert locked["adaptation"]["evaluation"]["reason_code"] == "level_held"
            event("adaptation.settings_changed", {"mode": "baseline_m1"})
            baseline = event("adaptation.evaluated", feedback(4, False))
            assert baseline["adaptation"]["effective_level"] == "M1"
            assert baseline["adaptation"]["evaluation"]["reason_code"] == "baseline"
            event("level.changed", {"level": "M3"}, 409)

            event("adaptation.settings_changed", {"mode": "adaptive", "keep_level": False})
            result = quiz["result"]
            result["id"] = "t22-quiz-low"
            for answer in result["answers"]:
                answer.update(selected_option="B" if answer["correct_option"] != "B" else "A", is_correct=False)
            result["score"] = {"correct": 0, "total": len(result["answers"]), "percentage": 0.0}
            event("quiz.completed", quiz)
            quiz_proposal = event("adaptation.evaluated", {"quiz_attempt_id": result["id"]})
            assert quiz_proposal["adaptation"]["evaluation"]["to_level"] == "M2"
            before = state()
        with TestClient(create_app(database)) as reopened:
            after = reopened.get(base + "/adaptation", headers=headers).json()
            assert before == after
            out = ROOT / "docs/t22/evidence"
            write_json(out / "before-restart.json", before)
            write_json(out / "after-restart.json", after)
            for format in ("csv", "jsonl"):
                response = reopened.get("/api/v1/session-logs", headers=headers, params={"format": format})
                assert response.status_code == 200, response.text
                (out / f"logs.{format}").write_text(response.text, encoding="utf-8")
    write_json(ROOT / "contracts/t22/examples/session-flow.json", {
        "contract": "t18.v1", "policy": "t22.rules.v1", "mode": "sample mock data",
        "instructions": "Use proposal_id and revision from each actual API response when replaying on a new database.",
        "steps": exchanges,
    })
    return {"http_exchanges": len(exchanges), "snapshot_equal_after_restart": before == after,
            "checks": ["confirm", "reject", "hold", "baseline", "quiz", "replay", "old_confirmation", "restart"]}


def main():
    out = ROOT / "docs/t22/evidence"
    out.mkdir(parents=True, exist_ok=True)
    stream = io.StringIO()
    loader = unittest.TestLoader()
    patterns = ("test_adaptation.py", "test_sessions.py", "test_backend.py", "test_uploads.py")
    suite = unittest.TestSuite(loader.discover(str(ROOT / "tests"), pattern=pattern) for pattern in patterns)
    result = unittest.TextTestRunner(stream=stream, verbosity=2).run(suite)
    (out / "unittest.txt").write_text(stream.getvalue(), encoding="utf-8")
    report = {"verified_at": now(), "test_files": patterns, "tests_run": result.testsRun,
              "failures": len(result.failures), "errors": len(result.errors), "skipped": len(result.skipped)}
    if result.wasSuccessful():
        report["sample_api"] = verify_examples()
    write_json(out / "verification.json", report)
    print(json.dumps(report, ensure_ascii=False))
    if not result.wasSuccessful():
        print(stream.getvalue())
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
