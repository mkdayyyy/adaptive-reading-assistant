import argparse
import json
import sys
from pathlib import Path

from .core import GeminiEmbedder, Retriever, build_index, load_env, write_json
from .collection import open_retriever, publish_collection


def main():
    parser = argparse.ArgumentParser(description="Build/query a local semantic retrieval index")
    commands = parser.add_subparsers(dest="command", required=True)
    build = commands.add_parser("build")
    build.add_argument("--bundle", required=True)
    build.add_argument("--out", required=True)
    build.add_argument("--env-file")
    build.add_argument("--delay", type=float, default=5.0)
    collection = commands.add_parser("collection")
    collection.add_argument("--out", required=True)
    collection.add_argument("--index", action="append", required=True)
    query = commands.add_parser("query")
    query.add_argument("--index", required=True)
    query.add_argument("--question", required=True)
    query.add_argument("--document-id")
    query.add_argument("--top-k", type=int, default=5)
    query.add_argument("--env-file")
    query.add_argument("--audit-dir", required=True)
    query.add_argument("--out")
    args = parser.parse_args()
    if getattr(args, "env_file", None):
        load_env(args.env_file)
    try:
        if args.command == "build":
            embedder = GeminiEmbedder(audit_dir=Path(args.out) / "requests", delay=args.delay)
            result = build_index(args.bundle, args.out, embedder,
                                 progress=lambda i, n, sid: print(f"Indexed {i}/{n}: {sid}", file=sys.stderr, flush=True))
        elif args.command == "collection":
            result = publish_collection(args.index, args.out)
        else:
            embedder = GeminiEmbedder(audit_dir=args.audit_dir)
            retriever = open_retriever(args.index, embedder=embedder)
            result = {"question": args.question, "results": retriever.retrieve(args.question, args.document_id, args.top_k)}
            if args.out:
                if Path(args.out).exists():
                    raise FileExistsError("Query output already exists; choose a new file")
                write_json(args.out, result)
        print(json.dumps(result, ensure_ascii=False, indent=2))
    except (ValueError, RuntimeError, OSError, KeyError) as exc:
        parser.exit(1, f"Error: {exc}\n")


if __name__ == "__main__":
    main()
