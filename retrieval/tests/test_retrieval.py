"""Offline contract/error tests. Synthetic vectors are not retrieval evaluation."""

import copy
import hashlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

from rag_retrieval.core import (DIMENSIONS, GeminiEmbedder, Retriever, build_index,
                                load_bundle, normalized, read_json, write_json)


def vector(x, y=0):
    return [x, y] + [0.0] * (DIMENSIONS - 2)


class FakeEmbedder:
    model = "gemini-embedding-2"
    dimensions = DIMENSIONS

    def __init__(self):
        self.calls = 0

    def embed(self, text):
        self.calls += 1
        return vector(0, 1) if "second body" in text else vector(1, 0)


class RetrievalTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        self.bundle, self.index = root / "bundle", root / "index"
        self.bundle.mkdir()
        pdf = b"synthetic fixture, not a PDF evaluation input"
        (self.bundle / "fixture.pdf").write_bytes(pdf)
        document = {"id": "fixture", "title": "Fixture", "file_name": "fixture.pdf", "page_count": 1,
                    "pdf_url": "/files/fixture.pdf", "sha256": hashlib.sha256(pdf).hexdigest()}
        chunks = []
        for sid, text, eligible in [("first", "first body", True), ("second", "second body", True), ("context", "figure label", False)]:
            chunks.append({"source_id": sid, "document_id": "fixture", "document_sha256": document["sha256"],
                           "page_number": 1, "original_page_number": 19, "section": "Section", "text": text,
                           "bbox": {"x": 0, "y": 0, "width": 10, "height": 10}, "bounding_boxes": [],
                           "coordinate_system": "pdf_points_top_left", "content_type": "prose" if eligible else "label_fragment",
                           "retrieval_eligible": eligible, "quality_warnings": [],
                           "page_context_source_ids": ["first"] if not eligible else []})
        self.source_keys = ("document_id", "page_number", "text", "bbox", "coordinate_system", "section")
        write_json(self.bundle / "chunks.json", chunks)
        write_json(self.bundle / "source-metadata.json", {"document": document,
                   "sources": [{"id": c["source_id"], **{k: c[k] for k in self.source_keys}} for c in chunks]})
        self.fake = FakeEmbedder()

    def build(self):
        build_index(self.bundle, self.index, self.fake)
        return Retriever(self.index, self.fake)

    def test_cosine_rank_and_scale_invariance(self):
        retriever = self.build()
        a = retriever.search_vector(vector(0.1, 0.9))
        b = retriever.search_vector(vector(1, 9))
        self.assertEqual([r["source_id"] for r in a], ["second", "first"])
        self.assertAlmostEqual(a[0]["score"], b[0]["score"])

    def test_context_only_never_ranked_and_reverse_context_mapping(self):
        results = self.build().search_vector(vector(1, 0))
        self.assertEqual([r["source_id"] for r in results], ["first", "second"])
        self.assertEqual([c["source_id"] for c in results[0]["context_sources"]], ["context"])
        self.assertEqual(results[1]["context_sources"], [])

    def test_context_does_not_cross_sections(self):
        chunks = read_json(self.bundle / "chunks.json")
        chunks[2]["section"] = "Other section"
        write_json(self.bundle / "chunks.json", chunks)
        metadata = read_json(self.bundle / "source-metadata.json")
        metadata["sources"][2]["section"] = "Other section"
        write_json(self.bundle / "source-metadata.json", metadata)
        self.assertEqual(self.build().search_vector(vector(1))[0]["context_sources"], [])

    def test_persistence_and_original_source_geometry(self):
        self.build()
        retriever = Retriever(self.index, self.fake)
        hit = retriever.retrieve("first", "fixture", 1)[0]
        self.assertEqual(hit["original_page_number"], 19)
        self.assertEqual(hit["pdf_url"], "/files/fixture.pdf")
        self.assertEqual(hit["bbox"]["width"], 10)
        hit["bbox"]["width"] = 999
        self.assertEqual(retriever.retrieve("first", "fixture", 1)[0]["bbox"]["width"], 10)

    def test_invalid_queries_rejected_before_network(self):
        retriever = self.build()
        calls = self.fake.calls
        for args in [("question", "other", 5), (" ", "fixture", 5), ("x" * 1001, "fixture", 5), ("question", "fixture", True), ("question", "fixture", 0)]:
            with self.assertRaises(ValueError):
                retriever.retrieve(*args)
        self.assertEqual(self.fake.calls, calls)

    def test_invalid_vectors(self):
        for values in [[1.0], vector(0), vector(float("nan")), vector(float("inf")), vector(True)]:
            with self.assertRaises(ValueError):
                normalized(values, DIMENSIONS)

    def test_checksum_tamper_rejected(self):
        self.build()
        with (self.index / "vectors.json").open("a") as stream:
            stream.write(" ")
        with self.assertRaisesRegex(ValueError, "checksum"):
            Retriever(self.index, self.fake)

    def test_pdf_mismatch_rejected(self):
        (self.bundle / "fixture.pdf").write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "hash"):
            load_bundle(self.bundle)

    def test_source_metadata_mismatch_rejected(self):
        metadata = read_json(self.bundle / "source-metadata.json")
        metadata["sources"][0]["text"] = "other"
        write_json(self.bundle / "source-metadata.json", metadata)
        with self.assertRaisesRegex(ValueError, "mismatch"):
            load_bundle(self.bundle)

    def test_old_release_without_eligibility_rejected(self):
        chunks = read_json(self.bundle / "chunks.json")
        chunks[0].pop("retrieval_eligible")
        write_json(self.bundle / "chunks.json", chunks)
        with self.assertRaisesRegex(ValueError, "release"):
            load_bundle(self.bundle)

    def test_failed_build_not_loadable_and_can_resume(self):
        with patch.object(self.fake, "embed", side_effect=RuntimeError("interrupted")):
            with self.assertRaises(RuntimeError):
                build_index(self.bundle, self.index, self.fake)
        self.assertFalse((self.index / "config.json").exists())
        self.assertEqual(read_json(self.index / "build-status.json")["status"], "failed")
        build_index(self.bundle, self.index, self.fake)
        self.assertEqual(len(Retriever(self.index, self.fake).vectors), 2)
        with self.assertRaises(FileExistsError):
            build_index(self.bundle, self.index, self.fake)

    def test_duplicate_vector_ids_rejected_even_with_updated_checksum(self):
        self.build()
        records = read_json(self.index / "vectors.json")
        records[1] = copy.deepcopy(records[0])
        write_json(self.index / "vectors.json", records)
        cfg = read_json(self.index / "config.json")
        cfg["index_sha256"]["vectors.json"] = hashlib.sha256((self.index / "vectors.json").read_bytes()).hexdigest()
        write_json(self.index / "config.json", cfg)
        with self.assertRaisesRegex(ValueError, "mapping"):
            Retriever(self.index, self.fake)


class ClientTests(unittest.TestCase):
    def test_cache_replays_exact_request_without_key(self):
        with tempfile.TemporaryDirectory() as temp:
            response = io.BytesIO(json.dumps({"embedding": {"values": vector(1)}}).encode())
            response.status = 200
            with patch("rag_retrieval.core.urlopen", return_value=response) as call:
                client = GeminiEmbedder("test-key-not-a-credential", audit_dir=temp, delay=0)
                original = client.embed("document")
                self.assertEqual(call.call_count, 1)
            cached = GeminiEmbedder("", audit_dir=temp, delay=0)
            self.assertEqual(cached.embed("document"), original)
            self.assertEqual(cached.calls, 0)
            with self.assertRaisesRegex(ValueError, "GEMINI_API_KEY"):
                cached.embed("different document")
            self.assertNotIn("test-key-not-a-credential", next(Path(temp).glob("*.json")).read_text())

    def test_bad_provider_vector_not_cached_as_success(self):
        with tempfile.TemporaryDirectory() as temp:
            response = io.BytesIO(b'{"embedding":{"values":[0,0]}}')
            response.status = 200
            with patch("rag_retrieval.core.urlopen", return_value=response):
                with self.assertRaises(RuntimeError):
                    GeminiEmbedder("test-key", audit_dir=temp).embed("text")
            self.assertTrue(all("failed" in p.name for p in Path(temp).glob("*.json")))

    def test_long_retry_after_does_not_retry(self):
        error = HTTPError("https://example.invalid", 429, "quota", {"Retry-After": "120"}, io.BytesIO(b'{"error":{"message":"quota"}}'))
        with patch("rag_retrieval.core.urlopen", side_effect=error) as call:
            with self.assertRaisesRegex(RuntimeError, "429"):
                GeminiEmbedder("test-key", delay=0).embed("text")
            self.assertEqual(call.call_count, 1)


if __name__ == "__main__":
    unittest.main()
