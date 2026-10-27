"""Offline T04 verification against the actual PDFs. Does not read dev/holdout."""
import argparse
import hashlib
import json
import math
import sys
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pdfplumber

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from pdf_processing import ChunkConfig, process_pdf


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def require(condition, message):
    if not condition:
        raise ValueError(message)


def region(page, box):
    # Numerical tolerance only, 0.00001 PDF point; not a text search window.
    eps = .00001
    return (max(0, box["x"] - eps), max(0, box["y"] - eps),
            min(page.width, box["x"] + box["width"] + eps),
            min(page.height, box["y"] + box["height"] + eps))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--results", type=Path, required=True)
    parser.add_argument("--visual-dir", type=Path, help="Optional annotated PNGs for the selected real HCI/DSA pages.")
    args = parser.parse_args()
    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    schema_path = ROOT / "contracts/schemas.json"
    defs = json.loads(schema_path.read_text(encoding="utf-8"))["$defs"]
    report = {"checked_at": datetime.now(timezone(timedelta(hours=7))).isoformat(),
              "status": "passed", "coordinate_tolerance_points": .00001,
              "schema_sha256": sha(schema_path),
              "processor_sha256": sha(ROOT / "pdf_processing/core.py"),
              "quality_rules_sha256": sha(ROOT / "pdf_processing/quality.py"),
              "documents": [], "word_crops_checked": 0, "span_crops_checked": 0,
              "span_order_differences": 0, "api_calls": 0, "holdout_questions_read": False}
    seen = set()
    for doc in manifest["documents"]:
        folder = args.results / doc["document_id"]
        result = json.loads((folder / "processing.json").read_text(encoding="utf-8"))
        metadata = json.loads((folder / "source-metadata.json").read_text(encoding="utf-8"))
        chunks = json.loads((folder / "chunks.json").read_text(encoding="utf-8"))
        path = args.manifest.parent / doc["file_path"]
        require(sha(path) == doc["sha256"] == result["document"]["sha256"], "Original PDF hash changed.")
        require(result["status"] == "processed" and chunks == result["chunks"], "Not a complete processed result.")
        require(len(result["pages"]) == len(metadata["pages"]) == doc["page_count"], "Page count mismatch.")
        for value, definition in [(metadata, "SourceMetadata"), (metadata["document"], "Document")]:
            require(set(value) == set(defs[definition]["required"]), "Contract fields mismatch: " + definition)
        require(metadata["schema_version"] == "1.0.0", "Contract version mismatch.")
        by_source = {s["id"]: s for s in metadata["sources"]}
        require(len(by_source) == len(chunks), "Duplicate/missing API sources.")
        repeated = process_pdf(path, document_id=doc["document_id"], title=doc["title"],
                               page_mapping=doc["selection"]["page_mapping"], config=ChunkConfig(**result["config"]))
        require(repeated.status == "processed" and repeated.chunks == chunks, "Processing is not deterministic.")
        with pdfplumber.open(path) as pdf:
            pages = [p.dedupe_chars(tolerance=1) for p in pdf.pages]
            for chunk in chunks:
                sid = chunk["source_id"]
                require(sid not in seen and len(sid) <= 100, "Duplicate or oversized source ID.")
                seen.add(sid)
                source = by_source[sid]
                require(set(source) == set(defs["Source"]["required"]), "Source contract fields mismatch.")
                require(source["document_id"] == chunk["document_id"] == doc["document_id"], "Wrong document.")
                require(source["text"] == chunk["text"] and source["bbox"] == chunk["bbox"], "Adapter changed source.")
                require(source["coordinate_system"] == "pdf_points_top_left", "Wrong coordinate system.")
                number = chunk["page_number"]
                require(doc["selection"]["page_mapping"][number-1]["original_page_number"] == chunk["original_page_number"], "Wrong original page.")
                page = pages[number - 1]
                require(chunk["text"] == "\n".join(s["text"] for s in chunk["spans"]), "Span/text mismatch.")
                for box in [chunk["bbox"]] + chunk["bounding_boxes"]:
                    require(set(box) == set(defs["BoundingBox"]["required"]), "Wrong box fields.")
                    require(all(math.isfinite(v) for v in box.values()), "Non-finite coordinates.")
                    require(box["x"] >= 0 and box["y"] >= 0 and box["width"] > 0 and box["height"] > 0, "Invalid box.")
                    require(box["x"] + box["width"] <= page.width + .00001 and
                            box["y"] + box["height"] <= page.height + .00001, "Box outside page.")
                for span in chunk["spans"]:
                    actual = page.within_bbox(region(page, span["bbox"])).extract_text(x_tolerance=2, y_tolerance=3) or ""
                    require(Counter(actual.split()) == Counter(span["text"].split()), f"Span crop mismatch: {sid}")
                    report["span_crops_checked"] += 1
                    if " ".join(actual.split()) != " ".join(span["text"].split()):
                        report["span_order_differences"] += 1
                    for word in span["words"]:
                        actual = page.within_bbox(region(page, word["bbox"])).extract_text(x_tolerance=2, y_tolerance=3) or ""
                        require("".join(actual.split()) == "".join(word["text"].split()), f"Word crop mismatch: {sid}")
                        report["word_crops_checked"] += 1
            if args.visual_dir:
                chosen = {"hci-the-human": [4, 15, 19, 20], "dsa-elementary-sorts": [3, 9, 11, 16]}.get(doc["document_id"], [1])
                args.visual_dir.mkdir(parents=True, exist_ok=True)
                for number in chosen:
                    if number > len(pdf.pages):
                        continue
                    rendered = pdf.pages[number-1].to_image(resolution=120)
                    for chunk in [c for c in chunks if c["page_number"] == number]:
                        rendered.draw_rect(region(pdf.pages[number-1], chunk["bbox"]), fill=None, stroke="red", stroke_width=1)
                        for box in chunk["bounding_boxes"]:
                            rendered.draw_rect(region(pdf.pages[number-1], box), fill=None, stroke="blue", stroke_width=1)
                    rendered.save(args.visual_dir / f"{doc['document_id']}-p{number:02d}.png")
        report["documents"].append({"document_id": doc["document_id"], "pages": len(result["pages"]),
                                     "chunks": len(chunks), "limited_text_chunks": sum(c["limited_text"] for c in chunks),
                                     "retrieval_eligible_chunks": sum(c["retrieval_eligible"] for c in chunks),
                                     "context_only_chunks": sum(not c["retrieval_eligible"] for c in chunks),
                                     "deterministic_ids_and_geometry": True, "input_pdf_unchanged": True,
                                     "vietnamese_present": any("tình tiết" in c["text"] for c in chunks),
                                     "english_present": any("sort" in c["text"] or "memory" in c["text"] for c in chunks)})
    report["note"] = "Word crops match text. Span token multisets also match; bullet/superscript ordering can differ from extract_text. Formula/code semantics and arbitrary multi-column reading order are not certified."
    (args.results / "verification.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    main()
