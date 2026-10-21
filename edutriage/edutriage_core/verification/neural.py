"""Optional neural backend for verification.

This module MUST import cleanly even if transformers/torch are not installed.
All third-party imports are lazy (inside ``__init__`` or a scoring method) to
keep ``edutriage_core`` usable from scripts and notebooks without an ML stack.
"""

from __future__ import annotations

import logging
import os
import re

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
    """Neural verifier with a per-check lexical fallback.

    Local checkpoints must expose meaningful label names (for example
    ``entailment`` and ``contradiction``).  A generic ``LABEL_0`` checkpoint
    is not safe for research scoring, so that check remains lexical rather
    than silently assigning a label order.
    """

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

        # Try to load sub-models if they exist.  Loading is local-only: model
        # paths are supplied by configuration and no weights are downloaded at
        # runtime.
        nli_path = os.path.join(model_dir, "nli")
        claim_path = os.path.join(model_dir, "claim_support")

        if os.path.exists(nli_path):
            try:
                # Load NLI model if possible (best effort)
                from transformers import AutoModelForSequenceClassification, AutoTokenizer

                self._nli_tokenizer = AutoTokenizer.from_pretrained(nli_path)
                self._nli_model = AutoModelForSequenceClassification.from_pretrained(nli_path)
                self._nli_model.eval()
                self._nli_entailment_index = _label_index(self._nli_model.config, "entail")
                self._nli_contradiction_index = _label_index(self._nli_model.config, "contradict")
                self.available["answer_support"] = self._nli_entailment_index is not None
                self.available["premise_check"] = self._nli_contradiction_index is not None
                if not self.available["answer_support"]:
                    logger.warning("NLI checkpoint has no entailment label; answer support stays lexical.")
                if not self.available["premise_check"]:
                    logger.warning("NLI checkpoint has no contradiction label; premise checks stay lexical.")
            except Exception as e:
                logger.warning("Failed to load NLI model: %s", e)
                self.available["premise_check"] = False
                self.available["answer_support"] = False
        else:
            self.available["premise_check"] = False
            self.available["answer_support"] = False

        if os.path.exists(claim_path):
            try:
                from transformers import AutoModelForSequenceClassification, AutoTokenizer

                self._claim_tokenizer = AutoTokenizer.from_pretrained(claim_path)
                self._claim_model = AutoModelForSequenceClassification.from_pretrained(claim_path)
                self._claim_model.eval()
                self._claim_support_index = _support_label_index(self._claim_model.config)
                self.available["claim_support"] = self._claim_support_index is not None
                if not self.available["claim_support"]:
                    logger.warning(
                        "Claim-support checkpoint has no supported/entailment label; using lexical checks."
                    )
            except Exception as e:
                logger.warning("Failed to load claim support model: %s", e)
                self.available["claim_support"] = False
        else:
            self.available["claim_support"] = False

        # Scope check - often lexical is fine, mark based on availability
        self.available["scope_check"] = False  # fall back to lexical by default

    def claim_support(self, sentence: str, chunk_text: str, chunk_id: int, sentence_index: int) -> ClaimScore:
        if self.available.get("claim_support"):
            score = _pair_probability(
                self._claim_tokenizer,
                self._claim_model,
                premise=chunk_text,
                hypothesis=sentence,
                positive_index=self._claim_support_index,
            )
            if score is None:
                return self._lexical.claim_support(sentence, chunk_text, chunk_id, sentence_index)
            return ClaimScore(
                sentence_index=sentence_index,
                chunk_id=chunk_id,
                supported=score >= 0.5,
                support_score=score,
            )
        return self._lexical.claim_support(sentence, chunk_text, chunk_id, sentence_index)

    def answer_support(self, question: str, answer: str, evidence: list[str]) -> AnswerSupport:
        if self.available.get("answer_support"):
            hypothesis = f"The answer to {question} is {answer}"
            if not evidence:
                return AnswerSupport(score=0.0, hypothesis=hypothesis, supported=False)
            scores = [
                score
                for passage in evidence
                if (
                    score := _pair_probability(
                        self._nli_tokenizer,
                        self._nli_model,
                        premise=passage,
                        hypothesis=hypothesis,
                        positive_index=self._nli_entailment_index,
                    )
                )
                is not None
            ]
            if not scores:
                return self._lexical.answer_support(question, answer, evidence)
            score = max(scores)
            return AnswerSupport(score=score, hypothesis=hypothesis, supported=score >= 0.5)
        return self._lexical.answer_support(question, answer, evidence)

    def premise_check(self, statements: list[str], evidence: list[tuple[int, str]]) -> PremiseVerdict:
        if self.available.get("premise_check"):
            best_score = 0.0
            best_chunk_id: int | None = None
            scored_any = False
            for statement in statements:
                for chunk_id, passage in evidence:
                    score = _pair_probability(
                        self._nli_tokenizer,
                        self._nli_model,
                        premise=passage,
                        hypothesis=statement,
                        positive_index=self._nli_contradiction_index,
                    )
                    if score is None:
                        continue
                    scored_any = True
                    if score > best_score:
                        best_score = score
                        best_chunk_id = chunk_id
            if not scored_any:
                return self._lexical.premise_check(statements, evidence)
            return PremiseVerdict(
                contradicted=best_score >= 0.5,
                statements=tuple(statements),
                contradicting_chunk_id=best_chunk_id if best_score >= 0.5 else None,
                confidence=best_score,
            )
        return self._lexical.premise_check(statements, evidence)

    def scope_check(self, answer: str, in_scope_vocabulary: set[str], glossary: set[str]) -> ScopeCheck:
        if self.available.get("scope_check"):
            pass
        return self._lexical.scope_check(answer, in_scope_vocabulary, glossary)

    @property
    def active_checks(self) -> tuple[str, ...]:
        """Names of checks that are genuinely using a local neural model."""
        return tuple(name for name, available in self.available.items() if available)


def _label_index(config, keyword: str) -> int | None:
    """Return the index whose checkpoint label contains ``keyword``."""
    for index, label in _label_items(config):
        words = re.findall(r"[a-z]+", str(label).lower())
        if any(word.startswith(keyword) for word in words):
            return int(index)
    return None


def _support_label_index(config) -> int | None:
    """Find a positive label for a claim-support classifier."""
    positive_words = ("entail", "support", "factual", "true", "yes")
    negative_words = ("not", "un", "contra", "false", "no")
    for index, label in _label_items(config):
        words = re.findall(r"[a-z]+", str(label).lower())
        if any(word.startswith(prefix) for word in words for prefix in negative_words):
            continue
        if any(word.startswith(prefix) for word in words for prefix in positive_words):
            return int(index)
    return None


def _label_items(config):
    """Yield ``(index, label)`` pairs from either Hugging Face label mapping."""
    label2id = getattr(config, "label2id", {}) or {}
    if label2id:
        yield from ((int(index), label) for label, index in label2id.items())
        return
    id2label = getattr(config, "id2label", {}) or {}
    yield from ((int(index), label) for index, label in id2label.items())


def _pair_probability(
    tokenizer, model, *, premise: str, hypothesis: str, positive_index: int | None
) -> float | None:
    """Probability that ``premise`` supports the labelled ``hypothesis``."""
    if positive_index is None or not premise or not hypothesis:
        return None
    try:
        import torch

        with torch.no_grad():
            inputs = tokenizer(premise, hypothesis, return_tensors="pt", truncation=True, max_length=512)
            logits = model(**inputs).logits[0]
            probability = torch.softmax(logits, dim=-1)[positive_index].item()
        return round(float(probability), 6)
    except Exception as exc:  # pragma: no cover - depends on optional local model runtime
        logger.warning("Neural verifier inference failed; falling back to lexical verification: %s", exc)
        return None
