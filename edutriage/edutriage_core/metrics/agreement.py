"""Inter-annotator agreement (plan §6.3).

Cohen's κ for two annotators, Krippendorff's α (nominal) for more.  Both are
computed from plain Python structures, so the annotation app can use them
without a scientific stack.
"""

from __future__ import annotations

from collections.abc import Sequence


def cohens_kappa(pairs: Sequence[tuple[str, str]]) -> float | None:
    """Cohen's κ for two raters over ``(label_a, label_b)`` pairs.

    Returns None when there are no pairs or when the expected agreement is 1
    (κ is undefined then).
    """
    if not pairs:
        return None
    labels = sorted({label for pair in pairs for label in pair})
    total = len(pairs)
    observed = sum(1 for a, b in pairs if a == b) / total

    a_counts = {label: 0 for label in labels}
    b_counts = {label: 0 for label in labels}
    for a, b in pairs:
        a_counts[a] += 1
        b_counts[b] += 1

    expected = sum((a_counts[label] / total) * (b_counts[label] / total) for label in labels)
    if expected >= 1:
        return None
    return (observed - expected) / (1 - expected)


def krippendorff_alpha_nominal(units: Sequence[dict]) -> float | None:
    """Krippendorff's α (nominal) for units like ``{rater_id: label}``.

    Units with fewer than two labels are ignored, as the definition requires.

    The implementation follows the coincidence-matrix formulation:

    * ``o[v][v']`` counts the ordered pairs of different positions in a unit
      that carry the values ``v`` and ``v'``, weighted by ``1 / (m_u - 1)``;
    * ``n_v`` is the number of values ``v`` in the pairable units and ``n`` the
      total number of pairable values;
    * the expected coincidences are ``e[v][v'] = n_v n_v' / (n - 1)``.

    For the nominal metric ``δ(v, v')`` is 1 when the values differ, so

        α = 1 - (Σ_{v≠v'} o[v][v']) / (Σ_{v≠v'} e[v][v'])
    """
    coincidence: dict[tuple[str, str], float] = {}
    pairable = 0
    for unit in units:
        values = list(unit.values())
        m = len(values)
        if m < 2:
            continue
        pairable += m
        weight = 1.0 / (m - 1)
        for index_a, value_a in enumerate(values):
            for index_b, value_b in enumerate(values):
                if index_a == index_b:
                    continue
                key = (value_a, value_b)
                coincidence[key] = coincidence.get(key, 0.0) + weight
    if pairable < 2:
        return None

    # Marginals: how often each value occurs in the pairable units.
    marginals: dict[str, float] = {}
    for (value_a, _), count in coincidence.items():
        marginals[value_a] = marginals.get(value_a, 0.0) + count
    n = sum(marginals.values())

    # Observed disagreement: the off-diagonal part of the coincidence matrix.
    observed = sum(count for (value_a, value_b), count in coincidence.items() if value_a != value_b)

    # Expected disagreement: every ordered pair of different values that the
    # marginals allow for.
    expected = 0.0
    for value_a, count_a in marginals.items():
        for value_b, count_b in marginals.items():
            if value_a == value_b:
                continue
            expected += count_a * count_b
    expected /= (n - 1)
    if expected <= 0:
        return None
    return 1 - observed / expected


def label_distribution(units: Sequence[dict]) -> list[dict]:
    """How often each label was used."""
    counts: dict[str, int] = {}
    for unit in units:
        for label in unit.values():
            counts[label] = counts.get(label, 0) + 1
    return [{"label": label, "count": count} for label, count in sorted(counts.items())]


def interpret_kappa(value: float | None) -> str:
    """The usual reading of a κ score."""
    if value is None:
        return "Not enough overlapping annotations to compute agreement."
    if value < 0:
        return "Worse than chance agreement."
    if value < 0.2:
        return "Slight agreement."
    if value < 0.4:
        return "Fair agreement."
    if value < 0.6:
        return "Moderate agreement."
    if value < 0.8:
        return "Substantial agreement."
    return "Almost perfect agreement."
