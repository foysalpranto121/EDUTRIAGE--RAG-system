"""
Generator client for llama.cpp's OpenAI-compatible server (proposal §5.2).

Pure standard library: the Django venv stays free of ML packages, and the
generator runs as a separate process on the GPU (decision P1).  The same
client works with any OpenAI-compatible server, so Ollama is a drop-in
alternative.

Nothing here knows about Django, the pipeline or the database.
"""

from __future__ import annotations

from .client import Completion, LlamaClient, ModelInfo
from .errors import LLMError, LLMUnavailable

__all__ = ["Completion", "LlamaClient", "LLMError", "LLMUnavailable", "ModelInfo"]
