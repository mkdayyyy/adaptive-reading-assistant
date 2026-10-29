"""Run one predetermined dev retrieval case and record source evidence."""

import argparse
import re
import sys
import unicodedata
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from rag_retrieval.core import GeminiEmbedder, Retriever, file_sha, load_env, now, read_json, write_json


def normalized_text(text):
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", text)).strip().casefold()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dev-file", type=Path, required=True)
    parser.add_argument("--case-id", default="DEV-01")
    parser.add_argument("--index", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--env-file", type=Path)
    args = parser.parse_args()
    if args.dev_file.name != "dev.json":
        parser.error("Expected dev.json")
    if args.out.exists():
        parser.error("Output already exists; select a new directory")
    dev = read_json(args.dev_file)
    if dev["split"] != "dev":
        parser.error("Only the dev split is allowed")
    question = next(q for q in dev["questions"] if q["id"] == args.case_id)
    if question["evidence_label"] != "sufficient":
        parser.error("Select a sufficient-evidence dev question")
    if args.env_file:
        load_env(args.env_file)
    embedder = GeminiEmbedder(audit_dir=args.out / "requests")
    retriever = Retriever(args.index, embedder)
    # Reference answer/quotes are used only below, after retrieval has completed.
    results = retriever.retrieve(question["question"], question["document_id"], top_k=5)
    write_json(args.out / "response.json", {"question": question["question"], "document_id": question["document_id"], "results": results})
    quote_checks = []
    for reference in question["reference_sources"]:
        for quote in reference["quotes"]:
            matching = []
            for hit in results:
                for source in [hit, *hit["context_sources"]]:
                    if (source["document_id"], source["page_number"]) == (reference["document_id"], reference["page_number"]) and normalized_text(quote) in normalized_text(source["text"]):
                        matching.append({"rank": hit["rank"], "retrieved_source_id": hit["source_id"], "evidence_source_id": source["source_id"],
                                         "evidence_role": "independent_hit" if source is hit else "context_only"})
            quote_checks.append({"reference_source_id": reference["source_id"], "page_number": reference["page_number"], "quote": quote,
                                 "matches": matching})
    report = {"task": "T09.a", "created_at": now(), "case_id": question["id"], "dataset_version": dev["dataset_version"],
              "dev_sha256": file_sha(args.dev_file), "index_config_sha256": file_sha(args.index / "config.json"),
              "question": question["question"], "document_id": question["document_id"], "top_k": 5,
              "retrieval_scope": "selected_document", "network_calls": embedder.calls, "cache_hits": embedder.cache_hits,
              "reference_mapping": "document_id + page_number + normalized quote; legacy page IDs are not compared to chunk IDs",
              "quote_checks": quote_checks, "all_reference_quotes_found": bool(quote_checks) and all(c["matches"] for c in quote_checks),
              "independent_hit_at_5": any(m["evidence_role"] == "independent_hit" for c in quote_checks for m in c["matches"]),
              "evaluation_scope": "one smoke question, not the 16-question dev evaluation",
              "generation_called": False, "holdout_read": False}
    write_json(args.out / "review.json", report)
    print(f"{question['id']}: independent hit@5={report['independent_hit_at_5']}; all quotes found={report['all_reference_quotes_found']}")
    for result in results:
        print(f"  {result['rank']}: page {result['page_number']}, score {result['score']:.6f}, {result['source_id']}")


if __name__ == "__main__":
    main()
