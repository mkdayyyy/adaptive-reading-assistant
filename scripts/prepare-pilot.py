"""Check readiness or build T09 indexes from the committed T19 PDFs with a local key."""
import argparse
import json
import os
from pathlib import Path
import shutil
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from dotenv import load_dotenv
from pdf_processing import process_pdf
from rag_retrieval import GeminiEmbedder, build_index, open_retriever, publish_collection
from rag_retrieval.core import load_bundle, write_json


def prepare(data_dir, index_dir, embedder, progress=None):
    """Reuse immutable PDFs and T04 chunks; interrupted embeddings resume from cache."""
    indexes = []
    for document_id, original_start in (("hci-the-human", 1), ("dsa-elementary-sorts", 19)):
        metadata = json.loads((ROOT / f"data/library/{document_id}.source-metadata.json").read_text(encoding="utf-8"))
        document = metadata["document"]
        pdf = ROOT / "data/documents" / document["file_name"]
        bundle = Path(data_dir) / document_id
        bundle.mkdir(parents=True, exist_ok=True)
        if not (bundle / "chunks.json").exists():
            processed = process_pdf(pdf, document_id=document_id, title=document["title"], original_start=original_start)
            if processed.status != "processed":
                raise ValueError(f"Cannot process {document_id}: {processed.error}")
            if {c["source_id"] for c in processed.chunks} != {s["id"] for s in metadata["sources"]}:
                raise ValueError("T04 chunk identities differ from the T19 library")
            shutil.copyfile(pdf, bundle / document["file_name"])
            write_json(bundle / "source-metadata.json", metadata)
            write_json(bundle / "chunks.json", processed.chunks)
        bundle_document, _ = load_bundle(bundle)
        if bundle_document != document:
            raise ValueError("Existing bundle differs from the committed library; choose a new runtime directory")
        directory = Path(index_dir) / document_id
        build_index(bundle, directory, embedder, progress=progress)
        indexes.append(directory)
    if not (Path(index_dir) / "collection.json").exists():
        publish_collection(indexes, index_dir)
    return open_retriever(index_dir, embedder)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", action="store_true", help="Call Gemini embeddings; uses API quota and records raw logs")
    parser.add_argument("--env-file", type=Path, default=ROOT / ".env")
    args = parser.parse_args()
    load_dotenv(args.env_file)
    key = os.getenv("GEMINI_API_KEY", "").strip()
    has_key = bool(key and key != "YOUR_KEY_HERE")
    data_dir = Path(os.getenv("RAG_DATA_DIR", ROOT / "retrieval/data"))
    index_dir = Path(os.getenv("RAG_INDEX_DIR", ROOT / "retrieval/index/hci-dsa-v1"))
    if args.build:
        if not has_key:
            raise SystemExit("GEMINI_API_KEY is missing. Set it locally in .env; do not paste the key into chat.")
        embedder = GeminiEmbedder(audit_dir=ROOT / "data/rag-runtime/prepare-embedding")
        prepare(data_dir, index_dir, embedder, progress=lambda *items: print(*items, flush=True))
    problems = []
    if not has_key:
        problems.append("GEMINI_API_KEY is missing")
    try:
        from backend.pipeline import Pipeline
        from rag_generation import GenerationConfig
        pipeline = Pipeline(index_dir, data_dir, ROOT / "data/rag-runtime", GenerationConfig.model_validate_json(
            Path(os.getenv("RAG_GENERATION_CONFIG", ROOT / "config/generation-m1.json")).read_text(encoding="utf-8")))
        documents = list(pipeline.indexes)
    except (ValueError, OSError, KeyError) as exc:
        documents = []
        problems.append(f"T09 runtime unavailable: {type(exc).__name__}; run this script with --build or install the handoff ZIP")
    bank = json.loads((ROOT / "data/quiz-bank.json").read_text(encoding="utf-8"))
    report = {"ready_for_live_smoke": not problems, "documents": documents, "problems": problems,
              "quiz_bank_status": bank.get("status"), "note": "Passing readiness does not replace a real AI/browser acceptance run."}
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
