"""Local semantic retrieval for the reading assistant."""

from .core import GeminiEmbedder, Retriever, build_index, load_env
from .collection import CollectionRetriever, open_retriever, publish_collection

__all__ = ["GeminiEmbedder", "Retriever", "CollectionRetriever", "open_retriever", "publish_collection", "build_index", "load_env"]
__version__ = "0.2.0"
