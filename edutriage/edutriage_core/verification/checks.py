"""Verification facade and factory.

The pipeline uses this facade to access the appropriate verifier backend.
"""

from __future__ import annotations

import logging

from edutriage_core.verification.lexical import LexicalVerifier
from edutriage_core.verification.neural import BackendUnavailable, NeuralVerifier
from edutriage_core.verification.types import (  # noqa: F401
    AnswerSupport,
    ClaimScore,
    PremiseVerdict,
    ScopeCheck,
)

logger = logging.getLogger(__name__)


def build_verifier(
    backend: str = "lexical",
    model_dir: str | None = None,
    in_scope_vocabulary: set[str] | None = None,
    glossary: set[str] | None = None,
) -> tuple[LexicalVerifier | NeuralVerifier, str]:
    """Return (verifier, backend_name_actually_used).

    backend is "lexical" or "neural".
    For "neural": if the packages/weights are missing, fall back to lexical and return "lexical".
    """
    if backend == "neural":
        if model_dir is None:
            logger.info("No model_dir provided for neural backend, falling back to lexical")
            verifier = LexicalVerifier(in_scope_vocabulary=in_scope_vocabulary, glossary=glossary)
            return verifier, "lexical"
        try:
            verifier = NeuralVerifier(model_dir=model_dir)
            # Use the passed vocab/glossary if needed
            if hasattr(verifier, "_lexical"):
                verifier._lexical = LexicalVerifier(
                    in_scope_vocabulary=in_scope_vocabulary, glossary=glossary
                )
            if not verifier.active_checks:
                raise BackendUnavailable("no usable neural verifier checks were loaded")
            return verifier, "neural"
        except (BackendUnavailable, Exception) as e:
            logger.info("Neural backend unavailable (%s), falling back to lexical", e)
            verifier = LexicalVerifier(in_scope_vocabulary=in_scope_vocabulary, glossary=glossary)
            return verifier, "lexical"
    else:
        verifier = LexicalVerifier(in_scope_vocabulary=in_scope_vocabulary, glossary=glossary)
        return verifier, "lexical"


class VerifierFacade:
    """Facade the pipeline uses."""

    def __init__(self, verifier: LexicalVerifier | NeuralVerifier, name: str) -> None:
        self._verifier = verifier
        self._name = name

    @property
    def backend_name(self) -> str:
        return self._name

    def claim_support(self, sentence: str, chunk_text: str, chunk_id: int, sentence_index: int) -> ClaimScore:
        return self._verifier.claim_support(sentence, chunk_text, chunk_id, sentence_index)

    def answer_support(self, question: str, answer: str, evidence: list[str]) -> AnswerSupport:
        return self._verifier.answer_support(question, answer, evidence)

    def premise_check(self, statements: list[str], evidence: list[tuple[int, str]]) -> PremiseVerdict:
        return self._verifier.premise_check(statements, evidence)

    def scope_check(self, answer: str, in_scope_vocabulary: set[str], glossary: set[str]) -> ScopeCheck:
        return self._verifier.scope_check(answer, in_scope_vocabulary, glossary)
