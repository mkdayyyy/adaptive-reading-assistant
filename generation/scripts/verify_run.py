"""Recheck saved T13 responses against T09 sources, without network access."""

import argparse
import hashlib
import json
import sys
from collections import Counter
from pathlib import Path

GENERATION = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(GENERATION), str(GENERATION.parent / "retrieval")]

from rag_generation import GenerationResult, SourceCatalog
from rag_generation.core import candidate_text, strict_json, validate_answer, value_sha, write_json
from rag_generation.models import GenerationInput, Source, sentence_count
from rag_retrieval import GeminiEmbedder, open_retriever


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def verify(run_dir, index_dir):
    root = Path(run_dir)
    plan = read(root / "plan.json")
    catalog = SourceCatalog.from_retriever(open_retriever(index_dir, GeminiEmbedder(api_key="")))
    assert value_sha([s.model_dump() for s in catalog.sources.values()]) == plan["catalog_sha256"]
    for relative, digest in plan["code_sha256"].items():
        assert hashlib.sha256((GENERATION / relative).read_bytes()).hexdigest() == digest, relative
    statuses, models, rows = Counter(), Counter(), []
    network_calls, repairs, embedding_calls, citations_count, usage, latency = 0, 0, 0, 0, Counter(), []
    for case in plan["cases"]:
        cid = case["case_id"]
        record = read(root / "cases" / f"{cid}.json")
        assert record["plan_sha256"] == hashlib.sha256((root / "plan.json").read_bytes()).hexdigest()
        if "error" in record:
            raise AssertionError(f"{cid}: generation did not complete: {record['error']['code']}")
        result = GenerationResult.model_validate(record["result"])
        raw_dir = root / "raw" / result.generation_id
        input_record = read(raw_dir / "input.json")
        inputs = input_record["input"]
        assert value_sha(inputs) == input_record["input_sha256"]
        request = GenerationInput.model_validate({k: v for k, v in inputs.items() if k != "sources"})
        context = catalog.context(request, record["retrieval_hits"], plan["config"]["max_context_characters"])
        assert [s.model_dump() for s in context] == inputs["sources"]
        config = read(raw_dir / "config.json")
        assert config["config"] == plan["config"]
        assert hashlib.sha256(config["prompt"].encode()).hexdigest() == config["prompt_sha256"]
        summary = read(raw_dir / "summary.json")
        assert summary["status"] == result.status
        assert summary["repair_count"] == result.repair_count
        attempts = sorted(raw_dir.glob("attempt-*-response.json"))
        assert len(attempts) == summary["network_calls"] <= 2
        assert len(attempts) == (1 + result.repair_count if context else 0)
        assert len(list(raw_dir.glob("attempt-*-request.json"))) == len(attempts)
        for i, path in enumerate(attempts):
            response = read(path)
            assert strict_json(response["raw_response_text"]) == response["response_json"]
            validation = read(raw_dir / f"attempt-{i}-validation.json")
            body = read(raw_dir / f"attempt-{i}-request.json")["request_without_credentials"]
            sent = strict_json(body["contents"][0]["parts"][0]["text"])
            if i:
                sent = sent["original_input"]
            assert sent["question"] == case["question"]
            assert sent["selected_source_id"] == case["selected_source_id"]
            assert sent["selected_text"] == case["selected_text"]
            assert set(sent) == {"question", "document_id", "selected_source_id", "selected_text", "level", "answer_language", "sources"}
            assert sent["sources"] == [{k: s.model_dump()[k] for k in ("source_id", "document_id", "page_number", "text", "section")} for s in context]
            assert body["systemInstruction"]["parts"][0]["text"] == config["prompt"]
            try:
                model_answer, resolved = validate_answer(candidate_text(response), context)
                valid = True
            except ValueError:
                valid = False
            assert valid == validation["valid"]
            if i == len(attempts) - 1:
                assert valid
                assert (result.answer, result.status) == (model_answer.answer, model_answer.status)
                assert result.citations == resolved
                assert result.model_returned == response["response_json"].get("modelVersion")
            usage.update({k: v for k, v in response["response_json"].get("usageMetadata", {}).items() if isinstance(v, int)})
            latency.append(response["latency_ms"])
        for citation in result.citations:
            assert Source.from_hit(citation.model_dump()) == catalog.sources[citation.source_id]
            assert citation.text[citation.quote_start:citation.quote_end] == citation.quote
        statuses[result.status] += 1
        models[str(result.model_returned)] += 1
        citations_count += len(result.citations)
        repairs += result.repair_count
        network_calls += len(attempts)
        embedding_calls += record["embedding_network_calls"]
        rows.append({"case_id": cid, "kind": case["kind"], "status": result.status,
                     "sentences": sentence_count(result.answer), "citations": len(result.citations),
                     "repair_count": result.repair_count, "generation_id": result.generation_id})
    return {"verified": True, "network_calls_during_verification": 0, "case_count": len(rows),
            "statuses": dict(statuses), "models_returned": dict(models), "generation_network_calls_in_run": network_calls,
            "embedding_network_calls_in_run": embedding_calls, "repair_count": repairs,
            "citation_count": citations_count, "usage_metadata_totals": dict(usage),
            "generation_latency_ms": {"min": min(latency), "max": max(latency), "sum": sum(latency)},
            "semantic_review": "separate_from_this_structural_and_source_check", "cases": rows}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", required=True)
    parser.add_argument("--index", required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    summary = verify(args.run, args.index)
    write_json(Path(args.out), summary)
    print(json.dumps({k: v for k, v in summary.items() if k not in {"cases", "usage_metadata_totals", "generation_latency_ms"}}, ensure_ascii=False))
