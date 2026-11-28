"""Install the exact frozen T09 runtime from the checked-in T30 archive."""
import hashlib
import json
from pathlib import Path
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[1]
spec = json.loads((ROOT / "config/research-runtime-archive.json").read_text(encoding="utf-8"))
archive = ROOT / spec["path"]
if hashlib.sha256(archive.read_bytes()).hexdigest() != spec["sha256"]:
    raise SystemExit("Runtime archive checksum mismatch")
manifest = json.loads((ROOT / "config/research-manifest.json").read_text(encoding="utf-8"))
expected = manifest["runtime_files"]
with zipfile.ZipFile(archive) as bundle:
    if set(bundle.namelist()) != set(expected) or len(bundle.namelist()) != len(expected):
        raise SystemExit("Runtime archive entries differ from the frozen manifest")
    planned = []
    for name in bundle.namelist():
        target = (ROOT / name).resolve()
        allowed = (ROOT / "retrieval/data").resolve(), (ROOT / "retrieval/index/hci-dsa-v1").resolve()
        if not any(target.is_relative_to(directory) for directory in allowed):
            raise SystemExit("Runtime path escaped its target directory")
        content = bundle.read(name)
        if hashlib.sha256(content).hexdigest() != expected[name]:
            raise SystemExit("Runtime entry checksum mismatch: " + name)
        if target.exists() and target.read_bytes() != content:
            raise SystemExit("Different runtime already exists; use a fresh checkout: " + name)
        planned.append((target, content))
    for target, content in planned:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
print(f"Installed {len(planned)} frozen runtime files; no embedding API calls.")
