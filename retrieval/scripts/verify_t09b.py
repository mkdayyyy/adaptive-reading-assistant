"""Verify collection provenance and replay all dev results without credentials/network."""

import argparse
import hashlib
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from rag_retrieval import CollectionRetriever, GeminiEmbedder
from rag_retrieval.core import file_sha, load_bundle, now, read_json, write_json
from rag_retrieval.evaluation import map_question, score_results


def verify(root):
    directory = root / "index/hci-dsa-v1"
    evaluation = root / "evaluation/t09b-dev-v1"
    client = GeminiEmbedder(api_key="", audit_dir=evaluation / "requests")
    collection = CollectionRetriever(directory, client)
    plan = read_json(evaluation / "plan.json")
    report = read_json(evaluation / "retrieval-dev.json")
    if file_sha(evaluation / "plan.json") != report["plan_sha256"] or file_sha(directory / "collection.json") != plan["collection_sha256"]:
        raise ValueError("Evaluation/collection hashes do not match")
    chunks, checked, attempts = [], 0, 0
    for doc_id, index in collection.indexes.items():
        bundle = root / "data" / doc_id
        document, input_chunks = load_bundle(bundle)
        if list(index.chunks.values()) != input_chunks or index.document != document:
            raise ValueError("Indexed snapshot differs from input")
        for name, digest in index.config["input_sha256"].items():
            if file_sha(bundle / name) != digest:
                raise ValueError("Frozen input checksum mismatch")
        chunks.extend(input_chunks)
        records = read_json(index.index_dir / "vectors.json")
        cache = GeminiEmbedder(api_key="", audit_dir=index.index_dir / "requests")
        for record in records:
            chunk = index.chunks[record["source_id"]]
            title = f"{document['title']} / {chunk['section']}" if chunk["section"] else document["title"]
            text = index.config["document_template"].format(title=title, text=chunk["text"])
            if hashlib.sha256(text.encode()).hexdigest() != record["embedding_text_sha256"] or cache.embed(text) != record["values"]:
                raise ValueError("Vector does not match its original successful provider response")
            checked += 1
        attempts += len(list((index.index_dir / "requests").glob("*-failed-*.json")))
        if cache.calls != 0:
            raise ValueError("Verification made an unexpected API call")
    if len(plan["cases"]) != 16 or len(report["cases"]) != 16:
        raise ValueError("Expected all 16 sufficient dev questions")
    for gold, case in zip(plan["cases"], report["cases"]):
        if gold["case_id"] != case["case_id"] or case != read_json(evaluation / "cases" / f"{gold['case_id']}.json"):
            raise ValueError("Case order/content mismatch")
        question = {"id": gold["case_id"], "subject": gold["subject"], "document_id": gold["document_id"], "question": gold["question"], "reference_sources": []}
        for requirement in gold["requirements"]:
            question["reference_sources"].append({"source_id": requirement["reference_source_id"], "document_id": requirement["document_id"],
                                                  "page_number": requirement["page_number"], "quotes": [requirement["quote"]]})
        if map_question(question, chunks) != gold:
            raise ValueError("Frozen relevance mapping differs from source text")
        selected = collection.retrieve(gold["question"], gold["document_id"])
        global_hits = collection.retrieve(gold["question"])
        for scope, results in [("selected_document", selected), ("all_documents", global_hits)]:
            if case[scope]["results"] != results or any(case[scope][key] != value for key, value in score_results(gold, results).items()):
                raise ValueError("Replay/scoring mismatch: " + gold["case_id"])
    for scope in ["selected_document", "all_documents"]:
        cases = report["cases"]
        hits = sum(c[scope]["hit_at_5"] for c in cases)
        complete = sum(c[scope]["all_evidence_at_5"] for c in cases)
        expected = {"hits": hits, "questions": 16, "hit_at_5": hits/16, "all_evidence_cases": complete}
        if report[scope] != expected:
            raise ValueError("Summary totals mismatch")
    return {"task": "T09.b", "verified_at": now(), "status": "passed", "documents": len(collection.indexes),
            "chunks": len(chunks), "vectors_verified_against_raw_responses": checked, "failed_document_attempts": attempts,
            "dev_cases_replayed": 16, "scopes_verified": ["selected_document", "all_documents"],
            "source_mapping_verified": True, "query_cache_hits": client.cache_hits, "network_calls": client.calls,
            "pdf_hashes_valid": True, "index_hashes_valid": True, "holdout_read": False,
            "selected_document": report["selected_document"], "all_documents": report["all_documents"]}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    report = verify(args.root)
    if args.out:
        write_json(args.out, report)
    print(f"Verified {report['vectors_verified_against_raw_responses']} real vectors and 16 cases in two scopes; network calls={report['network_calls']}")


if __name__ == "__main__":
    main()
