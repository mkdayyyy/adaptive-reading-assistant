"""Strict input and output types for the standalone generation callable."""

from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationInfo, field_validator, model_validator


Level = Literal["M1", "M2", "M3"]
LIST_OR_HEADING = re.compile(r"(?m)^\s*(?:[-*#]|\d+[.)])\s")
EXAMPLE_START = re.compile(r"^(?:ví dụ|chẳng hạn)\b", re.IGNORECASE)
EXAMPLE_LABEL = re.compile(r"^Ví dụ (?:giả định|trong tài liệu):\s+\w", re.IGNORECASE)


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class GenerationConfig(StrictModel):
    model: str = Field(min_length=1, pattern=r"^(?:models/)?[A-Za-z0-9][A-Za-z0-9._-]*$")
    temperature: float = Field(default=0.0, ge=0, le=2)
    max_output_tokens: int = Field(default=4096, ge=256, le=16384)
    timeout_seconds: float = Field(default=60.0, gt=0, le=120)
    min_interval_seconds: float = Field(default=5.0, ge=0, le=60)
    max_repairs: int = Field(default=1, ge=0, le=1)
    max_unavailable_retries: int = Field(default=0, ge=0, le=1)
    max_context_characters: int = Field(default=60000, ge=1000, le=200000)


class BoundingBox(StrictModel):
    x: float = Field(ge=0)
    y: float = Field(ge=0)
    width: float = Field(gt=0)
    height: float = Field(gt=0)


class Source(StrictModel):
    source_id: str = Field(min_length=1)
    document_id: str = Field(min_length=1)
    file_name: str = Field(min_length=1)
    pdf_url: str = Field(min_length=1)
    page_number: int = Field(ge=1)
    original_page_number: int = Field(ge=1)
    text: str = Field(min_length=1)
    section: str = Field(min_length=1)
    bbox: BoundingBox
    bounding_boxes: list[BoundingBox] = Field(min_length=1)
    coordinate_system: Literal["pdf_points_top_left"]

    @classmethod
    def from_hit(cls, hit: dict) -> Source:
        # Retrieval-only rank/score/quality fields do not belong to public citations.
        return cls.model_validate({k: hit[k] for k in cls.model_fields if k in hit})

    @field_validator("source_id", "document_id", "text", "section", "file_name", "pdf_url")
    @classmethod
    def nonblank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("must not be blank")
        return value


class GenerationInput(StrictModel):
    question: str = Field(min_length=3, max_length=1000)
    document_id: str | None = Field(default=None, min_length=1)
    selected_source_id: str | None = Field(default=None, min_length=1)
    selected_text: str | None = Field(default=None, min_length=1, max_length=20000)
    level: Level = "M1"

    @field_validator("question", "selected_text")
    @classmethod
    def nonblank(cls, value: str | None) -> str | None:
        if value is not None and not value.strip():
            raise ValueError("must not be blank")
        return value

    @model_validator(mode="after")
    def selection_scope(self):
        if self.selected_text is not None and self.selected_source_id is None:
            raise ValueError("selected_text requires selected_source_id")
        if self.selected_source_id is not None and self.document_id is None:
            raise ValueError("selection requires document_id")
        return self


class ModelCitation(StrictModel):
    source_id: str = Field(min_length=1)
    quote: str = Field(min_length=1, max_length=20000)


class ModelAnswer(StrictModel):
    status: Literal["answered", "insufficient_evidence"]
    answer: str = Field(min_length=1, max_length=8000)
    citations: list[ModelCitation] = Field(max_length=30)

    @field_validator("answer")
    @classmethod
    def nonblank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("answer must not be blank")
        return value

    @model_validator(mode="after")
    def status_and_format(self, info: ValidationInfo):
        if self.status == "insufficient_evidence":
            if self.citations:
                raise ValueError("insufficient_evidence requires empty citations")
            return self
        if not self.citations:
            raise ValueError("answered requires citations")

        level = (info.context or {}).get("level", "M1")
        if level == "M3":
            steps = self.answer.strip().splitlines()
            if not 3 <= len(steps) <= 5 or any(
                not re.fullmatch(rf"{number}\. +\S.*", step.strip())
                for number, step in enumerate(steps, 1)
            ):
                raise ValueError("answered M3 requires 3 to 5 consecutive numbered steps, one per line")
            return self

        if LIST_OR_HEADING.search(self.answer):
            raise ValueError(f"{level} must use prose, without lists or headings")
        sentences = split_sentences(self.answer)
        if level == "M1" and not 2 <= len(sentences) <= 3:
            raise ValueError("answered M1 requires 2 or 3 complete sentences")
        if level == "M2":
            if not 4 <= len(sentences) <= 6:
                raise ValueError("answered M2 requires 4 to 6 complete sentences including its example")
            examples = [sentence for sentence in sentences if EXAMPLE_START.match(sentence)]
            if len(examples) != 1 or not EXAMPLE_LABEL.match(examples[0]):
                raise ValueError("answered M2 requires one sentence labeled 'Ví dụ giả định:' or 'Ví dụ trong tài liệu:'")
        return self


def split_sentences(text: str) -> list[str]:
    """Prose convention; decimal points are not sentence boundaries."""
    text = text.strip()
    if not re.search(r"[.!?][\"'”’)]*$", text):
        return []
    return [sentence.strip() for sentence in re.split(r"[.!?]+[\"'”’)]*(?:\s+|$)", text) if sentence.strip()]


def sentence_count(text: str) -> int:
    return len(split_sentences(text))


class Citation(Source):
    quote: str = Field(min_length=1)
    quote_start: int = Field(ge=0)
    quote_end: int = Field(gt=0)


class GenerationResult(StrictModel):
    schema_version: Literal["t17.generation.v1"] = "t17.generation.v1"
    generation_id: str
    document_id: str | None
    level: Level = "M1"
    status: Literal["answered", "insufficient_evidence"]
    answer: str
    citations: list[Citation]
    repair_count: int = Field(ge=0, le=1)
    model_requested: str
    model_returned: str | None
