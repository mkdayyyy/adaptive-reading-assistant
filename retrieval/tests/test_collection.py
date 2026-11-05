"""Collection boundaries and evidence scoring, using synthetic fixtures only."""

import unittest

from rag_retrieval import CollectionRetriever, open_retriever, publish_collection
from rag_retrieval.core import build_index, read_json, write_json
from rag_retrieval.evaluation import map_question, score_results
import test_retrieval as fixtures

FakeEmbedder = fixtures.FakeEmbedder
vector = fixtures.vector


class CollectionTests(unittest.TestCase):
    def setUp(self):
        fixtures.RetrievalTests.setUp(self)
        build_index(self.bundle, self.index, self.fake)
        self.collection = self.index.parent / "collection"
        self.collection.mkdir()
        self.index.rename(self.collection / "first")
        self.index = self.collection / "first"
        chunks = read_json(self.bundle / "chunks.json")
        metadata = read_json(self.bundle / "source-metadata.json")
        metadata["document"]["id"] = "other"
        for chunk in chunks:
            chunk["document_id"] = "other"
            chunk["source_id"] = "other-" + chunk["source_id"]
            chunk["page_context_source_ids"] = ["other-" + sid for sid in chunk["page_context_source_ids"]]
        for source in metadata["sources"]:
            source["id"] = "other-" + source["id"]
            source["document_id"] = "other"
        write_json(self.bundle / "chunks.json", chunks)
        write_json(self.bundle / "source-metadata.json", metadata)
        self.other = self.collection / "second"
        build_index(self.bundle, self.other, self.fake)
        publish_collection([self.index, self.other], self.collection)

    def test_query_embeds_once_and_filters_document(self):
        client = FakeEmbedder()
        collection = CollectionRetriever(self.collection, client)
        hits = collection.retrieve("first", "other", 5)
        self.assertEqual(client.calls, 1)
        self.assertEqual(len(hits), 2)
        self.assertTrue(all(h["document_id"] == "other" for h in hits))

    def test_global_topk_and_deterministic_ties(self):
        collection = CollectionRetriever(self.collection, self.fake)
        hits = collection.search_vector(vector(1), top_k=3)
        self.assertEqual([h["source_id"] for h in hits], ["first", "other-first", "other-second"])
        self.assertEqual([h["rank"] for h in hits], [1, 2, 3])

    def test_missing_document_rejected_before_embedding(self):
        client = FakeEmbedder()
        collection = CollectionRetriever(self.collection, client)
        with self.assertRaises(ValueError):
            collection.retrieve("first", "missing")
        self.assertEqual(client.calls, 0)

    def test_child_path_escape_rejected(self):
        manifest = read_json(self.collection / "collection.json")
        manifest["indexes"][0]["path"] = "../elsewhere"
        write_json(self.collection / "collection.json", manifest)
        with self.assertRaisesRegex(ValueError, "escapes"):
            CollectionRetriever(self.collection, self.fake)

    def test_child_config_tamper_rejected(self):
        with (self.index / "config.json").open("a") as stream:
            stream.write(" ")
        with self.assertRaisesRegex(ValueError, "checksum"):
            CollectionRetriever(self.collection, self.fake)

    def test_collection_and_single_index_loader(self):
        self.assertIsInstance(open_retriever(self.collection, self.fake), CollectionRetriever)
        self.assertEqual(open_retriever(self.index, self.fake).document["id"], "fixture")

    def test_publish_rejects_duplicate_documents(self):
        (self.collection / "collection.json").unlink()
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            publish_collection([self.index, self.index], self.collection)

    def test_count_mismatch_rejected(self):
        manifest = read_json(self.collection / "collection.json")
        manifest["vector_count"] += 1
        write_json(self.collection / "collection.json", manifest)
        with self.assertRaisesRegex(ValueError, "totals"):
            CollectionRetriever(self.collection, self.fake)


class ScoringTests(unittest.TestCase):
    def setUp(self):
        self.chunks = [{"source_id": "a", "document_id": "doc", "page_number": 1, "text": "Sensory memories\nShort-term memory", "retrieval_eligible": True},
                       {"source_id": "b", "document_id": "doc", "page_number": 1, "text": "Long-term memory", "retrieval_eligible": True}]
        self.question = {"id": "DEV-X", "subject": "HCI", "document_id": "doc", "question": "memory?",
                         "reference_sources": [{"source_id": "legacy", "document_id": "doc", "page_number": 1,
                                                "quotes": ["Sensory memories Short-term memory Long-term memory"]}]}

    def test_quote_spanning_chunks_needs_both_for_full_evidence(self):
        gold = map_question(self.question, self.chunks)
        self.assertEqual(gold["requirements"][0]["source_groups"], [["a", "b"]])
        partial = score_results(gold, [{"source_id": "a", "rank": 1, "context_sources": []}])
        self.assertTrue(partial["hit_at_5"])
        self.assertFalse(partial["all_evidence_at_5"])
        full = score_results(gold, [{"source_id": sid, "rank": i, "context_sources": []} for i, sid in enumerate(["a", "b"], 1)])
        self.assertTrue(full["all_evidence_at_5"])

    def test_wrong_page_not_gold_even_with_matching_text(self):
        self.question["reference_sources"][0]["page_number"] = 2
        gold = map_question(self.question, self.chunks)
        self.assertFalse(gold["all_quotes_mapped"])
        self.assertFalse(score_results(gold, [{"source_id": "a", "rank": 1, "context_sources": []}])["hit_at_5"])

    def test_context_only_coverage_does_not_inflate_hit(self):
        for chunk in self.chunks:
            chunk["retrieval_eligible"] = False
        gold = map_question(self.question, self.chunks)
        score = score_results(gold, [{"source_id": "anchor", "rank": 1, "context_sources": self.chunks}])
        self.assertFalse(score["hit_at_5"])
        self.assertTrue(score["all_evidence_at_5"])

    def test_unrelated_chunk_on_correct_page_does_not_count(self):
        gold = map_question(self.question, self.chunks)
        self.assertFalse(score_results(gold, [{"source_id": "unrelated", "rank": 1, "context_sources": []}])["hit_at_5"])


if __name__ == "__main__":
    unittest.main()
