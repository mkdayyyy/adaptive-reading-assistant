"""Quiz bank loading, source reconciliation with document metadata, and grading.

The quiz bank (T03/T11) predates the RAG/T04 source IDs, so its labels such as
``hci-p05-text`` never equal a real source ID (``src-<hash>-p0005-c0001-...``).
Questions are therefore bound to sources by evidence, never by page number
alone:

* the PDF is identified by SHA-256, not by a document ID, so a preloaded PDF
  and an upload of the same bytes get the same quiz while a different file that
  merely reuses an ID or a page count gets none;
* the bank page is the 1-based physical PDF page. ``original_page_number``
  (slide/book numbering) is checked against the document's page offset and shown
  to learners but never used to find a source;
* on that physical page the bank's ``evidence_quote`` must occur in exactly one
  source passage. A page with several passages, or a quote that matches zero or
  several passages, is not guessed: the question is left out and counted as
  unresolved.
"""

from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

BANK_SCHEMA_VERSION = "t19.quiz.v2"
SHA256 = re.compile(r"[a-f0-9]{64}")
DIFFICULTIES = {"easy", "medium", "hard"}
MIN_QUOTE_CHARACTERS = 12

# Reasons a document has no usable quiz; they are part of the public contract.
NO_QUIZ = "no_quiz_for_document"
VERSION_MISMATCH = "document_version_mismatch"
NO_SOURCES = "sources_unavailable"
UNRESOLVED = "evidence_unresolved"


class QuizBankError(RuntimeError):
    pass


def normalize_text(text: str) -> str:
    """Compare PDF text and quotes regardless of layout.

    PDF text keeps hard line breaks and private-use bullet glyphs, while a quote
    is written as plain running text.
    """
    text = unicodedata.normalize("NFKC", text).casefold()
    text = "".join(" " if unicodedata.category(c) in ("Co", "Cf", "Cc", "Zs") else c for c in text)
    return " ".join(text.split())


@dataclass(frozen=True)
class BankDocument:
    document_id: str
    sha256: str
    title: str
    subject: str
    page_count: int
    original_page_offset: int


@dataclass(frozen=True)
class QuizBank:
    documents: tuple[BankDocument, ...]
    questions: tuple[dict, ...]

    def document_by_sha(self, sha256: str) -> BankDocument | None:
        return next((d for d in self.documents if d.sha256 == sha256), None)

    def questions_for(self, document_id: str) -> list[dict]:
        return [q for q in self.questions if q["source"]["document_id"] == document_id]


def load_quiz_bank(path: str | Path) -> QuizBank:
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise QuizBankError(f"Không đọc được quiz bank: {path}") from error
    if raw.get("schema_version") != BANK_SCHEMA_VERSION:
        raise QuizBankError(f"Quiz bank cần schema_version {BANK_SCHEMA_VERSION}.")
    documents = []
    for entry in raw.get("documents", []):
        try:
            document = BankDocument(
                entry["document_id"], entry["sha256"], entry["title"], entry["subject"],
                entry["page_count"], entry["original_page_offset"],
            )
        except KeyError as error:
            raise QuizBankError(f"Tài liệu quiz thiếu trường {error}.") from error
        if (not document.document_id or not SHA256.fullmatch(document.sha256) or not document.subject
                or type(document.page_count) is not int or document.page_count < 1
                or type(document.original_page_offset) is not int or document.original_page_offset < 0):
            raise QuizBankError(f"Tài liệu quiz không hợp lệ: {document.document_id}")
        documents.append(document)
    if not documents:
        raise QuizBankError("Quiz bank cần ít nhất một tài liệu.")
    if len({d.document_id for d in documents}) != len(documents) or len({d.sha256 for d in documents}) != len(documents):
        raise QuizBankError("Quiz bank có document ID hoặc SHA-256 trùng.")
    by_id = {d.document_id: d for d in documents}

    questions = raw.get("questions")
    if not isinstance(questions, list) or not questions:
        raise QuizBankError("Quiz bank cần danh sách questions.")
    seen = set()
    for question in questions:
        question_id = question.get("id")
        label = question_id or "<unknown>"
        source = question.get("source") or {}
        document = by_id.get(source.get("document_id"))
        options = question.get("options") or []
        option_ids = [option.get("id") for option in options]
        page, original = source.get("page_number"), source.get("original_page_number")
        quote = source.get("evidence_quote")
        valid = (
            question_id and question_id not in seen and document is not None
            and question.get("type") == "single_choice"
            and question.get("subject") == (document.subject if document else None)
            and question.get("topic_id") and question.get("stem")
            and question.get("difficulty") in DIFFICULTIES
            and isinstance(question.get("tags"), list)
            and len(options) >= 2 and all(o.get("id") and o.get("text") for o in options)
            and len(option_ids) == len(set(option_ids))
            and question.get("answer") in option_ids and question.get("explanation")
            and source.get("bank_source_id")
            and type(page) is int and type(original) is int
            and document is not None and 1 <= page <= document.page_count
            and original == page + document.original_page_offset
            and isinstance(quote, str) and len(normalize_text(quote)) >= MIN_QUOTE_CHARACTERS
        )
        if not valid:
            raise QuizBankError(f"Quiz item không hợp lệ: {label}")
        seen.add(question_id)
    return QuizBank(tuple(documents), tuple(questions))


@dataclass
class DocumentQuiz:
    """The quiz available for one opened document, bound to its real sources."""

    document_id: str
    bank_document: BankDocument | None = None
    reason: str | None = None
    questions: list[dict] = field(default_factory=list)  # bank questions with resolved ``source``
    unresolved: list[dict] = field(default_factory=list)

    @property
    def available(self) -> bool:
        return bool(self.questions)


def _public_source(question: dict, source: dict) -> dict:
    return {
        "document_id": source["document_id"],
        "source_id": source["id"],
        "page_number": source["page_number"],
        "original_page_number": question["source"]["original_page_number"],
        "section": source["section"],
        "bank_source_id": question["source"]["bank_source_id"],
        "evidence_quote": question["source"]["evidence_quote"],
    }


def resolve_document_quiz(bank: QuizBank, metadata: dict[str, Any]) -> DocumentQuiz:
    """Bind the bank to one document's source metadata, or explain why not."""
    document = metadata["document"]
    result = DocumentQuiz(document["id"])
    bank_document = bank.document_by_sha(document["sha256"])
    if bank_document is None:
        same_id = any(d.document_id == document["id"] for d in bank.documents)
        result.reason = VERSION_MISMATCH if same_id else NO_QUIZ
        return result
    if bank_document.page_count != document["page_count"]:
        result.reason = VERSION_MISMATCH
        return result
    result.bank_document = bank_document
    sources_by_page: dict[int, list[tuple[dict, str]]] = {}
    for source in metadata["sources"]:
        if source["document_id"] != document["id"]:
            continue
        sources_by_page.setdefault(source["page_number"], []).append((source, normalize_text(source["text"])))
    for question in bank.questions_for(bank_document.document_id):
        quote = normalize_text(question["source"]["evidence_quote"])
        original = question["source"]["original_page_number"]
        matches = [
            source for source, text in sources_by_page.get(question["source"]["page_number"], [])
            if quote in text and source.get("original_page_number", original) == original
        ]
        if len(matches) == 1:
            result.questions.append({**question, "source": _public_source(question, matches[0])})
        else:
            result.unresolved.append(question)
    if not result.questions:
        result.reason = NO_SOURCES if not metadata["sources"] else UNRESOLVED
    return result


def public_question(question: dict) -> dict:
    return {
        "id": question["id"], "document_id": question["source"]["document_id"],
        "subject": question["subject"], "topic_id": question["topic_id"],
        "source": question["source"], "difficulty": question["difficulty"],
        "type": question["type"], "stem": question["stem"],
        "options": question["options"], "tags": question["tags"],
    }


def catalog(quiz: DocumentQuiz) -> dict:
    topics: dict[str, int] = {}
    sources: dict[str, dict] = {}
    for question in quiz.questions:
        topics[question["topic_id"]] = topics.get(question["topic_id"], 0) + 1
        source = question["source"]
        entry = sources.setdefault(source["source_id"], {
            "source_id": source["source_id"], "page_number": source["page_number"],
            "original_page_number": source["original_page_number"], "section": source["section"],
            "topic_ids": [], "question_count": 0,
        })
        entry["question_count"] += 1
        if question["topic_id"] not in entry["topic_ids"]:
            entry["topic_ids"].append(question["topic_id"])
    bank_document = quiz.bank_document
    return {
        "document_id": quiz.document_id,
        "has_quiz": quiz.available,
        "reason": None if quiz.available else quiz.reason,
        "subject": bank_document.subject if quiz.available else None,
        "question_count": len(quiz.questions),
        "unresolved_count": len(quiz.unresolved),
        "topics": [{"topic_id": t, "question_count": n} for t, n in sorted(topics.items())],
        "sources": sorted(sources.values(), key=lambda s: (s["page_number"], s["source_id"])),
    }


def grade(questions: list[dict], submitted: dict[str, str]) -> tuple[dict, list[dict]]:
    """Grade exactly one answer per question; raises ValueError on a bad option."""
    results = []
    for question in questions:
        selected = submitted[question["id"]]
        if selected not in {option["id"] for option in question["options"]}:
            raise ValueError(question["id"])
        results.append({
            "question_id": question["id"], "selected_option": selected,
            "correct_option": question["answer"], "is_correct": selected == question["answer"],
            "explanation": question["explanation"], "source": question["source"],
        })
    correct = sum(result["is_correct"] for result in results)
    return {"correct": correct, "total": len(results), "percentage": round(correct * 100 / len(results), 2)}, results
