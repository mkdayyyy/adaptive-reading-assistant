"""Install/check/run the unchanged T30 app, or archive one rehearsal run."""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
FROZEN = ROOT / "config/research-manifest.json"


def python():
    return ROOT / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def node_version():
    return subprocess.check_output(["node", "--version"], text=True).strip()


def check_versions():
    expected = json.loads(FROZEN.read_text(encoding="utf-8"))["environment"]
    actual = ".".join(map(str, sys.version_info[:3]))
    if actual != expected["python"]:
        raise ValueError(f"Python {expected['python']} required for this snapshot; found {actual}")
    if node_version() != expected["node"]:
        raise ValueError(f"Node {expected['node']} required for this snapshot; found {node_version()}")


def run(command, *, env=None):
    print("Running:", " ".join(map(str, command)), flush=True)
    subprocess.run(list(map(str, command)), cwd=ROOT, env=env, check=True)


def run_directory(run_id):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", run_id) or run_id == "archive":
        raise ValueError("Use a run ID with letters, numbers, _ or -; 'archive' is reserved")
    parent = (ROOT / "data/rehearsal").resolve()
    if not parent.is_relative_to(ROOT.resolve()):
        raise ValueError("Rehearsal storage escaped the workspace")
    target = parent / run_id
    if target.is_symlink() or target.resolve().parent != parent:
        raise ValueError("Run directory escaped rehearsal storage")
    return target


def archive_run(run_id):
    target = run_directory(run_id)
    if not target.is_dir():
        raise ValueError("No rehearsal directory for this run ID")
    parent = (ROOT / "data/rehearsal").resolve()
    archive = parent / "archive"
    if archive.is_symlink() or archive.resolve().parent != parent:
        raise ValueError("Archive directory escaped rehearsal storage")
    destination = archive / f"{run_id}-{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}-{uuid4().hex[:8]}"
    if not destination.resolve().is_relative_to(parent):
        raise ValueError("Archive path escaped rehearsal storage")
    archive.mkdir(exist_ok=True)
    target.rename(destination)  # Atomic move; a locked Windows DB reports an error.
    return destination


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("install", "check", "run", "reset"))
    parser.add_argument("--mode", choices=("mock", "rag"), default="mock")
    parser.add_argument("--run-id", default="hieu-retest-01")
    parser.add_argument("--port", type=int, default=3034)
    parser.add_argument("--env-file", type=Path, default=ROOT / ".env")
    args = parser.parse_args()
    if args.action == "reset":
        print(json.dumps({"archived_rehearsal": str(archive_run(args.run_id)),
                          "next": "Restart with the same run ID, then reload the browser to create a fresh session."}))
        return 0
    check_versions()
    if args.action == "install":
        if not python().exists():
            run([sys.executable, "-m", "venv", ROOT / ".venv"])
        run([python(), "-m", "pip", "install", "-r", "t34/bootstrap.lock.txt"])
        run([python(), "-m", "pip", "install", "-r", "t34/requirements.lock.txt"])
        run([python(), "-m", "pip", "install", "--no-deps", "--no-build-isolation", "-e", "./retrieval", "-e", "./generation", "-e", "."])
        run([python(), "-m", "pip", "check"])
        npm = shutil.which("npm.cmd" if os.name == "nt" else "npm")
        if not npm:
            raise ValueError("npm is not installed")
        run([npm, "ci", "--no-audit", "--no-fund"])
        run([python(), "scripts/install-research-runtime.py"])
        if not (ROOT / ".env").exists():
            with (ROOT / ".env").open("x", encoding="utf-8", newline="\n") as target:
                target.write((ROOT / ".env.example").read_text(encoding="utf-8"))
    if args.action in ("install", "check"):
        run([python(), "scripts/research-release.py", "check"])
        print("T34 installation matches the frozen T30 app. Team handoff and the other-machine confirmation remain separate checks.")
        return 0
    if not python().is_file():
        raise ValueError("Run 'python t34/manage.py install' first")
    if not 1 <= args.port <= 65535:
        raise ValueError("Port must be in 1..65535")
    target = run_directory(args.run_id)
    if args.mode == "rag":
        run([python(), "scripts/research-release.py", "launch", "--dataset", "rehearsal", "--run-id", args.run_id,
             "--port", args.port, "--env-file", args.env_file])
    else:
        run([python(), "scripts/research-release.py", "check"])
        release = json.loads(FROZEN.read_text(encoding="utf-8"))["release_id"]
        context = {"dataset": "rehearsal", "run_id": args.run_id, "release_id": release, "api_mode": "mock", "model": "mock"}
        context_file = target / "run-context.json"
        if context_file.is_file() and json.loads(context_file.read_text(encoding="utf-8")) != context:
            raise ValueError("Run ID belongs to another mode/release; use another run ID")
        target.mkdir(parents=True, exist_ok=True)
        context_file.write_text(json.dumps(context, indent=2) + "\n", encoding="utf-8")
        env = {**os.environ, "API_MODE": "mock", "HOST": "127.0.0.1", "PORT": str(args.port),
               "DATABASE_PATH": str(target / "app.sqlite"), "UPLOAD_DIRECTORY": str(target / "uploads"),
               "RAG_RUNTIME_DIR": str(target / "rag-runtime"), "RESEARCH_DATASET": "rehearsal",
               "RESEARCH_RUN_ID": args.run_id, "RESEARCH_RELEASE_ID": release}
        print("MOCK: fixed sample answers; this run does not call Gemini.", flush=True)
        run([python(), "-m", "backend.server"], env=env)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("Server stopped by Ctrl+C.", file=sys.stderr)
        sys.exit(130)
    except (ValueError, OSError, subprocess.CalledProcessError) as exc:
        print(f"T34: {exc}", file=sys.stderr)
        sys.exit(1)
