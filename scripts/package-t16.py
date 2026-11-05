"""Package T16 API/integration and its separately supplied T13 dependency."""

import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import zipfile


ROOT = Path(__file__).resolve().parents[1]


def git(*args):
    return subprocess.check_output(["git", "-c", "safe.directory=" + ROOT.as_posix(), *args], cwd=ROOT)


def copy_tree(source, destination):
    shutil.copytree(source, destination, ignore=shutil.ignore_patterns("__pycache__", ".env", ".env.*", "*.pyc"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True)
    parser.add_argument("--bundle", help="Optional local Git bundle, made after commit/tag")
    args = parser.parse_args()
    out = Path(args.out).resolve()
    out.mkdir(parents=True, exist_ok=False)
    package = out / "T16"
    package.mkdir()
    for relative in git("ls-files", "-z").decode().split("\0"):
        if not relative:
            continue
        if Path(relative).name == ".env" or Path(relative).name == "holdout.json":
            raise ValueError("Private runtime data is tracked; stop packaging")
        target = package / "source" / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / relative, target)
    copy_tree(ROOT / "retrieval/data", package / "runtime/retrieval/data")
    copy_tree(ROOT / "retrieval/index", package / "runtime/retrieval/index")
    copy_tree(ROOT / "retrieval/evaluation", package / "runtime/retrieval/evaluation")
    copy_tree(ROOT / "data/rag-runtime", package / "runtime/app")
    for name in ["t16-live-v1", "reader-final-v2", "reader-real-final"]:
        copy_tree(ROOT / "output/verification" / name, package / "evidence" / name)
    copy_tree(ROOT / "docs", package / "docs")
    if args.bundle:
        shutil.copy2(Path(args.bundle), package / "source.bundle")
    instructions = """# T16 — Pipeline và Q&A API

Source trong source/. T13 được cài từ wheel ở source/vendor/, không có source generation trong task này.
T13 source/report/evidence được bàn giao ở branch feat/t13-generation và ZIP T13 riêng.

Để chạy: làm theo source/README.md; chép runtime/retrieval/data/, index/, evaluation/
vào source/retrieval/. Muốn clone bundle: git clone --branch feat/t16-qa-pipeline source.bundle t16.
Tag demo-v0.1 thuộc T16. Key không có trong gói.

docs/T16.md ghi kết quả/giới hạn. evidence/t16-live-v1/ là HTTP thật;
reader-final-v2/ là UI replay từ response thật. reader-real-final/ giữ lượt UI thật
đã qua HCI nhưng dừng ở provider 503 khi hỏi collection. Không tính replay là model sinh lại.
runtime/app/queries/ giữ cả logs thành công và lỗi. SHA256SUMS.json ghi hash file.
"""
    (package / "HUONG-DAN.md").write_text(instructions, encoding="utf-8")
    from rag_generation import load_env
    import os
    env_file = ROOT.parent / "t03-bao/.env"
    if env_file.exists():
        load_env(env_file)
    key = os.getenv("GEMINI_API_KEY", "").encode()
    sums = {}
    for file in sorted(package.rglob("*")):
        if not file.is_file():
            continue
        if file.name == ".env" or file.name == "holdout.json":
            raise ValueError("Private file in package")
        data = file.read_bytes()
        if key and key in data:
            raise ValueError("Credential found in package file: " + file.name)
        sums[file.relative_to(package).as_posix()] = hashlib.sha256(data).hexdigest()
    (package / "SHA256SUMS.json").write_text(json.dumps(sums, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    archive = out / "T16-QA-Pipeline.zip"
    with zipfile.ZipFile(archive, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for file in sorted(package.rglob("*")):
            if file.is_file():
                z.write(file, file.relative_to(out).as_posix())
    with zipfile.ZipFile(archive) as z:
        assert z.testzip() is None
        for relative, digest in sums.items():
            assert hashlib.sha256(z.read("T16/" + relative)).hexdigest() == digest
    print(json.dumps({"archive": str(archive), "files": len(sums), "archive_sha256": hashlib.sha256(archive.read_bytes()).hexdigest(),
                      "size_bytes": archive.stat().st_size, "checksum_verification": "passed", "credential_scan": "passed"}))


if __name__ == "__main__":
    main()
