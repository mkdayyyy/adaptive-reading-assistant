"""Prepare a fixed dev plan, then run M1 without sending gold labels to Gemini."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

GENERATION = Path(__file__).resolve().parents[1]
REPOSITORY = GENERATION.parent
sys.path[:0] = [str(GENERATION), str(REPOSITORY / "retrieval")]

from rag_generation import GenerationConfig, GenerationError, RAGGenerator, SourceCatalog, load_env
from rag_generation.core import now, value_sha, write_json
from rag_retrieval import GeminiEmbedder, open_retriever


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def code_hashes():
    files = [*sorted((GENERATION / "rag_generation").rglob("*.py")),
             *sorted((GENERATION / "rag_generation/prompts").glob("*.txt")), Path(__file__)]
    return {p.relative_to(GENERATION).as_posix(): sha(p) for p in files}


def prepare(args):
    out = Path(args.out)
    if out.exists():
        raise ValueError("Use a new output directory")
    dev = read(args.dev_file)
    if dev.get("split") != "dev" or len(dev["questions"]) != 20:
        raise ValueError("Expected the 20-question T02 dev split")
    config = GenerationConfig.model_validate(read(args.config))
    retriever = open_retriever(args.index, GeminiEmbedder(api_key=""))
    catalog = SourceCatalog.from_retriever(retriever)
    cached = Path(args.t09_cases)
    cases, gold = [], {}
    for question in dev["questions"]:
        qid = question["id"]
        if not qid.startswith("DEV-"):
            raise ValueError("Only DEV questions are allowed")
        case = {"case_id": qid, "question": question["question"], "document_id": question["document_id"],
                "kind": "dev", "selected_source_id": None, "selected_text": None}
        path = cached / f"{qid}.json"
        if path.exists():
            record = read(path)
            if record["question"] != question["question"] or record["document_id"] != question["document_id"]:
                raise ValueError("Cached query differs from dev question")
            case.update(hits=record["selected_document"]["results"], retrieval_origin="T09.b cached real retrieval",
                        retrieval_record_sha256=sha(path))
        else:
            case.update(hits=None, retrieval_origin="fresh T09 query during run")
        cases.append(case)
        gold[qid] = {k: question[k] for k in ("evidence_label", "expected_status", "required_points", "reference_sources", "reference_answer", "forbidden_conclusions")}
    for base_id, page in [("DEV-03", 9), ("DEV-18", 9)]:
        base = next(c for c in cases if c["case_id"] == base_id)
        source = next(s for s in catalog.sources.values() if s.document_id == base["document_id"] and s.page_number == page and len(s.text) > 100)
        selection = {**base, "case_id": base_id + "-SELECTED", "kind": "selected_text",
                     "selected_source_id": source.source_id, "selected_text": source.text,
                     "retrieval_origin": "T09.b cached retrieval plus catalog selection"}
        cases.append(selection)
        gold[selection["case_id"]] = gold[base_id]
    base = cases[0]
    collection_record = read(cached / "DEV-01.json")
    cases.append({**base, "case_id": "DEV-01-COLLECTION", "kind": "collection", "document_id": None,
                  "hits": collection_record["all_documents"]["results"], "retrieval_origin": "T09.b cached collection retrieval"})
    gold["DEV-01-COLLECTION"] = gold["DEV-01"]
    cases.append({"case_id": "EMPTY-CONTEXT", "kind": "empty_context", "question": "Tài liệu mô tả tri giác thị giác thế nào?",
                  "document_id": "hci-the-human", "selected_source_id": None, "selected_text": None,
                  "hits": [], "retrieval_origin": "deliberately empty context; no model call"})
    gold["EMPTY-CONTEXT"] = {"expected_status": "insufficient_evidence"}
    # An extra typed question exercises retrieval + generation without a cached query.
    cases.append({"case_id": "FRESH-QUERY", "kind": "fresh_query", "question": "Theo tài liệu, recognition có ít phức tạp hơn recall không?",
                  "document_id": "hci-the-human", "selected_source_id": None, "selected_text": None,
                  "hits": None, "retrieval_origin": "fresh T09 query during run"})
    gold["FRESH-QUERY"] = {"expected_status": "answered"}
    plan = {"created_at": now(), "split": "dev", "dev_sha256": sha(args.dev_file), "code_sha256": code_hashes(),
            "config": config.model_dump(), "catalog_sha256": value_sha([s.model_dump() for s in catalog.sources.values()]),
            "case_count": len(cases), "cases": cases, "holdout_read": False,
            "note": "Gold stays in gold-local-only.json; never supplied to generation."}
    out.mkdir(parents=True)
    write_json(out / "plan.json", plan)
    write_json(out / "gold-local-only.json", gold)
    print(json.dumps({"prepared": len(cases), "out": str(out), "network_calls": 0}))


def run(args):
    out = Path(args.out)
    plan = read(out / "plan.json")
    if plan["code_sha256"] != code_hashes():
        raise ValueError("Code/prompt changed after plan preparation; start a new run")
    if args.env_file:
        load_env(args.env_file)
    config = GenerationConfig.model_validate(plan["config"])
    embedder = GeminiEmbedder(audit_dir=out / "embedding", max_retries=0)
    retriever = open_retriever(args.index, embedder)
    catalog = SourceCatalog.from_retriever(retriever)
    if value_sha([s.model_dump() for s in catalog.sources.values()]) != plan["catalog_sha256"]:
        raise ValueError("Source catalog changed after plan preparation")
    generator = RAGGenerator(config, catalog, audit_root=out / "raw")
    wanted = set(args.case_id or [c["case_id"] for c in plan["cases"]])
    if not wanted <= {c["case_id"] for c in plan["cases"]}:
        raise ValueError("Unknown case ID")
    for case in plan["cases"]:
        cid = case["case_id"]
        if cid not in wanted or (out / "cases" / f"{cid}.json").exists():
            continue
        record = {"case_id": cid, "kind": case["kind"], "question": case["question"],
                  "document_id": case["document_id"], "plan_sha256": sha(out / "plan.json"),
                  "retrieval_origin": case["retrieval_origin"], "started_at": now()}
        before = embedder.calls
        try:
            hits = case["hits"]
            if hits is None:
                hits = retriever.retrieve(case["question"], document_id=case["document_id"], top_k=5)
            record["retrieval_hits"] = hits
            result = generator.generate(case["question"], hits, document_id=case["document_id"],
                         selected_source_id=case["selected_source_id"], selected_text=case["selected_text"])
            record.update(result=result.model_dump(), structurally_valid=True)
        except GenerationError as exc:
            record.update(structurally_valid=False, error={"code": exc.code, "generation_id": exc.generation_id, "issues": exc.issues})
        except (RuntimeError, ValueError) as exc:
            record.update(structurally_valid=False, error={"code": "RETRIEVAL_ERROR", "type": type(exc).__name__})
        record.update(completed_at=now(), embedding_network_calls=embedder.calls - before)
        write_json(out / "cases" / f"{cid}.json", record)
        print(json.dumps({"case_id": cid, "valid": record["structurally_valid"],
                          "status": record.get("result", {}).get("status"), "error": record.get("error", {}).get("code"),
                          "repair_count": record.get("result", {}).get("repair_count")}, ensure_ascii=False), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    p = sub.add_parser("prepare")
    p.add_argument("--dev-file", required=True)
    p.add_argument("--t09-cases", required=True)
    p.add_argument("--config", default=str(GENERATION / "config/m1.json"))
    p.add_argument("--index", required=True)
    p.add_argument("--out", required=True)
    r = sub.add_parser("run")
    r.add_argument("--index", required=True)
    r.add_argument("--out", required=True)
    r.add_argument("--env-file")
    r.add_argument("--case-id", action="append")
    args = parser.parse_args()
    if args.action == "prepare":
        prepare(args)
    else:
        run(args)


if __name__ == "__main__":
    main()
