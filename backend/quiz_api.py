import json
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Annotated
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field


PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DATABASE = PROJECT_ROOT / "data" / "app.sqlite"
DEFAULT_QUIZ_BANK = PROJECT_ROOT / "data" / "quiz-bank.json"


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class QuizAnswerInput(StrictModel):
    question_id: str = Field(min_length=1, max_length=100)
    selected_option: str = Field(min_length=1, max_length=20)


class QuizAttemptInput(StrictModel):
    document_id: str = Field(min_length=1, max_length=100)
    topic_id: str = Field(min_length=1, max_length=200)
    source_id: str | None = Field(default=None, min_length=1, max_length=100)
    answers: list[QuizAnswerInput] = Field(min_length=1, max_length=100)


def load_quiz_bank(path: Path) -> list[dict]:
    bank = json.loads(path.read_text(encoding="utf-8"))
    if bank.get("schema_version") != "t03.quiz.v1" or not isinstance(bank.get("questions"), list):
        raise RuntimeError(f"Quiz bank không đúng schema: {path}")

    questions = bank["questions"]
    question_ids = [question.get("id") for question in questions]
    if any(not question_id for question_id in question_ids) or len(question_ids) != len(set(question_ids)):
        raise RuntimeError("Quiz bank có question ID thiếu hoặc trùng.")

    for question in questions:
        source = question.get("source", {})
        options = question.get("options", [])
        option_ids = [option.get("id") for option in options]
        if (
            question.get("type") != "single_choice"
            or not source.get("document_id")
            or source["document_id"] != question.get("document_id", source["document_id"])
            or not options
            or len(option_ids) != len(set(option_ids))
            or question.get("answer") not in option_ids
            or not question.get("explanation")
        ):
            raise RuntimeError(f"Quiz item không hợp lệ: {question.get('id', '<unknown>')}")
    return questions


def connect(database_path: Path) -> sqlite3.Connection:
    connection = sqlite3.connect(database_path, timeout=5)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA busy_timeout = 5000")
    connection.execute("PRAGMA journal_mode = WAL")
    connection.execute(
        """CREATE TABLE IF NOT EXISTS quiz_attempts (
          id TEXT PRIMARY KEY,
          document_id TEXT NOT NULL,
          topic_id TEXT NOT NULL,
          source_id TEXT,
          answers_json TEXT NOT NULL,
          score_json TEXT NOT NULL,
          result_json TEXT NOT NULL,
          created_at TEXT NOT NULL
        )"""
    )
    connection.execute(
        """CREATE INDEX IF NOT EXISTS quiz_attempts_document_created
          ON quiz_attempts(document_id, created_at DESC)"""
    )
    return connection


def utc_timestamp() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def create_app(database_path: Path | None = None, quiz_bank_path: Path | None = None) -> FastAPI:
    configured_database = Path(os.environ.get("DATABASE_PATH", DEFAULT_DATABASE)) if database_path is None else database_path
    configured_bank = Path(os.environ.get("QUIZ_BANK_PATH", DEFAULT_QUIZ_BANK)) if quiz_bank_path is None else quiz_bank_path
    configured_database = configured_database.resolve()
    configured_database.parent.mkdir(parents=True, exist_ok=True)

    app = FastAPI(title="Reading Assistant Quiz API", version="1.0.0", docs_url=None, redoc_url=None)
    app.state.database_path = configured_database
    app.state.questions = load_quiz_bank(configured_bank)

    connection = connect(configured_database)
    connection.close()

    @app.exception_handler(HTTPException)
    async def http_error_handler(_request: Request, error: HTTPException) -> JSONResponse:
        details = error.detail if isinstance(error.detail, list) else None
        message = str(error.detail)
        code = "NOT_FOUND" if error.status_code == 404 else "VALIDATION_ERROR" if error.status_code == 422 else "REQUEST_ERROR"
        payload = {"error": {"code": code, "message": message}}
        if details:
            payload["error"]["details"] = details
        return JSONResponse(status_code=error.status_code, content=payload)

    @app.exception_handler(RequestValidationError)
    async def validation_error_handler(_request: Request, error: RequestValidationError) -> JSONResponse:
        details = [
            {"location": list(item["loc"]), "message": item["msg"], "type": item["type"]}
            for item in error.errors()
        ]
        return JSONResponse(
            status_code=422,
            content={"error": {"code": "VALIDATION_ERROR", "message": "Dữ liệu yêu cầu không đúng schema.", "details": details}},
        )

    @app.exception_handler(sqlite3.Error)
    async def database_error_handler(_request: Request, _error: sqlite3.Error) -> JSONResponse:
        return JSONResponse(
            status_code=500,
            content={"error": {"code": "DATABASE_ERROR", "message": "Không thể lưu hoặc đọc kết quả quiz."}},
        )

    @app.get("/healthz")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/api/v1/quizzes/catalog")
    def quiz_catalog() -> dict[str, list[dict]]:
        questions = app.state.questions
        documents: dict[str, dict] = {}
        topics: dict[tuple[str, str], dict] = {}
        sources: dict[tuple[str, str, str], dict] = {}
        for question in questions:
            document_id = question["source"]["document_id"]
            documents.setdefault(document_id, {"document_id": document_id, "subject": question["subject"], "question_count": 0})
            documents[document_id]["question_count"] += 1
            topic_key = (document_id, question["topic_id"])
            topics.setdefault(topic_key, {
                "document_id": document_id,
                "topic_id": question["topic_id"],
                "subject": question["subject"],
                "question_count": 0,
            })
            topics[topic_key]["question_count"] += 1
            source = question["source"]
            source_key = (document_id, question["topic_id"], source["source_id"])
            sources[source_key] = {**source, "topic_id": question["topic_id"]}

        return {
            "documents": sorted(documents.values(), key=lambda item: item["document_id"]),
            "topics": sorted(topics.values(), key=lambda item: (item["document_id"], item["topic_id"])),
            "sources": sorted(sources.values(), key=lambda item: (item["document_id"], item["topic_id"], item["page_number"], item["source_id"])),
        }

    @app.get("/api/v1/quizzes")
    def list_quizzes(
        document_id: Annotated[str, Query(min_length=1, max_length=100)],
        topic_id: Annotated[str, Query(min_length=1, max_length=200)],
        source_id: Annotated[str | None, Query(min_length=1, max_length=100)] = None,
    ) -> dict[str, list[dict]]:
        questions = [
            question for question in app.state.questions
            if question["source"]["document_id"] == document_id
            and question["topic_id"] == topic_id
            and (source_id is None or question["source"]["source_id"] == source_id)
        ]
        return {
            "questions": [
                {
                    "id": question["id"],
                    "document_id": question["source"]["document_id"],
                    "subject": question["subject"],
                    "topic_id": question["topic_id"],
                    "source": question["source"],
                    "difficulty": question["difficulty"],
                    "type": question["type"],
                    "stem": question["stem"],
                    "options": question["options"],
                    "tags": question["tags"],
                }
                for question in questions
            ]
        }

    @app.post("/api/v1/quiz-attempts", status_code=201)
    def submit_quiz(payload: QuizAttemptInput) -> dict:
        questions = [
            question for question in app.state.questions
            if question["source"]["document_id"] == payload.document_id
            and question["topic_id"] == payload.topic_id
            and (payload.source_id is None or question["source"]["source_id"] == payload.source_id)
        ]
        if not questions:
            raise HTTPException(status_code=404, detail="Không tìm thấy quiz phù hợp với tài liệu, chủ đề và nguồn đã chọn.")

        submitted = {answer.question_id: answer.selected_option for answer in payload.answers}
        expected_ids = {question["id"] for question in questions}
        if len(submitted) != len(payload.answers) or set(submitted) != expected_ids:
            raise HTTPException(status_code=422, detail="Cần nộp đúng một đáp án cho mỗi câu hỏi trong quiz đã chọn.")

        results = []
        for question in questions:
            selected_option = submitted[question["id"]]
            option_ids = {option["id"] for option in question["options"]}
            if selected_option not in option_ids:
                raise HTTPException(status_code=422, detail=f"Đáp án không hợp lệ cho câu hỏi {question['id']}.")
            results.append({
                "question_id": question["id"],
                "selected_option": selected_option,
                "correct_option": question["answer"],
                "is_correct": selected_option == question["answer"],
                "explanation": question["explanation"],
                "source": question["source"],
            })

        correct = sum(result["is_correct"] for result in results)
        score = {"correct": correct, "total": len(results), "percentage": round(correct * 100 / len(results), 2)}
        created_at = utc_timestamp()
        result = {
            "id": str(uuid4()),
            "document_id": payload.document_id,
            "topic_id": payload.topic_id,
            "source_id": payload.source_id,
            "score": score,
            "answers": results,
            "created_at": created_at,
        }
        connection = connect(app.state.database_path)
        try:
            connection.execute(
                """INSERT INTO quiz_attempts
                   (id, document_id, topic_id, source_id, answers_json, score_json, result_json, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    result["id"],
                    result["document_id"],
                    result["topic_id"],
                    result["source_id"],
                    json.dumps([answer.model_dump() for answer in payload.answers], ensure_ascii=False),
                    json.dumps(score),
                    json.dumps(result, ensure_ascii=False),
                    created_at,
                ),
            )
            connection.commit()
        except sqlite3.Error:
            connection.rollback()
            raise
        finally:
            connection.close()
        return result

    @app.get("/api/v1/quiz-attempts")
    def quiz_history(
        document_id: Annotated[str, Query(min_length=1, max_length=100)],
    ) -> dict[str, list[dict]]:
        connection = connect(app.state.database_path)
        try:
            rows = connection.execute(
                """SELECT result_json FROM quiz_attempts
                   WHERE document_id = ? ORDER BY created_at DESC, rowid DESC LIMIT 50""",
                (document_id,),
            ).fetchall()
        finally:
            connection.close()
        return {"attempts": [json.loads(row["result_json"]) for row in rows]}

    return app


app = create_app()
