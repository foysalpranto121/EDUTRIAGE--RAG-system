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
    *,
    strict: bool = False,
    scope_model_path: str | None = None,
    scope_nlp_model_path: str | None = None,
    scope_threshold: float = 0.8,
    claim_support_label_index: int | None = None,
    claim_support_input_format: str = "pair",
    claim_support_sentence_tokenizer_path: str | None = None,
    device: str = "cpu",
    dtype: str = "float32",
    scope_encoder=None,
) -> tuple[LexicalVerifier | NeuralVerifier, str]:
    """Return (verifier, backend_name_actually_used).

    backend is "lexical" or "neural".
    For "neural": if the packages/weights are missing, fall back to lexical and return "lexical".
    ``device``/``dtype`` place the NLI and claim-support models (e.g. ``cuda``/``float16``);
    ``scope_encoder`` reuses an already loaded sentence encoder instead of a second copy.
    """
    if backend == "neural":
        if model_dir is None:
            if strict:
                raise BackendUnavailable("Research verification requires local model paths")
            logger.info("No model_dir provided for neural backend, falling back to lexical")
            verifier = LexicalVerifier(in_scope_vocabulary=in_scope_vocabulary, glossary=glossary)
            return verifier, "lexical"
        try:
            verifier = NeuralVerifier(
                model_dir=model_dir,
                strict=strict,
                scope_model_path=scope_model_path,
                scope_nlp_model_path=scope_nlp_model_path,
                scope_threshold=scope_threshold,
                claim_support_label_index=claim_support_label_index,
                claim_support_input_format=claim_support_input_format,
                claim_support_sentence_tokenizer_path=claim_support_sentence_tokenizer_path,
                device=device,
                dtype=dtype,
                scope_encoder=scope_encoder,
            )
            # Use the passed vocab/glossary if needed
            if hasattr(verifier, "_lexical"):
                verifier._lexical = LexicalVerifier(
                    in_scope_vocabulary=in_scope_vocabulary, glossary=glossary
                )
            if not verifier.active_checks:
                raise BackendUnavailable("no usable neural verifier checks were loaded")
            return verifier, "neural"
        except Exception as e:
            if strict:
                raise BackendUnavailable(f"Research verifier could not load: {e}") from e
            logger.info("Neural backend unavailable (%s), falling back to lexical", e)
            verifier = LexicalVerifier(in_scope_vocabulary=in_scope_vocabulary, glossary=glossary)
            return verifier, "lexical"
    else:
        if strict:
            raise BackendUnavailable("Research verification requires VERIFIER_BACKEND=neural")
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

    def provenance(self) -> dict:
        method = getattr(self._verifier, "provenance", None)
        return method() if callable(method) else {"backend": self._name, "fallback_checks": []}

    def for_scope(self, documents: list[str], scope_index=None) -> VerifierFacade:
        method = getattr(self._verifier, "for_scope", None)
        if not callable(method):
            return VerifierFacade(self._verifier, self._name)
        scoped = method(documents, scope_index=scope_index) if scope_index is not None else method(documents)
        return VerifierFacade(scoped, self._name)

    @property
    def scope_models(self) -> tuple[str | None, str | None]:
        """The (embedding, spaCy) model digests a scope index must have been built with."""
        return getattr(self._verifier, "scope_models", (None, None))

    def claim_support(self, sentence: str, chunk_text: str, chunk_id: int, sentence_index: int) -> ClaimScore:
        return self._verifier.claim_support(sentence, chunk_text, chunk_id, sentence_index)

    def answer_support(self, question: str, answer: str, evidence: list[str]) -> AnswerSupport:
        return self._verifier.answer_support(question, answer, evidence)

    def premise_check(self, statements: list[str], evidence: list[tuple[int, str]]) -> PremiseVerdict:
        return self._verifier.premise_check(statements, evidence)

    def scope_check(self, answer: str, in_scope_vocabulary: set[str], glossary: set[str]) -> ScopeCheck:
        return self._verifier.scope_check(answer, in_scope_vocabulary, glossary)
