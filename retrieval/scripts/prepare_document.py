"""Copy a released T04 document with its unchanged PDF and verify identities."""

import argparse
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from rag_retrieval.core import file_sha, load_bundle, read_json, write_json


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--release-document", type=Path, required=True)
    parser.add_argument("--pdf", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    document = read_json(args.release_document / "source-metadata.json")["document"]
    if Path(document["file_name"]).name != document["file_name"] or file_sha(args.pdf) != document["sha256"]:
        parser.error("Invalid PDF basename or hash mismatch")
    args.out.mkdir(parents=True, exist_ok=False)
    for name in ("chunks.json", "source-metadata.json"):
        shutil.copyfile(args.release_document / name, args.out / name)
    shutil.copyfile(args.pdf, args.out / document["file_name"])
    _, chunks = load_bundle(args.out)
    write_json(args.out / "snapshot.json", {"task": "T09.b", "upstream": "T04", "processor_version": "1.1.0",
               "document_id": document["id"], "total_chunks": len(chunks),
               "eligible_chunks": sum(c["retrieval_eligible"] for c in chunks),
               "source_files": {name: file_sha(args.out / name) for name in ("chunks.json", "source-metadata.json", document["file_name"])}})
    print(f"Prepared {document['id']}: {len(chunks)} chunks")


if __name__ == "__main__":
    main()
