"""Replay recorded T17 Gemini exchanges through the FastAPI dev pipeline."""

import argparse
from io import BytesIO
import json
from pathlib import Path
import shutil
import sys
from time import perf_counter
from types import SimpleNamespace
from unittest.mock import patch
from urllib.error import HTTPError

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend.app import create_app
from backend.contracts import validate
from backend.pipeline import Pipeline
from rag_generation import GeminiClient, GenerationConfig
from rag_generation.core import write_json
from rag_retrieval import GeminiEmbedder


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def replay_input(request):
    # Prompt instructions and output schema belong to the archived provider run.
    # Still compare the complete captured question, sources, repair and settings.
    config = {key: value for key, value in request["generationConfig"].items() if key != "responseJsonSchema"}
    return {**{key: value for key, value in request.items() if key != "systemInstruction"}, "generationConfig": config}


def attempts(run, case):
    record = read(run / "cases" / f"{case}.json")
    query = run / "raw/queries" / record["query_id"]
    (audit,) = (query / "generation").iterdir()
    exchanges = [
        (read(path.with_name(path.name.replace("-response", "-request")))["request_without_credentials"], read(path))
        for path in sorted(audit.glob("attempt-*-response.json"))
    ]
    return record, exchanges, read(query / "retrieval.json")["hits"]


def replay(out, capture, case_ids, levels):
    original = capture / "live-dev-v2"
    plan = read(original / "plan.json")
    config = GenerationConfig.model_validate_json((ROOT / "config/generation-m1.json").read_text(encoding="utf-8"))
    effective_config = config.model_dump()
    if any(effective_config[key] != value for key, value in plan["config"].items()):
        raise ValueError("Generation config differs from T17 captures")

    cache = out / "raw/embedding"
    cache.mkdir(parents=True, exist_ok=False)
    for path in (original / "raw/embedding").glob("*.json"):
        if read(path)["http_status"] == 200:
            shutil.copyfile(path, cache / path.name)
    embedder = GeminiEmbedder(api_key="", audit_dir=cache, max_retries=0)
    gemini = GeminiClient(config, api_key="t17-replay-key")
    pipeline = Pipeline(ROOT / "retrieval/index/hci-dsa-v1", ROOT / "retrieval/data", out / "raw",
                        config, embedder=embedder, client=gemini)
    app = create_app(api_mode="rag", pipeline=pipeline, database_path=out / "app.sqlite",
                     upload_directory=out / "uploads")

    results = []
    for case_id in case_ids:
        for level in levels:
            case = f"{case_id}-{level}"
            before, exchanges, hits = attempts(original, case)
            expected = before
            if case == "DEV-01-M1":
                expected, recovered, recovered_hits = attempts(capture / "live-dev-v2-retry", case)
                if before["request"] != expected["request"] or hits != recovered_hits:
                    raise ValueError(f"Recorded retry inputs differ for {case}")
                exchanges.extend(recovered)
            statuses = []

            def send(request, **_):
                if len(statuses) >= len(exchanges):
                    raise AssertionError(f"Unexpected extra request for {case}")
                expected_request, recorded = exchanges[len(statuses)]
                if replay_input(json.loads(request.data)) != replay_input(expected_request):
                    raise AssertionError(f"Generation request changed for {case}")
                status = recorded["http_status"]
                statuses.append(status)
                data = BytesIO(recorded["raw_response_text"].encode("utf-8"))
                if status != 200:
                    raise HTTPError(request.full_url, status, "T17 capture", {}, data)
                data.status = status
                return data

            clock = SimpleNamespace(monotonic=lambda: 0.0, sleep=lambda _: None, perf_counter=lambda: 0.0)
            index = pipeline.indexes[before["request"]["document_id"]]
            # A recorded Gemini response is valid only for the original prompt,
            # including source order. Keep ranking changes out of historical replay.
            with (
                TestClient(app) as client,
                patch.object(index, "search_vector", return_value=hits),
                patch("rag_generation.client.urlopen", side_effect=send),
                patch("rag_generation.client.time", clock),
            ):
                started = perf_counter()
                response = client.post("/api/v1/questions", json=before["request"])
                latency_ms = round((perf_counter() - started) * 1000, 3)
            body = response.json()
            validate("QuestionResponse" if response.status_code == 201 else "ErrorResponse", body)
            matches = response.status_code == 201 and all(
                body[key] == expected["response"][key] for key in ("status", "level", "answer", "citations")
            )
            record = {
                "case": case, "http_status": response.status_code, "latency_ms": latency_ms,
                "generation_http_statuses": statuses, "matches_t17_success": matches,
                "query_id": body.get("id") if response.status_code == 201 else next(
                    (item["query_id"] for item in body["error"].get("details", []) if "query_id" in item), None
                ),
            }
            write_json(out / "cases" / f"{case}.json", {**record, "request": before["request"], "body": body})
            results.append(record)
            print(case, response.status_code, statuses, matches, flush=True)

    write_json(out / "summary.json", {"mode": "t17_http_replay", "retrieval_source": "recorded_t17_hits",
               "provider_contract": "recorded_t17_prompt_and_schema", "config": effective_config,
               "embedding_cache_hits": embedder.cache_hits, "results": results})
    return 0 if embedder.cache_hits == len(results) and all(row["matches_t17_success"] for row in results) else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--replay-dir", required=True, type=Path)
    parser.add_argument("--case", required=True, action="append")
    parser.add_argument("--level", required=True, action="append", choices=("M1", "M2", "M3"))
    args = parser.parse_args()
    raise SystemExit(replay(args.out, args.replay_dir, args.case, args.level))
