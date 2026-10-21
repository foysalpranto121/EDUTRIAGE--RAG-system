"""Conformal release gate."""

from __future__ import annotations

import math


def lambda_hat_from_reliability(
    reliability: list[float], harmful: list[bool], alpha: float
) -> tuple[float, int]:
    if len(reliability) != len(harmful):
        raise ValueError("length mismatch")
    if not (0 < alpha < 1):
        raise ValueError("alpha must be in (0,1)")
    if any(not math.isfinite(r) or not 0 <= r <= 1 for r in reliability):
        raise ValueError("reliability must contain finite probabilities in [0,1]")
    n = len(reliability)
    if n == 0:
        return (math.nextafter(1.0, math.inf), 0)
    candidates = sorted(set(reliability))
    for cand in candidates:
        harmful_released = sum(1 for r, h in zip(reliability, harmful, strict=False) if r >= cand and h)
        # R_hat_n = harmful_released / n
        bound = (n / (n + 1)) * (harmful_released / n) + 1.0 / (n + 1)
        if bound <= alpha:
            return (float(cand), n)
    # none: release nothing
    mx = max(reliability)
    thr = math.nextafter(mx, math.inf)
    return (float(thr), n)


def release_decision(r: float, lambda_hat: float) -> tuple[bool, str]:
    if not math.isfinite(r) or not 0 <= r <= 1 or not math.isfinite(lambda_hat):
        raise ValueError("gate scores and thresholds must be finite; scores must be in [0,1]")
    if r >= lambda_hat:
        return (True, "released")
    return (False, "below_threshold")
