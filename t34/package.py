"""Create an internal T34 source ZIP from frozen T30 files, excluding session data."""
import argparse
from datetime import datetime
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[1]
APP_COMMIT = "aad17152bd9d10924e9fa4fdfee23c7bc5d07870"
APP_TAG = "t30-research-rc.1"
PACKAGE_TAG = "t34-repro-v0.1-rc.1"
PREFIX = "adaptive-reading-assistant-t34/"


def digest(content):
    return hashlib.sha256(content).hexdigest()


def safe_name(name):
    path = PurePosixPath(name)
    if path.is_absolute() or ".." in path.parts or "\\" in name or ":" in name:
        raise ValueError("Invalid package path: " + name)
    return path


def scan(name, content):
    safe_name(name)
    path = PurePosixPath(name)
    if path.name == ".env" or path.suffix.lower() in (".sqlite", ".db", ".csv", ".jsonl"):
        raise ValueError("Private/runtime file cannot be packaged: " + name)
    if any(part in {".git", ".venv", "node_modules", "__pycache__", "rehearsal", "research", "uploads"} for part in path.parts):
        raise ValueError("Private/generated directory cannot be packaged: " + name)
    if re.search(rb"AIza[0-9A-Za-z_-]{30,}|-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----|gh[pousr]_[A-Za-z0-9]{30,}", content):
        raise ValueError("Credential-like value found in " + name)
    if name.endswith(".env.example"):
        for line in content.decode("utf-8").splitlines():
            if line.startswith("GEMINI_API_KEY=") and line.split("=", 1)[1].strip(" '\"") not in ("", "YOUR_KEY_HERE"):
                raise ValueError("Real API key in env example")
    if name.endswith(".zip"):
        import io
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            for member in archive.namelist():
                scan(member, archive.read(member))


def collect(root):
    manifest = json.loads((root / "config/research-manifest.json").read_text(encoding="utf-8"))
    supplement = json.loads((root / "t34/source-supplement.json").read_text(encoding="utf-8"))
    names = set(manifest["files"])
    names.update(supplement["files"])
    names.update(("README.md", "config/research-manifest.json", "config/t30-handoff.json", "vendor/t30-runtime.zip",
                  "docs/T30.md", "docs/t30/CHECKLIST.md"))
    handoff = json.loads((root / "config/t30-handoff.json").read_text(encoding="utf-8"))
    names.update(item["path"] for item in handoff["verification"].values() if item)
    names.update(p.relative_to(root).as_posix() for p in (root / "t34").rglob("*")
                 if p.is_file() and p.suffix in (".py", ".txt", ".md", ".json")
                 and "evidence" not in p.parts and "__pycache__" not in p.parts and p.name != "confirmation.json")
    contents = {}
    for name in sorted(names):
        safe_name(name)
        path = root / name
        if path.is_symlink() or not path.resolve().is_relative_to(root.resolve()):
            raise ValueError("Source escaped checkout: " + name)
        content = path.read_bytes()
        scan(name, content)
        expected = manifest["files"].get(name) or supplement["files"].get(name)
        normalized = content.replace(b"\r\n", b"\n") if path.suffix != ".pdf" else content
        if expected and digest(normalized) != expected:
            raise ValueError("Frozen app input changed: " + name)
        contents[name] = content
    metadata = {"schema": "t34.package.v1", "package_tag": PACKAGE_TAG, "application_commit": APP_COMMIT,
                "application_tag": APP_TAG, "research_release_id": manifest["release_id"],
                "application_changed_from_T30": False, "sharing_scope": "internal_course_team_only",
                "created_on": "2026-12-04", "reviewer_assigned": "Hiếu", "external_confirmation": "pending",
                "source_research_handoff": "candidate_pending_T24_T28_and_team_rehearsal",
                "excluded": ["real API keys", "databases", "participant/session logs", "browser storage", "Drive rosters", "historical evidence with identifiers"],
                "files": {name: digest(content) for name, content in contents.items()}}
    contents["T34-PACKAGE.json"] = (json.dumps(metadata, ensure_ascii=False, indent=2) + "\n").encode()
    return contents, metadata


def build(root, output):
    contents, metadata = collect(root)
    output.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for name, content in sorted(contents.items()):
            info = zipfile.ZipInfo(PREFIX + name, date_time=(2026, 12, 4, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, content)
    checksum = digest(output.read_bytes())
    output.with_suffix(output.suffix + ".sha256").write_text(checksum + "  " + output.name + "\n", encoding="utf-8")
    return {"path": str(output), "sha256": checksum, "file_count": len(contents), "size_bytes": output.stat().st_size,
            "application_commit": APP_COMMIT, "release_id": metadata["research_release_id"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT / "deliverables/T34-aad1715-internal.zip")
    args = parser.parse_args()
    print(json.dumps(build(ROOT, args.out.resolve()), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
