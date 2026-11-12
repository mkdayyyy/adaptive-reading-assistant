"""SQLite persistence, compatible with the application's existing database files."""

import json
from datetime import datetime, timezone
from pathlib import Path
import re
import sqlite3
from typing import Any


MIGRATIONS_DIRECTORY = Path(__file__).resolve().parent / "migrations"


def _timestamp() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def open_database(database_path: str | Path, metadata: dict[str, Any]) -> sqlite3.Connection:
    """Apply migrations and seed metadata without changing saved learning history.

    Autocommit matches the old server's single-statement writes. Explicit
    transactions keep each migration and each metadata seed atomic.
    """
    database_path = str(database_path)
    if database_path != ":memory:":
        Path(database_path).parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(database_path, isolation_level=None, check_same_thread=False)
    db.row_factory = sqlite3.Row
    try:
        db.execute("PRAGMA foreign_keys = ON")
        db.execute("PRAGMA busy_timeout = 5000")
        if database_path != ":memory:":
            db.execute("PRAGMA journal_mode = WAL")
        db.execute(
            "CREATE TABLE IF NOT EXISTS schema_migrations "
            "(version TEXT PRIMARY KEY, applied_at TEXT NOT NULL)"
        )
        migrations = sorted(
            path for path in MIGRATIONS_DIRECTORY.iterdir()
            if re.fullmatch(r"\d+.*\.sql", path.name)
        )
        for migration in migrations:
            if db.execute(
                "SELECT version FROM schema_migrations WHERE version = ?",
                (migration.name,),
            ).fetchone():
                continue
            try:
                # executescript commits a pending transaction before executing.
                # Start BEGIN inside the script so the migration and marker
                # belong to one transaction and both roll back on failure.
                db.executescript("BEGIN;\n" + migration.read_text(encoding="utf-8"))
                db.execute(
                    "INSERT INTO schema_migrations (version, applied_at) VALUES (?, ?)",
                    (migration.name, _timestamp()),
                )
                db.commit()
            except Exception:
                db.rollback()
                raise
        _seed_database(db, metadata)
        return db
    except Exception:
        db.close()
        raise


def _seed_database(db: sqlite3.Connection, metadata: dict[str, Any]) -> None:
    db.execute("BEGIN")
    try:
        document_id = metadata["document"]["id"]
        db.execute(
            """INSERT INTO documents (id, metadata_json, seeded_at) VALUES (?, ?, ?)
               ON CONFLICT(id) DO UPDATE SET metadata_json = excluded.metadata_json""",
            (document_id, _json(metadata["document"]), _timestamp()),
        )
        for page in metadata["pages"]:
            db.execute(
                """INSERT INTO pages (document_id, page_number, width, height, rotation)
                   VALUES (?, ?, ?, ?, ?)
                   ON CONFLICT(document_id, page_number) DO UPDATE SET
                     width = excluded.width, height = excluded.height,
                     rotation = excluded.rotation""",
                (document_id, page["page_number"], page["width"], page["height"], page["rotation"]),
            )
        # The seed is the whole truth for this document. Drop sources left by an
        # earlier seed (e.g. the mock library, before a RAG index replaced it) so
        # one passage is never listed under two IDs.
        current_ids = [source["id"] for source in metadata["sources"]]
        db.execute(
            "DELETE FROM sources WHERE document_id = ? AND id NOT IN (SELECT value FROM json_each(?))",
            (document_id, _json(current_ids)),
        )
        for source in metadata["sources"]:
            db.execute(
                """INSERT INTO sources (id, document_id, page_number, metadata_json)
                   VALUES (?, ?, ?, ?)
                   ON CONFLICT(id) DO UPDATE SET document_id = excluded.document_id,
                     page_number = excluded.page_number, metadata_json = excluded.metadata_json""",
                (source["id"], source["document_id"], source["page_number"], _json(source)),
            )
        db.commit()
    except Exception:
        db.rollback()
        raise


def read_metadata(
    db: sqlite3.Connection, document_id: str, schema_version: str
) -> dict[str, Any] | None:
    document = db.execute(
        "SELECT metadata_json FROM documents WHERE id = ?", (document_id,)
    ).fetchone()
    if document is None:
        return None
    pages = db.execute(
        "SELECT page_number, width, height, rotation FROM pages "
        "WHERE document_id = ? ORDER BY page_number",
        (document_id,),
    ).fetchall()
    sources = db.execute(
        "SELECT metadata_json FROM sources WHERE document_id = ? ORDER BY page_number, id",
        (document_id,),
    ).fetchall()
    return {
        "schema_version": schema_version,
        "document": json.loads(document["metadata_json"]),
        "pages": [dict(page) for page in pages],
        "sources": [json.loads(source["metadata_json"]) for source in sources],
    }
