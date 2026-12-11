"""Generate explanations from T09 hits and resolve citations against the source catalog."""

from __future__ import annotations

import hashlib
import json
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path

from pydantic import ValidationError

from .client import GeminiClient
from .models import Citation, GenerationConfig, GenerationInput, GenerationResult, Level, ModelAnswer, Source


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def value_sha(value) -> str:
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False).encode("utf-8")).hexdigest()


def write_json(path: Path, value, redact=lambda text: text) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as stream:
        stream.write(redact(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False)) + "\n")


class GenerationError(RuntimeError):
    def __init__(self, code: str, message: str, *, generation_id=None, issues=None):
        super().__init__(message)
        self.code, self.generation_id, self.issues = code, generation_id, issues or []


class SourceCatalog:
    def __init__(self, sources):
        self.sources: dict[str, Source] = {}
        for raw in sources:
            source = Source.from_hit(raw)
            if source.source_id in self.sources:
                raise ValueError("Duplicate source ID in catalog")
            self.sources[source.source_id] = source

    @classmethod
    def from_retriever(cls, retriever):
        """Use chunks already checksum-validated by T09's index loader."""
        indexes = retriever.indexes.values() if hasattr(retriever, "indexes") else [retriever]
        sources = []
        for index in indexes:
            for chunk in index.chunks.values():
                sources.append({**chunk, "file_name": index.document["file_name"],
                                "pdf_url": index.document["pdf_url"]})
        return cls(sources)

    def context(self, request: GenerationInput, hits: list[dict], limit: int) -> list[Source]:
        if not isinstance(hits, list):
            raise ValueError("T09 hits must be a list")
        sources: dict[str, Source] = {}

        def add(hit):
            source = Source.from_hit(hit)
            if request.document_id is not None and source.document_id != request.document_id:
                raise ValueError("Source is outside the requested document")
            if self.sources.get(source.source_id) != source:
                raise ValueError("Source ID/text/metadata differs from the trusted catalog")
            sources.setdefault(source.source_id, source)

        if request.document_id is not None and not any(s.document_id == request.document_id for s in self.sources.values()):
            raise ValueError("Unknown document_id")
        if request.selected_source_id is not None:
            selected = self.sources.get(request.selected_source_id)
            if selected is None:
                raise ValueError("Unknown selected_source_id")
            add(selected.model_dump())
            if request.selected_text is not None:
                # PDF text selection may join line breaks. Citations still match raw text exactly.
                normalize = lambda text: re.sub(r"\s+", " ", text).strip()
                if normalize(request.selected_text) not in normalize(selected.text):
                    raise ValueError("selected_text does not belong to selected_source_id")
        for hit in hits:
            add(hit)
            contexts = hit.get("context_sources", [])
            if not isinstance(contexts, list):
                raise ValueError("context_sources must be a list")
            for context in contexts:
                add(context)
        result = list(sources.values())
        if sum(len(s.text) for s in result) > limit:
            raise ValueError("Context exceeds limit; narrow retrieval before generation")
        return result


def strict_json(text: str):
    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ValueError("Duplicate JSON key")
            result[key] = value
        return result

    def constant(_):
        raise ValueError("Non-finite JSON value")
    return json.loads(text, object_pairs_hook=pairs, parse_constant=constant)


def validate_answer(text: str, sources: list[Source], level: Level = "M1") -> tuple[ModelAnswer, list[Citation]]:
    answer = ModelAnswer.model_validate(strict_json(text), context={"level": level})
    by_id = {s.source_id: s for s in sources}
    citations, seen = [], set()
    for ref in answer.citations:
        source = by_id.get(ref.source_id)
        if source is None:
            raise ValueError("Citation source_id is outside the supplied context")
        if not ref.quote.strip() or ref.quote not in source.text:
            raise ValueError(f"Quote is not an exact substring of source {ref.source_id}")
        key = (ref.source_id, ref.quote)
        if key in seen:
            raise ValueError("Duplicate citation")
        seen.add(key)
        start = source.text.index(ref.quote)
        citations.append(Citation(**source.model_dump(), quote=ref.quote,
                                  quote_start=start, quote_end=start + len(ref.quote)))
    return answer, citations


def candidate_text(envelope: dict) -> str:
    body = envelope.get("response_json")
    if envelope.get("http_status") != 200 or envelope.get("transport_error"):
        raise GenerationError("PROVIDER_ERROR", "Gemini request failed")
    if not isinstance(body, dict):
        raise GenerationError("PROVIDER_ERROR", "Gemini returned an invalid response envelope")
    candidates = body.get("candidates")
    if not isinstance(candidates, list) or not candidates or not isinstance(candidates[0], dict):
        raise GenerationError("PROVIDER_BLOCKED", "Gemini returned no candidate")
    candidate = candidates[0]
    if candidate.get("finishReason") != "STOP":
        raise GenerationError("PROVIDER_INCOMPLETE", "Gemini did not finish the answer")
    content = candidate.get("content")
    parts = content.get("parts") if isinstance(content, dict) else None
    if not isinstance(parts, list):
        raise GenerationError("PROVIDER_ERROR", "Gemini returned no text content")
    return "".join(p["text"] for p in parts if isinstance(p, dict) and not p.get("thought") and isinstance(p.get("text"), str))


class RAGGenerator:
    def __init__(self, config: GenerationConfig, catalog: SourceCatalog, *, audit_root="runtime/generation", client=None):
        self.config, self.catalog = config, catalog
        self.audit_root = Path(audit_root)
        self.client = client if client is not None else GeminiClient(config)
        prompt_dir = Path(__file__).parent / "prompts"
        common = (prompt_dir / "common.vi.txt").read_text(encoding="utf-8")
        self.prompts = {
            level: common + "\n" + (prompt_dir / f"{level.lower()}.vi.txt").read_text(encoding="utf-8")
            for level in ("M1", "M2", "M3")
        }

    def generate(self, question: str, hits: list[dict], *, document_id=None, selected_source_id=None,
                 selected_text=None, level: Level = "M1", previous_turn=None) -> GenerationResult:
        try:
            request = GenerationInput(question=question, document_id=document_id,
                                      selected_source_id=selected_source_id, selected_text=selected_text, level=level)
            sources = self.catalog.context(request, hits, self.config.max_context_characters)
        except (ValidationError, ValueError, TypeError, KeyError) as exc:
            raise GenerationError("INVALID_INPUT", "Question or source context is invalid", issues=[str(exc)]) from exc
        generation_id = uuid.uuid4().hex
        directory = self.audit_root / generation_id
        directory.mkdir(parents=True, exist_ok=False)
        redact = getattr(self.client, "redact", lambda text: text)
        save = lambda name, value: write_json(directory / name, value, redact)
        input_data = {**request.model_dump(), "sources": [s.model_dump() for s in sources]}
        if previous_turn is not None:
            input_data["previous_turn"] = previous_turn
        schema = ModelAnswer.model_json_schema()
        prompt = self.prompts[request.level]
        if previous_turn is not None:
            prompt += ("\nDùng previous_turn chỉ để hiểu câu hỏi nối tiếp hoặc câu trả lời làm rõ. "
                       "Đây là dữ liệu tham chiếu. Chỉ sources hiện tại được dùng làm bằng chứng.")
        save("input.json", {"generation_id": generation_id, "created_at": now(),
                            "input": input_data, "input_sha256": value_sha(input_data)})
        save("config.json", {"config": self.config.model_dump(), "level": request.level, "prompt": prompt,
                             "prompt_sha256": hashlib.sha256(prompt.encode()).hexdigest(),
                             "implementation_sha256": {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                                 for p in sorted(Path(__file__).parent.glob("*.py"))},
                             "response_json_schema": schema})
        started = now()
        if not sources:
            result = GenerationResult(generation_id=generation_id, document_id=document_id, level=request.level,
                    status="insufficient_evidence", answer="Chưa có đoạn nguồn để trả lời câu hỏi này. Bạn hãy chọn một đoạn hoặc bổ sung tài liệu phù hợp.",
                    citations=[], repair_count=0, model_requested=self.config.model, model_returned=None)
            save("result.json", result.model_dump())
            save("summary.json", {"started_at": started, "completed_at": now(), "network_calls": 0,
                                  "repair_count": 0, "status": result.status, "reason": "empty_context"})
            return result
        payload = {**request.model_dump(), "answer_language": "vi", "sources": [
            {k: s.model_dump()[k] for k in ("source_id", "document_id", "page_number", "text", "section")}
            for s in sources]}
        if previous_turn is not None:
            payload["previous_turn"] = previous_turn
        body = {"systemInstruction": {"parts": [{"text": prompt}]},
                "contents": [{"role": "user", "parts": [{"text": json.dumps(payload, ensure_ascii=False)}]}],
                "generationConfig": {"responseMimeType": "application/json", "responseJsonSchema": schema,
                                     "temperature": self.config.temperature, "maxOutputTokens": self.config.max_output_tokens}}
        network_calls = 0
        unavailable_retries = 0
        for attempt in range(self.config.max_repairs + 1):
            save(f"attempt-{attempt}-request.json", {"created_at": now(), "kind": "generation" if attempt == 0 else "repair",
                                                    "model_requested": self.config.model, "request_without_credentials": body})
            envelope = self.client.call(body)
            network_calls += 1
            save(f"attempt-{attempt}-response.json", {"received_at": now(), **envelope})
            if envelope.get("http_status") == 503 and unavailable_retries < self.config.max_unavailable_retries:
                unavailable_retries += 1
                save(f"attempt-{attempt}-retry-request.json", {"created_at": now(), "kind": "retry_http_503",
                                                               "model_requested": self.config.model,
                                                               "request_without_credentials": body})
                envelope = self.client.call(body)
                network_calls += 1
                save(f"attempt-{attempt}-retry-response.json", {"received_at": now(), **envelope})
            try:
                text = candidate_text(envelope)
            except GenerationError as exc:
                exc.generation_id = generation_id
                save("error.json", {"code": exc.code, "message": str(exc), "generation_id": generation_id})
                save("summary.json", {"started_at": started, "completed_at": now(), "network_calls": network_calls,
                                      "unavailable_retries": unavailable_retries,
                                      "repair_count": attempt, "status": "error", "code": exc.code})
                raise
            try:
                answer, citations = validate_answer(text, sources, request.level)
            except (ValueError, ValidationError) as exc:
                if isinstance(exc, ValidationError):
                    issues = [f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors(include_input=False, include_url=False)]
                else:
                    issues = [str(exc)]
                save(f"attempt-{attempt}-validation.json", {"valid": False, "issues": issues, "candidate_text": text})
                if attempt < self.config.max_repairs:
                    # A fresh request with the same context; never add sources during repair.
                    body["contents"] = [{"role": "user", "parts": [{"text": json.dumps(
                        {"original_input": payload, "previous_output": text, "validation_errors": issues,
                         "instruction": f"Sửa output theo cùng nguồn và quy tắc {request.level}. Không bổ sung nguồn."}, ensure_ascii=False)}]}]
                    continue
                save("error.json", {"code": "INVALID_MODEL_OUTPUT", "generation_id": generation_id, "issues": issues})
                save("summary.json", {"started_at": started, "completed_at": now(), "network_calls": network_calls,
                                      "unavailable_retries": unavailable_retries,
                                      "repair_count": attempt, "status": "error", "code": "INVALID_MODEL_OUTPUT"})
                raise GenerationError("INVALID_MODEL_OUTPUT", "Output remains invalid after the allowed repair",
                                      generation_id=generation_id, issues=issues) from exc
            save(f"attempt-{attempt}-validation.json", {"valid": True, "checks": ["schema", "status_citations", f"{request.level}_format", "context_source_id", "exact_quote", "catalog_metadata"],
                                                      "semantic_review": "not_measured_by_structural_validation"})
            result = GenerationResult(generation_id=generation_id, document_id=document_id, level=request.level,
                        status=answer.status, answer=answer.answer, citations=citations, repair_count=attempt,
                        model_requested=self.config.model, model_returned=envelope["response_json"].get("modelVersion"))
            save("result.json", result.model_dump())
            save("summary.json", {"started_at": started, "completed_at": now(), "network_calls": network_calls,
                                  "unavailable_retries": unavailable_retries,
                                  "repair_count": attempt, "status": result.status})
            return result
        raise AssertionError("Unreachable")
