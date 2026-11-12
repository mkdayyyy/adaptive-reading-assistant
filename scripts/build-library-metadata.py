"""Rebuild data/library/*.source-metadata.json from the bundled course PDFs.

The metadata is what T04 would publish for the preloaded PDFs. Mock mode seeds
it so the reader and quiz can be exercised without the T09 runtime index; RAG
mode ignores it and uses the metadata from the published index instead.

    python scripts/build-library-metadata.py          # rewrite files
    python scripts/build-library-metadata.py --check  # fail if they are stale
"""

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from pdf_processing import process_pdf  # noqa: E402
from pdf_processing.core import to_source_metadata  # noqa: E402

LIBRARY = [
    # document id, PDF, title, subject, original page of PDF page 1
    ("hci-the-human", "the-human.pdf", "HCI · The Human", "HCI", 1),
    ("dsa-elementary-sorts", "dsa-elementary-sorts.pdf", "DSA · Elementary Sorts", "DSA", 19),
]
PROVENANCE = {
    "kind": "licensed_source",
    "author": "Slide môn học do nhóm cung cấp",
    "license": "Chưa xác định; chỉ dùng học tập nội bộ",
    "description": "PDF học phần nạp sẵn cho bài tập lớn; không phải tài liệu do nhóm tự soạn.",
}


def build(document_id, file_name, title, subject, original_start):
    path = ROOT / "data/documents" / file_name
    result = process_pdf(path, document_id=document_id, title=title, original_start=original_start)
    if result.status != "processed":
        raise SystemExit(f"{file_name}: {result.error}")
    metadata = to_source_metadata(result, PROVENANCE)
    metadata["document"].update(subject=subject, size_bytes=path.stat().st_size)
    return json.dumps(metadata, ensure_ascii=False, indent=2) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    check = parser.parse_args().check
    stale = []
    for entry in LIBRARY:
        target = ROOT / "data/library" / f"{entry[0]}.source-metadata.json"
        text = build(*entry)
        if check:
            if not target.is_file() or target.read_text(encoding="utf-8") != text:
                stale.append(target.name)
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8", newline="\n")
            print(f"wrote {target.relative_to(ROOT)}")
    if stale:
        raise SystemExit(f"Stale library metadata: {', '.join(stale)}. Run scripts/build-library-metadata.py")
    if check:
        print("Library metadata is current.")


if __name__ == "__main__":
    main()
