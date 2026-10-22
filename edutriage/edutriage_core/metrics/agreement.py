"""Inter-annotator agreement (plan §6.3).

Cohen's κ for two annotators of a categorical label, and Krippendorff's α at
the nominal, ordinal or interval level for any number of annotators.  The 1-5
response ratings of the human study (proposal §7.4) are ordinal, so they use
ordinal α; a nominal statistic would count a 4-versus-5 split as a full
disagreement.  Everything is computed from plain Python structures, so the
annotation app can use it without a scientific stack.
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


KRIPPENDORFF_LEVELS = ("nominal", "ordinal", "interval")


def krippendorff_alpha_nominal(units: Sequence[dict]) -> float | None:
    """Krippendorff's α (nominal) for units like ``{rater_id: label}``."""
    return krippendorff_alpha(units, level="nominal")


def krippendorff_alpha(units: Sequence[dict], level: str = "nominal") -> float | None:
    """Krippendorff's α for units like ``{rater_id: value}``.

    Units with fewer than two values are ignored, as the definition requires,
    so raters may skip items.  The implementation follows the
    coincidence-matrix formulation (Krippendorff 2011, "Computing
    Krippendorff's Alpha-Reliability"):

    * ``o[c][k]`` counts the ordered pairs of different positions in a unit
      that carry the values ``c`` and ``k``, weighted by ``1 / (m_u - 1)``;
    * ``n_c`` is the number of values ``c`` in the pairable units and ``n``
      the total number of pairable values;

        α = 1 - (n - 1) Σ o[c][k] δ²(c, k) / Σ n_c n_k δ²(c, k)

    with ``δ²`` = 1 for different nominal values, ``(c - k)²`` at the
    interval level, and at the ordinal level the squared rank distance
    ``(Σ_{g=c..k} n_g - (n_c + n_k) / 2)²``.  Ordinal and interval values
    must be numbers (or numeric strings such as ``"4"``).
    """
    if level not in KRIPPENDORFF_LEVELS:
        raise ValueError(f"level must be one of {KRIPPENDORFF_LEVELS}")
    if level != "nominal":
        try:
            units = [{rater: float(value) for rater, value in unit.items()} for unit in units]
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{level} α needs numeric ratings") from exc
    coincidence: dict[tuple, float] = {}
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
    marginals: dict = {}
    for (value_a, _), count in coincidence.items():
        marginals[value_a] = marginals.get(value_a, 0.0) + count
    n = sum(marginals.values())
    delta = _delta_squared(level, marginals)

    # Observed disagreement: the coincidences weighted by their distance.
    observed = sum(count * delta(value_a, value_b) for (value_a, value_b), count in coincidence.items())

    # Expected disagreement: every ordered pair of values the marginals allow for.
    expected = 0.0
    for value_a, count_a in marginals.items():
        for value_b, count_b in marginals.items():
            if value_a != value_b:
                expected += count_a * count_b * delta(value_a, value_b)
    expected /= n - 1
    if expected <= 0:
        return None
    return 1 - observed / expected


def _delta_squared(level: str, marginals: dict):
    """The squared difference function δ² of Krippendorff's α at a level."""
    if level == "nominal":
        return lambda a, b: 0.0 if a == b else 1.0
    if level == "interval":
        return lambda a, b: (a - b) ** 2
    ordered = sorted(marginals)
    position = {value: index for index, value in enumerate(ordered)}

    def ordinal(a, b):
        low, high = sorted((position[a], position[b]))
        between = sum(marginals[ordered[index]] for index in range(low, high + 1))
        return (between - (marginals[a] + marginals[b]) / 2) ** 2

    return ordinal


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
