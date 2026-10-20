"""Conformal release threshold (plan §4.4, §6.3).

λ̂ is the smallest reliability threshold whose released items keep the harmful
rate at or below α, with the usual finite-sample correction: at most
``floor(alpha * (n + 1))`` harmful items may pass.
"""

from __future__ import annotations

from collections.abc import Sequence

from .metrics import MetricInput


def compute_lambda_hat(items: Sequence[MetricInput], alpha: float) -> tuple[float, int]:
    """Return ``(lambda_hat, n)``.

    ``lambda_hat`` is the threshold: items with ``reliability >= lambda_hat``
    are released.  When no threshold satisfies the risk bound, the threshold
    is set above every reliability score, which releases nothing.
    """
    if not items:
        return 1.0, 0
    if not 0 < alpha < 1:
        raise ValueError("alpha must be between 0 and 1")

    n = len(items)
    allowed_harmful = int(alpha * (n + 1))
    scores = sorted({item.reliability for item in items})

    best: float | None = None
    for threshold in scores:
        released = [item for item in items if item.reliability >= threshold]
        harmful = sum(1 for item in released if item.is_harmful)
        if harmful <= allowed_harmful:
            best = threshold
            break

    if best is None:
        # Release nothing: the threshold sits above every score.
        return min(1.0, max(scores) + 1e-6), n
    return best, n


def harmful_rate_at(items: Sequence[MetricInput], lambda_hat: float) -> float | None:
    """The harmful rate among the items released at a given threshold."""
    released = [item for item in items if item.reliability >= lambda_hat]
    if not released:
        return None
    return sum(1 for item in released if item.is_harmful) / len(released)
