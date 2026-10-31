"""A collection of compatible per-document indexes, with one query embedding."""

from pathlib import Path

from .core import GeminiEmbedder, Retriever, file_sha, now, read_json, write_json


def publish_collection(index_dirs, out):
    out = Path(out)
    if (out / "collection.json").exists():
        raise FileExistsError("Collection already published; select a new directory")
    children, seen = [], set()
    for directory in index_dirs:
        directory = Path(directory).resolve()
        index = Retriever(directory, GeminiEmbedder(api_key=""))
        doc_id = index.document["id"]
        if doc_id in seen:
            raise ValueError("Duplicate document in collection")
        seen.add(doc_id)
        # Child indexes must be beneath the collection for portable, bounded paths.
        relative = directory.relative_to(out.resolve()).as_posix()
        children.append({"document_id": doc_id, "path": relative,
                         "config_sha256": file_sha(directory / "config.json"),
                         "vector_count": len(index.vectors), "chunk_count": len(index.chunks)})
    if not children:
        raise ValueError("Collection must contain at least one index")
    manifest = {"schema_version": "1.0.0", "created_at": now(), "status": "ready", "indexes": children,
                "vector_count": sum(c["vector_count"] for c in children),
                "chunk_count": sum(c["chunk_count"] for c in children), "default_scope": "all_documents"}
    write_json(out / "collection.json", manifest)
    return manifest


class CollectionRetriever:
    def __init__(self, index_dir, embedder=None):
        root = Path(index_dir).resolve()
        self.manifest = read_json(root / "collection.json")
        if self.manifest.get("status") != "ready" or self.manifest.get("schema_version") != "1.0.0":
            raise ValueError("Unsupported or incomplete collection")
        self.embedder = embedder if embedder is not None else GeminiEmbedder()
        self.indexes = {}
        source_ids = set()
        for entry in self.manifest["indexes"]:
            child = (root / entry["path"]).resolve()
            if not child.is_relative_to(root) or child == root:
                raise ValueError("Child index path escapes collection")
            if file_sha(child / "config.json") != entry["config_sha256"]:
                raise ValueError("Child index config checksum mismatch")
            index = Retriever(child, self.embedder)
            doc_id = index.document["id"]
            if doc_id != entry["document_id"] or doc_id in self.indexes or source_ids.intersection(index.chunks):
                raise ValueError("Duplicate or inconsistent document/source identity")
            if (len(index.vectors), len(index.chunks)) != (entry["vector_count"], entry["chunk_count"]):
                raise ValueError("Child index count mismatch")
            source_ids.update(index.chunks)
            self.indexes[doc_id] = index
        if not self.indexes or sum(len(i.vectors) for i in self.indexes.values()) != self.manifest["vector_count"] or len(source_ids) != self.manifest["chunk_count"]:
            raise ValueError("Collection totals mismatch")

    def retrieve(self, question, document_id=None, top_k=5):
        self._validate(document_id, top_k)
        if not isinstance(question, str) or not question.strip() or len(question) > 1000:
            raise ValueError("Question must contain 1-1000 characters")
        index = next(iter(self.indexes.values()))
        vector = self.embedder.embed(index.config["query_template"].format(question=question.strip()))
        return self.search_vector(vector, document_id=document_id, top_k=top_k)

    def _validate(self, document_id, top_k):
        if isinstance(top_k, bool) or not isinstance(top_k, int) or not 1 <= top_k <= 50:
            raise ValueError("top_k must be an integer from 1 to 50")
        if document_id is not None and document_id not in self.indexes:
            raise ValueError("Document is not present in this collection")

    def search_vector(self, vector, *, document_id=None, top_k=5):
        self._validate(document_id, top_k)
        indexes = [self.indexes[document_id]] if document_id is not None else self.indexes.values()
        hits = [hit for index in indexes for hit in index.search_vector(vector, top_k=top_k)]
        hits.sort(key=lambda hit: (-hit["score"], hit["source_id"]))
        for rank, hit in enumerate(hits[:top_k], 1):
            hit["rank"] = rank
        return hits[:top_k]


def open_retriever(index_dir, embedder=None):
    if (Path(index_dir) / "collection.json").exists():
        return CollectionRetriever(index_dir, embedder)
    return Retriever(index_dir, embedder)
