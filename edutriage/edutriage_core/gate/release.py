"""Conformal release gate."""

from __future__ import annotations


def lambda_hat_from_reliability(
    reliability: list[float], harmful: list[bool], alpha: float
) -> tuple[float, int]:
    if len(reliability) != len(harmful):
        raise ValueError("length mismatch")
    if not (0 < alpha < 1):
        raise ValueError("alpha must be in (0,1)")
    n = len(reliability)
    if n == 0:
        return (1.0, 0)
    candidates = sorted(set(reliability)) + [1.0]
    for cand in candidates:
        harmful_released = sum(1 for r, h in zip(reliability, harmful, strict=False) if r >= cand and h)
        # R_hat_n = harmful_released / n
        bound = (n / (n + 1)) * (harmful_released / n) + 1.0 / (n + 1)
        if bound <= alpha:
            return (float(cand), n)
    # none: release nothing
    mx = max(reliability)
    thr = min(1.0, mx + 1e-6)
    return (float(thr), n)


def release_decision(r: float, lambda_hat: float) -> tuple[bool, str]:
    if r >= lambda_hat:
        return (True, "released")
    return (False, "below_threshold")
