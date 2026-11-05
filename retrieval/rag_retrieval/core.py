"""Standard-library embedding client and persisted cosine index."""

from __future__ import annotations

import copy
import hashlib
import json
import math
import os
import re
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

MODEL = "gemini-embedding-2"
DIMENSIONS = 3072
DOCUMENT_TEMPLATE = "title: {title} | text: {text}"
QUERY_TEMPLATE = "task: question answering | query: {question}"
BASE_URL = "https://generativelanguage.googleapis.com/v1beta/models"


def now():
    return datetime.now(timezone.utc).isoformat()


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def write_json(path, value):
    """Publish complete JSON with a same-directory atomic replace."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    try:
        temp.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
        temp.replace(path)
    finally:
        if temp.exists():
            temp.unlink()


def file_sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def value_sha(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False).encode("utf-8")).hexdigest()


def load_env(path):
    """Read only the API key; never execute or print .env contents."""
    for raw in Path(path).read_text(encoding="utf-8-sig").splitlines():
        line = raw.strip().removeprefix("export ")
        name, sep, value = line.partition("=")
        if sep and name.strip() == "GEMINI_API_KEY":
            value = value.strip()
            if value.startswith(("'", '"')):
                if len(value) < 2 or value[-1] != value[0]:
                    raise ValueError("Unclosed quote in GEMINI_API_KEY setting")
                value = value[1:-1]
            else:
                value = value.split(" #", 1)[0].rstrip()
            if not os.environ.get("GEMINI_API_KEY"):
                os.environ["GEMINI_API_KEY"] = value


def normalized(vector, dimensions):
    if not isinstance(vector, list) or len(vector) != dimensions:
        raise ValueError(f"Expected a {dimensions}-dimensional vector")
    if any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) for v in vector):
        raise ValueError("Embedding contains invalid/nonfinite values")
    norm = math.hypot(*vector)
    if not math.isfinite(norm) or norm <= 0:
        raise ValueError("Embedding must have a finite nonzero norm")
    return [v / norm for v in vector]


class GeminiEmbedder:
    """One text per embedContent call; optional exact-request cache and audit."""

    def __init__(self, api_key=None, *, model=MODEL, dimensions=DIMENSIONS, audit_dir=None,
                 delay=5.0, timeout=60.0, max_retries=1):
        if model != MODEL or dimensions != DIMENSIONS:
            raise ValueError("This release supports gemini-embedding-2 at 3072 dimensions")
        if delay < 0 or timeout <= 0 or max_retries not in (0, 1):
            raise ValueError("Invalid request limits")
        self.api_key = api_key if api_key is not None else os.environ.get("GEMINI_API_KEY", "")
        self.model, self.dimensions = model, dimensions
        self.audit_dir = Path(audit_dir) if audit_dir is not None else None
        self.delay, self.timeout, self.max_retries = delay, timeout, max_retries
        self.calls = 0
        self.cache_hits = 0
        self._last_request = None

    def embed(self, text):
        if not isinstance(text, str) or not text.strip():
            raise ValueError("Embedding input must be nonempty text")
        body = {"model": f"models/{self.model}", "content": {"parts": [{"text": text}]}}
        fingerprint = value_sha({"request": body, "dimensions": self.dimensions})
        cache_file = self.audit_dir / f"{fingerprint}.json" if self.audit_dir is not None else None
        if cache_file is not None and cache_file.exists():
            record = read_json(cache_file)
            if record.get("request") != body or record.get("http_status") != 200:
                raise ValueError("Embedding cache does not match request")
            vector = record["response"].get("embedding", {}).get("values")
            normalized(vector, self.dimensions)
            self.cache_hits += 1
            return vector
        if not self.api_key or self.api_key == "YOUR_KEY_HERE":
            raise ValueError("Set GEMINI_API_KEY or provide an exact cached request")
        endpoint = f"{BASE_URL}/{self.model}:embedContent"
        for attempt in range(self.max_retries + 1):
            if self._last_request is not None:
                time.sleep(max(0, self.delay - (time.monotonic() - self._last_request)))
            started_at, started = now(), time.monotonic()
            self._last_request = started
            req = Request(endpoint, data=json.dumps(body, ensure_ascii=False).encode("utf-8"), method="POST",
                          headers={"Content-Type": "application/json", "x-goog-api-key": self.api_key})
            status, error, response_body, retry_after = None, None, None, None
            self.calls += 1
            try:
                with urlopen(req, timeout=self.timeout) as response:
                    status = response.status
                    response_body = json.loads(response.read().decode("utf-8"))
            except HTTPError as exc:
                status = exc.code
                try:
                    response_body = json.loads(exc.read().decode("utf-8"))
                except (ValueError, UnicodeError):
                    response_body = {"error": "Provider returned a non-JSON error"}
                header = exc.headers.get("Retry-After", "")
                retry_after = float(header) if header.isdigit() else None
                for detail in response_body.get("error", {}).get("details", []) if isinstance(response_body.get("error"), dict) else []:
                    match = re.fullmatch(r"(\d+(?:\.\d+)?)s", str(detail.get("retryDelay", "")))
                    if match:
                        retry_after = max(retry_after or 0, float(match.group(1)))
                error = f"Embedding API HTTP {status}"
            except (URLError, TimeoutError, OSError):
                error = "Embedding transport failed; request may have reached provider"
            except (ValueError, UnicodeError):
                error = "Embedding API returned invalid JSON"
            if error is None:
                try:
                    vector = response_body.get("embedding", {}).get("values")
                    normalized(vector, self.dimensions)
                except (AttributeError, TypeError, ValueError) as exc:
                    error = str(exc)
            record = {"started_at": started_at, "endpoint": endpoint, "model_requested": self.model,
                      "model_returned": response_body.get("modelVersion") if isinstance(response_body, dict) else None,
                      "request": body, "http_status": status, "response": response_body,
                      "latency_ms": round((time.monotonic() - started) * 1000, 3), "error": error}
            # Defensive redaction also covers provider error messages that echo a key.
            record = json.loads(json.dumps(record, ensure_ascii=False).replace(self.api_key, "[REDACTED]"))
            if cache_file is not None:
                destination = cache_file if error is None else cache_file.with_name(f"{fingerprint}-failed-{uuid.uuid4().hex[:8]}.json")
                write_json(destination, record)
            if error is None:
                return vector
            if status not in (429, 500, 502, 503, 504) or attempt >= self.max_retries or (retry_after or 0) > 60:
                raise RuntimeError(error)
            time.sleep(max(5, retry_after or 5))
        raise RuntimeError("Embedding retries exhausted")


def load_bundle(bundle):
    bundle = Path(bundle)
    metadata = read_json(bundle / "source-metadata.json")
    chunks = read_json(bundle / "chunks.json")
    document = metadata["document"]
    pdf = bundle / document["file_name"]
    if Path(document["file_name"]).name != document["file_name"]:
        raise ValueError("PDF file_name must be a basename")
    if file_sha(pdf) != document["sha256"]:
        raise ValueError("PDF hash mismatch")
    sources = {source["id"]: source for source in metadata["sources"]}
    if len(sources) != len(metadata["sources"]):
        raise ValueError("Duplicate source IDs")
    ids = set()
    for chunk in chunks:
        sid = chunk["source_id"]
        if sid in ids or chunk["document_id"] != document["id"] or chunk["document_sha256"] != document["sha256"]:
            raise ValueError("Duplicate source or inconsistent document identity")
        ids.add(sid)
        if not isinstance(chunk.get("retrieval_eligible"), bool):
            raise ValueError("Use T04 release with explicit retrieval_eligible flags")
        source = sources.get(sid)
        if source is None or any(source[k] != chunk[k] for k in ("document_id", "page_number", "text", "bbox", "coordinate_system", "section")):
            raise ValueError("Chunk/public source mismatch")
        if not 1 <= chunk["page_number"] <= document["page_count"]:
            raise ValueError("Chunk page outside PDF")
    if ids != set(sources):
        raise ValueError("Chunk/source sets differ")
    for chunk in chunks:
        for sid in chunk["page_context_source_ids"]:
            if sid not in ids:
                raise ValueError("Unresolved context source ID")
    return document, chunks


def build_index(bundle, out, embedder, progress=None):
    """Resume matching cached calls; publish config only after all vectors exist."""
    bundle, out = Path(bundle), Path(out)
    document, chunks = load_bundle(bundle)
    eligible = [c for c in chunks if c["retrieval_eligible"]]
    if not eligible:
        raise ValueError("No independently retrievable chunks")
    if (out / "config.json").exists():
        raise FileExistsError("Index already published; select a new output directory")
    input_hashes = {name: file_sha(bundle / name) for name in ("chunks.json", "source-metadata.json", document["file_name"])}
    signature = {"document_id": document["id"], "input_sha256": input_hashes, "model": embedder.model,
                 "dimensions": embedder.dimensions, "document_template": DOCUMENT_TEMPLATE, "query_template": QUERY_TEMPLATE}
    plan_file = out / "build-plan.json"
    if plan_file.exists() and read_json(plan_file) != signature:
        raise ValueError("Output has a different build plan; select a new directory")
    write_json(plan_file, signature)
    write_json(out / "build-status.json", {"status": "building", "started_at": now()})
    records = []
    try:
        for i, chunk in enumerate(eligible, 1):
            title = f"{document['title']} / {chunk['section']}" if chunk["section"] else document["title"]
            embedding_text = DOCUMENT_TEMPLATE.format(title=title, text=chunk["text"])
            vector = embedder.embed(embedding_text)
            normalized(vector, embedder.dimensions)
            records.append({"source_id": chunk["source_id"], "embedding_text_sha256": hashlib.sha256(embedding_text.encode("utf-8")).hexdigest(), "values": vector})
            if progress:
                progress(i, len(eligible), chunk["source_id"])
        if any(file_sha(bundle / name) != digest for name, digest in input_hashes.items()):
            raise ValueError("Input changed during index build")
        write_json(out / "vectors.json", records)
        write_json(out / "sources.json", {"document": document, "chunks": chunks})
        config = {"schema_version": "1.0.0", "module_version": "0.1.0", "status": "ready", "created_at": now(),
                  **signature, "document_count": 1, "chunk_count": len(chunks), "vector_count": len(records),
                  "similarity": "cosine", "normalization": "L2 at load/query", "top_k_default": 5,
                  "candidate_policy": "retrieval_eligible=true", "context_policy": "same-page same-section context-only chunks referencing a hit",
                  "index_sha256": {name: file_sha(out / name) for name in ("vectors.json", "sources.json")}}
        write_json(out / "build-status.json", {"status": "complete", "finished_at": now(), "vector_count": len(records)})
        write_json(out / "config.json", config)
        return config
    except Exception:
        write_json(out / "build-status.json", {"status": "failed", "finished_at": now(), "completed_vectors": len(records)})
        raise


class Retriever:
    """Load once per application process, then call retrieve for each question."""

    def __init__(self, index_dir, embedder=None):
        self.index_dir = Path(index_dir)
        self.config = read_json(self.index_dir / "config.json")
        cfg = self.config
        if cfg.get("status") != "ready" or cfg.get("schema_version") != "1.0.0":
            raise ValueError("Index not ready or unsupported format")
        if (cfg["model"], cfg["dimensions"], cfg["document_template"], cfg["query_template"]) != (MODEL, DIMENSIONS, DOCUMENT_TEMPLATE, QUERY_TEMPLATE):
            raise ValueError("Unsupported embedding configuration")
        for name in ("sources.json", "vectors.json"):
            if file_sha(self.index_dir / name) != cfg["index_sha256"][name]:
                raise ValueError(f"Index checksum mismatch: {name}")
        data = read_json(self.index_dir / "sources.json")
        self.document = data["document"]
        self.chunks = {c["source_id"]: c for c in data["chunks"]}
        if len(self.chunks) != len(data["chunks"]) or len(self.chunks) != cfg["chunk_count"]:
            raise ValueError("Invalid chunk count or duplicate IDs")
        self.vectors = []
        seen = set()
        for record in read_json(self.index_dir / "vectors.json"):
            sid = record["source_id"]
            if sid in seen or sid not in self.chunks or not self.chunks[sid]["retrieval_eligible"]:
                raise ValueError("Invalid vector/source mapping")
            seen.add(sid)
            self.vectors.append((sid, normalized(record["values"], cfg["dimensions"])))
        if len(self.vectors) != cfg["vector_count"] or seen != {sid for sid, c in self.chunks.items() if c["retrieval_eligible"]}:
            raise ValueError("Incomplete index")
        self.embedder = embedder if embedder is not None else GeminiEmbedder(model=cfg["model"], dimensions=cfg["dimensions"])
        if (self.embedder.model, self.embedder.dimensions) != (cfg["model"], cfg["dimensions"]):
            raise ValueError("Query embedder incompatible with index")

    def _source(self, sid):
        chunk = self.chunks[sid]
        keys = ("source_id", "document_id", "text", "section", "page_number", "original_page_number", "bbox",
                "bounding_boxes", "coordinate_system", "content_type", "retrieval_eligible", "quality_warnings")
        return copy.deepcopy({**{key: chunk[key] for key in keys}, "file_name": self.document["file_name"], "pdf_url": self.document["pdf_url"]})

    def retrieve(self, question, document_id=None, top_k=5):
        if not isinstance(question, str) or not question.strip() or len(question) > 1000:
            raise ValueError("Question must contain 1-1000 characters")
        if isinstance(top_k, bool) or not isinstance(top_k, int) or not 1 <= top_k <= 50:
            raise ValueError("top_k must be an integer from 1 to 50")
        if document_id is not None and document_id != self.document["id"]:
            raise ValueError("Document is not present in this index")
        vector = self.embedder.embed(self.config["query_template"].format(question=question.strip()))
        return self.search_vector(vector, top_k=top_k)

    def search_vector(self, vector, *, top_k=5):
        """Offline ranking of a supplied embedding in this index's embedding space."""
        if isinstance(top_k, bool) or not isinstance(top_k, int) or not 1 <= top_k <= 50:
            raise ValueError("top_k must be an integer from 1 to 50")
        query = normalized(vector, self.config["dimensions"])
        ranked = sorted(((sum(a*b for a, b in zip(query, values)), sid) for sid, values in self.vectors), key=lambda item: (-item[0], item[1]))
        results = []
        for rank, (score, sid) in enumerate(ranked[:top_k], 1):
            hit = self.chunks[sid]
            # T04 context-only chunks reference eligible anchors; follow that reverse relation.
            contexts = [c for c in self.chunks.values() if not c["retrieval_eligible"]
                        and c["page_number"] == hit["page_number"] and c["section"] == hit["section"]
                        and sid in c["page_context_source_ids"]]
            results.append({"rank": rank, "score": max(-1.0, min(1.0, score)), **self._source(sid),
                            "context_sources": [self._source(c["source_id"]) for c in contexts]})
        return results
