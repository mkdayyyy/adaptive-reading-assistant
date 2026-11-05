"""Package the source, frozen inputs, real index and evidence with checksums."""

import argparse
import hashlib
import os
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from rag_retrieval.core import load_env, now, read_json, write_json


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--env-file", type=Path, help="Optional existing key file for exact credential exclusion scan; never packaged")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    if args.out.exists():
        parser.error("Archive already exists; choose a new path")
    if args.env_file:
        load_env(args.env_file)
    if read_json(root / "evaluation/verification.json")["status"] != "passed" or read_json(root / "evaluation/unit-tests.json")["status"] != "passed":
        parser.error("Release checks must pass before packaging")
    names = ["README.md", "BAO-CAO-T09A.md", "pyproject.toml", ".gitignore", ".env.example"]
    files = [root / name for name in names]
    for name in ["rag_retrieval", "scripts", "tests", "config", "reports", "data", "index", "evaluation"]:
        files.extend(p for p in (root / name).rglob("*") if p.is_file() and "__pycache__" not in p.parts and p.suffix != ".pyc")
    key = os.environ.get("GEMINI_API_KEY", "")
    for path in files:
        if path.name == ".env" or (path.name.startswith(".env.") and path.name != ".env.example") or "holdout" in path.name.casefold():
            raise ValueError("Private/out-of-scope file in package selection")
        if key and key != "YOUR_KEY_HERE" and key.encode() in path.read_bytes():
            raise ValueError(f"Credential found in package file: {path.relative_to(root)}")
    manifest = {"task": "T09.a", "created_at": now(), "algorithm": "SHA-256",
                "files": {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(files)}}
    write_json(root / "SHA256SUMS.json", manifest)
    files.append(root / "SHA256SUMS.json")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(args.out, "x", compression=zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(files):
            archive.write(path, "T09a/" + path.relative_to(root).as_posix())
    with zipfile.ZipFile(args.out) as archive:
        if archive.testzip() is not None:
            raise ValueError("Archive integrity check failed")
    print(f"Packaged {len(files)} files, {args.out.stat().st_size} bytes; credential exclusion scan passed")


if __name__ == "__main__":
    main()
