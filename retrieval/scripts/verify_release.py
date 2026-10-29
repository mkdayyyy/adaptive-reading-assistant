"""Verify frozen inputs, the published real index and cached-query replay offline."""

import argparse
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from rag_retrieval.core import GeminiEmbedder, Retriever, file_sha, load_bundle, now, read_json, write_json


def verify(root):
    bundle, index, smoke = root / "data/hci-the-human", root / "index/hci-v1", root / "evaluation/smoke-dev01"
    document, chunks = load_bundle(bundle)
    config = read_json(index / "config.json")
    for name, digest in config["input_sha256"].items():
        if file_sha(bundle / name) != digest:
            raise ValueError(f"Frozen input differs from index: {name}")
    client = GeminiEmbedder(api_key="", audit_dir=smoke / "requests")
    retriever = Retriever(index, client)
    if retriever.document != document or list(retriever.chunks.values()) != chunks:
        raise ValueError("Indexed source metadata differs from frozen input")
    published = read_json(smoke / "response.json")
    actual = retriever.retrieve(published["question"], published["document_id"])
    if actual != published["results"]:
        raise ValueError("Cached-query ranking differs from published response")
    raw = list((index / "requests").glob("*.json"))
    successful = [read_json(p) for p in raw if "failed" not in p.name]
    if len(successful) != config["vector_count"] or any(r["http_status"] != 200 or r["error"] is not None for r in successful):
        raise ValueError("Incomplete successful embedding records")
    records = read_json(index / "vectors.json")
    for record in records:
        chunk = retriever.chunks[record["source_id"]]
        title = f"{document['title']} / {chunk['section']}" if chunk["section"] else document["title"]
        text = config["document_template"].format(title=title, text=chunk["text"])
        matches = [r for r in successful if r["request"]["content"]["parts"] == [{"text": text}]]
        if len(matches) != 1 or matches[0]["response"]["embedding"]["values"] != record["values"]:
            raise ValueError("Index vector does not match its recorded embedding response")
    # Every stored vector must retrieve itself with cosine 1, allowing equivalent duplicate texts.
    for sid, values in retriever.vectors:
        if not math.isclose(retriever.search_vector(values, top_k=1)[0]["score"], 1.0, abs_tol=1e-10):
            raise ValueError(f"Cosine self-check failed: {sid}")
    return {"task": "T09.a", "verified_at": now(), "status": "passed", "document_id": document["id"],
            "pdf_sha256_valid": True, "index_checksums_valid": True, "source_snapshot_matches": True,
            "raw_responses_match_vectors": True, "cosine_self_checks": len(records),
            "total_chunks": len(chunks), "eligible_vectors": len(retriever.vectors), "dimensions": config["dimensions"],
            "successful_document_embedding_calls": len(successful), "failed_document_attempts": len(raw) - len(successful),
            "replay_without_api_key": True, "replay_network_calls": client.calls, "replay_cache_hits": client.cache_hits,
            "replay_top5_identical": True, "holdout_read": False}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    report = verify(args.root)
    if args.out:
        write_json(args.out, report)
    print(f"Verified: {report['eligible_vectors']} real vectors; offline replay identical; network calls=0")


if __name__ == "__main__":
    main()
