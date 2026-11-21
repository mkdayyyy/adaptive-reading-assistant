"""Standalone T18 application. Mounting into the shared app belongs to T25."""

from contextlib import asynccontextmanager
import os
from pathlib import Path
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import Depends, FastAPI, Header, Query, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, StreamingResponse

from . import __version__
from .models import (EventRequest, RestoreRequest, SessionCreate, Receipt,
                     RestoreResponse, SessionList, SessionSnapshot,
                     AdaptationRequest, AdaptationResponse, AdaptationState)
from .store import ROOT, SessionError, SessionStore, export_lines


class BodyLimit:
    def __init__(self, app, limit=256 * 1024, prefixes=None):
        self.app, self.limit = app, limit
        self.prefixes = prefixes

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] not in ("POST", "PUT", "PATCH"):
            return await self.app(scope, receive, send)
        if self.prefixes and not scope["path"].startswith(self.prefixes):
            return await self.app(scope, receive, send)
        chunks, size = [], 0
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            size += len(message.get("body", b""))
            if size > self.limit:
                response = JSONResponse({"error": {"code": "BODY_TOO_LARGE", "message": "T18 body limit is 256 KiB."}}, status_code=413)
                return await response(scope, receive, send)
            chunks.append(message.get("body", b""))
            if not message.get("more_body", False):
                break
        consumed = False

        async def replay():
            nonlocal consumed
            if not consumed:
                consumed = True
                return {"type": "http.request", "body": b"".join(chunks), "more_body": False}
            return await receive()

        await self.app(scope, replay, send)


def user_context(x_user_id: Annotated[str, Header(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]*$")]):
    """T08/T25 must supply a stable, trusted pseudonymous user ID."""
    return x_user_id


def request_context(x_request_id: Annotated[str | None, Header(min_length=1, max_length=128,
                                                            pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]*$")] = None):
    return x_request_id or str(uuid4())


User = Annotated[str, Depends(user_context)]
RequestId = Annotated[str, Depends(request_context)]


def create_app(database_path: str | Path | None = None, *, adaptation_policy=None):
    store = SessionStore(database_path or os.getenv("T18_DATABASE_PATH", str(ROOT / "data/t18.sqlite")), adaptation_policy)

    @asynccontextmanager
    async def lifespan(app):
        store.initialize()
        yield

    app = FastAPI(title="T18 Reading Sessions", version=__version__, lifespan=lifespan)
    app.state.store = store
    app.add_middleware(BodyLimit)

    @app.exception_handler(SessionError)
    async def domain_error(_request, exc):
        return JSONResponse({"error": {"code": exc.code, "message": str(exc)}}, status_code=exc.status)

    @app.exception_handler(RequestValidationError)
    async def validation_error(_request, exc):
        details = [{"location": list(e["loc"]), "message": e["msg"]} for e in exc.errors()]
        return JSONResponse({"error": {"code": "VALIDATION_ERROR", "message": "Request does not match t18.v1.", "details": details}}, status_code=422)

    @app.post("/api/v1/sessions", status_code=201, response_model=Receipt, responses={200: {"model": Receipt}})
    def create_session(body: SessionCreate, user: User, request_id: RequestId, response: Response):
        receipt = store.create(user, body, request_id)
        response.status_code = 200 if receipt["replayed"] else 201
        return receipt

    @app.get("/api/v1/sessions", response_model=SessionList)
    def list_sessions(user: User, limit: Annotated[int, Query(ge=1, le=100)] = 50,
                      offset: Annotated[int, Query(ge=0)] = 0):
        return store.list_sessions(user, limit, offset)

    @app.get("/api/v1/sessions/{session_id}", response_model=SessionSnapshot)
    def get_session(session_id: str, user: User):
        return store.snapshot(user, session_id)

    @app.post("/api/v1/sessions/{session_id}/events", response_model=Receipt)
    def append_event(session_id: str, body: EventRequest, user: User, request_id: RequestId):
        return store.event(user, session_id, body, request_id)

    @app.post("/api/v1/sessions/{session_id}/restore", response_model=RestoreResponse)
    def restore_session(session_id: str, body: RestoreRequest, user: User, request_id: RequestId):
        receipt = store.restore(user, session_id, body, request_id)
        return {"receipt": receipt, "session": store.snapshot(user, session_id)}

    @app.get("/api/v1/sessions/{session_id}/adaptation", response_model=AdaptationState)
    def get_adaptation(session_id: str, user: User):
        return store.adaptation(user, session_id)

    @app.post("/api/v1/sessions/{session_id}/adaptation", response_model=AdaptationResponse)
    def update_adaptation(session_id: str, body: AdaptationRequest, user: User, request_id: RequestId):
        receipt = store.event(user, session_id, body, request_id)
        return {"receipt": receipt, "adaptation": store.adaptation(user, session_id, body.event.event_id)}

    @app.get("/api/v1/session-logs")
    def export_logs(user: User, format: Literal["csv", "jsonl"] = "jsonl", session_id: str | None = None):
        if session_id is not None:
            with store.connection() as db:
                store.owned(db, user, session_id)
        media_type = "text/csv" if format == "csv" else "application/x-ndjson"
        return StreamingResponse(export_lines(store.export_rows(user, session_id), format), media_type=media_type,
                                 headers={"Content-Disposition": f'attachment; filename="t18-logs.{format}"',
                                          "Cache-Control": "no-store"})

    return app


app = create_app()
