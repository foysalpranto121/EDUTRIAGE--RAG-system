"""Reliability calibration for the gate."""

from __future__ import annotations

import json
import math
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from edutriage_core.triage.training import canonical_sha256, feature_vector


def default_calibrator(variant: str = "full") -> dict[str, object]:
    result = {
        "name": "default",
        "bias": -0.6,
        "weights": {
            "answer_support": 1.2,
            "claim_support_mean": 1.0,
            "top_rerank_score": 0.8,
            "generator_confidence": 0.5,
            "osr": -1.0,
            "false_premise_prob": -1.5,
        },
    }
    if variant == "generic":
        from edutriage_core.triage.policy import GENERIC_SIGNAL_NAMES

        result["weights"] = {
            key: value for key, value in result["weights"].items() if key in GENERIC_SIGNAL_NAMES
        }
    elif variant != "full":
        raise ValueError("Unknown reliability variant")
    return result


def platt_scale(features: dict[str, float], calibrator: dict[str, object] | None = None) -> float:
    if calibrator is None:
        calibrator = default_calibrator()
    f = raw_reliability_score(features, calibrator)
    f = max(-30.0, min(30.0, f))
    r = 1.0 / (1.0 + math.exp(-f))
    return round(r, 6)


def raw_reliability_score(
    features: Mapping[str, float], calibrator: Mapping[str, Any] | None = None
) -> float:
    """The frozen, pre-sigmoid score; fitting must record which scorer it used."""
    calibrator = calibrator if calibrator is not None else default_calibrator()
    bias = float(calibrator.get("bias", 0.0))
    weights = calibrator.get("weights", {})  # type: ignore[union-attr]
    f = bias
    for name, w in weights.items():  # type: ignore[union-attr]
        f += float(w) * float(features.get(name, 0.0))
    if not math.isfinite(f):
        raise ValueError("Reliability features and coefficients must be finite.")
    return f


def _sigmoid(value: float) -> float:
    if value >= 0:
        return 1.0 / (1.0 + math.exp(-value))
    exp_value = math.exp(value)
    return exp_value / (1.0 + exp_value)


def fit_platt_calibrator(
    scores: Sequence[float],
    labels: Sequence[bool | int],
    *,
    split: str,
    groups: Sequence[str] | None = None,
    source: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Fit sigmoid slope/intercept by smoothed binary cross-entropy.

    Only held-out calibration rows may be used. The Platt-fit subset must be
    disjoint from the subsequent conformal threshold subset; stored groups and
    row identities allow the caller to enforce that distinction. Smoothed
    targets avoid infinite coefficients on a perfectly separable small sample.
    """
    if split != "calibration":
        raise ValueError("Platt fitting only accepts the calibration split.")
    if len(scores) != len(labels) or len(scores) < 4:
        raise ValueError("Platt fitting needs at least four paired scores and labels.")
    x = [float(score) for score in scores]
    if any(not math.isfinite(score) for score in x):
        raise ValueError("Calibration scores must be finite.")
    if any(not isinstance(label, (bool, int)) or label not in (0, 1) for label in labels):
        raise ValueError("Calibration labels must be explicit binary independent judgments.")
    y = [int(label) for label in labels]
    positives = sum(y)
    negatives = len(y) - positives
    if not positives or not negatives:
        raise ValueError("Platt fitting requires both positive and negative independent judgments.")
    mean = sum(x) / len(x)
    variance = sum((score - mean) ** 2 for score in x) / len(x)
    if variance <= 1e-16:
        raise ValueError("Calibration scores are constant; the slope cannot be estimated.")
    scale = math.sqrt(variance)
    standardized = [(score - mean) / scale for score in x]
    target_pos = (positives + 1.0) / (positives + 2.0)
    target_neg = 1.0 / (negatives + 2.0)
    targets = [target_pos if label else target_neg for label in y]
    slope = 0.0
    bias = math.log((positives + 1.0) / (negatives + 1.0))
    regularization = 1e-6

    def loss(a, b):
        total = regularization * a * a / 2
        for score, target in zip(standardized, targets, strict=True):
            z = a * score + b
            total += max(z, 0) + math.log1p(math.exp(-abs(z))) - target * z
        return total

    converged = False
    iterations = 0
    for iteration in range(1, 101):
        iterations = iteration
        g_a = regularization * slope
        g_b = 0.0
        h_aa = regularization
        h_ab = 0.0
        h_bb = 1e-12
        for score, target in zip(standardized, targets, strict=True):
            probability = _sigmoid(slope * score + bias)
            delta = probability - target
            curvature = max(probability * (1 - probability), 1e-12)
            g_a += delta * score
            g_b += delta
            h_aa += curvature * score * score
            h_ab += curvature * score
            h_bb += curvature
        if max(abs(g_a), abs(g_b)) < 1e-8:
            converged = True
            break
        determinant = h_aa * h_bb - h_ab * h_ab
        if determinant <= 0 or not math.isfinite(determinant):
            raise ValueError("The Platt-fit Hessian is singular.")
        step_a = (h_bb * g_a - h_ab * g_b) / determinant
        step_b = (h_aa * g_b - h_ab * g_a) / determinant
        old_loss = loss(slope, bias)
        step = 1.0
        while step >= 1e-8:
            next_a, next_b = slope - step * step_a, bias - step * step_b
            if loss(next_a, next_b) < old_loss:
                slope, bias = next_a, next_b
                break
            step /= 2
        else:
            if max(abs(g_a), abs(g_b)) < 1e-6:
                converged = True
                break
            raise ValueError("The Platt fit failed to converge.")
    if not converged:
        raise ValueError("The Platt fit exceeded its iteration limit.")
    fitted_slope = slope / scale
    fitted_bias = bias - slope * mean / scale
    row_payload = [list(pair) for pair in zip(x, y, strict=True)]
    actual_groups = list(groups or [])
    if groups is not None and (
        len(actual_groups) != len(scores) or any(not group for group in actual_groups)
    ):
        raise ValueError("Each Platt fitting row needs a source group when groups are supplied.")
    return {
        "slope": fitted_slope,
        "intercept": fitted_bias,
        "fit": {
            "split": split,
            "purpose": "platt_fit",
            "n": len(x),
            "positives": positives,
            "negatives": negatives,
            "groups": sorted(set(actual_groups)),
            "rows_sha256": canonical_sha256(row_payload),
            "source": dict(source or {}),
            "converged": converged,
            "iterations": iterations,
            "objective": "platt_smoothed_binary_cross_entropy",
            "log_loss": sum(
                -label * math.log(max(_sigmoid(fitted_slope * score + fitted_bias), 1e-15))
                - (1 - label) * math.log(max(1 - _sigmoid(fitted_slope * score + fitted_bias), 1e-15))
                for score, label in zip(x, y, strict=True)
            )
            / len(x),
        },
    }


def fit_reliability(
    features: Sequence[Mapping[str, float]],
    labels: Sequence[bool | int],
    *,
    split: str,
    groups: Sequence[str] | None = None,
    source: Mapping[str, Any] | None = None,
    base_calibrator: Mapping[str, Any] | None = None,
    variant: str = "full",
) -> dict[str, Any]:
    """Fit a true scalar Platt mapping and compose it with the frozen base score."""
    base = dict(base_calibrator) if base_calibrator is not None else default_calibrator(variant)
    for row in features:
        feature_vector(row, variant=variant)
    scores = [raw_reliability_score(row, base) for row in features]
    fitted = fit_platt_calibrator(scores, labels, split=split, groups=groups, source=source)
    slope = fitted["slope"]
    artifact = {
        "format_version": 1,
        "name": "fitted_platt",
        "model_type": "platt_logistic",
        "variant": variant,
        "bias": slope * float(base.get("bias", 0.0)) + fitted["intercept"],
        "weights": {name: slope * float(value) for name, value in base.get("weights", {}).items()},
        "base_score": base,
        "base_score_sha256": canonical_sha256(base),
        "slope": slope,
        "intercept": fitted["intercept"],
        "fit": fitted["fit"],
    }
    artifact["artifact_sha256"] = canonical_sha256(artifact)
    return artifact


def load_calibrator(path: str | Path) -> dict[str, Any]:
    with Path(path).open(encoding="utf-8") as stream:
        artifact = json.load(stream)
    if not isinstance(artifact, dict):
        raise ValueError("The reliability artifact must be a JSON object.")
    if artifact.get("model_type") != "platt_logistic":
        raise ValueError("Research reliability calibration requires a fitted Platt artifact.")
    from edutriage_core.triage.policy import schema_for_variant

    _, allowed_features = schema_for_variant(artifact.get("variant", "full"))
    if set(artifact.get("weights", {})) - set(allowed_features):
        raise ValueError("Reliability weights contain signals excluded from this variant")
    fit = artifact.get("fit", {})
    if fit.get("split") != "calibration" or fit.get("purpose") != "platt_fit" or not fit.get("converged"):
        raise ValueError("The reliability artifact does not attest a valid held-out Platt fit.")
    expected = canonical_sha256({key: value for key, value in artifact.items() if key != "artifact_sha256"})
    if artifact.get("artifact_sha256") != expected:
        raise ValueError("The reliability artifact checksum does not match.")
    raw_reliability_score({}, artifact)
    return artifact
