"""Bounded PDF upload and page inspection helpers."""

import hashlib
import math
from pathlib import Path
from tempfile import NamedTemporaryFile

import pdfplumber
from fastapi import UploadFile


class UploadValidationError(ValueError):
    def __init__(self, code: str, message: str, status: int = 422):
        super().__init__(message)
        self.code, self.status = code, status


def reserve_upload_pages(db, document_id, page_count, seeded_pages, max_files, max_total_pages):
    # Concurrent uploads must see reservations even while the PDFs are being indexed.
    db.execute("BEGIN IMMEDIATE")
    try:
        count, pages = db.execute(
            """SELECT count(*), coalesce(sum(coalesce(u.page_count, json_extract(d.metadata_json, '$.page_count'))), 0)
               FROM document_uploads u LEFT JOIN documents d ON d.id = u.document_id
               WHERE u.document_id != ? AND
                 (u.status = 'ready' OR (u.status = 'processing' AND u.page_count IS NOT NULL))""",
            (document_id,),
        ).fetchone()
        if len(seeded_pages) + count >= max_files:
            raise UploadValidationError("TOO_MANY_FILES", f"Bộ tài liệu chỉ chứa tối đa {max_files} PDF.", 413)
        if sum(seeded_pages) + pages + page_count > max_total_pages:
            raise UploadValidationError("COLLECTION_TOO_MANY_PAGES", f"Bộ tài liệu chỉ chứa tối đa {max_total_pages} trang.", 413)
        db.execute("UPDATE document_uploads SET page_count = ? WHERE document_id = ?", (page_count, document_id))
        db.commit()
    except BaseException:
        db.rollback()
        raise


async def stage_pdf(file: UploadFile, directory: Path, max_bytes: int) -> tuple[Path, str, int]:
    directory.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256()
    size = 0
    with NamedTemporaryFile(dir=directory, prefix=".upload-", suffix=".tmp", delete=False) as output:
        staged = Path(output.name)
    try:
        with staged.open("wb") as output:
            while chunk := await file.read(1024 * 1024):
                size += len(chunk)
                if size > max_bytes:
                    raise UploadValidationError("FILE_TOO_LARGE", f"PDF vượt quá {max_bytes} byte.", 413)
                digest.update(chunk)
                output.write(chunk)
    except BaseException:
        staged.unlink(missing_ok=True)
        raise
    if size == 0:
        staged.unlink(missing_ok=True)
        raise UploadValidationError("EMPTY_FILE", "PDF không được rỗng.")
    with staged.open("rb") as input_file:
        signature = input_file.read(5)
    if signature != b"%PDF-":
        staged.unlink(missing_ok=True)
        raise UploadValidationError("INVALID_PDF", "Tệp không có cấu trúc PDF hợp lệ.")
    return staged, digest.hexdigest(), size


def inspect_pdf(path: Path, max_pages: int) -> list[dict]:
    try:
        with pdfplumber.open(path) as pdf:
            count = len(pdf.pages)
            if count == 0:
                raise UploadValidationError("INVALID_PDF", "PDF không có trang nào.")
            if count > max_pages:
                raise UploadValidationError("TOO_MANY_PAGES", f"PDF vượt quá {max_pages} trang.", 413)
            pages = []
            for number, page in enumerate(pdf.pages, 1):
                width, height = float(page.width), float(page.height)
                if not math.isfinite(width) or not math.isfinite(height) or width <= 0 or height <= 0:
                    raise UploadValidationError("INVALID_PDF", "Kích thước trang PDF không hợp lệ.")
                rotation = int(page.rotation or 0) % 360
                if rotation not in (0, 90, 180, 270):
                    raise UploadValidationError("INVALID_PDF", "Góc xoay trang PDF không được hỗ trợ.")
                pages.append({"page_number": number, "width": width, "height": height, "rotation": rotation})
            return pages
    except UploadValidationError:
        raise
    except Exception as error:
        raise UploadValidationError("INVALID_PDF", "Không thể đọc PDF; tệp có thể bị hỏng hoặc được mã hóa.") from error
