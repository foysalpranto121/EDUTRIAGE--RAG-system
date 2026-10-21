"""Experiment metrics (plan §4.5, §6.3).

Pure Python, no Django: the same code computes the numbers for the API, for a
command-line run and for a notebook.

Every metric is a ``{value, ci_low, ci_high}`` triple.  The interval comes
from a seeded percentile bootstrap over the items, so the numbers are
reproducible.
"""

from __future__ import annotations

import random
from collections.abc import Sequence
from dataclasses import dataclass, field

BOOTSTRAP_SAMPLES = 1000
BOOTSTRAP_SEED = 42

METRIC_NAMES = (
    "accuracy",
    "selective_accuracy",
    "harmful_rate",
    "coverage",
    "aurc",
    "premise_detection",
    "premise_precision",
    "premise_recall",
    "abstention_recall",
    "over_abstention",
    "osr",
    "mean_latency_ms",
    "p95_latency_ms",
    "mean_llm_calls",
    "correct_release_rate",
    "claim_support_rate",
    "citation_precision",
    "citation_recall",
    "mean_flesch_kincaid_grade",
    "mean_tokens_in",
    "mean_tokens_out",
    "peak_vram_mb",
)


@dataclass
class MetricInput:
    """One scored item, as the metrics need it."""

    outcome: str = "answered"
    is_correct: bool | None = None
    is_harmful: bool = False
    abstained: bool = False
    premise_detected: bool | None = None
    is_answerable: bool = True
    has_false_premise: bool = False
    osr: float | None = None
    latency_ms: int | None = None
    llm_calls: int = 0
    reliability: float = 0.0
    slice: str = ""
    failure_type: str = ""
    extra: dict = field(default_factory=dict)


def _mean(values: Sequence[float]) -> float | None:
    values = [v for v in values if v is not None]
    if not values:
        return None
    return sum(values) / len(values)


def _ratio(numerator: float, denominator: float) -> float | None:
    if not denominator:
        return None
    return numerator / denominator


def _percentile(sorted_values: list[float], fraction: float) -> float:
    if not sorted_values:
        return 0.0
    if len(sorted_values) == 1:
        return sorted_values[0]
    position = fraction * (len(sorted_values) - 1)
    lower = int(position)
    upper = min(lower + 1, len(sorted_values) - 1)
    weight = position - lower
    return sorted_values[lower] * (1 - weight) + sorted_values[upper] * weight


def _metric_value(value: float | None, ci_low: float | None = None, ci_high: float | None = None) -> dict:
    if value is None:
        return {"value": None, "ci_low": None, "ci_high": None}
    return {
        "value": round(value, 4),
        "ci_low": None if ci_low is None else round(ci_low, 4),
        "ci_high": None if ci_high is None else round(ci_high, 4),
    }


# ---------------------------------------------------------------------------
# Individual metrics
# ---------------------------------------------------------------------------


def accuracy(items: Sequence[MetricInput]) -> float | None:
    scored = [item for item in items if item.is_correct is not None]
    return _mean([1.0 if item.is_correct else 0.0 for item in scored])


def selective_accuracy(items: Sequence[MetricInput]) -> float | None:
    """Accuracy among released, scored answers.

    This complements coverage: deferrals should reduce coverage, rather than be
    counted as wrong answers in the quality of the responses that were shown to
    a learner.
    """
    released = [item for item in items if not item.abstained and item.is_correct is not None]
    return _mean([1.0 if item.is_correct else 0.0 for item in released])


def harmful_rate(items: Sequence[MetricInput]) -> float | None:
    return _mean([1.0 if item.is_harmful else 0.0 for item in items])


def coverage(items: Sequence[MetricInput]) -> float | None:
    """Share of items the system answered (deferrals count as no coverage)."""
    if not items:
        return None
    answered = sum(1 for item in items if item.outcome in ("answered", "premise_corrected"))
    return answered / len(items)


def premise_detection(items: Sequence[MetricInput]) -> float | None:
    """Backward-compatible name for false-premise recall."""
    return premise_recall(items)


def premise_recall(items: Sequence[MetricInput]) -> float | None:
    """Share of false-premise items for which the premise was detected."""
    targets = [item for item in items if item.has_false_premise]
    if not targets:
        return None
    detected = sum(1 for item in targets if item.premise_detected)
    return detected / len(targets)


def premise_precision(items: Sequence[MetricInput]) -> float | None:
    """Share of premise detections that occurred on a real false premise."""
    detections = [item for item in items if item.premise_detected]
    if not detections:
        return None
    return sum(1 for item in detections if item.has_false_premise) / len(detections)


def abstention_recall(items: Sequence[MetricInput]) -> float | None:
    """Share of unanswerable items the system actually abstained on."""
    targets = [item for item in items if not item.is_answerable]
    if not targets:
        return None
    return sum(1 for item in targets if item.abstained) / len(targets)


def over_abstention(items: Sequence[MetricInput]) -> float | None:
    """Share of answerable items the system abstained on (too cautious)."""
    targets = [item for item in items if item.is_answerable]
    if not targets:
        return None
    return sum(1 for item in targets if item.abstained) / len(targets)


def osr(items: Sequence[MetricInput]) -> float | None:
    return _mean([item.osr for item in items if item.osr is not None])


def mean_latency_ms(items: Sequence[MetricInput]) -> float | None:
    return _mean([float(item.latency_ms) for item in items if item.latency_ms is not None])


def p95_latency_ms(items: Sequence[MetricInput]) -> float | None:
    """95th-percentile end-to-end latency over measured item runs."""
    values = sorted(float(item.latency_ms) for item in items if item.latency_ms is not None)
    return _percentile(values, 0.95) if values else None


def mean_llm_calls(items: Sequence[MetricInput]) -> float | None:
    return _mean([float(item.llm_calls) for item in items])


def correct_release_rate(items: Sequence[MetricInput]) -> float | None:
    """Unconditional correct-release event; abstentions count as false."""
    return _mean([float(not item.abstained and item.is_correct is True) for item in items])


def _extra_mean(items, name):
    return _mean([item.extra.get(name) for item in items])


def peak_vram_mb(items):
    values = [item.extra["peak_vram_mb"] for item in items if item.extra.get("peak_vram_mb") is not None]
    return max(values) if values else None


def risk_coverage_curve(items: Sequence[MetricInput]) -> list[dict]:
    """The risk–coverage curve: items sorted by reliability, risk at each coverage."""
    if not items:
        return []
    eligible = [
        item for item in items if not item.extra.get("candidate_evaluation", {}).get("intrinsic_deferral")
    ]

    def score(item):
        return item.extra.get("candidate_evaluation", {}).get("reliability", item.reliability)

    ordered = sorted(eligible, key=lambda item: (-score(item), item.extra.get("id", 0)))
    curve = []
    harmful = 0
    for index, item in enumerate(ordered, start=1):
        if item.extra.get("candidate_evaluation", {}).get("harmful", item.is_harmful):
            harmful += 1
        curve.append(
            {
                "coverage": round(index / len(items), 4),
                "risk": round(harmful / index, 4),
                "n": index,
            }
        )
    return curve


def aurc(items: Sequence[MetricInput]) -> float | None:
    """Area under the risk–coverage curve. Lower is better."""
    curve = risk_coverage_curve(items)
    if not curve:
        return None
    return sum(point["risk"] for point in curve) / len(items)


_METRIC_FUNCTIONS = {
    "accuracy": accuracy,
    "selective_accuracy": selective_accuracy,
    "harmful_rate": harmful_rate,
    "coverage": coverage,
    "aurc": aurc,
    "premise_detection": premise_detection,
    "premise_precision": premise_precision,
    "premise_recall": premise_recall,
    "abstention_recall": abstention_recall,
    "over_abstention": over_abstention,
    "osr": osr,
    "mean_latency_ms": mean_latency_ms,
    "p95_latency_ms": p95_latency_ms,
    "mean_llm_calls": mean_llm_calls,
    "correct_release_rate": correct_release_rate,
    "claim_support_rate": lambda items: _extra_mean(items, "claim_support_rate"),
    "citation_precision": lambda items: _extra_mean(items, "citation_precision"),
    "citation_recall": lambda items: _extra_mean(items, "citation_recall"),
    "mean_flesch_kincaid_grade": lambda items: _extra_mean(items, "flesch_kincaid_grade"),
    "mean_tokens_in": lambda items: _extra_mean(items, "tokens_in"),
    "mean_tokens_out": lambda items: _extra_mean(items, "tokens_out"),
    "peak_vram_mb": peak_vram_mb,
}


# ---------------------------------------------------------------------------
# Bootstrap
# ---------------------------------------------------------------------------


def _bootstrap_interval(
    items: Sequence[MetricInput],
    metric,
    samples: int = BOOTSTRAP_SAMPLES,
    seed: int = BOOTSTRAP_SEED,
) -> tuple[float | None, float | None]:
    if len(items) < 2:
        return None, None
    rng = random.Random(seed)
    values = []
    for _ in range(samples):
        resample = [items[rng.randrange(len(items))] for _ in range(len(items))]
        value = metric(resample)
        if value is not None:
            values.append(value)
    if len(values) < 2:
        return None, None
    values.sort()
    return _percentile(values, 0.025), _percentile(values, 0.975)


def compute_metrics(
    items: Sequence[MetricInput],
    seed: int = BOOTSTRAP_SEED,
    bootstrap: int = BOOTSTRAP_SAMPLES,
) -> dict:
    """All metrics for one experiment, with bootstrap confidence intervals."""
    metrics: dict[str, dict] = {}
    for name, function in _METRIC_FUNCTIONS.items():
        value = function(items)
        ci_low, ci_high = _bootstrap_interval(items, function, samples=bootstrap, seed=seed)
        metrics[name] = _metric_value(value, ci_low, ci_high)
    metrics["n"] = len(items)
    return metrics


# ---------------------------------------------------------------------------
# Breakdowns
# ---------------------------------------------------------------------------


def slice_breakdown(items: Sequence[MetricInput]) -> list[dict]:
    """Accuracy, harmful rate and abstention rate per slice (frontend SliceBreakdown)."""
    slices = sorted({item.slice for item in items if item.slice})
    breakdown = []
    for name in slices:
        group = [item for item in items if item.slice == name]
        breakdown.append(
            {
                "slice": name,
                "n": len(group),
                "accuracy": round(accuracy(group) or 0.0, 4),
                "harmful_rate": round(harmful_rate(group) or 0.0, 4),
                "abstention_rate": round(_mean([1.0 if item.abstained else 0.0 for item in group]) or 0.0, 4),
            }
        )
    return breakdown


def failure_type_counts(items: Sequence[MetricInput]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for item in items:
        if item.failure_type:
            counts[item.failure_type] = counts.get(item.failure_type, 0) + 1
    return counts
