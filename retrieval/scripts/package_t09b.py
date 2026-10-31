"""Create an immutable T09.b archive after verification and credential exclusion."""

import argparse
import os
import re
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from rag_retrieval.core import file_sha, load_env, now, read_json, write_json


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--env-file", type=Path)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    if args.out.exists():
        parser.error("Choose a new archive path")
    if args.env_file:
        load_env(args.env_file)
    for name in ("verification-t09b.json", "unit-tests-t09b.json"):
        if read_json(root / "reports" / name)["status"] != "passed":
            parser.error("Verification and tests must pass before packaging")
    files = [root / name for name in ["README.md", "BAO-CAO-T09A.md", "BAO-CAO-T09B.md", "pyproject.toml", ".env.example", ".gitignore"]]
    for name in ("rag_retrieval", "scripts", "tests", "config", "reports", "data", "index", "evaluation"):
        files.extend(p for p in (root / name).rglob("*") if p.is_file() and "__pycache__" not in p.parts and p.suffix not in (".pyc", ".tmp"))
    key = os.environ.get("GEMINI_API_KEY", "")
    for path in files:
        if path.name == ".env" or (path.name.startswith(".env.") and path.name != ".env.example") or "holdout" in path.name.casefold():
            raise ValueError("Excluded file in package selection")
        body = path.read_bytes()
        if (key and key != "YOUR_KEY_HERE" and key.encode() in body) or re.search(rb"AIza[0-9A-Za-z_-]{30,}", body):
            raise ValueError("Credential detected in package selection")
    checksums = {"task": "T09.b", "created_at": now(), "algorithm": "SHA-256",
                 "files": {p.relative_to(root).as_posix(): file_sha(p) for p in sorted(files)}}
    write_json(root / "SHA256SUMS.json", checksums)
    files.append(root / "SHA256SUMS.json")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(args.out, "x", compression=zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(files):
            archive.write(path, "T09b/" + path.relative_to(root).as_posix())
    with zipfile.ZipFile(args.out) as archive:
        if archive.testzip() is not None:
            raise ValueError("Invalid ZIP")
    print(f"Packaged {len(files)} files, {args.out.stat().st_size} bytes; credential exclusion passed")


if __name__ == "__main__":
    main()
