"""Freeze a dev evaluation plan, then run/resume all 16 sufficient-evidence cases."""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from rag_retrieval import CollectionRetriever, GeminiEmbedder, load_env
from rag_retrieval.core import file_sha, load_bundle, now, read_json, value_sha, write_json
from rag_retrieval.evaluation import map_question, score_results


def prepare(dev_file, collection_dir, bundles, out):
    dev = read_json(dev_file)
    if dev_file.name != "dev.json" or dev.get("split") != "dev":
        raise ValueError("Only dev.json with split=dev is accepted")
    questions = [q for q in dev["questions"] if q["evidence_label"] == "sufficient"]
    if len(questions) != 16 or sum(q["subject"] == "HCI" for q in questions) != 13 or sum(q["subject"] == "DSA" for q in questions) != 3:
        raise ValueError("Expected exactly 13 HCI + 3 DSA sufficient-evidence questions")
    collection = CollectionRetriever(collection_dir, GeminiEmbedder(api_key=""))
    chunks = []
    for bundle in bundles:
        document, local_chunks = load_bundle(bundle)
        if list(collection.indexes[document["id"]].chunks.values()) != local_chunks:
            raise ValueError("Evaluation snapshot differs from index")
        chunks.extend(local_chunks)
    if len(chunks) != collection.manifest["chunk_count"]:
        raise ValueError("All collection bundles must be supplied exactly once")
    gold = [map_question(q, chunks) for q in questions]
    if not all(g["all_quotes_mapped"] for g in gold):
        raise ValueError("Some reference quotes cannot be mapped; review before evaluation")
    plan = {"task": "T09.b", "created_at": now(), "dev_sha256": file_sha(dev_file), "dataset_version": dev["dataset_version"],
            "collection_sha256": file_sha(collection_dir / "collection.json"), "top_k": 5, "cases": gold,
            "primary_scope": "selected_document", "secondary_scope": "all_documents",
            "hit_definition": "At least one independent top-5 chunk contains part or all of a reference quote mapped on the correct document/page; context-only hits do not count",
            "coverage_definition": "All reference quote token spans are present across top-5 chunks plus their linked context sources",
            "normalization": "NFKC + casefold + Unicode word tokens; exact contiguous sequence on the reference page, may span adjacent chunks",
            "target_hits": 14, "case_count": 16, "holdout_read": False, "tuning_rounds": 0}
    if out.exists():
        raise FileExistsError("Evaluation already prepared; run/resume it or choose a new output")
    write_json(out / "plan.json", plan)
    print(f"Frozen 16 cases; {sum(bool(g['relevant_independent_source_ids']) for g in gold)}/16 have independently retrievable reference chunks")


def run(collection_dir, out):
    plan = read_json(out / "plan.json")
    if file_sha(collection_dir / "collection.json") != plan["collection_sha256"]:
        raise ValueError("Collection differs from the frozen plan")
    client = GeminiEmbedder(audit_dir=out / "requests")
    collection = CollectionRetriever(collection_dir, client)
    cases = []
    for gold in plan["cases"]:
        path = out / "cases" / f"{gold['case_id']}.json"
        if path.exists():
            case = read_json(path)
            if case.get("plan_sha256") != file_sha(out / "plan.json"):
                raise ValueError("Existing case has a different plan")
        else:
            calls_before = client.calls
            selected = collection.retrieve(gold["question"], gold["document_id"], top_k=5)
            template = next(iter(collection.indexes.values())).config["query_template"]
            vector = client.embed(template.format(question=gold["question"].strip()))  # exact request cache, no extra network call
            all_ranked = collection.search_vector(vector, document_id=gold["document_id"], top_k=50)
            global_results = collection.search_vector(vector, top_k=5)
            primary, secondary = score_results(gold, selected), score_results(gold, global_results)
            relevant_ranks = [{"source_id": hit["source_id"], "rank": hit["rank"], "score": hit["score"]}
                              for hit in all_ranked if hit["source_id"] in gold["relevant_independent_source_ids"]]
            reasons = []
            if not gold["relevant_independent_source_ids"]:
                reasons.append("reference_chunks_excluded_by_T04_eligibility")
            elif not primary["hit_at_5"]:
                reasons.append("reference_chunks_rank_below_5")
            if primary["hit_at_5"] and not primary["all_evidence_at_5"]:
                reasons.append("partial_evidence_in_top5")
            if primary["first_relevant_rank"] and primary["first_relevant_rank"] > 1:
                reasons.append("relevant_evidence_not_ranked_first")
            if primary["hit_at_5"] and not secondary["hit_at_5"]:
                reasons.append("cross_document_competition")
            case = {"case_id": gold["case_id"], "subject": gold["subject"], "document_id": gold["document_id"], "question": gold["question"],
                    "created_at": now(), "plan_sha256": file_sha(out / "plan.json"), "network_calls": client.calls - calls_before,
                    "selected_document": {"results": selected, **primary}, "all_documents": {"results": global_results, **secondary},
                    "reference_ranks_in_selected_document": relevant_ranks, "failure_labels": reasons}
            write_json(path, case)
        cases.append(case)
        print(f"{case['case_id']}: hit={case['selected_document']['hit_at_5']}, complete={case['selected_document']['all_evidence_at_5']}, rank={case['selected_document']['first_relevant_rank']}", flush=True)
    def summary(items, scope):
        hits = sum(c[scope]["hit_at_5"] for c in items)
        return {"hits": hits, "questions": len(items), "hit_at_5": hits / len(items),
                "all_evidence_cases": sum(c[scope]["all_evidence_at_5"] for c in items)}
    report = {"task": "T09.b", "completed_at": now(), "plan_sha256": file_sha(out / "plan.json"),
              "dataset_version": plan["dataset_version"], "dev_sha256": plan["dev_sha256"], "collection_sha256": plan["collection_sha256"],
              "primary_scope": plan["primary_scope"], "metric_definition": plan["hit_definition"], "coverage_definition": plan["coverage_definition"],
              "selected_document": summary(cases, "selected_document"), "all_documents": summary(cases, "all_documents"),
              "by_subject": {s: summary([c for c in cases if c["subject"] == s], "selected_document") for s in ("HCI", "DSA")},
              "target_hits": 14, "target_met": sum(c["selected_document"]["hit_at_5"] for c in cases) >= 14,
              "network_calls_recorded": sum(c["network_calls"] for c in cases), "holdout_read": False, "tuning_rounds": 0,
              "cases": cases}
    write_json(out / "retrieval-dev.json", report)
    print(f"COMPLETE: {report['selected_document']['hits']}/16 Hit@5; full evidence {report['selected_document']['all_evidence_cases']}/16")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["prepare", "run"])
    parser.add_argument("--collection", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--dev-file", type=Path)
    parser.add_argument("--bundle", action="append", type=Path, default=[])
    parser.add_argument("--env-file", type=Path)
    args = parser.parse_args()
    if args.action == "prepare":
        if not args.dev_file or not args.bundle:
            parser.error("prepare requires --dev-file and --bundle")
        prepare(args.dev_file, args.collection, args.bundle, args.out)
    else:
        if args.env_file:
            load_env(args.env_file)
        run(args.collection, args.out)


if __name__ == "__main__":
    main()
