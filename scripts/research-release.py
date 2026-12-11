"""Snapshot/check T30, or launch an isolated rehearsal/research run."""
import argparse
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "generation"), str(ROOT / "retrieval")]
sys.path.insert(0, str(ROOT))
from dotenv import load_dotenv
from backend.research_release import readiness, run_paths, snapshot, verify


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("snapshot", "check", "launch"))
    parser.add_argument("--manifest", type=Path, default=ROOT / "config/research-manifest.json")
    parser.add_argument("--handoff", type=Path, default=ROOT / "config/t30-handoff.json")
    parser.add_argument("--ready", action="store_true", help="Require T24/T28 and a confirmed team rehearsal, as well as technical checks")
    parser.add_argument("--dataset", choices=("rehearsal", "research"), default="rehearsal")
    parser.add_argument("--run-id", default="local-rehearsal")
    parser.add_argument("--env-file", type=Path, default=ROOT / ".env")
    parser.add_argument("--port", type=int, default=3030)
    parser.add_argument("--check-only", action="store_true")
    parser.add_argument("--compatible", action="store_true", help="Check frozen files while allowing a different rehearsal environment")
    args = parser.parse_args()
    if args.action == "snapshot":
        value = snapshot(ROOT)
        args.manifest.parent.mkdir(parents=True, exist_ok=True)
        args.manifest.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps({"release_id": value["release_id"], "status": "candidate; check --ready before research"}))
        return 0
    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    handoff = json.loads(args.handoff.read_text(encoding="utf-8"))
    need_handoff = args.ready or (args.action == "launch" and args.dataset == "research")
    if args.compatible and need_handoff:
        parser.error("--compatible is only available for technical checks and rehearsal")
    if need_handoff:
        release_id = manifest["release_id"]
        problems = readiness(ROOT, manifest, handoff)
    else:
        actual = snapshot(ROOT)
        release_id = actual["release_id"]
        problems = verify(ROOT, manifest, actual=actual, check_environment=not args.compatible)
    if problems:
        print(json.dumps({"passed": False, "problems": problems}, ensure_ascii=False, indent=2))
        return 1
    if args.action == "check":
        print(json.dumps({"passed": True, "release_id": release_id, "handoff_verified": need_handoff}))
        return 0
    load_dotenv(args.env_file)
    if os.getenv("GEMINI_API_KEY", "") in ("", "YOUR_KEY_HERE"):
        raise ValueError("Configure GEMINI_API_KEY locally; research/rehearsal launch never falls back to mock")
    if not 1 <= args.port <= 65535:
        raise ValueError("Port must be in 1..65535")
    paths = run_paths(ROOT, args.dataset, args.run_id)
    context = {"dataset": args.dataset, "run_id": args.run_id, "release_id": release_id,
               "api_mode": "rag", "model": json.loads((ROOT / "config/generation-m1.json").read_text(encoding="utf-8"))["model"]}
    if paths["context"].is_file() and json.loads(paths["context"].read_text(encoding="utf-8")) != context:
        raise ValueError("This run ID belongs to another release; choose a new run ID")
    print(json.dumps({**context, "directory": str(paths["directory"]), "check_only": args.check_only}, ensure_ascii=False))
    if args.check_only:
        return 0
    paths["directory"].mkdir(parents=True, exist_ok=True)
    paths["context"].write_text(json.dumps(context, indent=2) + "\n", encoding="utf-8")
    os.environ.update(API_MODE="rag", DATABASE_PATH=str(paths["database"]), RAG_RUNTIME_DIR=str(paths["runtime"]),
                      UPLOAD_DIRECTORY=str(paths["uploads"]), RESEARCH_DATASET=args.dataset, RESEARCH_RUN_ID=args.run_id,
                      RESEARCH_RELEASE_ID=release_id, RAG_INDEX_DIR=str(ROOT / "retrieval/index/hci-dsa-v1"),
                      RAG_DATA_DIR=str(ROOT / "retrieval/data"), RAG_GENERATION_CONFIG=str(ROOT / "config/generation-m1.json"),
                      QUIZ_BANK_PATH=str(ROOT / "data/quiz-bank.json"), LIBRARY_DIR=str(ROOT / "data/library"),
                      PILOT_OPERATION_TIMEOUT_SECONDS=str(json.loads((ROOT / "config/research-runtime.json").read_text(encoding="utf-8"))["operation_timeout_seconds"]))
    import uvicorn
    uvicorn.run("backend.app:app", host="127.0.0.1", port=args.port, workers=1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
