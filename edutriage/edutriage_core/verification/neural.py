"""Optional neural backend for verification.

This module MUST import cleanly even if transformers/torch are not installed.
All third-party imports are lazy (inside __init__) to keep edutriage_core pure.
"""

from __future__ import annotations

import logging
import os

from edutriage_core.verification.lexical import LexicalVerifier
from edutriage_core.verification.types import (  # noqa: F401
    AnswerSupport,
    ClaimScore,
    PremiseVerdict,
    ScopeCheck,
)

logger = logging.getLogger(__name__)


class BackendUnavailable(Exception):
    """Raised when the neural backend's packages or weights are missing."""


class NeuralVerifier:
    """Neural verifier with lazy loading and lexical fallback."""

    def __init__(self, model_dir: str, device: str = "cpu") -> None:
        self.model_dir = model_dir
        self.device = device
        self.available: dict[str, bool] = {
            "claim_support": False,
            "answer_support": False,
            "premise_check": False,
            "scope_check": False,
        }
        self._lexical = LexicalVerifier()

        # Try to lazy import transformers
        try:
            import transformers  # noqa: F401
        except Exception as exc:
            raise BackendUnavailable("transformers not available") from exc

        if not model_dir or not os.path.exists(model_dir):
            raise BackendUnavailable(f"model directory missing: {model_dir}")

        # Try to load sub-models if they exist
        nli_path = os.path.join(model_dir, "nli")
        claim_path = os.path.join(model_dir, "claim_support")

        if os.path.exists(nli_path):
            try:
                # Load NLI model if possible (best effort)
                from transformers import AutoModelForSequenceClassification, AutoTokenizer  # noqa: F401

                self._nli_tokenizer = AutoTokenizer.from_pretrained(nli_path)
                self._nli_model = AutoModelForSequenceClassification.from_pretrained(nli_path)
                self.available["premise_check"] = True
                self.available["answer_support"] = True  # can use NLI
            except Exception as e:
                logger.warning("Failed to load NLI model: %s", e)
                self.available["premise_check"] = False
                self.available["answer_support"] = False
        else:
            self.available["premise_check"] = False
            self.available["answer_support"] = False

        if os.path.exists(claim_path):
            try:
                from transformers import AutoModelForSequenceClassification, AutoTokenizer  # noqa: F401

                self._claim_tokenizer = AutoTokenizer.from_pretrained(claim_path)
                self._claim_model = AutoModelForSequenceClassification.from_pretrained(claim_path)
                self.available["claim_support"] = True
            except Exception as e:
                logger.warning("Failed to load claim support model: %s", e)
                self.available["claim_support"] = False
        else:
            self.available["claim_support"] = False

        # Scope check - often lexical is fine, mark based on availability
        self.available["scope_check"] = False  # fall back to lexical by default

    def claim_support(self, sentence: str, chunk_text: str, chunk_id: int, sentence_index: int) -> ClaimScore:
        if self.available.get("claim_support"):
            # If we had a real implementation, we'd use the model
            # For now, fall back to lexical as per requirement
            pass
        return self._lexical.claim_support(sentence, chunk_text, chunk_id, sentence_index)

    def answer_support(self, question: str, answer: str, evidence: list[str]) -> AnswerSupport:
        if self.available.get("answer_support"):
            pass
        return self._lexical.answer_support(question, answer, evidence)

    def premise_check(self, statements: list[str], evidence: list[tuple[int, str]]) -> PremiseVerdict:
        if self.available.get("premise_check"):
            pass
        return self._lexical.premise_check(statements, evidence)

    def scope_check(self, answer: str, in_scope_vocabulary: set[str], glossary: set[str]) -> ScopeCheck:
        if self.available.get("scope_check"):
            pass
        return self._lexical.scope_check(answer, in_scope_vocabulary, glossary)
