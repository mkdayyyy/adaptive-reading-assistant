"""Operational counts for rehearsal log reconciliation; T24 determines research metrics."""
from collections import Counter
import json


def summarize(rows):
    groups, seen = {}, {}
    for row in rows:
        key = (row["user_id"], row["session_id"])
        result = groups.setdefault(key, {"user_id": key[0], "session_id": key[1], "completed_queries": 0,
            "failed_queries": 0, "insufficient_evidence": 0, "needs_clarification": 0, "feedback": 0, "understood_feedback": 0,
            "quiz_attempts": 0, "quiz_correct": 0, "quiz_total": 0, "operation_deliveries": 0,
            "repeat_deliveries": 0, "levels": Counter(), "modes": Counter()})
        if row["record_type"] == "operation_request":
            result["operation_deliveries"] += 1
            result["repeat_deliveries"] += row.get("outcome") in ("pending", "replayed")
        if row["record_type"] != "event":
            continue
        identity = row["event_id"]
        if identity in seen:
            raise ValueError("Duplicate event in export: " + identity)
        seen[identity] = row
        payload = row.get("payload_json") or "{}"
        payload = json.loads(payload) if isinstance(payload, str) else payload
        kind = row["event_type"]
        if kind == "query.completed":
            level = row["answer_level"]
            mode = row["experimental_mode"]
            if mode == "baseline_m1" and level != "M1":
                raise ValueError("Baseline answer was not generated at M1")
            result["completed_queries"] += 1
            result["insufficient_evidence"] += payload["response"]["status"] == "insufficient_evidence"
            result["needs_clarification"] += payload["response"]["status"] == "needs_clarification"
            result["levels"][level] += 1
            result["modes"][mode] += 1
        elif kind == "query.failed":
            result["failed_queries"] += 1
        elif kind == "feedback.submitted":
            result["feedback"] += 1
            result["understood_feedback"] += payload["understood"] is True
        elif kind == "quiz.completed":
            result["quiz_attempts"] += 1
            result["quiz_correct"] += payload["result"]["score"]["correct"]
            result["quiz_total"] += payload["result"]["score"]["total"]
    return {"schema": "t30.operational-counts.v1", "note": "Counts of immutable events, not T24 research metrics. Quiz totals include retakes; deliveries are never counted as new answers.",
            "sessions": list(groups.values())}
