"""Capture and summarize AI evaluation runs on the T02 development split."""

import argparse
from collections import Counter
import csv
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
from statistics import median
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]
WORKSPACE = ROOT.parent
DEV = WORKSPACE / "t03-bao/data/dev.json"
CONFIG = ROOT / "config/generation-m1.json"
LIVE_SCRIPT = ROOT / "scripts/verify-t17-live.py"
REPLAY_SCRIPT = ROOT / "scripts/replay-t17-dev.py"
REPLAY_DATA = WORKSPACE / "output/ban-giao-t17"
DEFAULT_CASES = ("DEV-01", "DEV-14", "DEV-18")
LEVELS = ("M1", "M2", "M3")
SCORES = ("answer_correctness", "citation_correctness", "groundedness")
GRADE_FIELDS = (
    "case_id", "level", "subject", "question", "expected_status", "status", "answer",
    "citation_pages", "latency_ms", "http_status", "error", "generation_calls",
    "incidents", "evidence_path", *SCORES, "notes",
)


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def git_commit():
    try:
        result = subprocess.run(
            ["git", "-c", f"safe.directory={ROOT.as_posix()}", "-C", str(ROOT), "rev-parse", "HEAD"],
            capture_output=True, text=True, check=True,
        )
        return result.stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return None


def read_attempts(audit):
    attempts = []
    if audit is None:
        return attempts
    for path in sorted((audit / "generation").glob("*/attempt-*-response.json")):
        reply = read_json(path)
        validation = path.with_name(path.name.replace("-response.json", "-validation.json"))
        payload = reply.get("response_json")
        attempts.append({
            "http_status": reply.get("http_status"),
            "transport_error": reply.get("transport_error"),
            "model_returned": payload.get("modelVersion") if isinstance(payload, dict) else None,
            "valid_output": read_json(validation)["valid"] if validation.is_file() else None,
        })
    return attempts


def capture_record(out, case, level, versions, mode):
    evidence = Path("capture/cases") / f"{case['id']}-{level}.json"
    capture = read_json(out / evidence)
    request = capture["request"]
    if (request["question"], request["document_id"], request["level"]) != (
        case["question"], case["document_id"], level
    ):
        raise ValueError(f"Captured request differs from T02: {case['id']} {level}")
    body = capture.get("response", capture.get("body"))
    query_id = body.get("id") or capture.get("query_id")
    audit = out / "capture/raw/queries" / query_id if query_id else None
    attempts = read_attempts(audit)
    api_error = body.get("error")
    check = capture.get("error")
    if isinstance(api_error, dict) and check == api_error.get("code"):
        check = None
    technical_error = capture["http_status"] != 201 or bool(api_error) or check == "api_contract_invalid"
    expected = case["expected_status"]
    if mode == "replay" and expected == "needs_clarification":
        expected = "insufficient_evidence"
    answer, citations = body.get("answer"), body.get("citations")
    return {
        "schema_version": "t27.dev-evaluation.v1", "split": "dev", "mode": mode,
        "case_id": case["id"], "subject": case["subject"], "document_id": case["document_id"],
        "question": request["question"], "level": level, "response_level": body.get("level"),
        "expected_status": expected, "status": body.get("status"),
        "status_matches_expected": None if technical_error else body.get("status") == expected,
        "answer": answer if isinstance(answer, str) else None,
        "citations": citations if isinstance(citations, list) else [],
        "latency_ms": capture["latency_ms"], "http_status": capture["http_status"],
        "error": api_error if isinstance(api_error, dict) else None,
        "validation_issue": check, "technical_error": technical_error,
        "created_at": body.get("created_at"),
        "query_id": query_id, "generation_id": body.get("generation_id"),
        "generation_attempts": attempts, "versions": versions,
        "evidence_path": evidence.as_posix(),
        "audit_path": audit.relative_to(out).as_posix() if audit and audit.is_dir() else None,
    }


def spreadsheet_text(value):
    # Imported spreadsheet cells must treat model and dataset text as text.
    if isinstance(value, str) and (
        value.startswith(("\t", "\r", "\n")) or value.lstrip().startswith(("=", "+", "-", "@"))
    ):
        return "'" + value
    return value


def write_grading(path, records):
    with path.open("x", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=GRADE_FIELDS)
        writer.writeheader()
        for row in records:
            incidents = []
            for attempt in row["generation_attempts"]:
                if attempt["transport_error"]:
                    incidents.append(attempt["transport_error"])
                if attempt["valid_output"] is False:
                    incidents.append("INVALID_MODEL_OUTPUT")
            citations = dict.fromkeys(
                f"{cite['file_name']} tr. {cite['page_number']}" for cite in row["citations"]
                if isinstance(cite, dict) and "file_name" in cite and "page_number" in cite
            )
            error = row["error"] or {}
            cells = {
                **{key: row[key] for key in GRADE_FIELDS if key in row},
                "citation_pages": " | ".join(citations),
                "error": " | ".join(filter(None, (error.get("code"), row["validation_issue"]))),
                "generation_calls": len(row["generation_attempts"]),
                "incidents": " | ".join(incidents),
                **dict.fromkeys(SCORES, "KĐG" if row["technical_error"] else ""),
            }
            writer.writerow({key: spreadsheet_text(value) for key, value in cells.items()})


def operational_summary(records, planned):
    technical_errors = sum(row["technical_error"] for row in records)
    latencies = [row["latency_ms"] for row in records]
    return {
        "planned": planned,
        "attempted": len(records),
        "unattempted": planned - len(records),
        "technical_errors": technical_errors,
        "technical_error_pct": round(100 * technical_errors / len(records), 2) if records else None,
        "valid_status_counts": dict(Counter(row["status"] for row in records if not row["technical_error"])),
        "unexpected_status": sum(row["status_matches_expected"] is False for row in records),
        "cases_with_generation_retry_or_repair": sum(len(row["generation_attempts"]) > 1 for row in records),
        "latency_ms": {"count": len(latencies), "median": median(latencies), "max": max(latencies)}
        if latencies else {"count": 0, "median": None, "max": None},
    }


def read_grades(path, records):
    expected = {(row["case_id"], row["level"]): row for row in records}
    grades = {}
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        if not {"case_id", "level", *SCORES}.issubset(reader.fieldnames or ()):
            raise ValueError("Missing grading columns")
        for row in reader:
            key = (row["case_id"], row["level"])
            if key not in expected or key in grades:
                raise ValueError(f"Unexpected or duplicate grading row: {key}")
            ratings = {score: (row[score] or "").strip().upper() for score in SCORES}
            for score, rating in ratings.items():
                if rating not in ("", "0", "1", "2", "N/A", "KĐG"):
                    raise ValueError(f"Invalid rating for {key}, {score}: {rating}")
                if expected[key]["technical_error"] and rating != "KĐG":
                    raise ValueError(f"Technical error must be graded KĐG: {key}, {score}")
            grades[key] = ratings
    if grades.keys() != expected.keys():
        raise ValueError(f"Missing grading rows: {sorted(expected.keys() - grades.keys())}")
    return grades


def rubric_summary(ratings):
    metrics = {}
    for score in SCORES:
        counts = Counter(row[score] for row in ratings)
        earned = counts["1"] + 2 * counts["2"]
        possible = 2 * sum(counts[str(value)] for value in range(3))
        metrics[score] = {
            "earned": earned, "possible": possible, "scored": possible // 2,
            "n_a": counts["N/A"], "not_gradable": counts["KĐG"], "pending": counts[""],
            "percent": round(100 * earned / possible, 2) if possible else (None if counts[""] else "N/A"),
        }
    return metrics


def export_run(args):
    dataset = read_json(args.dev_file)
    if dataset.get("task_id") != "T02" or dataset.get("split") != "dev":
        raise ValueError("Expected the T02 dev split")
    cases = {row["id"]: row for row in dataset["questions"] if row.get("split") == "dev"}
    case_ids = tuple(dict.fromkeys(args.case or DEFAULT_CASES))
    levels = tuple(dict.fromkeys(args.level or LEVELS))
    invalid = [case for case in case_ids if case not in cases or not case.startswith("DEV-")]
    if invalid:
        raise ValueError(f"Unknown dev case IDs: {', '.join(invalid)}")

    out = args.out
    dataset_hash = sha256(args.dev_file)
    capture_script = LIVE_SCRIPT if args.mode == "live" else REPLAY_SCRIPT
    if args.mode == "replay":
        replay_plan = read_json(args.replay_dir / "live-dev-v2/plan.json")
        recorded = {case["case_id"] for case in replay_plan["cases"]}
        if not set(case_ids).issubset(recorded):
            raise ValueError(f"Replay is available for: {', '.join(sorted(recorded))}")
        if dataset_hash != replay_plan["dev_sha256"]:
            raise ValueError("Dev dataset bytes differ from the T17 replay inputs")
        if args.config.resolve() != CONFIG.resolve() or args.env_file:
            raise ValueError("Replay uses the T21 config and requires no environment file")
        command = ["--out", str(out / "capture"), "--replay-dir", str(args.replay_dir)]
    else:
        command = ["--out", str(out / "capture"), "--dev-file", str(args.dev_file), "--config", str(args.config)]
        if args.env_file:
            command.extend(["--env-file", str(args.env_file)])

    config = read_json(args.config)
    versions = {
        "git_commit": git_commit(), "runner_sha256": sha256(Path(__file__)),
        "capture_script_sha256": sha256(capture_script), "dataset_version": dataset["dataset_version"],
        "dataset_sha256": dataset_hash, "generation_config_sha256": sha256(args.config),
        "contracts_sha256": sha256(ROOT / "contracts/schemas.json"),
        "index_collection_sha256": sha256(ROOT / "retrieval/index/hci-dsa-v1/collection.json"),
        "model_requested": config["model"],
    }
    out.mkdir(parents=True, exist_ok=False)
    for case in case_ids:
        command.extend(["--case", case])
    for level in levels:
        command.extend(["--level", level])
    exit_code = subprocess.run([sys.executable, "-B", "-X", "utf8", str(capture_script), *command]).returncode
    records = []
    missing = []
    with (out / "results.jsonl").open("x", encoding="utf-8", newline="\n") as stream:
        for case in case_ids:
            for level in levels:
                if not (out / "capture/cases" / f"{case}-{level}.json").is_file():
                    missing.append({"case_id": case, "level": level})
                    continue
                record = capture_record(out, cases[case], level, versions, args.mode)
                records.append(record)
                stream.write(json.dumps(record, ensure_ascii=False) + "\n")
    write_grading(out / "grading.csv", records)
    reference_fields = (
        "expected_status", "required_points", "reference_answer", "reference_sources",
        "related_sources", "forbidden_conclusions",
    )
    write_json(out / "references.json", {
        case: {field: cases[case][field] for field in reference_fields} for case in case_ids
    })
    capture_summary = out / "capture/summary.json"
    capture_details = read_json(capture_summary) if capture_summary.is_file() else {}
    capture_plan = out / "capture/plan.json"
    effective_config = read_json(capture_plan)["config"] if capture_plan.is_file() else capture_details.get("config", config)
    summary = {
        "created_at": datetime.now(timezone.utc).isoformat(), "split": "dev", "mode": args.mode,
        "versions": versions, "generation_config": effective_config, "capture_exit_code": exit_code,
        "capture_blocked": capture_details.get("blocked"), "missing_cases": missing,
        "overall": operational_summary(records, len(case_ids) * len(levels)),
        "by_level": {
            level: operational_summary([row for row in records if row["level"] == level], len(case_ids))
            for level in levels
        },
    }
    write_json(out / "summary.json", summary)
    print(f"Saved {len(records)}/{len(case_ids) * len(levels)} dev results to {out}")
    return 1 if exit_code or missing or summary["overall"]["technical_errors"] else 0


def summarize(run, grading):
    with (run / "results.jsonl").open(encoding="utf-8") as stream:
        records = [json.loads(line) for line in stream if line.strip()]
    grades = read_grades(grading or run / "grading.csv", records)
    summary = read_json(run / "summary.json")
    summary["rubric"] = {
        "overall": rubric_summary(list(grades.values())),
        "by_level": {
            level: rubric_summary([rating for (_, grade_level), rating in grades.items() if grade_level == level])
            for level in summary["by_level"]
        },
    }
    write_json(run / "summary-graded.json", summary)
    print(run / "summary-graded.json")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run", help="Run the FastAPI evaluation and export JSONL and CSV")
    run.add_argument("--mode", choices=("replay", "live"), default="replay")
    run.add_argument("--out", required=True, type=Path, help="New output directory")
    run.add_argument("--dev-file", default=DEV, type=Path)
    run.add_argument("--replay-dir", default=REPLAY_DATA, type=Path, help="Directory with live-dev-v2 and live-dev-v2-retry")
    run.add_argument("--config", default=CONFIG, type=Path)
    run.add_argument("--env-file", type=Path, help="Optional local Gemini credentials for live runs")
    run.add_argument("--case", action="append", help="T02 dev ID; repeat to select additional cases")
    run.add_argument("--level", action="append", choices=LEVELS, help="Repeat to select additional levels")
    score = commands.add_parser("summarize", help="Aggregate the T21 rubric from an edited grading CSV")
    score.add_argument("--run", required=True, type=Path)
    score.add_argument("--grading", type=Path, help="Optional edited copy of grading.csv")
    args = parser.parse_args()
    try:
        if args.command == "run":
            return export_run(args)
        summarize(args.run, args.grading)
        return 0
    except (OSError, ValueError, KeyError) as error:
        parser.exit(2, f"{error}\n")


if __name__ == "__main__":
    raise SystemExit(main())
