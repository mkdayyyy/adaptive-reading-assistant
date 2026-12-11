"""Session-bound operations with durable replay and T18/T22 audit integration."""

import asyncio
import hashlib
import json
import os
from contextvars import ContextVar
from typing import Literal
from uuid import NAMESPACE_URL, uuid4, uuid5

import httpx
from fastapi import APIRouter
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, ConfigDict

from reading_sessions.adapters import t16_event, t11_event
from reading_sessions.api import User
from reading_sessions.models import AdaptationState, EventRequest, Identifier, SessionSnapshot
from reading_sessions.store import EXPORT_FIELDS, SessionError, encode, export_lines, now


pilot_previous_turn = ContextVar("pilot_previous_turn", default=None)


def previous_turn(db, state, payload):
    row = db.execute(
        """SELECT q.request_json, q.response_json, e.experimental_mode
           FROM reading_queries q JOIN reading_events e ON e.event_id = q.event_id
           WHERE q.session_id = ? AND q.status != 'failed'
           ORDER BY e.sequence DESC LIMIT 1""",
        (state["session_id"],),
    ).fetchone()
    if row is None or row["experimental_mode"] != state["experimental_mode"]:
        return None
    prior = json.loads(row["request_json"])
    if (prior.get("document_id") != payload.get("document_id")
            or prior.get("scope", "document") != payload.get("scope", "document")
            or sorted(prior.get("document_ids") or []) != sorted(payload.get("document_ids") or [])):
        return None
    response = json.loads(row["response_json"])
    return {"question": prior["question"], "answer": response["answer"][:1000], "status": response["status"]}


class OperationInput(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", allow_inf_nan=False)
    operation_id: Identifier
    kind: Literal["question", "feedback", "quiz"]
    payload: dict


class OperationResponse(BaseModel):
    operation_id: Identifier
    status: Literal["running", "result_ready", "completed"]
    kind: Literal["question", "feedback", "quiz"]
    http_status: int | None
    result: dict | None
    session: SessionSnapshot
    adaptation: AdaptationState


def stable_id(operation_id, suffix):
    return str(uuid5(NAMESPACE_URL, operation_id + ":" + suffix))


class PilotService:
    def __init__(self, app, store, mode, root):
        self.app, self.store, self.mode = app, store, mode
        self.run_context = {"dataset": os.getenv("RESEARCH_DATASET", "development"),
                            "run_id": os.getenv("RESEARCH_RUN_ID", "local"),
                            "release_id": os.getenv("RESEARCH_RELEASE_ID", "unfrozen")}
        self.tasks = set()
        self.timeout = float(os.getenv("PILOT_OPERATION_TIMEOUT_SECONDS", "240"))
        if not 0 < self.timeout <= 600:
            raise ValueError("PILOT_OPERATION_TIMEOUT_SECONDS must be in (0, 600]")
        prompt_files = sorted((root / "generation/rag_generation/prompts").glob("*.txt"))
        prompt_hash = hashlib.sha256(b"".join(path.read_bytes() for path in prompt_files)).hexdigest()
        model = getattr(getattr(app.state.pipeline, "config", None), "model", "adapter-unspecified") if mode == "rag" else "mock"
        self.versions = {"app": "HexPrism:0.1.0-rc2", "contract": "t18.v1",
                         "pipeline": hashlib.sha256((root / "backend/pipeline.py").read_bytes()).hexdigest(),
                         "model": "configured:" + model, "prompt": prompt_hash}

    def initialize(self):
        with self.store.connection(write=True) as db:
            db.execute("""CREATE TABLE IF NOT EXISTS pilot_operations (
                user_id TEXT NOT NULL, operation_id TEXT NOT NULL, session_id TEXT NOT NULL,
                kind TEXT NOT NULL, fingerprint TEXT NOT NULL, context_json TEXT NOT NULL,
                status TEXT NOT NULL, result_json TEXT, http_status INTEGER,
                created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
                PRIMARY KEY(user_id,operation_id))""")
            db.execute("""CREATE TABLE IF NOT EXISTS pilot_deliveries (
                sequence INTEGER PRIMARY KEY AUTOINCREMENT, attempt_id TEXT NOT NULL,
                user_id TEXT NOT NULL, session_id TEXT NOT NULL, operation_id TEXT NOT NULL,
                outcome TEXT NOT NULL, recorded_at TEXT NOT NULL)""")
            rows = [dict(row) for row in db.execute("SELECT * FROM pilot_operations WHERE status IN ('running','result_ready')")]
        for row in rows:
            if row["status"] == "running":
                self.save_result(row["user_id"], row["operation_id"], 503, {
                    "error": {"code": "OPERATION_INTERRUPTED", "message": "Lượt xử lý bị gián đoạn. Kiểm tra kết quả trước khi tạo lượt mới."}})
            self.finalize(row["user_id"], row["operation_id"])

    async def close(self):
        if self.tasks:
            await asyncio.gather(*self.tasks, return_exceptions=True)

    def row(self, db, user, operation_id):
        row = db.execute("SELECT * FROM pilot_operations WHERE user_id=? AND operation_id=?", (user, operation_id)).fetchone()
        if row is None:
            raise SessionError(404, "OPERATION_NOT_FOUND", "Không tìm thấy lượt xử lý của người dùng này.")
        self.store.owned(db, user, row["session_id"])
        return dict(row)

    def claim(self, user, session_id, value):
        try:
            fingerprint = hashlib.sha256(encode({"session_id": session_id, **value.model_dump()}).encode()).hexdigest()
        except ValueError as exc:
            raise SessionError(422, "INVALID_JSON_VALUE", "Dữ liệu thao tác cần là JSON hữu hạn.") from exc
        with self.store.connection(write=True) as db:
            state = dict(self.store.owned(db, user, session_id))
            prior = db.execute("SELECT * FROM pilot_operations WHERE user_id=? AND operation_id=?", (user, value.operation_id)).fetchone()
            if prior is not None:
                if prior["fingerprint"] != fingerprint:
                    raise SessionError(409, "OPERATION_ID_CONFLICT", "Mã thao tác đã được dùng với nội dung khác.")
                outcome = "replayed" if prior["status"] == "completed" else "pending"
                created = False
            else:
                payload = dict(value.payload)
                from .contracts import ContractError, validate
                try:
                    if value.kind == "feedback":
                        from pydantic import TypeAdapter
                        TypeAdapter(Identifier).validate_python(payload.get("query_id"), strict=True)
                        validate("FeedbackRequest", {k: v for k, v in payload.items() if k != "query_id"})
                    elif value.kind == "quiz":
                        validate("QuizAttemptRequest", payload)
                except (ValueError, ContractError) as exc:
                    raise SessionError(422, "VALIDATION_ERROR", "Nội dung thao tác không khớp contract.") from exc
                if value.kind == "question":
                    payload.update(document_id=state["document_id"], level="M1" if state["experimental_mode"] == "baseline_m1" else state["current_level"])
                    from .pipeline import QuestionInput
                    from pydantic import ValidationError
                    try:
                        QuestionInput.model_validate(payload)
                    except ValidationError as exc:
                        raise SessionError(422, "VALIDATION_ERROR", "Nội dung câu hỏi không khớp contract T16.") from exc
                elif value.kind == "quiz":
                    if payload.get("document_id") != state["document_id"]:
                        raise SessionError(409, "DOCUMENT_CHANGED", "Quiz không thuộc tài liệu của phiên đang đọc.")
                else:
                    query_id = payload.get("query_id")
                    if not db.execute("SELECT 1 FROM reading_queries WHERE session_id=? AND query_id=? AND status!='failed'", (session_id, query_id)).fetchone():
                        raise SessionError(404, "QUERY_NOT_FOUND", "Câu trả lời không thuộc phiên này.")
                context = {"payload": payload, "mode": state["experimental_mode"], "versions": self.versions,
                           "occurred_at": now()}
                if value.kind == "question" and self.mode == "rag":
                    context["previous_turn"] = previous_turn(db, state, payload)
                db.execute("INSERT INTO pilot_operations VALUES (?,?,?,?,?,?,'running',NULL,NULL,?,?)",
                           (user, value.operation_id, session_id, value.kind, fingerprint, encode(context), now(), now()))
                outcome, created = "started", True
            db.execute("INSERT INTO pilot_deliveries(attempt_id,user_id,session_id,operation_id,outcome,recorded_at) VALUES (?,?,?,?,?,?)",
                       (str(uuid4()), user, session_id, value.operation_id, outcome, now()))
        return created

    def save_result(self, user, operation_id, status, result):
        with self.store.connection(write=True) as db:
            db.execute("UPDATE pilot_operations SET status='result_ready',http_status=?,result_json=?,updated_at=? WHERE user_id=? AND operation_id=?",
                       (status, encode(result), now(), user, operation_id))

    def record(self, user, session_id, event):
        # T18 recognizes an already applied event before checking a later revision.
        for _ in range(3):
            revision = self.store.snapshot(user, session_id)["revision"]
            try:
                return self.store.event(user, session_id, EventRequest(expected_revision=revision, event=event), event.event_id)
            except SessionError as exc:
                if exc.code != "REVISION_CONFLICT":
                    raise
        raise SessionError(409, "REVISION_CONFLICT", "Phiên đang thay đổi. Hãy tải lại kết quả đã lưu.")

    def finalize(self, user, operation_id):
        with self.store.connection() as db:
            row = self.row(db, user, operation_id)
        if row["status"] != "result_ready":
            return
        from reading_sessions.models import FeedbackEvent, AdaptationEvaluationEvent
        context, result = json.loads(row["context_json"]), json.loads(row["result_json"])
        operation_key = encode([user, operation_id])
        envelope = {"event_id": stable_id(operation_key, "saved"), "occurred_at": context["occurred_at"], "versions": context["versions"]}
        evidence = None
        if row["kind"] == "question":
            event = t16_event(**envelope, experimental_mode=context["mode"], request=context["payload"],
                              status_code=row["http_status"], response=result,
                              fallback_query_id="client:" + stable_id(operation_key, "query"))
        elif (row["kind"] == "quiz" and row["http_status"] != 201) or (row["kind"] == "feedback" and row["http_status"] != 200):
            # The delivery ledger retains unsuccessful quiz/feedback requests.
            event = None
        elif row["kind"] == "quiz":
            event = t11_event(**envelope, result=result)
            evidence = {"quiz_attempt_id": result["id"]}
        else:
            event = FeedbackEvent(**envelope, event_type="feedback.submitted", payload={
                "feedback_id": stable_id(operation_key, "feedback"), "query_id": result["question_id"],
                "understood": result["understood"], "suggested_level": result["suggested_level"]})
            evidence = {"feedback_id": event.payload.feedback_id}
        if event is not None:
            self.record(user, row["session_id"], event)
        if evidence is not None:
            try:
                evaluation = AdaptationEvaluationEvent(**{**envelope, "event_id": stable_id(operation_key, "evaluation")},
                                                       event_type="adaptation.evaluated", payload=evidence)
                self.record(user, row["session_id"], evaluation)
            except SessionError as exc:
                if exc.code != "STALE_EVIDENCE":
                    raise
        with self.store.connection(write=True) as db:
            db.execute("UPDATE pilot_operations SET status='completed',updated_at=? WHERE user_id=? AND operation_id=?", (now(), user, operation_id))

    async def run(self, user, operation_id):
        with self.store.connection() as db:
            row = self.row(db, user, operation_id)
        context = json.loads(row["context_json"])
        payload = dict(context["payload"])
        path = {"question": "/api/v1/questions", "quiz": "/api/v1/quiz-attempts"}.get(row["kind"])
        if row["kind"] == "feedback":
            path = f"/api/v1/questions/{payload.pop('query_id')}/feedback"
        token = pilot_previous_turn.set(context.get("previous_turn"))
        try:
            transport = httpx.ASGITransport(app=self.app, raise_app_exceptions=False)
            async with httpx.AsyncClient(transport=transport, base_url="http://pilot-internal") as client:
                response = await asyncio.wait_for(client.post(path, json=payload), self.timeout)
            status, result = response.status_code, response.json()
        except asyncio.TimeoutError:
            status, result = 504, {"error": {"code": "OPERATION_TIMEOUT", "message": "Lượt xử lý vượt thời gian chờ. Mã thao tác được giữ để kiểm tra kết quả."}}
        except Exception:
            status, result = 502, {"error": {"code": "OPERATION_FAILED", "message": "Chưa nhận được kết quả hợp lệ từ dịch vụ."}}
        finally:
            pilot_previous_turn.reset(token)
        self.save_result(user, operation_id, status, result)
        try:
            await asyncio.to_thread(self.finalize, user, operation_id)
        except Exception:
            # result_ready is durable; GET or startup will retry only persistence.
            import logging
            logging.getLogger(__name__).exception("Không lưu xong sự kiện cho operation %s", operation_id)

    def result(self, user, operation_id):
        with self.store.connection() as db:
            row = self.row(db, user, operation_id)
        if row["status"] == "result_ready":
            self.finalize(user, operation_id)
            with self.store.connection() as db:
                row = self.row(db, user, operation_id)
        return {"operation_id": operation_id, "status": row["status"], "kind": row["kind"],
                "http_status": row["http_status"], "result": json.loads(row["result_json"]) if row["result_json"] else None,
                "session": self.store.snapshot(user, row["session_id"]),
                "adaptation": self.store.adaptation(user, row["session_id"], stable_id(encode([user, operation_id]), "evaluation"))}


def install_pilot(app, session_app, root):
    from fastapi.routing import APIRoute
    for route in session_app.routes:
        if isinstance(route, APIRoute):
            app.router.routes.append(route)
    app.add_exception_handler(SessionError, session_app.exception_handlers[SessionError])
    from fastapi.exceptions import RequestValidationError
    app.add_exception_handler(RequestValidationError, session_app.exception_handlers[RequestValidationError])
    router = APIRouter(prefix="/api/v1/pilot")

    def service():
        if app.state.pilot is None:
            raise SessionError(503, "PILOT_STORAGE_UNAVAILABLE", "Cần SQLite dạng file để lưu phiên pilot.")
        return app.state.pilot

    @router.get("/config")
    def config():
        pilot = service()
        return {"api_mode": pilot.mode, "versions": pilot.versions, "levels": ["M1", "M2", "M3"],
                "run_context": pilot.run_context,
                "policy": pilot.store.adaptation_policy.model_dump(), "operation_timeout_seconds": pilot.timeout}

    @router.post("/sessions/{session_id}/operations", status_code=202, response_model=OperationResponse,
                 responses={200: {"model": OperationResponse}})
    async def operation(session_id: str, value: OperationInput, user: User):
        pilot = service()
        created = pilot.claim(user, session_id, value)
        if created:
            task = asyncio.create_task(pilot.run(user, value.operation_id))
            pilot.tasks.add(task)
            task.add_done_callback(pilot.tasks.discard)
        result = await asyncio.to_thread(pilot.result, user, value.operation_id)
        return JSONResponse(result, status_code=200 if result["status"] == "completed" else 202)

    @router.get("/operations/{operation_id}", response_model=OperationResponse)
    async def operation_result(operation_id: str, user: User):
        return await asyncio.to_thread(service().result, user, operation_id)

    @router.get("/sessions/{session_id}/logs")
    def logs(session_id: str, user: User, format: Literal["csv", "jsonl"] = "jsonl"):
        pilot = service()
        pilot.store.snapshot(user, session_id)
        # Operation deliveries use the common T18 export columns for CSV/JSONL.
        def records():
            yield from pilot.store.export_rows(user, session_id)
            with pilot.store.connection() as db:
                for row in db.execute("SELECT * FROM pilot_operations WHERE user_id=? AND session_id=? ORDER BY created_at,operation_id", (user, session_id)):
                    context = json.loads(row["context_json"])
                    result = json.loads(row["result_json"]) if row["result_json"] else None
                    yield {"record_type": "operation", "user_id": user, "session_id": session_id,
                           "event_id": row["operation_id"], "request_id": row["operation_id"],
                           "query_id": result.get("id") if result and row["kind"] == "question" else None,
                           "occurred_at": context["occurred_at"], "recorded_at": row["updated_at"],
                           "outcome": row["status"], "http_status": row["http_status"],
                           "experimental_mode": context["mode"], "answer_level": context["payload"].get("level"),
                           "versions_json": encode(context["versions"]),
                           "payload_json": encode({"kind": row["kind"], "request": context["payload"], "result": result})}
                attempts = {}
                for row in db.execute("SELECT * FROM pilot_deliveries WHERE user_id=? AND session_id=? ORDER BY sequence", (user, session_id)):
                    value = dict(row)
                    operation_id = value.pop("operation_id")
                    attempts[operation_id] = attempts.get(operation_id, 0) + 1
                    value.update(record_type="operation_request", event_id=operation_id, request_id=operation_id, attempt_number=attempts[operation_id])
                    yield value
        def rows():
            for row in records():
                yield {**row, **pilot.run_context}
        return StreamingResponse(export_lines(rows(), format), media_type="text/csv" if format == "csv" else "application/x-ndjson",
                                 headers={"Cache-Control": "no-store", "Content-Disposition": f'attachment; filename="pilot-logs.{format}"'})

    app.router.routes.extend(router.routes)
