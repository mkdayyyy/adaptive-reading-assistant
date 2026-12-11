"""FastAPI routes, shared-contract validation, SQLite persistence and static files."""

import json
import hashlib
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
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile
from starlette.exceptions import HTTPException
from pydantic import ValidationError

from .contracts import ContractError, PROJECT_ROOT, validate
from .database import open_database, read_metadata, _seed_database
from .mock import find_source, mock_answer, suggested_level
from .quiz import (
    NO_QUIZ, NO_SOURCES, UNRESOLVED, VERSION_MISMATCH, catalog as quiz_catalog,
    grade, load_quiz_bank, public_question, resolve_document_quiz,
)
from .uploads import UploadValidationError, inspect_pdf, reserve_upload_pages, stage_pdf

SCHEMA_VERSION = "1.0.0"
MAX_BODY_BYTES = 16 * 1024
MAX_PDF_BYTES = 5 * 1024 * 1024
MAX_PDF_PAGES = 100
MAX_PDF_FILES = 5
LOGGER = logging.getLogger(__name__)
QUIZ_UNAVAILABLE_MESSAGES = {
    NO_QUIZ: "PDF này chưa có quiz. Bạn vẫn có thể đọc và hỏi đáp; quiz của tài liệu khác không được dùng thay.",
    VERSION_MISMATCH: "Quiz hiện có dành cho một bản PDF khác (SHA-256 hoặc số trang không khớp), nên không được dùng cho tệp này.",
    NO_SOURCES: "PDF này chưa có metadata đoạn nguồn để đối chiếu quiz. Hãy chạy chế độ rag hoặc dùng tài liệu đã lập chỉ mục.",
    UNRESOLVED: "Không đối chiếu được câu quiz nào với đúng tài liệu, trang và đoạn của PDF này.",
}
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
    upload_directory: str | Path | None = None,
    max_pdf_bytes: int = MAX_PDF_BYTES,
    max_pdf_pages: int = MAX_PDF_PAGES,
    pipeline=None,
    quiz_bank_path: str | Path | None = None,
    library_directory: str | Path | None = None,
    enable_library: bool = True,
    max_pdf_files: int = MAX_PDF_FILES,
) -> FastAPI:
    mode = api_mode if api_mode is not None else os.getenv("API_MODE", "mock")
    if mode not in ("mock", "rag"):
        raise ValueError("API_MODE cần là mock hoặc rag.")
    database_path = database_path if database_path is not None else os.getenv("DATABASE_PATH", str(PROJECT_ROOT / "data/app.sqlite"))
    metadata_path = Path(metadata_path) if metadata_path is not None else PROJECT_ROOT / "data/source-metadata.json"
    upload_directory = Path(upload_directory if upload_directory is not None else os.getenv("UPLOAD_DIRECTORY", PROJECT_ROOT / "data/uploads"))
    # The mock-mode library: preloaded course PDFs whose T04 metadata is committed, so
    # reader, Q&A and quiz run without the T09 index. RAG mode uses the published index.
    library_directory = Path(library_directory if library_directory is not None else os.getenv("LIBRARY_DIR", PROJECT_ROOT / "data/library"))
    quiz_bank = load_quiz_bank(quiz_bank_path if quiz_bank_path is not None else os.getenv("QUIZ_BANK_PATH", PROJECT_ROOT / "data/quiz-bank.json"))
    if min(max_pdf_bytes, max_pdf_pages, max_pdf_files) < 1:
        raise ValueError("PDF limits must be positive.")
    from reading_sessions.api import create_app as create_session_app, BodyLimit, user_context
    from .pilot import PilotService, install_pilot, pilot_previous_turn
    session_app = create_session_app(database_path if str(database_path) != ":memory:" else PROJECT_ROOT / "data/app.sqlite")

    def seed_library(db) -> dict[str, Path]:
        files: dict[str, Path] = {}
        for path in sorted(library_directory.glob("*.source-metadata.json")):
            metadata = validate("SourceMetadata", json.loads(path.read_text(encoding="utf-8")))
            document = metadata["document"]
            pdf = library_directory.parent / "documents" / document["file_name"]
            if not pdf.is_file() or hashlib.sha256(pdf.read_bytes()).hexdigest() != document["sha256"]:
                LOGGER.warning("Bỏ qua tài liệu thư viện %s: thiếu PDF hoặc SHA-256 không khớp.", document["id"])
                continue
            _seed_database(db, metadata)
            files[document["id"]] = pdf
        return files

    @asynccontextmanager
    async def lifespan(application: FastAPI):
        seed = validate("SourceMetadata", json.loads(metadata_path.read_text(encoding="utf-8")))
        application.state.db = open_database(str(database_path), seed)
        application.state.library_files = {}
        if mode == "mock" and enable_library:
            application.state.library_files = seed_library(application.state.db)
        application.state.db.execute(
            "UPDATE document_uploads SET status = 'failed', error = ?, updated_at = ? WHERE status = 'processing'",
            ("Quá trình xử lý bị gián đoạn; vui lòng tải lên lại.", utc_now()),
        )
        try:
            application.state.pipeline = None
            if mode == "rag":
                from .pipeline import Pipeline
                from rag_generation import GenerationConfig
                config_path = Path(os.getenv("RAG_GENERATION_CONFIG", str(PROJECT_ROOT / "config/generation-m1.json")))
                application.state.pipeline = pipeline or await run_in_threadpool(
                    Pipeline,
                    os.getenv("RAG_INDEX_DIR", str(PROJECT_ROOT / "retrieval/index/hci-dsa-v1")),
                    os.getenv("RAG_DATA_DIR", str(PROJECT_ROOT / "retrieval/data")),
                    os.getenv("RAG_RUNTIME_DIR", str(PROJECT_ROOT / "data/rag-runtime")),
                    GenerationConfig.model_validate_json(config_path.read_text(encoding="utf-8")),
                )
                for metadata in application.state.pipeline.metadata.values():
                    _seed_database(application.state.db, validate("SourceMetadata", metadata))
            visible_seed_ids = (set(application.state.pipeline.indexes) if mode == "rag"
                                else {seed["document"]["id"], *application.state.library_files})
            application.state.seeded_pdf_pages = []
            for row in application.state.db.execute(
                "SELECT id, metadata_json FROM documents WHERE id NOT IN (SELECT document_id FROM document_uploads)"
            ):
                if row["id"] in visible_seed_ids:
                    doc = json.loads(row["metadata_json"])
                    application.state.seeded_pdf_pages.append(doc["page_count"])
            if str(database_path) != ":memory:":
                session_app.state.store.initialize()
                application.state.pilot = PilotService(application, session_app.state.store, mode, PROJECT_ROOT)
                application.state.pilot.initialize()
            yield
        finally:
            if application.state.pilot is not None:
                await application.state.pilot.close()
            application.state.db.close()

    application = FastAPI(
        title="Nhóm 4 - Course Reading Assistant", version=SCHEMA_VERSION,
        lifespan=lifespan, openapi_url="/api/v1/openapi.json",
    )
    application.state.pilot = None
    application.add_middleware(BodyLimit, prefixes=("/api/v1/sessions", "/api/v1/pilot"))
    if str(database_path) == ":memory:":
        def require_file_storage():
            from reading_sessions.store import SessionError
            raise SessionError(503, "PILOT_STORAGE_UNAVAILABLE", "Cần SQLite dạng file để lưu phiên pilot.")
        application.dependency_overrides[user_context] = require_file_storage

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
        rows = application.state.db.execute(
            "SELECT metadata_json FROM documents WHERE id NOT IN "
            "(SELECT document_id FROM document_uploads WHERE status != 'ready') ORDER BY (id = 'hci-reading-sample') DESC, id"
        ).fetchall()
        documents = [json.loads(row["metadata_json"]) for row in rows]
        if mode == "rag":
            documents = [d for d in documents if d["id"] in application.state.pipeline.indexes]
        return json_response("DocumentList", {"documents": documents})

    @application.post("/api/v1/documents/upload")
    async def upload_document(request: Request):
        if not request.headers.get("content-type", "").lower().startswith("multipart/form-data"):
            raise ApiError(415, "UNSUPPORTED_MEDIA_TYPE", "Cần gửi multipart/form-data với file PDF và subject.")
        try:
            async with request.form(max_files=1, max_fields=2, max_part_size=4096) as form:
                file = form.get("file")
                subject = form.get("subject")
                if len(form) != 2 or not isinstance(file, UploadFile) or not isinstance(subject, str):
                    raise ApiError(422, "VALIDATION_ERROR", "Cần đúng hai trường file và subject.")
                subject = subject.strip()
                if not subject or len(subject) > 200:
                    raise ApiError(422, "VALIDATION_ERROR", "Tên môn học phải có 1 đến 200 ký tự.")
                file_name = (file.filename or "").replace("\\", "/").split("/")[-1].strip()
                if not file_name.lower().endswith(".pdf") or len(file_name) > 255:
                    raise ApiError(422, "INVALID_FILE_NAME", "Tên tệp phải kết thúc bằng .pdf và không quá 255 ký tự.")
                try:
                    staged, digest, size = await stage_pdf(file, upload_directory, max_pdf_bytes)
                except UploadValidationError as error:
                    raise ApiError(error.status, error.code, str(error)) from error
        except HTTPException as error:
            raise ApiError(422, "INVALID_MULTIPART", "Biểu mẫu upload không hợp lệ.") from error

        db = application.state.db
        try:
            existing = db.execute("SELECT status FROM document_uploads WHERE document_id = ?", (digest,)).fetchone()
            if existing and existing["status"] == "ready" and not (upload_directory / f"{digest}.pdf").is_file():
                db.execute(
                    "UPDATE document_uploads SET status = 'failed', error = ?, updated_at = ? WHERE document_id = ?",
                    ("Tệp PDF đã lưu không còn tồn tại; vui lòng tải lên lại.", utc_now(), digest),
                )
                existing = None
            if existing and existing["status"] in ("ready", "processing"):
                return json_response("UploadResponse", {"document_id": digest, "status": existing["status"], "duplicate": True}, 200)
            now = utc_now()
            db.execute(
                "INSERT INTO document_uploads (document_id, subject, size_bytes, status, error, created_at, updated_at) "
                "VALUES (?, ?, ?, 'processing', NULL, ?, ?) "
                "ON CONFLICT(document_id) DO UPDATE SET status = 'processing', error = NULL, page_count = NULL, "
                "subject = excluded.subject, size_bytes = excluded.size_bytes, updated_at = excluded.updated_at",
                (digest, subject, size, now, now),
            )
            try:
                pages = await run_in_threadpool(inspect_pdf, staged, max_pdf_pages)
                reserve_upload_pages(db, digest, len(pages), application.state.seeded_pdf_pages,
                                     max_pdf_files, max_pdf_pages)
            except UploadValidationError as error:
                db.execute(
                    "UPDATE document_uploads SET status = 'failed', error = ?, updated_at = ? WHERE document_id = ?",
                    (str(error), utc_now(), digest),
                )
                raise ApiError(error.status, error.code, str(error)) from error
            destination = upload_directory / f"{digest}.pdf"
            created_file = False
            if not destination.exists():
                try:
                    staged.replace(destination)
                except OSError as error:
                    db.execute(
                        "UPDATE document_uploads SET status = 'failed', error = ?, updated_at = ? WHERE document_id = ?",
                        ("Không thể lưu PDF trên đĩa.", utc_now(), digest),
                    )
                    raise ApiError(500, "STORAGE_ERROR", "Không thể lưu PDF trên đĩa.") from error
                created_file = True
            document = {
                "id": digest, "title": Path(file_name).stem, "file_name": file_name,
                "page_count": len(pages), "pdf_url": f"/files/{digest}.pdf", "sha256": digest,
                "subject": subject, "size_bytes": size,
                "provenance": {"kind": "user_uploaded", "author": "Người tải lên", "license": "Chưa xác định", "description": "PDF do người dùng tải lên."},
            }
            rag_metadata = None
            if mode == "rag":
                from .pipeline import PipelineError
                try:
                    rag_metadata = await run_in_threadpool(application.state.pipeline.ingest, destination, document,
                                                           max_bytes=max_pdf_bytes, max_pages=max_pdf_pages)
                    validate("SourceMetadata", rag_metadata)
                except PipelineError as error:
                    db.execute("UPDATE document_uploads SET status = 'failed', error = ?, updated_at = ? WHERE document_id = ?",
                               (str(error), utc_now(), digest))
                    raise ApiError(error.status, error.code, str(error)) from error
            db.execute("BEGIN")
            try:
                db.execute(
                    "INSERT INTO documents (id, metadata_json, seeded_at) VALUES (?, ?, ?) "
                    "ON CONFLICT(id) DO UPDATE SET metadata_json = excluded.metadata_json",
                    (digest, json.dumps(document, ensure_ascii=False), now),
                )
                db.executemany(
                    "INSERT INTO pages (document_id, page_number, width, height, rotation) VALUES (?, ?, ?, ?, ?) "
                    "ON CONFLICT(document_id, page_number) DO UPDATE SET width = excluded.width, height = excluded.height, rotation = excluded.rotation",
                    [(digest, p["page_number"], p["width"], p["height"], p["rotation"]) for p in pages],
                )
                if rag_metadata is not None:
                    db.execute("DELETE FROM sources WHERE document_id = ?", (digest,))
                    db.executemany("INSERT INTO sources (id, document_id, page_number, metadata_json) VALUES (?, ?, ?, ?)",
                        [(s["id"], digest, s["page_number"], json.dumps(s, ensure_ascii=False)) for s in rag_metadata["sources"]])
                db.execute("UPDATE document_uploads SET status = 'ready', updated_at = ? WHERE document_id = ?", (utc_now(), digest))
                db.commit()
            except Exception:
                db.rollback()
                if created_file:
                    destination.unlink(missing_ok=True)
                db.execute(
                    "UPDATE document_uploads SET status = 'failed', error = ?, updated_at = ? WHERE document_id = ?",
                    ("Không thể lưu metadata tài liệu; vui lòng tải lên lại.", utc_now(), digest),
                )
                raise
            return json_response("UploadResponse", {"document_id": digest, "status": "ready", "duplicate": False}, 201)
        finally:
            staged.unlink(missing_ok=True)

    @application.get("/api/v1/documents/{document_id}/status")
    async def document_status(document_id: str):
        row = application.state.db.execute(
            "SELECT status, error, subject, size_bytes, created_at, updated_at FROM document_uploads WHERE document_id = ?",
            (document_id,),
        ).fetchone()
        if row is None:
            if mode == "rag" and document_id in application.state.pipeline.metadata:
                doc = application.state.pipeline.metadata[document_id]["document"]
                return json_response("DocumentStatus", {"document_id": document_id, "status": "ready", "error": None,
                    "subject": doc.get("subject", doc["title"]), "size_bytes": application.state.pipeline.pdf_files[document_id].stat().st_size,
                    "created_at": utc_now(), "updated_at": utc_now()})
            raise ApiError(404, "DOCUMENT_NOT_FOUND", "Không tìm thấy trạng thái tài liệu upload.")
        if row["status"] == "ready" and not (upload_directory / f"{document_id}.pdf").is_file():
            application.state.db.execute(
                "UPDATE document_uploads SET status = 'failed', error = ?, updated_at = ? WHERE document_id = ?",
                ("Tệp PDF đã lưu không còn tồn tại; vui lòng tải lên lại.", utc_now(), document_id),
            )
            row = application.state.db.execute(
                "SELECT status, error, subject, size_bytes, created_at, updated_at FROM document_uploads WHERE document_id = ?",
                (document_id,),
            ).fetchone()
        return json_response("DocumentStatus", {"document_id": document_id, **dict(row)})

    def get_metadata(document_id: str) -> dict:
        upload = application.state.db.execute(
            "SELECT status FROM document_uploads WHERE document_id = ?", (document_id,)
        ).fetchone()
        if upload is not None and upload["status"] != "ready":
            raise ApiError(409, "DOCUMENT_NOT_READY", "Tài liệu chưa sẵn sàng; hãy kiểm tra status.")
        metadata = read_metadata(application.state.db, document_id, SCHEMA_VERSION)
        if metadata is None:
            raise ApiError(404, "DOCUMENT_NOT_FOUND", "Không tìm thấy tài liệu.")
        return metadata

    @application.get("/api/v1/documents/{document_id}/sources")
    async def sources(document_id: str):
        return json_response("SourceMetadata", get_metadata(document_id))

    @application.get("/api/v1/documents/{document_id}/content")
    async def reader_content(document_id: str):
        """Binary reader endpoint, separate from the user's downloadable PDF URL."""
        metadata = get_metadata(document_id)
        if mode == "rag":
            file = application.state.pipeline.pdf_files.get(document_id)
        elif document_id == "hci-reading-sample":
            file = PROJECT_ROOT / "data/hci-reading-sample.pdf"
        elif document_id in application.state.library_files:
            file = application.state.library_files[document_id]
        else:
            file = upload_directory / f"{document_id}.pdf"
        if file is None or not file.is_file():
            raise ApiError(404, "NOT_FOUND", "Không tìm thấy dữ liệu PDF.")
        return FileResponse(file, media_type="application/octet-stream", headers={"Cache-Control": "no-cache"})

    @application.post("/api/v1/questions", status_code=201)
    async def ask_question(request: Request):
        data = await read_json(request, "QuestionRequest")
        if mode == "rag":
            from .pipeline import QuestionInput, PipelineError
            query_id = str(uuid4())
            try:
                payload = QuestionInput.model_validate(data)
                if payload.document_id is not None:
                    get_metadata(payload.document_id)
                previous = pilot_previous_turn.get()
                if previous is None:
                    response, storage_document_id = await run_in_threadpool(application.state.pipeline.ask, payload, query_id)
                else:
                    response, storage_document_id = await run_in_threadpool(
                        application.state.pipeline.ask, payload, query_id, previous_turn=previous)
                validate("QuestionResponse", response)
            except ValidationError as error:
                raise ApiError(422, "VALIDATION_ERROR", "Phạm vi câu hỏi hoặc đoạn chọn không hợp lệ.") from error
            except PipelineError as error:
                raise ApiError(error.status, error.code, str(error), [{"query_id": query_id}]) from error
            application.state.db.execute(
                "INSERT INTO questions (id, document_id, question, level, response_json, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (response["id"], storage_document_id, data["question"], data["level"], json.dumps(response, ensure_ascii=False), response["created_at"]),
            )
            return json_response("QuestionResponse", response, 201)
        if data.get("scope", "document") != "document" or "document_id" not in data:
            raise ApiError(422, "SCOPE_NOT_SUPPORTED", "Chế độ mock chỉ nhận câu hỏi trong một tài liệu.")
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
        if request.query_params.get("scope") == "collection":
            rows = application.state.db.execute(
                "SELECT response_json FROM questions WHERE json_extract(response_json, '$.scope') = 'collection' "
                "ORDER BY created_at DESC, rowid DESC LIMIT 50").fetchall()
            return json_response("HistoryResponse", {"questions": [json.loads(row["response_json"]) for row in rows]})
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

    # ---- Quiz (T11) on the same app, SQLite connection and source metadata ----

    def query_value(request: Request, name: str, *, required: bool = False, limit: int = 200) -> str | None:
        value = request.query_params.get(name)
        if value is None:
            if required:
                raise ApiError(422, "VALIDATION_ERROR", f"Cần query parameter {name}.")
            return None
        if not value or len(value) > limit:
            raise ApiError(422, "VALIDATION_ERROR", f"Query parameter {name} phải có 1 đến {limit} ký tự.")
        return value

    def open_quiz(document_id: str):
        """Metadata and the quiz bound to this exact document, or a clear error."""
        if mode == "rag" and document_id not in application.state.pipeline.indexes:
            raise ApiError(404, "DOCUMENT_NOT_FOUND", "Không tìm thấy tài liệu.")
        metadata = get_metadata(document_id)
        return metadata, resolve_document_quiz(quiz_bank, metadata)

    def select_quiz(metadata: dict, quiz, topic_id: str | None, source_id: str | None) -> list[dict]:
        if not quiz.available:
            raise ApiError(404, "QUIZ_NOT_AVAILABLE", QUIZ_UNAVAILABLE_MESSAGES[quiz.reason])
        if topic_id is not None and not any(q["topic_id"] == topic_id for q in quiz.questions):
            raise ApiError(404, "QUIZ_TOPIC_NOT_FOUND", "Chủ đề quiz không thuộc tài liệu đã chọn.")
        if source_id is not None and not any(s["id"] == source_id for s in metadata["sources"]):
            raise ApiError(400, "SOURCE_NOT_FOUND", "Đoạn nguồn không thuộc tài liệu đã chọn.")
        questions = [
            q for q in quiz.questions
            if (topic_id is None or q["topic_id"] == topic_id)
            and (source_id is None or q["source"]["source_id"] == source_id)
        ]
        if not questions:
            raise ApiError(404, "QUIZ_NOT_FOUND", "Không có câu hỏi quiz nào ứng với chủ đề và đoạn nguồn đã chọn trong tài liệu này.")
        return questions

    @application.get("/api/v1/quizzes/catalog")
    async def quiz_catalog_route(request: Request):
        _, quiz = open_quiz(query_value(request, "document_id", required=True, limit=100))
        return json_response("QuizCatalog", quiz_catalog(quiz))

    @application.get("/api/v1/quizzes")
    async def list_quizzes(request: Request):
        document_id = query_value(request, "document_id", required=True, limit=100)
        topic_id, source_id = query_value(request, "topic_id"), query_value(request, "source_id", limit=150)
        metadata, quiz = open_quiz(document_id)
        questions = select_quiz(metadata, quiz, topic_id, source_id)
        return json_response("QuizList", {
            "document_id": document_id, "topic_id": topic_id, "source_id": source_id,
            "questions": [public_question(q) for q in questions],
        })

    @application.post("/api/v1/quiz-attempts", status_code=201)
    async def submit_quiz(request: Request):
        data = await read_json(request, "QuizAttemptRequest")
        metadata, quiz = open_quiz(data["document_id"])
        topic_id, source_id = data.get("topic_id"), data.get("source_id")
        questions = select_quiz(metadata, quiz, topic_id, source_id)
        submitted = {answer["question_id"]: answer["selected_option"] for answer in data["answers"]}
        if len(submitted) != len(data["answers"]) or set(submitted) != {q["id"] for q in questions}:
            raise ApiError(422, "ANSWERS_MISMATCH", "Cần nộp đúng một đáp án cho mỗi câu hỏi trong quiz đã chọn.")
        try:
            score, results = grade(questions, submitted)
        except ValueError as error:
            raise ApiError(422, "INVALID_OPTION", f"Đáp án không hợp lệ cho câu hỏi {error.args[0]}.") from error
        attempt = {
            "id": str(uuid4()), "document_id": data["document_id"], "topic_id": topic_id, "source_id": source_id,
            "score": score, "answers": results, "created_at": utc_now(),
        }
        validate("QuizAttemptResult", attempt)
        application.state.db.execute(
            "INSERT INTO quiz_attempts (id, document_id, topic_id, source_id, answers_json, score_json, result_json, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (attempt["id"], attempt["document_id"], topic_id or "", source_id,
             json.dumps(data["answers"], ensure_ascii=False), json.dumps(score),
             json.dumps(attempt, ensure_ascii=False), attempt["created_at"]),
        )
        return json_response("QuizAttemptResult", attempt, 201)

    @application.get("/api/v1/quiz-attempts")
    async def quiz_history(request: Request):
        document_id = query_value(request, "document_id", required=True, limit=100)
        open_quiz(document_id)
        rows = application.state.db.execute(
            "SELECT result_json FROM quiz_attempts WHERE document_id = ? ORDER BY created_at DESC, rowid DESC",
            (document_id,),
        )
        attempts = []
        for row in rows:
            attempt = json.loads(row["result_json"])
            try:
                attempts.append(validate("QuizAttemptResult", attempt))
            except ContractError:
                # Attempts saved by the pre-T19 quiz service lack resolved sources; never show them as current.
                LOGGER.warning("Bỏ qua lượt quiz %s: không đúng contract hiện tại.", attempt.get("id"))
            if len(attempts) == 50:
                break
        return json_response("QuizAttemptHistory", {"document_id": document_id, "attempts": attempts})

    install_pilot(application, session_app, PROJECT_ROOT)

    @application.api_route("/{path:path}", methods=["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "TRACE"], include_in_schema=False)
    async def serve_static(request: Request, path: str):
        pathname = request.scope["path"]
        if pathname.startswith("/api/"):
            raise ApiError(404, "NOT_FOUND", "Không tìm thấy API.")
        if request.method not in ("GET", "HEAD"):
            raise ApiError(405, "METHOD_NOT_ALLOWED", "Phương thức không được hỗ trợ.")
        if mode == "rag" and pathname.startswith("/files/"):
            for doc_id, metadata in application.state.pipeline.metadata.items():
                if metadata["document"]["pdf_url"] == pathname:
                    get_metadata(doc_id)
                    file = application.state.pipeline.pdf_files[doc_id]
                    if not file.is_file():
                        raise ApiError(404, "NOT_FOUND", "Không tìm thấy PDF.")
                    return FileResponse(file, media_type="application/pdf", headers={"Cache-Control": "no-cache"})
        library = re.fullmatch(r"/files/([A-Za-z0-9][A-Za-z0-9_.-]{0,99})\.pdf", pathname)
        if library and library.group(1) in application.state.library_files:
            return FileResponse(application.state.library_files[library.group(1)], media_type="application/pdf",
                                headers={"Cache-Control": "no-cache"})
        match = re.fullmatch(r"/files/([a-f0-9]{64})\.pdf", pathname)
        if match:
            row = application.state.db.execute(
                "SELECT status FROM document_uploads WHERE document_id = ?", (match.group(1),)
            ).fetchone()
            if row is None or row["status"] != "ready":
                raise ApiError(404, "NOT_FOUND", "Không tìm thấy PDF.")
            file = upload_directory / f"{match.group(1)}.pdf"
            if not file.is_file():
                raise ApiError(404, "NOT_FOUND", "Không tìm thấy PDF.")
            return FileResponse(file, media_type="application/pdf", headers={"Cache-Control": "no-cache"})
        file = static_file(pathname)
        if file is None or not file.is_file():
            raise ApiError(404, "NOT_FOUND", "Không tìm thấy tài nguyên.")
        return FileResponse(file, media_type=MEDIA_TYPES.get(file.suffix, "application/octet-stream"), headers={"Cache-Control": "no-cache"})

    return application


app = create_app()
