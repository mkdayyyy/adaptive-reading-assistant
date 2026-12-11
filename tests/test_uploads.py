"""Upload, storage, and processing state regression tests."""

from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from fastapi.testclient import TestClient
from pypdf import PdfWriter

from backend.app import create_app
from backend.contracts import PROJECT_ROOT, validate


SAMPLE = (PROJECT_ROOT / "data/hci-reading-sample.pdf").read_bytes()
BASE = "/api/v1"


def blank_pdf(pages, title):
    output = BytesIO()
    writer = PdfWriter()
    writer.add_metadata({"/Title": title})
    for _ in range(pages):
        writer.add_blank_page(612, 792)
    writer.write(output)
    return output.getvalue()


class UploadTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.app = create_app(database_path=self.root / "app.sqlite", upload_directory=self.root / "uploads", enable_library=False)
        self.client = TestClient(self.app)
        self.client.__enter__()

    def tearDown(self):
        self.client.__exit__(None, None, None)
        self.temp.cleanup()

    def upload(self, content=SAMPLE, name="notes.pdf", subject="Tương tác người máy"):
        return self.client.post(f"{BASE}/documents/upload", files={"file": (name, content, "application/pdf")}, data={"subject": subject})

    def test_distinct_contents_same_name_and_duplicate_upload(self):
        first = self.upload()
        self.assertEqual(first.status_code, 201, first.text)
        first_body = validate("UploadResponse", first.json())
        self.assertEqual(first_body["document_id"], sha256(SAMPLE).hexdigest())
        self.assertEqual(first_body["status"], "ready")
        self.assertFalse(first_body["duplicate"])
        second_content = SAMPLE + b"\n% another upload\n"
        second = self.upload(second_content)
        self.assertEqual(second.status_code, 201, second.text)
        second_body = validate("UploadResponse", second.json())
        self.assertNotEqual(first_body["document_id"], second_body["document_id"])
        duplicate = self.upload()
        self.assertEqual(duplicate.status_code, 200, duplicate.text)
        self.assertTrue(duplicate.json()["duplicate"])
        self.assertEqual(duplicate.json()["document_id"], first_body["document_id"])
        documents = validate("DocumentList", self.client.get(f"{BASE}/documents").json())["documents"]
        self.assertEqual(len(documents), 3)  # Two uploads plus the seeded sample.
        for document_id, content in ((first_body["document_id"], SAMPLE), (second_body["document_id"], second_content)):
            self.assertEqual((self.root / "uploads" / f"{document_id}.pdf").read_bytes(), content)
            self.assertEqual(self.client.get(f"/files/{document_id}.pdf").content, content)
            status = validate("DocumentStatus", self.client.get(f"{BASE}/documents/{document_id}/status").json())
            self.assertEqual(status["status"], "ready")
            self.assertIsNone(status["error"])
        self.assertEqual(self.app.state.db.execute("SELECT COUNT(*) FROM document_uploads").fetchone()[0], 2)
        metadata = self.client.get(f"{BASE}/documents/{first_body['document_id']}/sources")
        self.assertEqual(metadata.status_code, 200, metadata.text)
        self.assertEqual(validate("SourceMetadata", metadata.json())["sources"], [])

    def test_bad_inputs_and_limits(self):
        cases = [
            (self.upload(b"", "empty.pdf"), 422, "EMPTY_FILE"),
            (self.upload(b"not a PDF"), 422, "INVALID_PDF"),
            (self.upload(SAMPLE, "notes.txt"), 422, "INVALID_FILE_NAME"),
            (self.upload(SAMPLE, subject=" "), 422, "VALIDATION_ERROR"),
            (self.client.post(f"{BASE}/documents/upload", json={}), 415, "UNSUPPORTED_MEDIA_TYPE"),
        ]
        for response, code, error in cases:
            with self.subTest(error=error):
                self.assertEqual(response.status_code, code, response.text)
                self.assertEqual(validate("ErrorResponse", response.json())["error"]["code"], error)
        broken = self.upload(b"%PDF-broken")
        self.assertEqual(broken.status_code, 422, broken.text)
        self.assertEqual(broken.json()["error"]["code"], "INVALID_PDF")
        failed = validate("DocumentStatus", self.client.get(f"{BASE}/documents/{sha256(b'%PDF-broken').hexdigest()}/status").json())
        self.assertEqual(failed["status"], "failed")
        self.assertTrue(failed["error"])
        self.assertEqual(self.client.get(f"/files/{sha256(b'%PDF-broken').hexdigest()}.pdf").status_code, 404)
        self.assertEqual(self.client.get(f"{BASE}/documents/{sha256(b'%PDF-broken').hexdigest()}/sources").status_code, 409)
        self.assertEqual(list((self.root / "uploads").glob("*.tmp")), [])

    def test_size_and_page_limits(self):
        with TemporaryDirectory() as directory:
            app = create_app(database_path=Path(directory) / "db.sqlite", upload_directory=Path(directory) / "uploads", max_pdf_bytes=len(SAMPLE)-1, max_pdf_pages=1)
            with TestClient(app) as client:
                size = client.post(f"{BASE}/documents/upload", files={"file": ("a.pdf", SAMPLE)}, data={"subject": "Bất kỳ môn nào"})
                self.assertEqual(size.status_code, 413, size.text)
                self.assertEqual(size.json()["error"]["code"], "FILE_TOO_LARGE")
            app = create_app(database_path=Path(directory) / "db.sqlite", upload_directory=Path(directory) / "uploads", max_pdf_pages=1)
            with TestClient(app) as client:
                pages = client.post(f"{BASE}/documents/upload", files={"file": ("a.pdf", SAMPLE)}, data={"subject": "Bất kỳ môn nào"})
                self.assertEqual(pages.status_code, 413, pages.text)
                self.assertEqual(pages.json()["error"]["code"], "TOO_MANY_PAGES")
                self.assertEqual(client.get(f"{BASE}/documents/{sha256(SAMPLE).hexdigest()}/status").json()["status"], "failed")

    def test_collection_limits_keep_duplicates_and_release_rejected_slots(self):
        # One two-page bundled file plus four uploads adds up to five PDFs/100 pages.
        for i, pages in enumerate((24, 24, 25, 25)):
            content = blank_pdf(pages, f"part {i}")
            self.assertEqual(self.upload(content).status_code, 201)
        self.assertTrue(self.upload(content).json()["duplicate"])
        extra = self.upload(blank_pdf(1, "sixth file"))
        self.assertEqual((extra.status_code, extra.json()["error"]["code"]), (413, "TOO_MANY_FILES"))

    def test_concurrent_uploads_share_the_collection_page_budget(self):
        def upload(i):
            return self.upload(blank_pdf(50, f"parallel {i}"))
        with ThreadPoolExecutor(max_workers=2) as pool:
            responses = list(pool.map(upload, range(2)))
        self.assertEqual(sorted(r.status_code for r in responses), [201, 413])
        self.assertEqual(next(r for r in responses if r.status_code == 413).json()["error"]["code"],
                         "COLLECTION_TOO_MANY_PAGES")
        self.assertEqual(self.upload(blank_pdf(48, "uses remaining budget")).status_code, 201)
        self.assertEqual(self.upload(blank_pdf(1, "101st page")).status_code, 413)

    def test_restart_keeps_metadata_and_marks_interrupted_processing_failed(self):
        uploaded = self.upload(subject="Tên môn tự do")
        document_id = uploaded.json()["document_id"]
        self.app.state.db.execute("UPDATE document_uploads SET status = 'processing' WHERE document_id = ?", (document_id,))
        self.client.__exit__(None, None, None)
        self.client = TestClient(create_app(database_path=self.root / "app.sqlite", upload_directory=self.root / "uploads", enable_library=False))
        self.client.__enter__()
        status = self.client.get(f"{BASE}/documents/{document_id}/status").json()
        self.assertEqual(status["status"], "failed")
        self.assertIn("gián đoạn", status["error"])
        self.assertEqual(self.client.get(f"/files/{document_id}.pdf").status_code, 404)

    def test_missing_stored_file_changes_status_and_can_be_reuploaded(self):
        document_id = self.upload().json()["document_id"]
        (self.root / "uploads" / f"{document_id}.pdf").unlink()
        status = self.client.get(f"{BASE}/documents/{document_id}/status").json()
        self.assertEqual(status["status"], "failed")
        self.assertTrue(status["error"])
        self.assertNotIn(document_id, [item["id"] for item in self.client.get(f"{BASE}/documents").json()["documents"]])
        retry = self.upload()
        self.assertEqual(retry.status_code, 201, retry.text)
        self.assertFalse(retry.json()["duplicate"])
        self.assertEqual(self.client.get(f"{BASE}/documents/{document_id}/status").json()["status"], "ready")


if __name__ == "__main__":
    unittest.main()
