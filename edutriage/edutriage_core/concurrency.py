"""Thread-safety for local model inference.

Experiments may answer several questions at once so that their generator
requests (HTTP calls to llama-server) overlap and are batched by the server.
Everything else a question runs on local models stays serialized behind this
lock: Hugging Face fast tokenizers raise "Already borrowed" when one tokenizer
is used from several threads, and spaCy does not promise thread safety. The
lock is re-entrant because a scope check calls the shared sentence encoder.
"""

from __future__ import annotations

import threading

MODEL_LOCK = threading.RLock()

__all__ = ["MODEL_LOCK"]
