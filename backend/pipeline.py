"""Adapter for PDF processing, published T09 indexes and T17 generation."""

from __future__ import annotations

import json
import re
import shutil
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from pdf_processing import ChunkConfig, process_pdf
from rag_generation import GeminiClient, GenerationConfig, GenerationError, RAGGenerator, SourceCatalog
from rag_generation.core import now, write_json
from rag_generation.models import GenerationInput, Level
from rag_retrieval import GeminiEmbedder, Retriever, build_index, open_retriever
from rag_retrieval.core import QUERY_TEMPLATE, load_bundle


FOLLOW_UP = re.compile(r"\b(đó|này|nó|vậy|kia|cụ thể hơn|giải thích thêm|cho ví dụ)\b", re.IGNORECASE)


class PipelineError(RuntimeError):
    def __init__(self, status, code, message):
        super().__init__(message)
        self.status, self.code = status, code


class QuestionInput(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    document_id: str | None = Field(default=None, min_length=1, max_length=100)
    document_ids: list[str] | None = Field(default=None, min_length=1, max_length=50)
    scope: Literal["document", "collection"] = "document"
    question: str = Field(min_length=3, max_length=1000)
    level: Level
    source_id: str | None = Field(default=None, min_length=1, max_length=150)
    selected_text: str | None = Field(default=None, min_length=1, max_length=10000)

    @model_validator(mode="after")
    def scope_rules(self):
        if not self.question.strip():
            raise ValueError("Question must not be blank")
        if self.scope == "document" and self.document_id is None:
            raise ValueError("Document scope requires document_id")
        if self.document_ids is not None and (self.scope != "collection" or len(set(self.document_ids)) != len(self.document_ids)):
            raise ValueError("document_ids is a unique collection filter")
        if self.selected_text is not None and self.source_id is None:
            raise ValueError("selected_text requires source_id")
        if self.source_id is not None and self.scope != "document":
            raise ValueError("Selection requires document scope")
        return self


def public_source(source):
    return {"id": source["source_id"], **{k: source[k] for k in (
        "document_id", "page_number", "bbox", "coordinate_system", "text", "section")}}


class Pipeline:
    def __init__(self, index_dir, data_dir, runtime_dir, generation_config, *, embedder=None, client=None):
        self.runtime = Path(runtime_dir)
        self.runtime.mkdir(parents=True, exist_ok=True)
        self.config = generation_config
        self.embedder = embedder or GeminiEmbedder(audit_dir=self.runtime / "embedding", max_retries=0)
        self.client = client or GeminiClient(self.config)
        self.lock = threading.RLock()
        self.embedding_lock = threading.Lock()
        self.indexes, self.metadata, self.pdf_files = {}, {}, {}
        retriever = open_retriever(index_dir, self.embedder)
        indexes = retriever.indexes.values() if hasattr(retriever, "indexes") else [retriever]
        for index in indexes:
            bundle = Path(data_dir) / index.document["id"]
            self._register(index, bundle)
        for bundle in sorted((self.runtime / "documents").glob("*")):
            if (bundle / "index/config.json").is_file():
                self._register(Retriever(bundle / "index", self.embedder), bundle)

    def _register(self, index, bundle):
        # Validate the PDF bytes as well as the index and source snapshots.
        document, chunks = load_bundle(bundle)
        if document != index.document or {s["source_id"]: s for s in chunks} != index.chunks:
            raise ValueError("Bundle and index use different snapshots")
        metadata = json.loads((bundle / "source-metadata.json").read_text(encoding="utf-8"))
        with self.lock:
            self.indexes[document["id"]] = index
            self.metadata[document["id"]] = metadata
            self.pdf_files[document["id"]] = bundle / document["file_name"]

    def ingest(self, pdf_path, document, *, max_bytes, max_pages):
        doc_id = document["id"]
        bundle = self.runtime / "documents" / doc_id
        with self.lock:
            if doc_id in self.indexes:
                return self.metadata[doc_id]
        # Upload API serializes duplicate IDs through document_uploads.status.
        bundle.mkdir(parents=True, exist_ok=True)
        if (bundle / "index/config.json").exists():
            index = Retriever(bundle / "index", self.embedder)
            self._register(index, bundle)
            return self.metadata[doc_id]
        result = process_pdf(pdf_path, document_id=doc_id, title=document["title"],
                             config=ChunkConfig(max_bytes=max_bytes, max_pages=max_pages))
        if result.status != "processed":
            error = result.error or {}
            raise PipelineError(422, error.get("code", "PDF_UNSUPPORTED"), error.get("message", "Không thể trích văn bản từ PDF này."))
        if not any(c["retrieval_eligible"] for c in result.chunks):
            raise PipelineError(422, "NO_RETRIEVABLE_TEXT", "PDF chưa có đoạn văn bản đủ để lập chỉ mục.")
        shutil.copyfile(pdf_path, bundle / document["file_name"])
        metadata = {"schema_version": "1.0.0", "document": document,
                    "pages": [{k: p[k] for k in ("page_number", "width", "height", "rotation")} for p in result.pages],
                    "sources": [public_source(c) for c in result.chunks]}
        # A failed build can resume from its embedding cache; input is immutable by content hash.
        for name, value in [("chunks.json", result.chunks), ("source-metadata.json", metadata), ("processing.json", result.to_dict())]:
            path = bundle / name
            if path.exists():
                if json.loads(path.read_text(encoding="utf-8")) != value and name != "processing.json":
                    raise PipelineError(409, "SNAPSHOT_CHANGED", "Đầu vào xử lý đã đổi; cần thư mục runtime mới.")
            else:
                write_json(path, value)
        try:
            with self.embedding_lock:
                build_index(bundle, bundle / "index", self.embedder)
            index = Retriever(bundle / "index", self.embedder)
            self._register(index, bundle)
        except (ValueError, RuntimeError, OSError) as exc:
            raise PipelineError(503, "INDEX_BUILD_FAILED", "Chưa lập được chỉ mục. Kiểm tra API/quota rồi thử tải lại.") from exc
        return metadata

    def validate_request(self, request):
        with self.lock:
            if request.document_id is not None and request.document_id not in self.indexes:
                raise PipelineError(409, "DOCUMENT_NOT_INDEXED", "Tài liệu chưa có chỉ mục sẵn sàng.")
            allowed = request.document_ids or list(self.indexes)
            if any(doc not in self.indexes for doc in allowed):
                raise PipelineError(404, "DOCUMENT_NOT_FOUND", "Collection chứa tài liệu không tồn tại hoặc chưa có chỉ mục.")
            selected = [request.document_id] if request.scope == "document" else allowed
            indexes = {doc: self.indexes[doc] for doc in selected}
        catalog = SourceCatalog.from_retriever(SimpleNamespace(indexes=indexes))
        if request.source_id:
            source = catalog.sources.get(request.source_id)
            if source is None or source.document_id != request.document_id:
                raise PipelineError(400, "SOURCE_NOT_FOUND", "Đoạn nguồn không thuộc tài liệu đã chọn.")
        try:
            gen_input = GenerationInput(question=request.question,
                  document_id=request.document_id if request.scope == "document" else None,
                  selected_source_id=request.source_id, selected_text=request.selected_text, level=request.level)
            catalog.context(gen_input, [], self.config.max_context_characters)
        except ValueError as exc:
            raise PipelineError(422, "INVALID_SELECTION", "Đoạn được chọn không khớp nguồn trong tài liệu.") from exc
        return indexes, catalog

    def ask(self, request: QuestionInput, query_id, *, previous_turn=None):
        indexes, catalog = self.validate_request(request)
        audit = self.runtime / "queries" / query_id
        audit.mkdir(parents=True, exist_ok=False)
        write_json(audit / "request.json", {"query_id": query_id, "created_at": now(), "input": request.model_dump()})
        started = time.perf_counter()
        try:
            retrieval_question = request.question.strip()
            if previous_turn and not request.source_id and (
                FOLLOW_UP.search(retrieval_question) or previous_turn["status"] == "needs_clarification"
            ):
                retrieval_question += "\nNgữ cảnh trước: " + previous_turn["question"]
            with self.embedding_lock:
                vector = self.embedder.embed(QUERY_TEMPLATE.format(question=retrieval_question))
            hits = [hit for index in indexes.values() for hit in index.search_vector(vector, top_k=5)]
            hits.sort(key=lambda hit: (-hit["score"], hit["source_id"]))
            hits = hits[:5]
            for rank, hit in enumerate(hits, 1):
                hit["rank"] = rank
            write_json(audit / "retrieval.json", {"document_ids": list(indexes), "hits": hits,
                                                  "retrieval_question": retrieval_question})
            generator = RAGGenerator(self.config, catalog, audit_root=audit / "generation", client=self.client)
            result = generator.generate(request.question, hits,
                      document_id=request.document_id if request.scope == "document" else None,
                      selected_source_id=request.source_id, selected_text=request.selected_text, level=request.level,
                      previous_turn=previous_turn)
            citations = []
            for c in result.citations:
                raw = c.model_dump()
                citations.append({"id": raw.pop("source_id"), **raw})
            response = {"id": query_id, "document_id": request.document_id, "question": request.question,
                        "level": result.level, "mode": "rag", "scope": request.scope,
                        "status": result.status, "answer": result.answer, "citations": citations,
                        "generation_id": result.generation_id,
                        "created_at": now().replace("+00:00", "Z")}
            # API timestamp convention is milliseconds.
            from datetime import datetime, timezone
            response["created_at"] = datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
            write_json(audit / "response.json", response)
            return response, request.document_id or next(iter(indexes))
        except GenerationError as exc:
            status, code = 502, exc.code
            if exc.code == "INVALID_INPUT":
                status = 422
            if exc.generation_id:
                responses = sorted((audit / "generation" / exc.generation_id).glob("attempt-*-response.json"))
                if responses:
                    last = json.loads(responses[-1].read_text(encoding="utf-8"))
                    if last.get("http_status") in (429, 503):
                        status = last["http_status"]
                    if last.get("transport_error") == "TimeoutError":
                        status = 504
            write_json(audit / "error.json", {"code": code, "generation_id": exc.generation_id, "http_status": status})
            raise PipelineError(status, code, "Chưa tạo được câu trả lời hợp lệ. Xem logs theo mã câu hỏi.") from exc
        except (ValueError, RuntimeError, OSError) as exc:
            write_json(audit / "error.json", {"code": "RETRIEVAL_ERROR", "type": type(exc).__name__})
            raise PipelineError(503, "RETRIEVAL_ERROR", "Truy xuất chưa thành công. Kiểm tra API/quota rồi thử lại.") from exc
        finally:
            write_json(audit / "timing.json", {"elapsed_ms": round((time.perf_counter() - started) * 1000, 3)})
