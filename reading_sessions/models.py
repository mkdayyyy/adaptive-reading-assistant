"""Versioned T18 input contract. Identity comes from the host's user context."""

from datetime import datetime, timezone
from typing import Annotated, Literal, Union

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


CONTRACT_VERSION = "t18.v1"
Identifier = Annotated[str, Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]*$")]
Level = Literal["M1", "M2", "M3"]
Label = Annotated[str, Field(min_length=1, max_length=200, pattern=r"\S")]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Versions(StrictModel):
    contract: Literal["t18.v1"] = CONTRACT_VERSION
    app: Label
    pipeline: Label | None = None
    model: Label | None = None
    prompt: Label | None = None


class Envelope(StrictModel):
    event_id: Identifier
    occurred_at: str
    versions: Versions

    @field_validator("occurred_at")
    @classmethod
    def timestamp_with_timezone(cls, value):
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError("occurred_at must be an ISO 8601 timestamp") from exc
        if parsed.tzinfo is None or "T" not in value:
            raise ValueError("occurred_at must include time and timezone")
        return parsed.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


class SessionCreate(Envelope):
    session_id: Identifier
    document_id: Identifier
    page_number: Annotated[int, Field(ge=1)] = 1
    current_level: Level = "M1"
    experimental_mode: Label


class Progress(StrictModel):
    document_id: Identifier
    page_number: Annotated[int, Field(ge=1)]


class LevelChange(StrictModel):
    level: Level


class ExperimentChange(StrictModel):
    experimental_mode: Label


class QueryCompleted(StrictModel):
    experimental_mode: Label
    request: dict
    response: dict


class QueryFailed(StrictModel):
    query_id: Identifier
    experimental_mode: Label
    request: dict
    http_status: Annotated[int, Field(ge=400, le=599)]
    error: dict


class Feedback(StrictModel):
    feedback_id: Identifier
    query_id: Identifier
    understood: bool
    suggested_level: Level | None = None


class QuizCompleted(StrictModel):
    result: dict


class ProgressEvent(Envelope):
    event_type: Literal["reading.progress"]
    payload: Progress


class LevelEvent(Envelope):
    event_type: Literal["level.changed"]
    payload: LevelChange


class ExperimentEvent(Envelope):
    event_type: Literal["experiment.changed"]
    payload: ExperimentChange


class QueryEvent(Envelope):
    event_type: Literal["query.completed"]
    payload: QueryCompleted


class QueryErrorEvent(Envelope):
    event_type: Literal["query.failed"]
    payload: QueryFailed


class FeedbackEvent(Envelope):
    event_type: Literal["feedback.submitted"]
    payload: Feedback


class QuizEvent(Envelope):
    event_type: Literal["quiz.completed"]
    payload: QuizCompleted


class AdaptationEvidence(StrictModel):
    feedback_id: Identifier | None = None
    quiz_attempt_id: Identifier | None = None

    @model_validator(mode="after")
    def require_evidence(self):
        if self.feedback_id is None and self.quiz_attempt_id is None:
            raise ValueError("Supply feedback_id or quiz_attempt_id")
        return self


class AdaptationDecision(StrictModel):
    proposal_id: Identifier
    decision: Literal["accept", "reject"]


class AdaptationSettings(StrictModel):
    keep_level: bool | None = None
    mode: Literal["adaptive", "baseline_m1"] | None = None

    @model_validator(mode="after")
    def require_setting(self):
        if self.keep_level is None and self.mode is None:
            raise ValueError("Supply keep_level or mode")
        return self


class AdaptationEvaluationEvent(Envelope):
    event_type: Literal["adaptation.evaluated"]
    payload: AdaptationEvidence


class AdaptationDecisionEvent(Envelope):
    event_type: Literal["adaptation.decided"]
    payload: AdaptationDecision


class AdaptationSettingsEvent(Envelope):
    event_type: Literal["adaptation.settings_changed"]
    payload: AdaptationSettings


Event = Annotated[Union[ProgressEvent, LevelEvent, ExperimentEvent, QueryEvent,
                        QueryErrorEvent, FeedbackEvent, QuizEvent,
                        AdaptationEvaluationEvent, AdaptationDecisionEvent,
                        AdaptationSettingsEvent], Field(discriminator="event_type")]


class EventRequest(StrictModel):
    # Optimistic revision protects state against out-of-order writes / old tabs.
    expected_revision: Annotated[int, Field(ge=1)]
    event: Event


class AdaptationRequest(StrictModel):
    expected_revision: Annotated[int, Field(ge=1)]
    event: Annotated[Union[AdaptationEvaluationEvent, AdaptationDecisionEvent,
                           AdaptationSettingsEvent], Field(discriminator="event_type")]


class RestoreRequest(Envelope):
    pass


class Receipt(StrictModel):
    session_id: str
    event_id: str
    revision: int
    replayed: bool
    attempt_id: str
    attempt_number: int
    request_id: str


class AdaptationState(StrictModel):
    session_id: str
    revision: int
    current_level: Level
    effective_level: Level
    experimental_mode: str
    keep_level: bool
    pending_proposal: dict | None
    evaluation: dict | None
    policy: dict


class AdaptationResponse(StrictModel):
    receipt: Receipt
    adaptation: AdaptationState


class SessionSummary(StrictModel):
    session_id: str
    document_id: str
    page_number: int
    current_level: Level
    experimental_mode: str
    revision: int
    created_at: str
    updated_at: str


class SavedQuery(StrictModel):
    query_id: str
    session_id: str
    event_id: str
    status: Literal["answered", "insufficient_evidence", "needs_clarification", "failed"]
    requested_level: Level
    answer_level: Level | None
    request: dict
    response: dict | None
    error: dict | None
    http_status: int
    created_at: str
    experimental_mode: str
    versions: Versions
    occurred_at: str


class SavedFeedback(StrictModel):
    feedback_id: str
    session_id: str
    query_id: str
    event_id: str
    understood: bool
    suggested_level: Level | None
    created_at: str
    answer_level: Level
    experimental_mode: str
    versions: Versions
    occurred_at: str


class SavedQuiz(StrictModel):
    attempt_id: str
    session_id: str
    event_id: str
    result: dict
    created_at: str
    experimental_mode: str
    current_level: Level
    versions: Versions
    occurred_at: str


class SessionSnapshot(SessionSummary):
    user_id: str
    versions: Versions
    document: dict
    document_status: str
    page: dict
    queries: list[SavedQuery]
    feedback: list[SavedFeedback]
    quizzes: list[SavedQuiz]


class RestoreResponse(StrictModel):
    receipt: Receipt
    session: SessionSnapshot


class SessionList(StrictModel):
    sessions: list[SessionSummary]
    limit: int
    offset: int
