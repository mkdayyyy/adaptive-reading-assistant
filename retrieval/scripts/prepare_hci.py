"""Freeze the released T04 HCI snapshot and its original PDF."""

import argparse
import hashlib
import json
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from rag_retrieval.core import load_bundle, write_json


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--release-document", type=Path, required=True)
    parser.add_argument("--pdf", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    metadata = json.loads((args.release_document / "source-metadata.json").read_text(encoding="utf-8"))
    document = metadata["document"]
    if document["id"] != "hci-the-human":
        parser.error("Expected the released hci-the-human document")
    if hashlib.sha256(args.pdf.read_bytes()).hexdigest() != document["sha256"]:
        parser.error("PDF hash differs from source metadata")
    args.out.mkdir(parents=True, exist_ok=False)
    for name in ("chunks.json", "source-metadata.json"):
        shutil.copyfile(args.release_document / name, args.out / name)
    shutil.copyfile(args.pdf, args.out / document["file_name"])
    _, chunks = load_bundle(args.out)
    write_json(args.out / "snapshot.json", {"task": "T09.a", "upstream": "T04", "processor_version": "1.1.0",
               "document_id": document["id"], "total_chunks": len(chunks),
               "eligible_chunks": sum(c["retrieval_eligible"] for c in chunks),
               "source_files": {name: hashlib.sha256((args.out / name).read_bytes()).hexdigest()
                                for name in ("chunks.json", "source-metadata.json", document["file_name"])}})
    print(f"Prepared {document['id']}: {len(chunks)} chunks")


if __name__ == "__main__":
    main()
