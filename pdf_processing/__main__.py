"""python -m pdf_processing --manifest path/to/source-manifest.json --out new-directory"""
import argparse
import json
import sys
from pathlib import Path

from .core import ChunkConfig, process_pdf, to_source_metadata


def dump(path, value):
    with path.open("x", encoding="utf-8") as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2, allow_nan=False)
        stream.write("\n")


def export_result(result, directory, provenance=None):
    """Exclusive output directory avoids confusing an old success with a failure."""
    directory.mkdir(parents=True, exist_ok=False)
    metadata = to_source_metadata(result, provenance) if result.status == "processed" and provenance else None
    dump(directory / "processing.json", result.to_dict())
    dump(directory / "chunks.json", result.chunks)
    dump(directory / "source-metadata.json", metadata)


def manifest_provenance(document):
    rights = document.get("usage_rights", {})
    if rights.get("status") != "confirmed_by_user_for_project_use" and not rights.get("license"):
        return None
    names = document.get("provenance", {}).get("authors_or_credits_as_shown", [])
    return {"kind": "licensed_source", "author": "; ".join(names) or "Not specified in supplied manifest",
            "license": rights.get("license") or "Project use confirmed; no named license supplied",
            "description": "Selected teaching material. Usage basis and page selection are recorded in the input source manifest."}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--manifest", type=Path)
    source.add_argument("--pdf", type=Path)
    parser.add_argument("--out", type=Path, required=True, help="New output directory; never overwrite an existing run.")
    parser.add_argument("--document-id")
    parser.add_argument("--title")
    parser.add_argument("--original-start", type=int, default=1)
    parser.add_argument("--max-chars", type=int, default=1000)
    parser.add_argument("--overlap-lines", type=int, default=1)
    parser.add_argument("--provenance", type=Path, help="JSON object with kind/author/license/description for --pdf.")
    args = parser.parse_args(argv)
    config = ChunkConfig(max_chars=args.max_chars, overlap_lines=args.overlap_lines)
    if args.out.exists():
        parser.error("Output path already exists; choose a new directory.")
    if args.original_start < 1:
        parser.error("--original-start must be positive.")
    if args.manifest:
        if args.document_id or args.title or args.provenance or args.original_start != 1:
            parser.error("Per-document flags are only for --pdf; manifest supplies these fields.")
        manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
        documents = manifest["documents"]
        ids = [d["document_id"] for d in documents]
        if len(set(ids)) != len(ids):
            parser.error("Manifest contains duplicate document IDs.")
        # Check IDs before using them as output paths.
        import re
        if any(not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,99}", x) or x in {".", ".."} for x in ids):
            parser.error("Unsafe document ID in manifest.")
        args.out.mkdir(parents=True)
        summary = []
        for doc in documents:
            result = process_pdf(args.manifest.parent / doc["file_path"], document_id=doc["document_id"],
                                 title=doc["title"], config=config, page_mapping=doc["selection"]["page_mapping"],
                                 expected_sha256=doc["sha256"])
            export_result(result, args.out / doc["document_id"], manifest_provenance(doc))
            item = {"document_id": doc["document_id"], "status": result.status,
                    "pages": len(result.pages), "chunks": len(result.chunks), "error": result.error}
            summary.append(item)
            print(json.dumps(item, ensure_ascii=False), flush=True)
        dump(args.out / "summary.json", {"documents": summary, "no_ocr": True, "embedding_index_created": False})
        return 0 if all(x["status"] == "processed" for x in summary) else 2
    provenance = json.loads(args.provenance.read_text(encoding="utf-8")) if args.provenance else None
    result = process_pdf(args.pdf, document_id=args.document_id, title=args.title, config=config,
                         original_start=args.original_start)
    export_result(result, args.out, provenance)
    print(json.dumps({"status": result.status, "pages": len(result.pages), "chunks": len(result.chunks),
                      "error": result.error, "output": str(args.out)}, ensure_ascii=False))
    return 0 if result.status == "processed" else 2


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    try:
        raise SystemExit(main())
    except (ValueError, OSError, KeyError) as exc:
        print(str(exc), file=sys.stderr)
        raise SystemExit(1)
