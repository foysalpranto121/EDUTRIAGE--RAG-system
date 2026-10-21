"""Experiment metrics for EduTriage core.

Pure Python, no Django imports: the API, the command line runner and the
notebooks all use the same code (plan principle 5).
"""

from .agreement import (
    cohens_kappa,
    interpret_kappa,
    krippendorff_alpha_nominal,
    label_distribution,
)
from .calibration import compute_lambda_hat, harmful_rate_at
from .judge import CORRECT_THRESHOLD, gold_text, is_correct, is_harmful, token_f1
from .metrics import (
    BOOTSTRAP_SAMPLES,
    BOOTSTRAP_SEED,
    METRIC_NAMES,
    MetricInput,
    accuracy,
    aurc,
    compute_metrics,
    coverage,
    failure_type_counts,
    harmful_rate,
    mean_latency_ms,
    mean_llm_calls,
    osr,
    over_abstention,
    p95_latency_ms,
    premise_detection,
    premise_precision,
    premise_recall,
    risk_coverage_curve,
    selective_accuracy,
    slice_breakdown,
)

__all__ = [
    "BOOTSTRAP_SAMPLES",
    "BOOTSTRAP_SEED",
    "CORRECT_THRESHOLD",
    "METRIC_NAMES",
    "MetricInput",
    "accuracy",
    "aurc",
    "cohens_kappa",
    "compute_lambda_hat",
    "compute_metrics",
    "coverage",
    "failure_type_counts",
    "gold_text",
    "harmful_rate",
    "harmful_rate_at",
    "interpret_kappa",
    "is_correct",
    "is_harmful",
    "krippendorff_alpha_nominal",
    "label_distribution",
    "mean_latency_ms",
    "mean_llm_calls",
    "osr",
    "over_abstention",
    "premise_detection",
    "premise_precision",
    "premise_recall",
    "p95_latency_ms",
    "risk_coverage_curve",
    "selective_accuracy",
    "slice_breakdown",
    "token_f1",
]
