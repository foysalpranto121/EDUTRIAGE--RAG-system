"""Truthful provenance for experiment outputs.

The application deliberately supports a scripted mock pipeline and lightweight
fallbacks so the UI can be developed on a laptop.  Those runs are useful for
testing the application, but they must never silently become evidence for the
research proposal.  This module records the configuration actually used for a
run and evaluates whether it satisfies the minimum publication-readiness
requirements from the implementation plan.

The result is stored inside a :class:`MetricSnapshot` rather than inferred by
the frontend.  That makes exported metrics self-describing and preserves the
information even if settings change after a run completes.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from django.conf import settings

if TYPE_CHECKING:
    from .models import Experiment


@dataclass(frozen=True)
class Readiness:
    """A stable, serialisable assessment of one completed experiment."""

    research_ready: bool
    reasons: tuple[str, ...]
    provenance: dict[str, Any]

    def as_dict(self) -> dict[str, Any]:
        """Return the public metric metadata shape."""
        return {
            "status": "research_ready" if self.research_ready else "development_only",
            "research_ready": self.research_ready,
            "reasons": list(self.reasons),
            **self.provenance,
        }


def assess_experiment(experiment: Experiment, *, judge_sources: Iterable[str] = ()) -> Readiness:
    """Describe the actual evidence behind an experiment's metrics.

    ``research_ready`` intentionally has a high bar.  A missing requirement
    does not make a run useless—it is still an application or development
    result—but it prevents the result from being labelled as paper evidence.
    """
    # Local imports prevent a model import cycle when Django discovers apps.
    from .models import Dataset, GateCalibration, TriageModel

    system = experiment.system_config
    mode = str(getattr(settings, "PIPELINE_MODE", "mock"))
    verifier_backend = str(getattr(settings, "VERIFIER_BACKEND", "lexical"))
    model_dir = Path(getattr(settings, "VERIFIER_MODEL_DIR", ""))
    configured_neural_models = {
        "nli": (model_dir / "nli").is_dir(),
        "claim_support": (model_dir / "claim_support").is_dir(),
    }
    active_policy = (
        TriageModel.objects.select_related("training_dataset")
        .filter(is_active=True)
        .order_by("-created_at")
        .first()
    )
    active_calibration = (
        GateCalibration.objects.select_related("calibration_dataset")
        .filter(system_config=system, is_active=True)
        .order_by("-computed_at")
        .first()
    )
    dataset_rows = list(experiment.datasets.all().order_by("id"))
    source_judges = sorted({source for source in judge_sources if source})

    reasons: list[str] = []
    if mode != "real":
        reasons.append("pipeline_mode_is_not_real")
    if system.key == "mock":
        reasons.append("mock_pipeline")
    if (experiment.generator_model or "").strip().lower() in {"", "mock"}:
        reasons.append("real_generator_model_not_recorded")
    if verifier_backend != "neural":
        reasons.append("neural_verifier_not_configured")
    if not all(configured_neural_models.values()):
        reasons.append("neural_verifier_weights_not_available")
    # The current core stores neither the verifier instance nor its active
    # neural checks on PipelineRun.  A configured checkpoint directory is not
    # proof that it loaded or that every proposed check ran, so preserve that
    # distinction instead of silently upgrading a result to research-ready.
    reasons.append("actual_neural_verifier_checks_not_attested")
    # The shipped retrieval backend is a hashing-trick lexical proxy combined
    # by normalised-score addition.  It is deliberately not described as the
    # proposal's bge + RRF + cross-encoder stack.
    reasons.append("semantic_retrieval_not_implemented")
    reasons.append("rrf_reranker_not_implemented")
    # Scope checking is currently vocabulary based.  The proposed embedding
    # similarity check has no configured implementation yet.
    reasons.append("semantic_scope_check_not_implemented")
    if active_policy is None:
        reasons.append("trained_triage_policy_not_registered")
    elif (
        active_policy.training_dataset_id is None
        or active_policy.training_dataset.split != Dataset.Split.TRAIN
    ):
        reasons.append("triage_policy_training_split_not_recorded")
    elif not Path(active_policy.file_path).is_file():
        reasons.append("triage_policy_file_not_available")
    if active_calibration is None:
        reasons.append("active_gate_calibration_missing")
    elif active_calibration.calibration_dataset.split != Dataset.Split.CALIBRATION:
        reasons.append("gate_calibration_not_from_calibration_split")
    if not experiment.corpus_version_id:
        reasons.append("corpus_version_not_recorded")
    if not dataset_rows:
        reasons.append("no_datasets_attached")
    elif not any(dataset.split == Dataset.Split.TEST for dataset in dataset_rows):
        reasons.append("no_test_split_in_experiment")
    if any(not dataset.content_sha256 for dataset in dataset_rows):
        reasons.append("dataset_content_hash_missing")
    if not source_judges:
        reasons.append("judge_source_not_recorded")
    elif "rule" in source_judges:
        reasons.append("rule_based_judge_used")

    provenance: dict[str, Any] = {
        "pipeline_mode": mode,
        "system_key": system.key,
        "generator_model": experiment.generator_model or None,
        "seed": experiment.seed,
        "corpus_version": (
            {
                "id": experiment.corpus_version_id,
                "name": experiment.corpus_version.name,
                "status": experiment.corpus_version.status,
                "embedding_model": experiment.corpus_version.embedding_model,
                "chunk_size_words": experiment.corpus_version.chunk_size_words,
            }
            if experiment.corpus_version_id
            else None
        ),
        "datasets": [
            {
                "id": dataset.id,
                "name": dataset.name,
                "source": dataset.source,
                "slice": dataset.slice,
                "split": dataset.split,
                "item_count": dataset.item_count,
                "license_note": dataset.license_note,
                "content_sha256": dataset.content_sha256 or None,
                "source_filename": dataset.source_filename or None,
            }
            for dataset in dataset_rows
        ],
        "verifier": {
            "configured_backend": verifier_backend,
            "configured_models_present": configured_neural_models,
            "actual_neural_checks": None,
            "actual_neural_checks_attested": False,
        },
        "retrieval": {
            "dense_backend": "hashing_tfidf_cosine",
            "fusion": "normalised_weighted_score_sum",
            "reranker": None,
        },
        "scope_check": {"backend": "lexical_vocabulary", "semantic_similarity": False},
        "triage_policy": (
            {
                "version": active_policy.version,
                "training_dataset_id": active_policy.training_dataset_id,
                "training_split": (
                    active_policy.training_dataset.split if active_policy.training_dataset_id else None
                ),
                "file_available": Path(active_policy.file_path).is_file(),
            }
            if active_policy is not None
            else None
        ),
        "gate_calibration": (
            {
                "id": active_calibration.id,
                "dataset_id": active_calibration.calibration_dataset_id,
                "dataset_split": active_calibration.calibration_dataset.split,
                "alpha": active_calibration.alpha,
                "lambda_hat": active_calibration.lambda_hat,
                "n": active_calibration.n,
            }
            if active_calibration is not None
            else None
        ),
        "judge_sources": source_judges,
    }
    return Readiness(research_ready=not reasons, reasons=tuple(reasons), provenance=provenance)
