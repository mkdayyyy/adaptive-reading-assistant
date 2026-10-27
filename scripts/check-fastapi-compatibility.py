"""Validate real T04 outputs with a separate FastAPI checkout and temporary DB.

Install that checkout's requirements-dev.txt in an isolated Python environment.
No real application DB, source files, or upstream code are changed.
"""
import argparse
import hashlib
import importlib.metadata
import json
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def require(condition, message):
    if not condition:
        raise ValueError(message)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--backend-root", required=True, type=Path)
    parser.add_argument("--results", required=True, type=Path)
    args = parser.parse_args()
    backend = args.backend_root.resolve()
    schema = backend / "contracts/schemas.json"
    require((backend / "backend/contracts.py").exists(), "Expected a Python FastAPI checkout.")
    sys.path.insert(0, str(backend))
    from backend.contracts import validate, ContractError
    from backend.database import open_database, read_metadata
    from backend.app import create_app
    from fastapi.testclient import TestClient

    commit = subprocess.check_output(
        ["git", "-c", f"safe.directory={backend.as_posix()}", "-C", str(backend), "rev-parse", "HEAD"],
        text=True, encoding="utf-8").strip()
    branch = subprocess.check_output(
        ["git", "-c", f"safe.directory={backend.as_posix()}", "-C", str(backend), "branch", "--show-current"],
        text=True, encoding="utf-8").strip()
    identical = load(schema) == load(ROOT / "contracts/schemas.json")
    report = {
        "checked_at": datetime.now(timezone(timedelta(hours=7))).isoformat(),
        "repository": "https://github.com/mkdayyyy/adaptive-reading-assistant",
        "branch": branch, "reference_branch": "feat/python-fastapi-backend", "commit": commit,
        "status": "passed", "schema_json_identical_to_T04_local_contract": identical,
        "schema_sha256": sha(schema), "backend_contract_validator_sha256": sha(backend / "backend/contracts.py"),
        "coordinate_helper_identical": sha(backend / "shared/coordinates.mjs") == sha(ROOT / "shared/coordinates.mjs"),
        "migration_identical": sha(backend / "backend/migrations/001_initial.sql") == sha(ROOT / "backend/migrations/001_initial.sql"),
        "dependencies": {p: importlib.metadata.version(p) for p in ["fastapi", "jsonschema", "httpx"]},
        "documents": [], "temporary_database_only": True,
        "llm_api_calls": 0, "real_pdf_serving_integrated": False,
    }
    require(identical, "Schema changed; inspect and adapt T04 before declaring compatibility.")
    summary = load(args.results / "summary.json")
    require(all(d["status"] == "processed" for d in summary["documents"]), "Need complete processed outputs.")
    metadata = [load(args.results / d["document_id"] / "source-metadata.json") for d in summary["documents"]]
    total = 0
    with tempfile.TemporaryDirectory(prefix="t04-fastapi-check-") as directory:
        database = Path(directory) / "comparison.sqlite"
        for item in metadata:
            validate("SourceMetadata", item)
            for source in item["sources"]:
                validate("Source", source)
                validate("QuestionRequest", {"document_id": item["document"]["id"],
                                              "source_id": source["id"], "question": "Giải thích đoạn đã chọn", "level": "M1"})
            db = open_database(database, item)
            try:
                restored = read_metadata(db, item["document"]["id"], "1.0.0")
                validate("SourceMetadata", restored)
                require(restored["document"] == item["document"] and restored["pages"] == item["pages"], "DB changed document or page geometry.")
                require({s["id"]: s for s in restored["sources"]} == {s["id"]: s for s in item["sources"]}, "DB changed a source.")
                before = db.execute("SELECT COUNT(*) FROM sources").fetchone()[0]
            finally:
                db.close()
            # Reopen/reseed, as the actual application does at startup.
            db = open_database(database, item)
            try:
                require(db.execute("SELECT COUNT(*) FROM sources").fetchone()[0] == before, "Reseeding duplicated sources.")
            finally:
                db.close()
            doc_id = item["document"]["id"]
            path = args.results / doc_id / "source-metadata.json"
            http_cases = 0
            with TestClient(create_app(database_path=database, metadata_path=path)) as client:
                response = client.get(f"/api/v1/documents/{doc_id}/sources")
                require(response.status_code == 200, "SourceMetadata HTTP route failed.")
                validate("SourceMetadata", response.json())
                require({s["id"]: s for s in response.json()["sources"]} == {s["id"]: s for s in item["sources"]}, "HTTP changed citation metadata.")
                for source in [item["sources"][0], item["sources"][-1]]:
                    for level in ["M1", "M2", "M3"]:
                        response = client.post("/api/v1/questions", json={"document_id": doc_id,
                            "question": "Giải thích đoạn đã chọn", "source_id": source["id"], "level": level})
                        require(response.status_code == 201, f"Selected-source question failed: {response.text}")
                        answer = validate("QuestionResponse", response.json())
                        require(answer["citations"] == [source], "HTTP changed citation ID/text/page/bbox.")
                        http_cases += 1
                # Current file-serving behavior is deliberately observed, not patched here.
                file_response = client.get(item["document"]["pdf_url"])
                require(file_response.status_code in {200, 404}, "Unexpected response from the PDF route.")
                if file_response.status_code == 200:
                    require(hashlib.sha256(file_response.content).hexdigest() == item["document"]["sha256"],
                            "PDF route returned a different file.")
            report["documents"].append({"document_id": doc_id, "pages": len(item["pages"]),
                "sources_validated": len(item["sources"]), "sqlite_roundtrip": "passed",
                "restart_no_duplicate_sources": True, "http_metadata_route": "passed",
                "selected_source_questions_M1_M2_M3": http_cases,
                "citation_id_text_page_bbox_unchanged": True, "pdf_route_status": file_response.status_code})
            total += len(item["sources"])
        # Verify document isolation after both documents have been inserted.
        require(len(metadata) >= 2, "Expected HCI and DSA metadata.")
        doc_a, doc_b = metadata[:2]
        path_a = args.results / doc_a["document"]["id"] / "source-metadata.json"
        with TestClient(create_app(database_path=database, metadata_path=path_a)) as client:
            wrong_source = client.post("/api/v1/questions", json={"document_id": doc_a["document"]["id"],
                "source_id": doc_b["sources"][0]["id"], "question": "Giải thích đoạn đã chọn", "level": "M1"})
            require(wrong_source.status_code == 400, "Cross-document source was accepted.")
            validate("ErrorResponse", wrong_source.json())
        report["cross_document_source_rejected"] = True
        # Contract must reject internal processing fields if accidentally added to Source.
        invalid = {**metadata[0]["sources"][0], "bounding_boxes": []}
        try:
            validate("Source", invalid)
        except ContractError:
            report["internal_fields_rejected_by_API_contract"] = True
        else:
            raise ValueError("Strict Source contract unexpectedly accepted internal fields.")
    report["sources_validated"] = total
    report["adapter_changes_required"] = False
    report["real_pdf_serving_integrated"] = all(d["pdf_route_status"] == 200 for d in report["documents"])
    report["remaining_integration"] = [
        "This check seeds metadata directly; it does not exercise an upload/processing pipeline.",
        "API remains mock; passing selected-source HTTP tests verifies transport/citation shape, not generation quality.",
        "Keep fine line/word boxes and original_page_number in the T04 store; the current public Source contract accepts only one bbox and PDF page_number.",
    ]
    if not report["real_pdf_serving_integrated"]:
        report["remaining_integration"].append("HCI/DSA file URLs return 404; T06/T13 must register the actual PDFs.")
    target = args.results / "fastapi-compatibility.json"
    target.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    main()
