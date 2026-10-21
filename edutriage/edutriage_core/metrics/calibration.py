"""Conformal release threshold (plan §4.4, §6.3).

The loss is a harmful release per student question, not error conditional on
answering. The finite-sample upper bound is ``(harmful_releases + 1)/(n + 1)``.
"""

from __future__ import annotations

from collections.abc import Sequence

from edutriage_core.gate.release import lambda_hat_from_reliability

from .metrics import MetricInput


def compute_lambda_hat(items: Sequence[MetricInput], alpha: float) -> tuple[float, int]:
    """Return ``(lambda_hat, n)``.

    ``lambda_hat`` is the threshold: items with ``reliability >= lambda_hat``
    are released.  When no threshold satisfies the risk bound, the threshold
    is set above every reliability score, which releases nothing.
    """
    return lambda_hat_from_reliability(
        [item.reliability for item in items], [item.is_harmful for item in items], alpha
    )


def joint_harmful_risk_at(items: Sequence[MetricInput], lambda_hat: float) -> float | None:
    """Proposal loss: harmful releases divided by ALL calibration questions."""
    if not items:
        return None
    return sum(item.is_harmful and item.reliability >= lambda_hat for item in items) / len(items)


def corrected_risk_bound(items: Sequence[MetricInput], lambda_hat: float) -> float:
    """Finite-sample CRC criterion, including its +1 correction."""
    return (sum(item.is_harmful and item.reliability >= lambda_hat for item in items) + 1) / (len(items) + 1)


def harmful_rate_at(items: Sequence[MetricInput], lambda_hat: float) -> float | None:
    """The harmful rate among the items released at a given threshold."""
    released = [item for item in items if item.reliability >= lambda_hat]
    if not released:
        return None
    return sum(1 for item in released if item.is_harmful) / len(released)
