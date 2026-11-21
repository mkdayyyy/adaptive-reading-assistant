"""Adapters from upstream HTTP results into immutable T18 events.

These do not send Q&A requests: retrying delivery to T18 must not call T16 again.
The caller retains event_id, occurred_at and the complete event until acknowledged.
"""

from .models import QueryEvent, QueryErrorEvent, QuizEvent


def t16_event(*, event_id, occurred_at, versions, experimental_mode, request, status_code, response, fallback_query_id=None):
    envelope = dict(event_id=event_id, occurred_at=occurred_at, versions=versions)
    if status_code == 201:
        return QueryEvent(**envelope, event_type="query.completed", payload={
            "experimental_mode": experimental_mode, "request": request, "response": response})
    if not 400 <= status_code <= 599 or not isinstance(response.get("error"), dict):
        raise ValueError("Expected a T16 201 response or an error envelope.")
    error = response["error"]
    query_id = next((item["query_id"] for item in error.get("details", [])
                     if isinstance(item, dict) and isinstance(item.get("query_id"), str)), fallback_query_id)
    if not query_id:
        raise ValueError("This error has no T16 query_id; supply a client correlation ID as fallback_query_id.")
    return QueryErrorEvent(**envelope, event_type="query.failed", payload={
        "query_id": query_id, "experimental_mode": experimental_mode,
        "request": request, "http_status": status_code, "error": error})


def t11_event(*, event_id, occurred_at, versions, result):
    return QuizEvent(event_id=event_id, occurred_at=occurred_at, versions=versions,
                     event_type="quiz.completed", payload={"result": result})
