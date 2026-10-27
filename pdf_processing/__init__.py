"""Independent PDF processing; no API calls, model, database, or server required."""
from .core import ChunkConfig, ProcessingResult, process_pdf, to_source_metadata, resolve_source

__all__ = ["ChunkConfig", "ProcessingResult", "process_pdf", "to_source_metadata", "resolve_source"]
