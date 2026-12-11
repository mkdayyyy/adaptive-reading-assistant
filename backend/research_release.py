"""Immutable T30 configuration snapshot and explicit research handoff checks."""
import hashlib
from importlib.metadata import PackageNotFoundError, version
import json
from pathlib import Path
import re
import subprocess
import sys

SOURCE_DIRS = ("backend", "frontend", "shared", "scripts", "reading_sessions", "pdf_processing",
               "generation/rag_generation", "retrieval/rag_retrieval", "tests", "contracts", "config")
ROOT_FILES = ("requirements.txt", "requirements-dev.txt", "package.json", "package-lock.json", "pyproject.toml",
              "playwright.config.mjs", "playwright.live.config.mjs", ".env.example", ".nvmrc", ".gitattributes", ".gitignore")
PACKAGES = ("fastapi", "starlette", "uvicorn", "jsonschema", "python-dotenv", "python-multipart",
            "pdfplumber", "pdfminer.six", "pydantic", "httpx", "pypdf", "httpcore", "anyio")
TEXT_SUFFIXES = {".py", ".mjs", ".json", ".css", ".html", ".txt", ".sql"}


def sha(path):
    path = Path(path)
    content = path.read_bytes()
    if path.suffix in TEXT_SUFFIXES | {".md", ".csv", ".jsonl", ".example"} or path.name.startswith('.'):
        content = content.replace(b"\r\n", b"\n")
    return hashlib.sha256(content).hexdigest()


def encoded(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()


def environment():
    packages = {}
    for package in PACKAGES:
        try:
            packages[package] = version(package)
        except PackageNotFoundError:
            packages[package] = None
    try:
        node = subprocess.check_output(["node", "--version"], text=True, timeout=5).strip()
    except (OSError, subprocess.SubprocessError):
        node = None
    return {"python": ".".join(map(str, sys.version_info[:3])), "node": node, "packages": packages}


def snapshot(root):
    root = Path(root)
    files = {root / name for name in ROOT_FILES if (root / name).is_file()}
    for name in SOURCE_DIRS:
        files.update(p for p in (root / name).rglob("*") if p.is_file() and p.suffix in TEXT_SUFFIXES
                     and "__pycache__" not in p.parts and p.name not in ("research-manifest.json", "t30-handoff.json"))
    for pattern in ("data/documents/*.pdf", "data/library/*.json", "data/hci-reading-sample.pdf",
                    "data/source-metadata.json", "data/quiz-bank.json"):
        files.update(root.glob(pattern))
    # These are the immutable input indexes/bundles; uploaded PDFs belong to a run's runtime.
    runtime = {}
    for name in ("retrieval/index/hci-dsa-v1", "retrieval/data"):
        for path in (root / name).rglob("*"):
            if path.is_file() and path.suffix in (".json", ".pdf"):
                runtime[path.relative_to(root).as_posix()] = hashlib.sha256(path.read_bytes()).hexdigest()
    contents = {"schema": "t30.release.v1", "files": {p.relative_to(root).as_posix(): sha(p) for p in sorted(files)},
                "runtime_files": dict(sorted(runtime.items())), "environment": environment()}
    contents["release_id"] = hashlib.sha256(encoded(contents)).hexdigest()
    return contents


def verify(root, manifest, *, actual=None, check_environment=True):
    if actual is None:
        actual = snapshot(root)
    problems = []
    for group in ("files", "runtime_files"):
        expected = manifest.get(group, {})
        for name in sorted(set(expected) | set(actual[group])):
            if expected.get(name) != actual[group].get(name):
                problems.append(f"{group} changed: {name}")
    if not manifest.get("runtime_files"):
        problems.append("No frozen retrieval runtime")
    if check_environment and manifest.get("environment") != actual["environment"]:
        problems.append("Python/runtime dependency versions differ from the snapshot")
    expected_content = {**actual, "environment": manifest.get("environment")}
    del expected_content["release_id"]
    if manifest.get("release_id") != hashlib.sha256(encoded(expected_content)).hexdigest():
        problems.append("Release identity differs from the frozen content")
    return problems


def reference_problem(root, reference, label):
    if not isinstance(reference, dict) or not reference.get("path") or not reference.get("sha256"):
        return f"Missing {label} file/reference"
    path = (Path(root) / reference["path"]).resolve()
    if not path.is_relative_to(Path(root).resolve()) or not path.is_file() or sha(path) != reference["sha256"]:
        return f"Invalid or changed {label} reference"
    return None


def readiness(root, manifest, handoff):
    problems = verify(root, manifest)
    for key in ("quiz_answer_key", "adaptation_policy"):
        approval = handoff.get("approvals", {}).get(key, {})
        if not approval.get("confirmed_by") or not approval.get("confirmed_on") or not approval.get("evidence"):
            problems.append("Missing team confirmation: " + key)
    for key in ("T24", "T28"):
        issue = reference_problem(root, handoff.get("inputs", {}).get(key), key)
        if issue:
            problems.append(issue)
    rehearsal = handoff.get("team_rehearsal", {})
    if not rehearsal.get("confirmed_by") or not rehearsal.get("form_and_metrics_reconciled"):
        problems.append("Team rehearsal with Quan and T24/log reconciliation is not confirmed")
    issue = reference_problem(root, rehearsal.get("evidence"), "team rehearsal")
    if issue:
        problems.append(issue)
    for key in ("regression", "live_http", "live_browser"):
        reference = handoff.get("verification", {}).get(key)
        issue = reference_problem(root, reference, key)
        if issue:
            problems.append(issue)
            continue
        report = json.loads((Path(root) / reference["path"]).read_text(encoding="utf-8"))
        if report.get("passed") is not True or report.get("release_id") != manifest["release_id"]:
            problems.append("Verification is failed or belongs to another release: " + key)
    if handoff.get("unresolved_blockers") != []:
        problems.append("Pilot blocker triage is incomplete")
    return problems


def run_paths(root, dataset, run_id):
    if dataset not in ("rehearsal", "research") or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", run_id):
        raise ValueError("Use rehearsal/research and a run ID with letters, numbers, _ or - (1-64 characters)")
    directory = (Path(root) / "data" / dataset / run_id).resolve()
    if not directory.is_relative_to((Path(root) / "data" / dataset).resolve()):
        raise ValueError("Run path escaped dataset directory")
    return {"directory": directory, "database": directory / "app.sqlite", "runtime": directory / "rag-runtime",
            "uploads": directory / "uploads", "context": directory / "run-context.json"}
