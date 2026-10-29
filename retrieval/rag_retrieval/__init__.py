"""Local semantic retrieval for the reading assistant."""

from .core import GeminiEmbedder, Retriever, build_index, load_env

__all__ = ["GeminiEmbedder", "Retriever", "build_index", "load_env"]
__version__ = "0.1.0"
