"""Package the T13 module and its generation evidence, independently of T16."""

import argparse
import hashlib
import json
from pathlib import Path
import shutil
import zipfile

GENERATION = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True)
    parser.add_argument("--bundle")
    args = parser.parse_args()
    out = Path(args.out).resolve()
    out.mkdir(parents=True, exist_ok=False)
    package = out / "T13"
    package.mkdir()
    shutil.copytree(GENERATION, package / "source/generation", ignore=shutil.ignore_patterns(
        "evaluation", "runtime", "dist", "build", "*.egg-info", "__pycache__", ".venv", ".env", "*.pyc"))
    shutil.copytree(GENERATION / "dist", package / "dist")
    shutil.copytree(GENERATION / "evaluation/t13-dev-v3", package / "evidence/t13-dev-v3")
    if args.bundle:
        shutil.copy2(args.bundle, package / "source.bundle")
    (package / "HUONG-DAN.md").write_text("""# T13 — Generation M1

Source trong source/generation/. Cài bằng python -m pip install ./source/generation
hoặc cài wheel trong dist/. T13 nhận context/source catalog từ T09; chưa cần API T16.

README, callable và schema nằm trong source/generation/. Báo cáo T13 ở reports/.
evidence/t13-dev-v3/ có raw requests/responses và verification của 25 ca.

Để chạy verify_run.py cần runtime/index từ gói T09.b. Gói T13 này không chép lại PDF/vector.
Source.bundle có thể clone bằng git clone --branch feat/t13-generation source.bundle t13.

Wheel trong dist/ là dependency bàn giao cho T16. T16 có branch, báo cáo và ZIP riêng.
Đặt GEMINI_API_KEY bằng môi trường hoặc file .env của bạn; key không có trong gói.
SHA256SUMS.json ghi hash các file trừ chính file hash.
""", encoding="utf-8")
    sums = {}
    for p in sorted(package.rglob("*")):
        if p.is_file():
            if p.name in (".env", "holdout.json"):
                raise ValueError("Private file in T13 package")
            sums[p.relative_to(package).as_posix()] = hashlib.sha256(p.read_bytes()).hexdigest()
    (package / "SHA256SUMS.json").write_text(json.dumps(sums, indent=2) + "\n", encoding="utf-8")
    archive = out / "T13-RAG-Generation.zip"
    with zipfile.ZipFile(archive, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for p in sorted(package.rglob("*")):
            if p.is_file():
                z.write(p, p.relative_to(out).as_posix())
    with zipfile.ZipFile(archive) as z:
        assert z.testzip() is None
        for relative, digest in sums.items():
            assert hashlib.sha256(z.read("T13/" + relative)).hexdigest() == digest
    print(json.dumps({"task": "T13", "archive": str(archive), "files": len(sums), "verified": True}))


if __name__ == "__main__":
    main()
