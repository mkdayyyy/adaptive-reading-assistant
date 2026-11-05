from __future__ import annotations

import hashlib
import io
import json
import math
import re
import statistics
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import pdfplumber
from pdfminer.pdfexceptions import PDFException
from pypdf import PdfReader, PdfWriter
from pypdf.errors import PdfReadError
from .quality import annotate_quality

PROCESSOR_VERSION = "1.1.0"
COORDINATE_SYSTEM = "pdf_points_top_left"


@dataclass(frozen=True)
class ChunkConfig:
    max_chars: int = 1000
    overlap_lines: int = 1
    max_pages: int = 100
    max_bytes: int = 5_000_000

    def __post_init__(self):
        if any(type(v) is not int for v in asdict(self).values()):
            raise ValueError("Chunk configuration values must be integers.")
        if not 120 <= self.max_chars <= 12000:
            raise ValueError("max_chars must be between 120 and 12000.")
        if not 0 <= self.overlap_lines <= 5:
            raise ValueError("overlap_lines must be between 0 and 5.")
        if self.max_pages < 1 or self.max_bytes < 1:
            raise ValueError("Resource limits must be positive.")


@dataclass
class ProcessingResult:
    status: str
    document: dict[str, Any]
    config: dict[str, Any]
    pages: list[dict] = field(default_factory=list)
    chunks: list[dict] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    error: dict | None = None
    processor_version: str = PROCESSOR_VERSION

    def to_dict(self):
        return asdict(self)


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _rect(x0, top, x1, bottom):
    # Round outwards: rounding inwards can drop a character during a crop check.
    x0 = max(0, math.nextafter(math.floor(x0 * 1e6) / 1e6, -math.inf))
    top = max(0, math.nextafter(math.floor(top * 1e6) / 1e6, -math.inf))
    x1 = math.nextafter(math.ceil(x1 * 1e6) / 1e6, math.inf)
    bottom = math.nextafter(math.ceil(bottom * 1e6) / 1e6, math.inf)
    return {"x": x0, "y": top, "width": math.nextafter(x1 - x0, math.inf),
            "height": math.nextafter(bottom - top, math.inf)}


def _union(boxes):
    return _rect(min(b["x"] for b in boxes), min(b["y"] for b in boxes),
                 max(b["x"] + b["width"] for b in boxes),
                 max(b["y"] + b["height"] for b in boxes))


def _line(words):
    words = sorted(words, key=lambda w: w["bbox"]["x"])
    return {"text": " ".join(w["text"] for w in words),
            "bbox": _union([w["bbox"] for w in words]), "words": words,
            "font_size": statistics.median(w["font_size"] for w in words)}


def _lines(page, max_chars):
    words = []
    for word in page.dedupe_chars(tolerance=1).extract_words(
            x_tolerance=2, y_tolerance=3, return_chars=True):
        text = word["text"].strip()
        if not text:
            continue
        box = _rect(max(0, word["x0"]), max(0, word["top"]),
                    min(float(page.width), word["x1"]), min(float(page.height), word["bottom"]))
        if box["width"] <= 0 or box["height"] <= 0:
            continue
        words.append({"text": text, "bbox": box,
                      "font_size": statistics.median(float(c["size"]) for c in word["chars"]),
                      "font_name": word["chars"][0].get("fontname", "")})
    rows = []
    markers = {"\uf06c", "\uf076", "・", "•", "‣", "◦", "▪", "●", "○"}
    # Large bullet glyphs have a different font ascent. Assign them after text
    # rows exist, otherwise they can pull a nearby side-note into the wrong row.
    regular = [w for w in words if w["text"] not in markers]
    for word in sorted(regular, key=lambda w: (w["bbox"]["y"], w["bbox"]["x"])):
        center = word["bbox"]["y"] + word["bbox"]["height"] / 2
        best = None
        for row in reversed(rows[-4:]):
            ref = statistics.median(w["bbox"]["y"] + w["bbox"]["height"] / 2 for w in row)
            height = statistics.median(w["bbox"]["height"] for w in row)
            if abs(center - ref) <= max(3, max(height, word["bbox"]["height"]) * .45):
                best = row
                break
        if best is None:
            rows.append([word])
        else:
            best.append(word)
    for marker in [w for w in words if w["text"] in markers]:
        box = marker["bbox"]
        center = box["y"] + box["height"] / 2
        matches = []
        for row in rows:
            for word in row:
                other = word["bbox"]
                gap = other["x"] - box["x"]
                delta = abs(center - (other["y"] + other["height"] / 2))
                if 0 <= gap <= max(120, marker["font_size"] * 3) and delta <= max(box["height"], other["height"]) * .6:
                    matches.append((delta + gap * .1, row))
        if matches:
            min(matches, key=lambda pair: pair[0])[1].append(marker)
        else:
            rows.append([marker])
    lines, column_splits = [], 0
    for row in rows:
        row.sort(key=lambda w: w["bbox"]["x"])
        groups, current = [], []
        for word in row:
            gap = word["bbox"]["x"] - (current[-1]["bbox"]["x"] + current[-1]["bbox"]["width"]) if current else 0
            # CID fonts need not expose a family name. A font change plus a wide
            # gap can still distinguish a side note from the paragraph beside it.
            style_break = bool(current and current[-1]["font_name"] != word["font_name"]
                               and gap > min(current[-1]["font_size"], word["font_size"]) * 1.2)
            if current and (gap > max(48, word["font_size"] * 4) or style_break):
                groups.append(current)
                current = []
                column_splits += 1
            # Split long lines at a real word boundary; never invent a smaller box.
            if current and len(" ".join(w["text"] for w in current + [word])) > max_chars:
                groups.append(current)
                current = []
            current.append(word)
        if current:
            groups.append(current)
        lines.extend(_line(g) for g in groups)
    return sorted(lines, key=lambda line: (line["bbox"]["y"], line["bbox"]["x"])), column_splits


def _edge_key(text):
    return re.sub(r"\d+", "#", re.sub(r"\s+", " ", text).casefold())


def _page_chunks(lines, section, config):
    """Pack adjacent lines, keeping page/section and geometric block boundaries."""
    if not lines:
        return []
    blocks = []
    for line in lines:
        candidates = []
        for current in blocks:
            last = current[-1]["bbox"]
            box = line["bbox"]
            gap = box["y"] - (last["y"] + last["height"])
            overlap = min(box["x"] + box["width"], last["x"] + last["width"]) - max(box["x"], last["x"])
            same_column = (overlap >= min(box["width"], last["width"]) * .15 or
                           abs(box["x"] - last["x"]) <= max(16, min(box["height"], last["height"]) * 1.5))
            same_row_separate = (abs(box["y"] - last["y"]) < 3 and
                                 box["x"] > last["x"] + last["width"] + 6)
            if same_column and not same_row_separate and gap <= max(48, last["height"] * 2.5):
                candidates.append((max(0, gap) + abs(box["x"] - last["x"]) * .2, current))
        if candidates:
            min(candidates, key=lambda pair: pair[0])[1].append(line)
        else:
            blocks.append([line])
    chunks = []
    for block in blocks:
        start = 0
        while start < len(block):
            end, size = start, 0
            while end < len(block):
                needed = len(block[end]["text"]) + (1 if end > start else 0)
                if end > start and size + needed > config.max_chars:
                    break
                size += needed
                end += 1
            spans = block[start:end]
            chunks.append({"text": "\n".join(s["text"] for s in spans), "section": section,
                           "bbox": _union([s["bbox"] for s in spans]),
                           "bounding_boxes": [s["bbox"] for s in spans], "spans": spans})
            if end == len(block):
                break
            start = max(start + 1, end - config.overlap_lines)
    return chunks


def process_pdf(path, *, document_id=None, title=None, config=None, page_mapping=None, original_start=1,
                expected_sha256=None) -> ProcessingResult:
    """Return processed/unsupported/error. Never report indexing or OCR success.

    Text comes only from the PDF text layer. All chunks are page-local. Rotation
    is removed in memory for extraction; returned boxes use the original page's
    unrotated MediaBox, matching the T03 Source coordinate contract.
    A mixed text/scan document is unsupported as a whole, preventing partial ready.
    """
    path = Path(path)
    config = config or ChunkConfig()
    result = ProcessingResult("error", {"file_name": path.name}, asdict(config))

    def fail(status, code, message, **details):
        result.status = status
        result.chunks = []
        result.error = {"code": code, "message": message, "details": details}
        return result

    try:
        if path.stat().st_size > config.max_bytes:
            return fail("unsupported", "PDF_TOO_LARGE", "PDF exceeds configured byte limit.")
        raw = path.read_bytes()
        digest = _digest(raw)
        doc_id = document_id or "doc-" + digest
        if not isinstance(doc_id, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,99}", doc_id):
            raise ValueError("document_id must be 1-100 URL-safe characters.")
        result.document.update(id=doc_id, sha256=digest, title=title or path.stem)
        if expected_sha256 and digest != expected_sha256:
            return fail("error", "PDF_HASH_MISMATCH", "PDF differs from the supplied manifest.")
        reader = PdfReader(io.BytesIO(raw))
        if reader.is_encrypted:
            return fail("unsupported", "PDF_ENCRYPTED", "Encrypted PDFs require a separately approved decryption step.")
        count = len(reader.pages)
        result.document["page_count"] = count
        if not count:
            return fail("unsupported", "PDF_NO_PAGES", "PDF has no pages.")
        if count > config.max_pages:
            return fail("unsupported", "PDF_TOO_MANY_PAGES", "PDF exceeds configured page limit.")
        if type(original_start) is not int or original_start < 1:
            raise ValueError("original_start must be a positive integer.")
        if page_mapping is not None and original_start != 1:
            raise ValueError("Use either page_mapping or original_start, not both.")
        if page_mapping is None:
            mapping = list(range(original_start, original_start + count))
        else:
            if (len(page_mapping) != count or
                    [x.get("page_number") for x in page_mapping] != list(range(1, count + 1)) or
                    any(type(x.get("original_page_number")) is not int or x["original_page_number"] < 1 for x in page_mapping)):
                raise ValueError("page_mapping must map every 1-based PDF page to a positive original page.")
            mapping = [x["original_page_number"] for x in page_mapping]
        rotations = []
        for number, page in enumerate(reader.pages, 1):
            rotation = page.rotation % 360
            if rotation not in {0, 90, 180, 270}:
                return fail("unsupported", "PDF_ROTATION", "Page rotation must be a multiple of 90.", page_number=number)
            if float(page.mediabox.left) != 0 or float(page.mediabox.bottom) != 0 or float(page.get("/UserUnit", 1)) != 1:
                return fail("unsupported", "PDF_NONSTANDARD_GEOMETRY",
                            "Nonzero MediaBox origins or non-unit UserUnit need an explicit viewer mapping.", page_number=number)
            rotations.append(rotation)
        extraction_bytes = raw
        if any(rotations):
            writer = PdfWriter()
            for page, rotation in zip(reader.pages, rotations):
                if rotation:
                    page.rotate(-rotation)
                writer.add_page(page)
            stream = io.BytesIO()
            writer.write(stream)
            extraction_bytes = stream.getvalue()
        all_lines, scan_pages = [], []
        with pdfplumber.open(io.BytesIO(extraction_bytes)) as pdf:
            for number, page in enumerate(pdf.pages, 1):
                lines, columns = _lines(page, config.max_chars)
                readable = any(any(c.isalnum() for c in line["text"]) for line in lines)
                image_only = bool(page.images) and not any(any(c.isalpha() for c in line["text"]) for line in lines)
                page_info = {"page_number": number, "original_page_number": mapping[number - 1],
                             "width": float(page.width), "height": float(page.height), "rotation": rotations[number - 1],
                             "text_status": "scan_requires_ocr" if image_only else ("text" if readable else "blank"),
                             "text": "\n".join(line["text"] for line in lines),
                             "section": "", "excluded_lines": [], "warnings": []}
                if image_only:
                    scan_pages.append(number)
                if columns:
                    page_info["warnings"].append("Separated wide horizontal gaps; complex multi-column reading order needs review.")
                if page.images:
                    page_info["warnings"].append("Only text-layer content was extracted; image content was not interpreted.")
                result.pages.append(page_info)
                all_lines.append(lines)
        if scan_pages:
            return fail("unsupported", "PDF_SCAN_REQUIRES_OCR", "Image-only pages require OCR; no document marked ready.", page_numbers=scan_pages)
        if not any(p["text_status"] == "text" for p in result.pages):
            return fail("unsupported", "PDF_NO_EXTRACTABLE_TEXT", "No extractable text; OCR is not implemented.")
        # Repeated edge text is metadata, not paragraph content. Keep page text intact.
        footers = {}
        for info, lines in zip(result.pages, all_lines):
            for line in lines:
                if line["bbox"]["y"] > info["height"] * .9:
                    footers.setdefault(_edge_key(line["text"]), set()).add(info["page_number"])
        threshold = max(2, math.ceil(count * .5))
        identity = _digest(json.dumps({"document_id": doc_id, "sha256": digest,
                                      "processor": PROCESSOR_VERSION, "pdfplumber": pdfplumber.__version__,
                                      "config": asdict(config), "page_mapping": mapping}, sort_keys=True).encode())[:24]
        for info, lines in zip(result.pages, all_lines):
            body = []
            for line in lines:
                edge = line["bbox"]["y"] > info["height"] * .9
                key = _edge_key(line["text"])
                if edge and (len(footers.get(key, ())) >= threshold or
                             re.fullmatch(r"(?:page\s*)?\d+", line["text"], flags=re.I)):
                    info["excluded_lines"].append({"text": line["text"], "bbox": line["bbox"], "reason": "footer"})
                else:
                    body.append(line)
            font_sizes = [w["font_size"] for line in body for w in line["words"]]
            typical = statistics.median(font_sizes) if font_sizes else 0
            headings = [line for line in body if line["bbox"]["y"] < info["height"] * .25 and
                        line["font_size"] >= typical * 1.15 and
                        not re.match(r"^[\uf06c\uf076・•‣◦▪●○]", line["text"])]
            if not headings and body and body[0]["bbox"]["y"] < info["height"] * .12 and len(body[0]["text"]) < 100:
                headings = [body[0]]
            heading_ids = {id(line) for line in headings}
            section = " / ".join(line["text"] for line in headings) or f"{result.document['title']} - page {info['page_number']}"
            info["section"] = section
            content = [line for line in body if id(line) not in heading_ids]
            # A heading-only page is still text, but never supplies unseen diagram labels.
            if not content:
                content = body
            if len(" ".join(line["text"] for line in content)) < 80:
                info["warnings"].append("Limited text: do not infer diagram, animation, or formula content absent from the text layer.")
            for index, chunk in enumerate(_page_chunks(content, section, config), 1):
                text_hash = _digest(chunk["text"].encode())[:12]
                chunk.update(source_id=f"src-{identity}-p{info['page_number']:04d}-c{index:04d}-{text_hash}",
                             document_id=doc_id, document_sha256=digest, page_number=info["page_number"],
                             original_page_number=info["original_page_number"], coordinate_system=COORDINATE_SYSTEM,
                             section_bounding_boxes=[line["bbox"] for line in headings])
                chunk["limited_text"] = len(chunk["text"]) < 80
                if len(chunk["text"]) > config.max_chars:
                    info["warnings"].append("A single unsplittable word exceeds max_chars; retained with its real box.")
                result.chunks.append(chunk)
        if not result.chunks:
            return fail("unsupported", "PDF_NO_CHUNKS", "No source chunks could be extracted.")
        annotate_quality(result.chunks)
        result.status = "processed"
        result.warnings = ["No OCR or image understanding. Formula/code layout may require review.",
                           "processed means extraction complete; no embedding or retrieval index was created."]
        return result
    except (OSError, PdfReadError, PDFException) as exc:
        return fail("error", "PDF_READ_ERROR", str(exc))


def resolve_source(result: ProcessingResult, source_id: str):
    """Resolve only within this document; callers must not accept invented IDs."""
    if result.status != "processed":
        raise ValueError("Only processed documents have usable sources.")
    for chunk in result.chunks:
        if chunk["source_id"] == source_id:
            return chunk
    raise KeyError(source_id)


def to_source_metadata(result: ProcessingResult, provenance: dict) -> dict:
    """Adapter to the exact T03 SourceMetadata schema, without extra chunk fields."""
    if result.status != "processed":
        raise ValueError("Unsupported or failed PDFs cannot expose ready source metadata.")
    if (set(provenance) != {"kind", "author", "license", "description"} or
            provenance["kind"] not in {"self_authored", "licensed_source"} or
            any(not isinstance(provenance[k], str) or not provenance[k].strip() for k in provenance)):
        raise ValueError("Supply explicit provenance; do not invent author or license.")
    doc = result.document
    return {"schema_version": "1.0.0", "document": {
        "id": doc["id"], "title": doc["title"], "file_name": doc["file_name"],
        "page_count": doc["page_count"], "pdf_url": f"/files/{doc['id']}.pdf",
        "sha256": doc["sha256"], "provenance": dict(provenance)},
        "pages": [{k: p[k] for k in ("page_number", "width", "height", "rotation")} for p in result.pages],
        "sources": [{"id": c["source_id"], **{k: c[k] for k in (
            "document_id", "page_number", "bbox", "coordinate_system", "text", "section")}} for c in result.chunks]}
