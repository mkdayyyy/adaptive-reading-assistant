"""Run a real T09 -> T17 query from the command line."""

import argparse
import json
from pathlib import Path

from . import GenerationConfig, GenerationError, RAGGenerator, SourceCatalog, load_env


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--index", required=True)
    parser.add_argument("--question", required=True)
    parser.add_argument("--level", choices=("M1", "M2", "M3"), default="M1")
    parser.add_argument("--document-id")
    parser.add_argument("--selected-source-id")
    parser.add_argument("--selected-text")
    parser.add_argument("--env-file")
    parser.add_argument("--config", required=True)
    parser.add_argument("--model", help="Override the model in --config")
    parser.add_argument("--audit-dir", required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    out = Path(args.out)
    if out.exists():
        parser.error("--out must be a new file")
    if args.env_file:
        load_env(args.env_file)
    config_data = json.loads(Path(args.config).read_text(encoding="utf-8"))
    if args.model:
        config_data["model"] = args.model
    config = GenerationConfig.model_validate(config_data)
    from rag_retrieval import GeminiEmbedder, open_retriever
    embedder = GeminiEmbedder(audit_dir=Path(args.audit_dir) / "embedding", max_retries=0)
    retriever = open_retriever(args.index, embedder)
    generator = RAGGenerator(config, SourceCatalog.from_retriever(retriever),
                             audit_root=Path(args.audit_dir) / "generation")
    try:
        hits = retriever.retrieve(args.question, document_id=args.document_id, top_k=5)
        result = generator.generate(args.question, hits, document_id=args.document_id,
                    selected_source_id=args.selected_source_id, selected_text=args.selected_text, level=args.level)
    except GenerationError as exc:
        print(json.dumps({"error": exc.code, "generation_id": exc.generation_id}, ensure_ascii=False))
        return 1
    except (ValueError, RuntimeError):
        print(json.dumps({"error": "RETRIEVAL_OR_INPUT_ERROR"}))
        return 1
    from .core import write_json
    write_json(out, result.model_dump())
    print(json.dumps({"status": result.status, "generation_id": result.generation_id,
                      "citations": len(result.citations), "output": str(out)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
