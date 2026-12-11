"""Run T02 dev questions through FastAPI with live Gemini and preserve the evidence."""

import argparse
import hashlib
import json
from pathlib import Path
import sys
from time import perf_counter

from dotenv import load_dotenv
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend.app import create_app
from backend.contracts import validate
from backend.pipeline import Pipeline
from rag_generation import GenerationConfig
from rag_generation.core import now, write_json


DEFAULT_CASES = ("DEV-01", "DEV-08", "DEV-18", "DEV-14", "DEV-16", "DEV-20")
LEVELS = ("M1", "M2", "M3")


def load_cases(dataset_bytes, case_ids, pipeline):
    dev = json.loads(dataset_bytes)
    if dev.get("task_id") != "T02" or dev.get("split") != "dev":
        raise ValueError("T17 requires the T02 dev set")
    questions = {q["id"]: q for q in dev["questions"]}
    cases = []
    for case_id in case_ids:
        row = questions[case_id]
        if not case_id.startswith("DEV-") or row.get("split") != "dev":
            raise ValueError("Only dev cases are permitted")
        request = {"document_id": row["document_id"], "question": row["question"]}
        if row["selected_source_id"]:
            ref = next(ref for ref in row["reference_sources"] if ref["source_id"] == row["selected_source_id"])
            sources = pipeline.metadata[row["document_id"]]["sources"]
            source = next(s for s in sources if s["page_number"] == ref["page_number"] and
                          all(" ".join(quote.split()) in " ".join(s["text"].split()) for quote in ref["quotes"]))
            request.update(source_id=source["id"], selected_text=source["text"])
        expected = row["expected_status"]
        if expected == "needs_clarification":
            expected = "insufficient_evidence"
        cases.append({"case_id": case_id, "request": request, "expected_status": expected,
                      "reference": {key: row[key] for key in (
                          "required_points", "reference_answer", "reference_sources", "related_sources",
                          "forbidden_conclusions",
                      )}})
    return cases


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dev-file", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--env-file", type=Path)
    parser.add_argument("--config", type=Path, default=ROOT / "config/generation-m1.json")
    parser.add_argument("--case", action="append", help="T02 dev ID, repeat to override the default six questions")
    parser.add_argument("--level", action="append", choices=LEVELS, help="Repeat to override all three levels")
    args = parser.parse_args()
    if args.env_file:
        load_dotenv(args.env_file)
    args.out.mkdir(parents=True, exist_ok=False)
    config = GenerationConfig.model_validate_json(args.config.read_text(encoding="utf-8"))
    pipeline = Pipeline(ROOT / "retrieval/index/hci-dsa-v1", ROOT / "retrieval/data", args.out / "raw", config)
    dev = args.dev_file.read_bytes()
    cases = load_cases(dev, tuple(dict.fromkeys(args.case or DEFAULT_CASES)), pipeline)
    levels = tuple(dict.fromkeys(args.level or LEVELS))
    write_json(args.out / "plan.json", {
        "created_at": now(), "split": "dev", "dev_sha256": hashlib.sha256(dev).hexdigest(),
        "config": config.model_dump(), "levels": levels,
        "cases": [{k: v for k, v in case.items() if k != "reference"} for case in cases],
    })
    write_json(args.out / "reference-local-only.json", {case["case_id"]: case["reference"] for case in cases})
    app = create_app(api_mode="rag", pipeline=pipeline, database_path=args.out / "app.sqlite",
                     upload_directory=args.out / "uploads")
    results = []
    blocked = None
    consecutive_provider_errors = 0
    with TestClient(app, raise_server_exceptions=False) as client:
        for case in cases:
            for level in levels:
                request = {**case["request"], "level": level}
                started = perf_counter()
                response = client.post("/api/v1/questions", json=request)
                latency_ms = round((perf_counter() - started) * 1000, 3)
                try:
                    body = response.json()
                except ValueError:
                    body = None
                if not isinstance(body, dict):
                    body = {"error": {"code": "INVALID_API_RESPONSE", "message": "Expected a JSON object."}}
                error_body = body.get("error")
                if not isinstance(error_body, dict):
                    error_body = {}
                error = error_body.get("code")
                details = error_body.get("details")
                query_id = body.get("id")
                if not query_id and isinstance(details, list):
                    query_id = next(
                        (detail["query_id"] for detail in details
                         if isinstance(detail, dict) and "query_id" in detail),
                        None,
                    )
                check = None
                try:
                    validate("QuestionResponse" if response.status_code == 201 else "ErrorResponse", body)
                    if response.status_code == 201:
                        if body["status"] != case["expected_status"] or body["level"] != level:
                            check = "unexpected_status_or_level"
                        elif any(c["text"][c["quote_start"]:c["quote_end"]] != c["quote"] for c in body["citations"]):
                            check = "invalid_quote_offsets"
                except ValueError:
                    check = "api_contract_invalid"
                record = {"case_id": case["case_id"], "level": level, "http_status": response.status_code,
                          "latency_ms": latency_ms,
                          "expected_status": case["expected_status"], "status": body.get("status"),
                          "query_id": query_id, "generation_id": body.get("generation_id"),
                          "error": check or error, "pass": response.status_code == 201 and check is None}
                write_json(args.out / "cases" / f"{case['case_id']}-{level}.json", {
                    **record, "request": request, "response": body,
                })
                results.append(record)
                print(case["case_id"], level, response.status_code, check or error or body.get("status"), flush=True)
                consecutive_provider_errors = consecutive_provider_errors + 1 if error == "PROVIDER_ERROR" else 0
                if error == "RETRIEVAL_ERROR" or response.status_code == 429 or consecutive_provider_errors == 2:
                    blocked = error
                    break
            if blocked:
                break
    planned = len(cases) * len(levels)
    passed = sum(r["pass"] for r in results)
    write_json(args.out / "summary.json", {
        "planned": planned, "attempted": len(results), "passed": passed,
        "blocked": blocked, "results": results, "semantic_review": "pending",
    })
    return 0 if passed == planned else 1


if __name__ == "__main__":
    raise SystemExit(main())
