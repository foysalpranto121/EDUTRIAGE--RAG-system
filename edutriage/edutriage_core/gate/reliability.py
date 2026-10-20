"""Reliability calibration for the gate."""

from __future__ import annotations

import math


def default_calibrator() -> dict[str, object]:
    return {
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


def platt_scale(features: dict[str, float], calibrator: dict[str, object] | None = None) -> float:
    if calibrator is None:
        calibrator = default_calibrator()
    bias = float(calibrator.get("bias", 0.0))  # type: ignore[union-attr]
    weights = calibrator.get("weights", {})  # type: ignore[union-attr]
    f = bias
    for name, w in weights.items():  # type: ignore[union-attr]
        f += float(w) * float(features.get(name, 0.0))
    f = max(-30.0, min(30.0, f))
    r = 1.0 / (1.0 + math.exp(-f))
    return round(r, 6)
