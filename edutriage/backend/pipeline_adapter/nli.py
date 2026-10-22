"""
The NLI stage of the judge (proposal section 7.3).

The judge's first stage is a normalized match; the second maps the answer to
the gold option with an NLI model.  The model is optional: when it is not
installed the judge keeps the rule's verdict and the results are recorded with
``judge_source="rule"``, so a run can never be mistaken for an NLI-judged one.

The model is loaded lazily, so the Django process does not pay for it unless
an experiment actually needs it.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

from django.conf import settings
from edutriage_core.artifacts import artifact_identity
from edutriage_core.retrieval.semantic import checkpoint_fingerprint

logger = logging.getLogger(__name__)

_scorer: Callable[[str, str], bool] | None = None
_entailment: Callable[[str, list[str]], list[tuple[float, bool]]] | None = None
_loaded = False
_provenance: dict = {}


def nli_model_path() -> str:
    """Where the NLI model is expected to live."""
    return str(settings.EVALUATION_NLI_MODEL_DIR)


def get_nli_scorer() -> Callable[[str, str], bool] | None:
    """The NLI scorer, or None when the model is not installed.

    The scorer answers "does the hypothesis follow from the reference?" and is
    used for the second stage of the judge.
    """
    global _scorer, _entailment, _loaded, _provenance
    if _loaded:
        return _scorer
    _loaded = True

    path = nli_model_path()
    if os.path.realpath(path) == os.path.realpath(os.path.join(str(settings.VERIFIER_MODEL_DIR), "nli")):
        logger.warning("The evaluation NLI checkpoint must be separate from the internal verifier")
        return None
    if not os.path.isdir(path):
        logger.info("No NLI model at %s; the judge stays rule-based.", path)
        return None
    internal_path = Path(settings.VERIFIER_MODEL_DIR) / "nli"

    def weights(root):
        return sorted(
            artifact_identity(file)["sha256"]
            for file in Path(root).rglob("*")
            if file.is_file() and file.suffix in {".safetensors", ".bin"}
        )

    if weights(path) and weights(path) == weights(internal_path):
        logger.warning("Evaluation NLI reuses the internal verifier weights; refusing circular evaluation")
        return None

    try:
        from transformers import AutoModelForSequenceClassification, AutoTokenizer
    except ImportError:
        logger.info("transformers is not installed; the judge stays rule-based.")
        return None

    try:
        tokenizer = AutoTokenizer.from_pretrained(path, local_files_only=True)
        model = AutoModelForSequenceClassification.from_pretrained(path, local_files_only=True)
        model.eval()
    except Exception as exc:  # pragma: no cover - depends on the local weights
        logger.warning("The NLI model at %s could not be loaded (%s).", path, exc)
        return None

    try:
        _scorer = _make_scorer(tokenizer, model)
        _entailment = _make_entailment(tokenizer, model)
        _provenance = {
            "backend": "nli",
            "model_path": path,
            "model_sha256": checkpoint_fingerprint(path),
            "independent": True,
        }
    except ValueError as exc:
        logger.warning("The NLI model at %s has no identifiable entailment label (%s).", path, exc)
        return None
    return _scorer


def nli_provenance() -> dict:
    return dict(_provenance)


def get_nli_entailment() -> Callable[[str, list[str]], list[tuple[float, bool]]] | None:
    """``entailment(premise, hypotheses)``: per hypothesis, P(entailment) and whether it is the top label."""
    get_nli_scorer()
    return _entailment


def _make_entailment(tokenizer: Any, model: Any) -> Callable[[str, list[str]], list[tuple[float, bool]]]:
    import torch

    entail_index = _entailment_index(model.config)

    def entailment(premise: str, hypotheses: list[str]) -> list[tuple[float, bool]]:
        rows = []
        with torch.no_grad():
            for hypothesis in hypotheses:
                inputs = tokenizer(premise, hypothesis, return_tensors="pt", truncation=True, max_length=512)
                probabilities = torch.softmax(model(**inputs).logits[0], dim=-1)
                rows.append(
                    (float(probabilities[entail_index]), int(probabilities.argmax().item()) == entail_index)
                )
        return rows

    return entailment


def _make_scorer(tokenizer: Any, model: Any) -> Callable[[str, str], bool]:
    """Build the entailment scorer from a loaded sequence-classification model."""
    import torch

    entail_index = _entailment_index(model.config)

    def scorer(hypothesis: str, reference: str) -> bool:
        with torch.no_grad():
            inputs = tokenizer(
                reference,
                hypothesis,
                return_tensors="pt",
                truncation=True,
                max_length=512,
            )
            logits = model(**inputs).logits[0]
        return int(logits.argmax().item()) == entail_index

    return scorer


def _entailment_index(config: Any) -> int:
    """Find the model's entailment class without assuming a label order.

    Hugging Face checkpoints commonly use either ``label2id`` or ``id2label``;
    using an enumeration index for the latter can silently turn a
    contradiction class into entailment.  Research scoring must fail closed
    when the checkpoint does not expose a meaningful label name.
    """
    label2id = getattr(config, "label2id", {}) or {}
    for label, index in label2id.items():
        if "entail" in str(label).lower():
            return int(index)

    id2label = getattr(config, "id2label", {}) or {}
    for index, label in id2label.items():
        if "entail" in str(label).lower():
            return int(index)

    raise ValueError("checkpoint labels do not include an entailment class")


def reset_cache() -> None:
    """Forget the loaded model (used by the tests)."""
    global _scorer, _loaded, _provenance
    _scorer = None
    _loaded = False
    _provenance = {}
