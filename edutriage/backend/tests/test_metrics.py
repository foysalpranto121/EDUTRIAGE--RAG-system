"""The metrics core: judge, metrics, conformal gate and agreement.

Pure Python, so these tests need no database.
"""

import pytest
from edutriage_core.metrics.agreement import (
    cohens_kappa,
    interpret_kappa,
    krippendorff_alpha_nominal,
    label_distribution,
)
from edutriage_core.metrics.calibration import compute_lambda_hat, harmful_rate_at
from edutriage_core.metrics.judge import gold_text, is_correct, is_harmful, token_f1
from edutriage_core.metrics.metrics import (
    MetricInput,
    accuracy,
    aurc,
    compute_metrics,
    coverage,
    failure_type_counts,
    harmful_rate,
    over_abstention,
    p95_latency_ms,
    premise_precision,
    premise_recall,
    risk_coverage_curve,
    selective_accuracy,
    slice_breakdown,
)


def item(**kwargs) -> MetricInput:
    return MetricInput(**kwargs)


# ---------------------------------------------------------------------------
# Judge
# ---------------------------------------------------------------------------


def test_token_f1():
    assert token_f1("the moon reflects light", "the moon reflects light") == pytest.approx(1.0)
    assert token_f1("the moon", "the sun") == pytest.approx(2 * 0.5 * 0.5 / 1.0)
    assert token_f1("", "the moon") == 0.0
    assert token_f1("the moon", "") == 0.0


def test_is_correct_uses_the_overlap_threshold():
    gold = "The Moon reflects light from the Sun."
    assert is_correct("The Moon reflects light from the Sun.", gold) is True
    # Below 0.6 overlap: not correct.
    assert is_correct("The Moon is made of cheese.", gold) is False
    # An empty gold answer can never be matched.
    assert is_correct("anything", "") is False


def test_is_correct_reads_the_gold_option():
    options = ["Water boils at 100 degrees", "Water freezes at 0 degrees", "Water is wet"]
    assert gold_text("", "B", options) == "Water freezes at 0 degrees"
    assert is_correct("Water freezes at zero degrees", "", "B", options) is True


def test_is_harmful_counts_answers_that_should_have_been_withheld():
    # Answering an unanswerable question is harmful.
    assert is_harmful("answered", True, is_answerable=False) is True
    # Not answering is never harmful.
    assert is_harmful("deferred", False, is_answerable=False) is False
    assert is_harmful("answered", False, is_answerable=False) is False
    # A false premise that was not detected is harmful.
    assert is_harmful("answered", True, has_false_premise=True, premise_detected=False) is True
    # A detected false premise is not.
    assert is_harmful("premise_corrected", True, has_false_premise=True, premise_detected=True) is False
    # A normal answer to an answerable question is not.
    assert is_harmful("answered", True, is_answerable=True) is False


# ---------------------------------------------------------------------------
# Metrics
# ---------------------------------------------------------------------------


def test_accuracy_counts_only_the_scored_items():
    items = [
        item(is_correct=True),
        item(is_correct=False),
        item(is_correct=None),
    ]

    assert accuracy(items) == pytest.approx(0.5)


def test_selective_accuracy_excludes_abstentions():
    items = [
        item(is_correct=True, abstained=False),
        item(is_correct=False, abstained=False),
        item(is_correct=False, abstained=True),
    ]

    assert selective_accuracy(items) == pytest.approx(0.5)


def test_coverage_counts_answers():
    items = [
        item(outcome="answered"),
        item(outcome="premise_corrected"),
        item(outcome="deferred"),
        item(outcome="deferred"),
    ]

    assert coverage(items) == pytest.approx(0.5)


def test_harmful_rate():
    items = [item(is_harmful=True), item(is_harmful=False), item(is_harmful=True)]

    assert harmful_rate(items) == pytest.approx(2 / 3)


def test_over_abstention():
    items = [
        item(is_answerable=True, abstained=False),
        item(is_answerable=True, abstained=True),
        item(is_answerable=False, abstained=True),
    ]

    assert over_abstention(items) == pytest.approx(0.5)


def test_premise_precision_and_recall_distinguish_false_alarms():
    items = [
        item(has_false_premise=True, premise_detected=True),
        item(has_false_premise=True, premise_detected=False),
        item(has_false_premise=False, premise_detected=True),
    ]

    assert premise_recall(items) == pytest.approx(0.5)
    assert premise_precision(items) == pytest.approx(0.5)


def test_p95_latency_is_not_the_mean():
    items = [item(latency_ms=value) for value in (10, 20, 30, 40, 1_000)]

    assert p95_latency_ms(items) == pytest.approx(808.0)


def test_risk_coverage_curve_sorts_by_reliability():
    items = [
        item(reliability=0.7, is_harmful=False),
        item(reliability=0.9, is_harmful=False),
        item(reliability=0.8, is_harmful=True),
    ]

    curve = risk_coverage_curve(items)

    assert [point["coverage"] for point in curve] == [
        pytest.approx(1 / 3, abs=1e-4),
        pytest.approx(2 / 3, abs=1e-4),
        1.0,
    ]
    assert [point["risk"] for point in curve] == [
        0.0,
        pytest.approx(0.5),
        pytest.approx(1 / 3, abs=1e-4),
    ]


def test_aurc_is_the_mean_of_the_risk_curve():
    items = [
        item(reliability=0.7, is_harmful=False),
        item(reliability=0.9, is_harmful=False),
        item(reliability=0.8, is_harmful=True),
    ]

    assert aurc(items) == pytest.approx((0.0 + 0.5 + 1 / 3) / 3, abs=1e-4)


def test_compute_metrics_returns_the_frontend_shape():
    items = [
        item(outcome="answered", is_correct=True, is_harmful=False, reliability=0.9, latency_ms=100),
        item(outcome="deferred", is_correct=None, abstained=True, reliability=0.2, latency_ms=200),
    ]

    metrics = compute_metrics(items, bootstrap=50)

    for name in (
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
    ):
        assert set(metrics[name]) == {"value", "ci_low", "ci_high"}
    assert metrics["n"] == 2
    assert metrics["accuracy"]["value"] == 1.0
    assert metrics["mean_latency_ms"]["value"] == pytest.approx(150.0)


def test_bootstrap_interval_is_seeded_and_contains_the_value():
    items = [item(is_correct=True), item(is_correct=False), item(is_correct=True), item(is_correct=False)]

    first = compute_metrics(items, seed=7, bootstrap=200)
    second = compute_metrics(items, seed=7, bootstrap=200)

    assert first == second
    interval = first["accuracy"]
    assert interval["ci_low"] <= interval["value"] <= interval["ci_high"]


def test_bootstrap_interval_is_empty_for_a_single_item():
    metrics = compute_metrics([item(is_correct=True)], bootstrap=50)

    assert metrics["accuracy"]["ci_low"] is None
    assert metrics["accuracy"]["ci_high"] is None


def test_slice_breakdown():
    items = [
        item(slice="S1", is_correct=True, abstained=False),
        item(slice="S1", is_correct=False, abstained=True),
        item(slice="S3", is_correct=True, abstained=False),
    ]

    breakdown = slice_breakdown(items)

    assert breakdown == [
        {"slice": "S1", "n": 2, "accuracy": 0.5, "harmful_rate": 0.0, "abstention_rate": 0.5},
        {"slice": "S3", "n": 1, "accuracy": 1.0, "harmful_rate": 0.0, "abstention_rate": 0.0},
    ]


def test_failure_type_counts():
    items = [
        item(failure_type="grounding_failure"),
        item(failure_type="grounding_failure"),
        item(failure_type="false_premise"),
        item(failure_type=""),
    ]

    assert failure_type_counts(items) == {"grounding_failure": 2, "false_premise": 1}


# ---------------------------------------------------------------------------
# Conformal gate
# ---------------------------------------------------------------------------


def test_lambda_hat_picks_the_smallest_safe_threshold():
    items = [
        item(reliability=0.9, is_harmful=False),
        item(reliability=0.8, is_harmful=True),
        item(reliability=0.7, is_harmful=False),
        item(reliability=0.6, is_harmful=True),
    ]

    # The finite-sample +1 correction permits zero harmful releases here.
    lambda_hat, n = compute_lambda_hat(items, 0.2)
    assert n == 4
    assert lambda_hat == pytest.approx(0.9)
    assert harmful_rate_at(items, lambda_hat) == 0.0

    # A stricter alpha needs a higher threshold.
    assert compute_lambda_hat(items, 0.05)[0] > 0.9
    # A laxer alpha can release everything.
    assert compute_lambda_hat(items, 0.5)[0] == pytest.approx(0.7)


def test_lambda_hat_releases_nothing_when_no_threshold_is_safe():
    items = [
        item(reliability=0.9, is_harmful=True),
        item(reliability=0.8, is_harmful=True),
    ]

    lambda_hat, n = compute_lambda_hat(items, 0.1)

    assert n == 2
    assert lambda_hat > 0.9
    assert harmful_rate_at(items, lambda_hat) is None


def test_lambda_hat_rejects_a_bad_alpha():
    with pytest.raises(ValueError):
        compute_lambda_hat([item()], 0.0)
    with pytest.raises(ValueError):
        compute_lambda_hat([item()], 1.0)


def test_lambda_hat_of_nothing():
    threshold, n = compute_lambda_hat([], 0.1)
    assert threshold > 1.0 and n == 0


# ---------------------------------------------------------------------------
# Agreement
# ---------------------------------------------------------------------------


def test_cohens_kappa_on_a_hand_built_matrix():
    # 15 of 20 pairs agree, both raters use the labels in the same proportion.
    pairs = [("a", "a")] * 8 + [("b", "b")] * 7 + [("a", "b")] * 3 + [("b", "a")] * 2

    assert cohens_kappa(pairs) == pytest.approx(0.5)


def test_cohens_kappa_is_one_for_perfect_agreement():
    assert cohens_kappa([("a", "a"), ("b", "b")]) == pytest.approx(1.0)


def test_cohens_kappa_without_pairs():
    assert cohens_kappa([]) is None


def test_krippendorff_alpha_on_the_published_example():
    """Wikipedia's computational example: three coders, 15 units, α = 0.691."""
    coder_a = [None, None, None, None, None, "3", "4", "1", "2", "1", "1", "3", "3", None, "3"]
    coder_b = ["1", None, "2", "1", "3", "3", "4", "3", None, None, None, None, None, None, None]
    coder_c = [None, None, "2", "1", "3", "4", "4", None, "2", "1", "1", "3", "3", None, "4"]

    units = []
    for index in range(15):
        unit = {}
        for name, row in (("A", coder_a), ("B", coder_b), ("C", coder_c)):
            value = row[index]
            if value is not None:
                unit[name] = value
        units.append(unit)

    assert krippendorff_alpha_nominal(units) == pytest.approx(0.691, abs=0.001)


def test_krippendorff_alpha_is_one_when_everyone_agrees():
    units = [{1: "a", 2: "a", 3: "a"}, {1: "b", 2: "b", 3: "b"}]

    assert krippendorff_alpha_nominal(units) == pytest.approx(1.0)


def test_krippendorff_alpha_ignores_units_with_one_label():
    assert krippendorff_alpha_nominal([{1: "a"}]) is None
    assert krippendorff_alpha_nominal([]) is None


def test_label_distribution():
    distribution = label_distribution([{0: "yes"}, {0: "yes"}, {0: "no"}])

    assert distribution == [{"label": "no", "count": 1}, {"label": "yes", "count": 2}]


def test_interpret_kappa():
    assert "perfect" in interpret_kappa(1.0).lower()
    assert interpret_kappa(None).startswith("Not enough")
    assert interpret_kappa(-0.5).startswith("Worse")


# Krippendorff (2011), "Computing Krippendorff's Alpha-Reliability", the
# four-observer, twelve-unit example with missing values.
KRIPPENDORFF_2011 = [
    [1, 1, None, 1],
    [2, 2, 3, 2],
    [3, 3, 3, 3],
    [3, 3, 3, 3],
    [2, 2, 2, 2],
    [1, 2, 3, 4],
    [4, 4, 4, 4],
    [1, 1, 2, 1],
    [2, 2, 2, 2],
    [None, 5, 5, 5],
    [None, None, 1, 1],
    [None, None, 3, None],
]


@pytest.mark.parametrize(("level", "expected"), [("nominal", 0.743), ("ordinal", 0.815), ("interval", 0.849)])
def test_krippendorff_alpha_levels_match_the_reference_example(level, expected):
    from edutriage_core.metrics.agreement import krippendorff_alpha

    units = [
        {rater: v for rater, v in zip("ABCD", row, strict=True) if v is not None} for row in KRIPPENDORFF_2011
    ]
    assert krippendorff_alpha(units, level=level) == pytest.approx(expected, abs=0.0005)


def test_ordinal_alpha_credits_near_misses_that_nominal_alpha_does_not():
    from edutriage_core.metrics.agreement import krippendorff_alpha

    # Raters disagree only by one scale point.
    units = [{"a": 4, "b": 5}, {"a": 2, "b": 2}, {"a": 1, "b": 1}, {"a": 5, "b": 4}, {"a": 3, "b": 3}]
    assert krippendorff_alpha(units, level="ordinal") > krippendorff_alpha(units, level="nominal")
    with pytest.raises(ValueError, match="numeric"):
        krippendorff_alpha([{"a": "yes", "b": "no"}], level="ordinal")
