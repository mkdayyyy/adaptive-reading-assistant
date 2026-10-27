import io
import json
import re
import shutil
import tempfile
import unittest
from pathlib import Path

from pypdf import PdfReader, PdfWriter
from pypdf.generic import NameObject, NumberObject
from reportlab.pdfgen import canvas
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont

from pdf_processing import ChunkConfig, process_pdf, resolve_source, to_source_metadata
from pdf_processing.__main__ import main

ROOT = Path(__file__).resolve().parents[2]
PROVENANCE = {"kind": "self_authored", "author": "Test fixture", "license": "CC0-1.0",
              "description": "Synthetic fixture for source mapping tests."}


def pdf_bytes(texts, *, unicode=False, scan_pages=()):
    stream = io.BytesIO()
    c = canvas.Canvas(stream, pagesize=(612, 792), invariant=1)
    font = "Helvetica"
    if unicode:
        candidates = [Path("C:/Windows/Fonts/arial.ttf"),
                      Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")]
        font_path = next((p for p in candidates if p.exists()), None)
        if font_path is None:
            raise unittest.SkipTest("A Unicode TrueType font is needed for this fixture.")
        if "FixtureUnicode" not in pdfmetrics.getRegisteredFontNames():
            pdfmetrics.registerFont(TTFont("FixtureUnicode", str(font_path)))
        font = "FixtureUnicode"
    for index, text in enumerate(texts, 1):
        if index in scan_pages:
            # Embedded image without text, distinct from a genuinely blank page.
            from PIL import Image
            from reportlab.lib.utils import ImageReader
            c.drawImage(ImageReader(Image.new("RGB", (20, 20), "gray")), 40, 40, width=500, height=700)
        elif text is not None:
            c.setFont(font, 20)
            c.drawString(50, 742, "Reading notes")
            c.setFont(font, 12)
            for n, line in enumerate(text.split("\n")):
                c.drawString(50, 690 - n * 20, line)
            c.drawString(50, 20, f"Page {index}")
        c.showPage()
    c.save()
    return stream.getvalue()


def assert_contract(test, payload, schema, definitions):
    """Check the subset used by SourceMetadata against the actual T03 definitions."""
    if "$ref" in schema:
        return assert_contract(test, payload, definitions[schema["$ref"].split("/")[-1]], definitions)
    if "const" in schema:
        test.assertEqual(payload, schema["const"])
    if "enum" in schema:
        test.assertIn(payload, schema["enum"])
    kind = schema.get("type")
    if kind == "object":
        test.assertIsInstance(payload, dict)
        test.assertTrue(set(schema.get("required", ())).issubset(payload))
        if schema.get("additionalProperties") is False:
            test.assertTrue(set(payload).issubset(schema["properties"]))
        for key, value in payload.items():
            assert_contract(test, value, schema["properties"][key], definitions)
    elif kind == "array":
        test.assertIsInstance(payload, list)
        test.assertGreaterEqual(len(payload), schema.get("minItems", 0))
        for value in payload:
            assert_contract(test, value, schema["items"], definitions)
    elif kind == "string":
        test.assertIsInstance(payload, str)
        test.assertGreaterEqual(len(payload), schema.get("minLength", 0))
        if "pattern" in schema:
            test.assertRegex(payload, schema["pattern"])
    elif kind in {"integer", "number"}:
        test.assertIsInstance(payload, int if kind == "integer" else (int, float))
        test.assertNotIsInstance(payload, bool)
        if "minimum" in schema:
            test.assertGreaterEqual(payload, schema["minimum"])
        if "exclusiveMinimum" in schema:
            test.assertGreater(payload, schema["exclusiveMinimum"])


class PDFProcessingTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="t04-test-")
        self.directory = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def pdf(self, name="sample.pdf", texts=("Memory stores facts and experiences.",), **kwargs):
        path = self.directory / name
        path.write_bytes(pdf_bytes(texts, **kwargs))
        return path

    def test_vietnamese_english_and_real_boxes(self):
        result = process_pdf(self.pdf(texts=("Tri giác thị giác: tiếp nhận và diễn giải.\nMemory stores facts.",), unicode=True))
        self.assertEqual(result.status, "processed")
        text = "\n".join(c["text"] for c in result.chunks)
        self.assertIn("Tri giác thị giác", text)
        self.assertIn("Memory stores facts", text)
        for chunk in result.chunks:
            page = result.pages[chunk["page_number"] - 1]
            self.assertEqual(chunk["text"], "\n".join(s["text"] for s in chunk["spans"]))
            for box in chunk["bounding_boxes"]:
                self.assertGreaterEqual(box["x"], 0)
                self.assertGreaterEqual(box["y"], 0)
                self.assertLessEqual(box["x"] + box["width"], page["width"] + 1e-5)
                self.assertLessEqual(box["y"] + box["height"], page["height"] + 1e-5)

    def test_contract_adapter_matches_actual_t03_schema(self):
        result = process_pdf(self.pdf())
        metadata = to_source_metadata(result, PROVENANCE)
        defs = json.loads((ROOT / "contracts/schemas.json").read_text(encoding="utf-8"))["$defs"]
        assert_contract(self, metadata, defs["SourceMetadata"], defs)
        self.assertNotIn("source_id", metadata["sources"][0])
        self.assertEqual(metadata["sources"][0]["id"], result.chunks[0]["source_id"])
        with self.assertRaises(ValueError):
            to_source_metadata(result, {"author": "Missing provenance"})

    def test_source_ids_stable_across_paths_and_change_with_content_or_config(self):
        original = self.pdf()
        copy = self.directory / "renamed.pdf"
        shutil.copyfile(original, copy)
        first = process_pdf(original)
        self.assertEqual(first.chunks, process_pdf(copy).chunks)
        other = process_pdf(self.pdf("other.pdf", texts=("Different content with the same display name.",)))
        changed = process_pdf(original, config=ChunkConfig(max_chars=500))
        self.assertNotEqual(first.chunks[0]["source_id"], other.chunks[0]["source_id"])
        self.assertNotEqual(first.chunks[0]["source_id"], changed.chunks[0]["source_id"])

    def test_page_mapping_and_cross_document_source_rejection(self):
        path = self.pdf(texts=("Page one content.", "Page two content."))
        mapping = [{"page_number": 1, "original_page_number": 19}, {"page_number": 2, "original_page_number": 20}]
        result = process_pdf(path, document_id="dsa", page_mapping=mapping)
        for c in result.chunks:
            self.assertEqual(c["original_page_number"], c["page_number"] + 18)
            self.assertIs(resolve_source(result, c["source_id"]), c)
        other = process_pdf(path, document_id="different-document")
        with self.assertRaises(KeyError):
            resolve_source(other, result.chunks[0]["source_id"])
        with self.assertRaises(ValueError):
            process_pdf(path, page_mapping=mapping[:1])

    def test_chunk_boundaries_overlap_and_maximum_length(self):
        lines = [f"Line {i:02d} has enough content to test a stable overlap boundary." for i in range(18)]
        result = process_pdf(self.pdf(texts=("\n".join(lines),)), config=ChunkConfig(max_chars=180, overlap_lines=1))
        self.assertGreater(len(result.chunks), 2)
        covered = set()
        for c in result.chunks:
            self.assertLessEqual(len(c["text"]), 180)
            self.assertEqual(c["page_number"], 1)
            covered.update(c["text"].splitlines())
        self.assertTrue(set(lines).issubset(covered))
        self.assertEqual(result.chunks[0]["spans"][-1], result.chunks[1]["spans"][0])

    def test_rotation_90_180_270_uses_unrotated_coordinates(self):
        path = self.pdf()
        original = process_pdf(path)
        for rotation in (90, 180, 270):
            with self.subTest(rotation=rotation):
                reader = PdfReader(path)
                reader.pages[0].rotate(rotation)
                writer = PdfWriter()
                writer.add_page(reader.pages[0])
                rotated = self.directory / f"rotated-{rotation}.pdf"
                writer.write(rotated)
                before = rotated.read_bytes()
                result = process_pdf(rotated)
                self.assertEqual(result.status, "processed")
                self.assertEqual(result.pages[0]["rotation"], rotation)
                self.assertEqual(result.pages[0]["width"], 612)
                self.assertEqual(result.pages[0]["height"], 792)
                self.assertEqual(result.chunks[0]["bbox"], original.chunks[0]["bbox"])
                self.assertEqual(result.chunks[0]["text"], original.chunks[0]["text"])
                self.assertEqual(rotated.read_bytes(), before)

    def test_scan_is_unsupported_and_cannot_export_ready_sources(self):
        result = process_pdf(self.pdf(texts=(None,), scan_pages=(1,)))
        self.assertEqual(result.status, "unsupported")
        self.assertEqual(result.error["code"], "PDF_SCAN_REQUIRES_OCR")
        self.assertEqual(result.error["details"]["page_numbers"], [1])
        self.assertFalse(result.chunks)
        with self.assertRaises(ValueError):
            to_source_metadata(result, PROVENANCE)
        with self.assertRaises(ValueError):
            resolve_source(result, "invented")

    def test_mixed_scan_never_reports_partial_ready(self):
        result = process_pdf(self.pdf(texts=("Text page.", None), scan_pages=(2,)))
        self.assertEqual(result.status, "unsupported")
        self.assertEqual(result.error["details"]["page_numbers"], [2])
        self.assertFalse(result.chunks)

    def test_blank_page_is_distinct_from_scan(self):
        result = process_pdf(self.pdf(texts=(None, "Usable text on second page.")))
        self.assertEqual(result.status, "processed")
        self.assertEqual(result.pages[0]["text_status"], "blank")
        self.assertEqual({c["page_number"] for c in result.chunks}, {2})
        blank = process_pdf(self.pdf("blank.pdf", texts=(None,)))
        self.assertEqual(blank.status, "unsupported")
        self.assertEqual(blank.error["code"], "PDF_NO_EXTRACTABLE_TEXT")

    def test_corrupt_missing_and_hash_mismatch(self):
        path = self.directory / "invalid.pdf"
        path.write_bytes(b"not a PDF")
        self.assertEqual(process_pdf(path).status, "error")
        self.assertEqual(process_pdf(self.directory / "missing.pdf").status, "error")
        mismatch = process_pdf(self.pdf(), expected_sha256="0" * 64)
        self.assertEqual(mismatch.error["code"], "PDF_HASH_MISMATCH")

    def test_encrypted_and_nonstandard_geometry_are_explicitly_unsupported(self):
        path = self.pdf()
        reader = PdfReader(path)
        writer = PdfWriter()
        writer.add_page(reader.pages[0])
        writer.encrypt("test-password")
        encrypted = self.directory / "encrypted.pdf"
        writer.write(encrypted)
        self.assertEqual(process_pdf(encrypted).error["code"], "PDF_ENCRYPTED")
        writer = PdfWriter()
        writer.add_page(PdfReader(path).pages[0])
        writer.pages[0][NameObject("/UserUnit")] = NumberObject(2)
        special = self.directory / "unit.pdf"
        writer.write(special)
        self.assertEqual(process_pdf(special).error["code"], "PDF_NONSTANDARD_GEOMETRY")

    def test_limits_and_invalid_config(self):
        path = self.pdf(texts=("First.", "Second."))
        self.assertEqual(process_pdf(path, config=ChunkConfig(max_pages=1)).error["code"], "PDF_TOO_MANY_PAGES")
        self.assertEqual(process_pdf(path, config=ChunkConfig(max_bytes=100)).error["code"], "PDF_TOO_LARGE")
        with self.assertRaises(ValueError):
            ChunkConfig(max_chars=0)
        with self.assertRaises(ValueError):
            ChunkConfig(overlap_lines=10)

    def test_cli_writes_unsupported_report_and_rejects_existing_output(self):
        path = self.pdf(texts=(None,), scan_pages=(1,))
        output = self.directory / "output"
        self.assertEqual(main(["--pdf", str(path), "--out", str(output)]), 2)
        self.assertIsNone(json.loads((output / "source-metadata.json").read_text(encoding="utf-8")))
        before = (output / "processing.json").read_bytes()
        with self.assertRaises(SystemExit):
            main(["--pdf", str(path), "--out", str(output)])
        self.assertEqual((output / "processing.json").read_bytes(), before)

    def test_repeated_footer_removed_but_available_in_page_metadata(self):
        result = process_pdf(self.pdf(texts=("First content.", "Second content.")))
        self.assertNotIn("Page 1", "\n".join(c["text"] for c in result.chunks))
        self.assertTrue(any(line["text"] == "Page 1" for line in result.pages[0]["excluded_lines"]))

    def test_large_bullet_is_not_attached_to_a_distant_side_note(self):
        pdf_bytes(("Register Unicode fixture font.",), unicode=True)
        stream = io.BytesIO()
        c = canvas.Canvas(stream, pagesize=(612, 792), invariant=1)
        c.setFont("FixtureUnicode", 12)
        c.drawString(380, 420, "Side note in another region.")
        c.drawString(95, 400, "Main bullet content on the left.")
        c.setFont("FixtureUnicode", 40)
        c.drawString(50, 400, "•")
        c.showPage()
        c.save()
        path = self.directory / "bullet.pdf"
        path.write_bytes(stream.getvalue())
        result = process_pdf(path)
        self.assertEqual(result.status, "processed")
        spans = [s for chunk in result.chunks for s in chunk["spans"]]
        self.assertTrue(any("•" in s["text"] and "Main bullet" in s["text"] for s in spans))
        self.assertFalse(any("•" in s["text"] and "Side note" in s["text"] for s in spans))

    def test_original_page_offset_is_part_of_the_source_identity(self):
        path = self.pdf()
        normal = process_pdf(path)
        offset = process_pdf(path, original_start=19)
        self.assertEqual(offset.chunks[0]["original_page_number"], 19)
        self.assertNotEqual(normal.chunks[0]["source_id"], offset.chunks[0]["source_id"])
        with self.assertRaises(ValueError):
            ChunkConfig(overlap_lines=1.5)

    def test_two_columns_keep_attribute_values_with_their_own_labels(self):
        stream = io.BytesIO()
        c = canvas.Canvas(stream, pagesize=(612, 792), invariant=1)
        c.setFont("Helvetica", 12)
        for x, heading, rows in [(50, "DOG", ["Fixed", "legs: 4", "sound: bark"]),
                                  (350, "COLLIE", ["Fixed", "breed: DOG", "type: sheepdog"])]:
            c.drawString(x, 500, heading)
            for i, text in enumerate(rows):
                c.drawString(x, 480 - i * 20, text)
        c.showPage()
        c.save()
        path = self.directory / "columns.pdf"
        path.write_bytes(stream.getvalue())
        result = process_pdf(path)
        texts = [chunk["text"] for chunk in result.chunks]
        self.assertTrue(any("DOG" in text and "legs: 4" in text for text in texts))
        self.assertTrue(any("COLLIE" in text and "breed: DOG" in text for text in texts))
        self.assertFalse(any("legs: 4" in text and "breed: DOG" in text for text in texts))

    def test_large_intro_bullet_remains_body_not_section_heading(self):
        pdf_bytes(("Register font.",), unicode=True)
        stream = io.BytesIO()
        c = canvas.Canvas(stream, pagesize=(612, 792), invariant=1)
        c.setFont("FixtureUnicode", 24)
        c.drawString(50, 742, "Scripts")
        c.setFont("FixtureUnicode", 20)
        c.drawString(50, 650, "• Elements can be filled with information.")
        c.setFont("FixtureUnicode", 12)
        for y in (620, 600, 580):
            c.drawString(50, y, "A complete example supplies additional context and several details.")
        c.showPage()
        c.save()
        path = self.directory / "intro.pdf"
        path.write_bytes(stream.getvalue())
        result = process_pdf(path)
        self.assertNotIn("Elements", result.pages[0]["section"])
        self.assertIn("Elements can be filled", "\n".join(x["text"] for x in result.chunks))

    def test_short_fragments_exercises_and_formulas_are_not_standalone_evidence(self):
        from pdf_processing.quality import annotate_quality
        examples = [("i", "Algorithm"), ("A. one\nB. two", "Quiz"),
                    ("Worst case makes ∼ 1 n2 compares\n2", "Analysis"),
                    ("IF a dog is growling\nTHEN run away", "Production rules")]
        chunks = [{"source_id": str(i), "document_id": "doc", "page_number": 1,
                   "section": section, "text": text} for i, (text, section) in enumerate(examples)]
        annotate_quality(chunks)
        self.assertEqual([x["retrieval_eligible"] for x in chunks], [False, False, False, True])
        self.assertEqual(chunks[0]["text"], "i")

    def test_context_references_never_cross_page_or_document(self):
        from pdf_processing.quality import annotate_quality
        chunks = [
            {"source_id": "fragment", "document_id": "a", "page_number": 1, "section": "same", "text": "i"},
            {"source_id": "local", "document_id": "a", "page_number": 1, "section": "same", "text": "Memory can store facts and experiences."},
            {"source_id": "other-page", "document_id": "a", "page_number": 2, "section": "same", "text": "Memory can store facts and experiences."},
            {"source_id": "other-doc", "document_id": "b", "page_number": 1, "section": "same", "text": "Memory can store facts and experiences."}]
        annotate_quality(chunks)
        self.assertEqual(chunks[0]["page_context_source_ids"], ["local"])

    def test_font_change_and_wide_gap_keep_side_note_separate(self):
        stream = io.BytesIO()
        c = canvas.Canvas(stream, pagesize=(612, 792), invariant=1)
        c.setFont("Helvetica", 12)
        c.drawString(50, 500, "A paragraph can explain the principle.")
        c.setFont("Times-Italic", 10)
        c.drawString(300, 500, "Side note on the right")
        c.showPage()
        c.save()
        path = self.directory / "side-note.pdf"
        path.write_bytes(stream.getvalue())
        result = process_pdf(path)
        self.assertTrue(any("Side note" in x["text"] for x in result.chunks))
        self.assertFalse(any("Side note" in x["text"] and "paragraph" in x["text"] for x in result.chunks))


if __name__ == "__main__":
    unittest.main()
