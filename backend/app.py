"""FastAPI routes, shared-contract validation, SQLite persistence and static files."""

import json
import logging
import os
import re
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import unquote
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from starlette.exceptions import HTTPException

from .contracts import ContractError, PROJECT_ROOT, validate
from .database import open_database, read_metadata
from .mock import find_source, mock_answer, suggested_level

SCHEMA_VERSION = "1.0.0"
MAX_BODY_BYTES = 16 * 1024
LOGGER = logging.getLogger(__name__)
MEDIA_TYPES = {
    ".html": "text/html", ".js": "text/javascript", ".mjs": "text/javascript",
    ".css": "text/css", ".json": "application/json", ".svg": "image/svg+xml",
    ".png": "image/png", ".ico": "image/x-icon", ".pdf": "application/pdf",
    ".bcmap": "application/octet-stream", ".pfb": "application/octet-stream",
    ".ttf": "font/ttf", ".wasm": "application/wasm", ".woff2": "font/woff2",
}


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str, details: list | None = None):
        super().__init__(message)
        self.status, self.code, self.message, self.details = status, code, message, details


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def json_response(schema: str, payload: dict, status: int = 200) -> JSONResponse:
    return JSONResponse(validate(schema, payload), status_code=status, headers={
        "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
    })


def error_response(error: ApiError) -> JSONResponse:
    payload = {"error": {"code": error.code, "message": error.message}}
    if error.details is not None:
        payload["error"]["details"] = error.details
    return json_response("ErrorResponse", payload, error.status)


def _reject_json_constant(value: str):
    raise ValueError(f"Invalid JSON constant: {value}")


async def read_json(request: Request, schema: str) -> dict:
    if not re.match(r"^application/json(?:\s*;|$)", request.headers.get("content-type", ""), re.I):
        raise ApiError(415, "UNSUPPORTED_MEDIA_TYPE", "Yêu cầu cần Content-Type: application/json.")
    content_length = request.headers.get("content-length")
    if content_length is not None:
        try:
            size = int(content_length)
        except ValueError:
            raise ApiError(400, "INVALID_REQUEST", "Độ dài yêu cầu không hợp lệ.") from None
        if size > MAX_BODY_BYTES:
            raise ApiError(413, "PAYLOAD_TOO_LARGE", "Nội dung yêu cầu vượt quá 16 KiB.")
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > MAX_BODY_BYTES:
            raise ApiError(413, "PAYLOAD_TOO_LARGE", "Nội dung yêu cầu vượt quá 16 KiB.")
        body.extend(chunk)
    try:
        data = json.loads(body.decode("utf-8"), parse_constant=_reject_json_constant)
    except (ValueError, RecursionError):
        raise ApiError(400, "INVALID_JSON", "Nội dung JSON không hợp lệ.") from None
    try:
        return validate(schema, data)
    except ContractError as error:
        raise ApiError(422, "VALIDATION_ERROR", "Dữ liệu yêu cầu không đúng schema.", error.issues) from error


def static_file(pathname: str) -> Path | None:
    if pathname == "/files/hci-reading-sample.pdf":
        return PROJECT_ROOT / "data/hci-reading-sample.pdf"
    if pathname.startswith("/vendor/pdfjs/"):
        directory = PROJECT_ROOT / "node_modules/pdfjs-dist"
        relative = pathname[len("/vendor/pdfjs/"):]
        if relative in ("pdf.mjs", "pdf.worker.mjs"):
            relative = f"build/{relative}"
        elif not re.fullmatch(r"(?:standard_fonts|cmaps|wasm)/[a-zA-Z0-9_.-]+", relative):
            return None
    elif pathname == "/shared/coordinates.mjs":
        directory, relative = PROJECT_ROOT / "shared", "coordinates.mjs"
    elif pathname.startswith(("/shared/", "/contracts/")):
        return None
    else:
        directory = PROJECT_ROOT / "frontend"
        relative = "index.html" if pathname == "/" else pathname.lstrip("/")
    candidate = (directory / relative).resolve()
    return candidate if candidate.is_relative_to(directory.resolve()) and candidate != directory.resolve() else None


def create_app(
    database_path: str | Path | None = None,
    metadata_path: str | Path | None = None,
    api_mode: str | None = None,
) -> FastAPI:
    mode = api_mode if api_mode is not None else os.getenv("API_MODE", "mock")
    if mode != "mock":
        raise ValueError("API_MODE hiện chỉ hỗ trợ mock.")
    database_path = database_path if database_path is not None else os.getenv("DATABASE_PATH", str(PROJECT_ROOT / "data/app.sqlite"))
    metadata_path = Path(metadata_path) if metadata_path is not None else PROJECT_ROOT / "data/source-metadata.json"

    @asynccontextmanager
    async def lifespan(application: FastAPI):
        seed = validate("SourceMetadata", json.loads(metadata_path.read_text(encoding="utf-8")))
        application.state.db = open_database(str(database_path), seed)
        try:
            yield
        finally:
            application.state.db.close()

    application = FastAPI(
        title="Nhóm 4 - Course Reading Assistant", version=SCHEMA_VERSION,
        lifespan=lifespan, openapi_url="/api/v1/openapi.json",
    )

    # The same canonical OpenAPI drives Swagger/ReDoc and other API clients.
    def openapi() -> dict:
        if application.openapi_schema is None:
            application.openapi_schema = json.loads((PROJECT_ROOT / "contracts/openapi.json").read_text(encoding="utf-8"))
        return application.openapi_schema

    application.openapi = openapi

    @application.head("/api/v1/openapi.json", include_in_schema=False)
    async def openapi_head():
        return JSONResponse(openapi())

    @application.middleware("http")
    async def validate_path(request: Request, call_next):
        try:
            raw_path = request.scope.get("raw_path", b"").split(b"?", 1)[0].decode("ascii")
            if re.search(r"%(?![0-9a-fA-F]{2})", raw_path):
                raise ValueError("Malformed percent encoding")
            pathname = unquote(raw_path, errors="strict")
            if "\\" in pathname or "\0" in pathname or ".." in pathname.split("/"):
                raise ValueError("Invalid path")
        except (ValueError, UnicodeError):
            return error_response(ApiError(400, "INVALID_PATH", "Đường dẫn không hợp lệ."))
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    @application.exception_handler(ApiError)
    async def api_error_handler(request: Request, error: ApiError):
        return error_response(error)

    @application.exception_handler(HTTPException)
    async def http_error_handler(request: Request, error: HTTPException):
        code = "METHOD_NOT_ALLOWED" if error.status_code == 405 else "NOT_FOUND"
        message = "Phương thức không được hỗ trợ." if error.status_code == 405 else "Không tìm thấy tài nguyên."
        return error_response(ApiError(error.status_code, code, message))

    @application.exception_handler(Exception)
    async def internal_error_handler(request: Request, error: Exception):
        LOGGER.error("Lỗi xử lý trong hệ thống.", exc_info=error)
        return error_response(ApiError(500, "INTERNAL_ERROR", "Lỗi xử lý trong hệ thống."))

    @application.get("/api/v1/health")
    async def health():
        return json_response("HealthResponse", {"status": "ok", "mode": mode, "database": "sqlite", "schema_version": SCHEMA_VERSION})

    @application.get("/api/v1/documents")
    async def list_documents():
        rows = application.state.db.execute("SELECT metadata_json FROM documents ORDER BY id").fetchall()
        return json_response("DocumentList", {"documents": [json.loads(row["metadata_json"]) for row in rows]})

    def get_metadata(document_id: str) -> dict:
        metadata = read_metadata(application.state.db, document_id, SCHEMA_VERSION)
        if metadata is None:
            raise ApiError(404, "DOCUMENT_NOT_FOUND", "Không tìm thấy tài liệu.")
        return metadata

    @application.get("/api/v1/documents/{document_id}/sources")
    async def sources(document_id: str):
        return json_response("SourceMetadata", get_metadata(document_id))

    @application.post("/api/v1/questions", status_code=201)
    async def ask_question(request: Request):
        data = await read_json(request, "QuestionRequest")
        metadata = get_metadata(data["document_id"])
        if "source_id" in data:
            source = next((source for source in metadata["sources"] if source["id"] == data["source_id"]), None)
            if source is None:
                raise ApiError(400, "SOURCE_NOT_FOUND", "Đoạn nguồn không thuộc tài liệu đã chọn.")
        else:
            source = find_source(data["question"], metadata["sources"])
        response = validate("QuestionResponse", {
            "id": str(uuid4()), "document_id": data["document_id"], "question": data["question"],
            "level": data["level"], "mode": mode,
            "status": "answered" if source else "insufficient_evidence",
            "answer": mock_answer(source, data["level"]) if source else "Tài liệu mẫu chưa có đủ bằng chứng để trả lời câu hỏi này. Hãy chọn một đoạn nguồn hoặc hỏi về hiển thị trạng thái, quyền kiểm soát, phản hồi hay giải thích thích ứng.",
            "citations": [source] if source else [], "created_at": utc_now(),
        })
        application.state.db.execute(
            "INSERT INTO questions (id, document_id, question, level, response_json, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (response["id"], response["document_id"], response["question"], response["level"], json.dumps(response, ensure_ascii=False), response["created_at"]),
        )
        return json_response("QuestionResponse", response, 201)

    @application.get("/api/v1/questions")
    async def history(request: Request):
        document_id = request.query_params.get("document_id")
        if not document_id:
            raise ApiError(422, "VALIDATION_ERROR", "Cần query parameter document_id.")
        get_metadata(document_id)
        rows = application.state.db.execute(
            "SELECT response_json FROM questions WHERE document_id = ? ORDER BY created_at DESC, rowid DESC LIMIT 50", (document_id,),
        ).fetchall()
        return json_response("HistoryResponse", {"questions": [json.loads(row["response_json"]) for row in rows]})

    @application.post("/api/v1/questions/{question_id}/feedback")
    async def feedback(question_id: str, request: Request):
        question = application.state.db.execute("SELECT level FROM questions WHERE id = ?", (question_id,)).fetchone()
        if question is None:
            raise ApiError(404, "QUESTION_NOT_FOUND", "Không tìm thấy câu hỏi.")
        data = await read_json(request, "FeedbackRequest")
        response = validate("FeedbackResponse", {
            "question_id": question_id, "understood": data["understood"], "current_level": question["level"],
            "suggested_level": suggested_level(question["level"], data["understood"]), "requires_confirmation": True,
        })
        application.state.db.execute(
            "INSERT INTO feedback (question_id, understood, current_level, suggested_level, created_at) VALUES (?, ?, ?, ?, ?)",
            (question_id, int(data["understood"]), response["current_level"], response["suggested_level"], utc_now()),
        )
        return json_response("FeedbackResponse", response)

    @application.api_route("/{path:path}", methods=["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "TRACE"], include_in_schema=False)
    async def serve_static(request: Request, path: str):
        pathname = request.scope["path"]
        if pathname.startswith("/api/"):
            raise ApiError(404, "NOT_FOUND", "Không tìm thấy API.")
        if request.method not in ("GET", "HEAD"):
            raise ApiError(405, "METHOD_NOT_ALLOWED", "Phương thức không được hỗ trợ.")
        file = static_file(pathname)
        if file is None or not file.is_file():
            raise ApiError(404, "NOT_FOUND", "Không tìm thấy tài nguyên.")
        return FileResponse(file, media_type=MEDIA_TYPES.get(file.suffix, "application/octet-stream"), headers={"Cache-Control": "no-cache"})

    return application


app = create_app()
