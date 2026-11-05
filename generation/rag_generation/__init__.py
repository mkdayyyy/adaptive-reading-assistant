"""Standalone T13 generation module; no API calls at import time."""

from .client import GeminiClient, load_env
from .core import GenerationError, RAGGenerator, SourceCatalog, validate_answer
from .models import GenerationConfig, GenerationResult, ModelAnswer

__all__ = ["GeminiClient", "load_env", "GenerationError", "RAGGenerator", "SourceCatalog",
           "validate_answer", "GenerationConfig", "GenerationResult", "ModelAnswer"]
__version__ = "0.1.0"
