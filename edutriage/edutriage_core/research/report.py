"""Paired experiment comparisons and explicitly counted human-evaluation evidence.

The report never invents missing judgements, intersects mismatched test sets,
or treats repeated seeds as independent questions. A single seed uses a paired
item bootstrap; multiple seeds use a paired hierarchical seed/item bootstrap.
"""

from __future__ import annotations

import math
import random
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from itertools import combinations
from typing import Any

from edutriage_core.metrics import metrics as metric_functions
from edutriage_core.metrics.agreement import cohens_kappa, krippendorff_alpha, krippendorff_alpha_nominal
from edutriage_core.metrics.metrics import MetricInput

DEFAULT_RESAMPLES = 10_000
COMPARISON_METRICS = ("accuracy", "harmful_rate", "coverage", "selective_accuracy", "aurc")


@dataclass(frozen=True)
class RunEvidence:
    experiment_id: str
    system: str
    seed: int
    items: Mapping[str, MetricInput]
    judges: Mapping[str, str]
    judge_labels: Mapping[str, str] = field(default_factory=dict)
    provenance: dict = field(default_factory=dict)
    metrics: dict = field(default_factory=dict)
    status: str = "succeeded"


def _percentile(values: Sequence[float], quantile: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    position = quantile * (len(ordered) - 1)
    lower = int(position)
    upper = min(lower + 1, len(ordered) - 1)
    return ordered[lower] + (ordered[upper] - ordered[lower]) * (position - lower)


def exact_mcnemar(left: Sequence[bool], right: Sequence[bool]) -> dict:
    """Two-sided exact binomial McNemar test; no chi-square approximation."""
    if len(left) != len(right) or not left:
        raise ValueError("McNemar requires nonempty paired verdicts for the same questions.")
    if any(type(value) is not bool for value in (*left, *right)):
        raise ValueError("McNemar requires actual boolean verdicts; unscored items cannot be dropped.")
    left_only = sum(a and not b for a, b in zip(left, right, strict=True))
    right_only = sum(b and not a for a, b in zip(left, right, strict=True))
    discordant = left_only + right_only
    if discordant:
        k = min(left_only, right_only)
        log_probabilities = [
            math.lgamma(discordant + 1)
            - math.lgamma(i + 1)
            - math.lgamma(discordant - i + 1)
            - discordant * math.log(2)
            for i in range(k + 1)
        ]
        peak = max(log_probabilities)
        p_value = min(1.0, 2 * math.exp(peak) * sum(math.exp(value - peak) for value in log_probabilities))
    else:
        p_value = 1.0
    return {
        "n_pairs": len(left),
        "left_only_correct": left_only,
        "right_only_correct": right_only,
        "p_value": p_value,
        "method": "exact_two_sided_mcnemar",
    }


def holm_adjust(p_values: Mapping[str, float]) -> dict[str, float]:
    """Holm step-down familywise correction across the supplied hypotheses."""
    if any(not math.isfinite(value) or not 0 <= value <= 1 for value in p_values.values()):
        raise ValueError("Holm correction requires finite p-values in [0, 1].")
    ordered = sorted(p_values.items(), key=lambda item: (item[1], item[0]))
    adjusted, previous = {}, 0.0
    for rank, (name, value) in enumerate(ordered):
        previous = min(1.0, max(previous, value * (len(ordered) - rank)))
        adjusted[name] = previous
    return adjusted


def _aligned_runs(
    left: Sequence[RunEvidence], right: Sequence[RunEvidence]
) -> list[tuple[RunEvidence, RunEvidence]]:
    left_map, right_map = {run.seed: run for run in left}, {run.seed: run for run in right}
    if len(left_map) != len(left) or len(right_map) != len(right):
        raise ValueError("Each system may have only one run per seed; select one model/corpus/configuration.")
    if not left_map or set(left_map) != set(right_map):
        raise ValueError("Paired comparisons require exactly matching seed sets.")
    paired = []
    for seed in sorted(left_map):
        a, b = left_map[seed], right_map[seed]
        if not a.items or set(a.items) != set(b.items):
            raise ValueError(f"Seed {seed}: paired comparisons require exactly matching, nonempty item IDs.")
        paired.append((a, b))
    return paired


def paired_bootstrap(
    left: Sequence[RunEvidence],
    right: Sequence[RunEvidence],
    *,
    metric: str,
    resamples: int = DEFAULT_RESAMPLES,
    seed: int = 42,
) -> dict:
    """Estimate left-minus-right with preserved same-question/seed pairing.

    Systems must share every seed and every question within a seed. Resampling
    first selects seeds and then selects questions within each selected seed;
    bootstrap samples where a metric is mathematically undefined are counted
    explicitly rather than silently converted to zero.
    """
    if metric not in metric_functions.METRIC_NAMES:
        raise ValueError(f"Unknown metric {metric!r}.")
    if resamples < 1:
        raise ValueError("At least one bootstrap resample is required.")
    pairs = _aligned_runs(left, right)
    if metric in {"accuracy", "selective_accuracy"} and any(
        item.is_correct is None and not item.abstained
        for pair in pairs
        for run in pair
        for item in run.items.values()
    ):
        return {"metric": metric, "not_computable": "unscored_items", "n_seeds": len(pairs)}
    function = metric_functions._METRIC_FUNCTIONS[metric]
    if metric == "accuracy":
        # Match the unconditional McNemar endpoint, even when a legacy
        # snapshot used accuracy only among released responses.
        def function(items):
            return sum(not item.abstained and item.is_correct is True for item in items) / len(items)

    by_seed = [
        ([a.items[key] for key in sorted(a.items)], [b.items[key] for key in sorted(a.items)])
        for a, b in pairs
    ]

    def difference(groups: Sequence[tuple[list, list]]) -> float | None:
        effects = []
        for a, b in groups:
            av, bv = function(a), function(b)
            if av is None or bv is None:
                return None
            effects.append(av - bv)
        return sum(effects) / len(effects)

    estimate = difference(by_seed)
    rng = random.Random(seed)
    distribution = []
    for _ in range(resamples):
        sampled = []
        selected = [rng.randrange(len(by_seed)) for _ in by_seed] if len(by_seed) > 1 else [0]
        for index in selected:
            a, b = by_seed[index]
            positions = [rng.randrange(len(a)) for _ in a]
            sampled.append(([a[position] for position in positions], [b[position] for position in positions]))
        value = difference(sampled)
        if value is not None:
            distribution.append(value)
    return {
        "metric": metric,
        "metric_definition": "unconditional_correct_release" if metric == "accuracy" else metric,
        "left_minus_right": estimate,
        "ci_low": _percentile(distribution, 0.025),
        "ci_high": _percentile(distribution, 0.975),
        "confidence": 0.95,
        "resamples_requested": resamples,
        "resamples_defined": len(distribution),
        "n_seeds": len(pairs),
        "item_counts_per_seed": {str(a.seed): len(a.items) for a, _ in pairs},
        "method": "paired_hierarchical_seed_item_bootstrap" if len(pairs) > 1 else "paired_item_bootstrap",
        "ci_scope": "across seeds and items"
        if len(pairs) > 1
        else "items within one seed; not seed variation",
    }


def human_evaluation_summary(units: Sequence[Mapping[str, Any]]) -> dict:
    """Summarise actual blinded annotation units, never scheduled assignments.

    A unit has task_type, source_id, system, blind and ratings_by_rater. Ratings
    are dictionaries (e.g. correctness/helpfulness/premise/grade scores), and
    every dimension receives its own agreement calculation.
    """
    seen, counts = set(), defaultdict(int)
    dimension_units: dict[tuple[str, str, str], list[dict]] = defaultdict(list)
    incomplete_dimensions = 0
    auto_human_pairs = []
    unresolved_judge_units = 0
    for unit in units:
        key = (str(unit.get("task_type")), str(unit.get("source_id")))
        if key in seen:
            raise ValueError(
                "A human-evaluation source item was supplied more than once for the same task type."
            )
        seen.add(key)
        ratings = unit.get("ratings_by_rater") or {}
        if not isinstance(ratings, dict):
            raise ValueError("ratings_by_rater must be a dictionary.")
        task, system = str(unit.get("task_type") or ""), str(unit.get("system") or "")
        if len(ratings) < 2 or not unit.get("blind"):
            continue
        if task == "response_rating":
            required = {"correctness", "helpfulness", "premise", "grade"}
            valid = all(
                isinstance(scores, dict)
                and required <= set(scores)
                and all(
                    type(scores[dimension]) in {int, float} and 1 <= scores[dimension] <= 5
                    for dimension in required
                )
                for scores in ratings.values()
            )
            if not valid:
                incomplete_dimensions += 1
                continue
        counts[(task, system)] += 1
        if task == "judge_validation":
            automatic = unit.get("automatic_label")
            human_labels = [
                str(value["label"])
                for value in ratings.values()
                if isinstance(value, dict) and "label" in value
            ]
            adjudicated = unit.get("adjudicated_label")
            consensus = (
                adjudicated
                if adjudicated is not None
                else (
                    human_labels[0]
                    if len(human_labels) == len(ratings) and len(set(human_labels)) == 1
                    else None
                )
            )
            if automatic is not None and consensus is not None:
                auto_human_pairs.append((str(automatic), str(consensus)))
            else:
                unresolved_judge_units += 1
        dimensions = (
            set.intersection(*(set(value) for value in ratings.values() if isinstance(value, dict)))
            if all(isinstance(value, dict) for value in ratings.values())
            else set()
        )
        for dimension in sorted(dimensions):
            dimension_units[(task, system, dimension)].append(
                {str(rater): str(value[dimension]) for rater, value in ratings.items()}
            )
    agreement = []
    for (task, system, dimension), selected in sorted(dimension_units.items()):
        raters = sorted({rater for unit in selected for rater in unit})
        if task == "response_rating":
            # 1-5 scales are ordinal (proposal §7.4 reports Krippendorff's α).
            value, method = krippendorff_alpha(selected, level="ordinal"), "krippendorff_alpha_ordinal"
        elif len(raters) == 2:
            pairs = [(unit[raters[0]], unit[raters[1]]) for unit in selected if set(raters) <= set(unit)]
            value, method = cohens_kappa(pairs), "cohen_kappa"
        else:
            value, method = krippendorff_alpha_nominal(selected), "krippendorff_alpha_nominal"
        agreement.append(
            {
                "task_type": task,
                "system": system,
                "dimension": dimension,
                "value": value,
                "method": method,
                "n_items": len(selected),
            }
        )
    reasons = []
    for system in ("B3", "B9", "edutriage"):
        if counts[("response_rating", system)] < 150:
            reasons.append(f"response_rating_below_150:{system}")
    judge_count = sum(count for (task, _), count in counts.items() if task == "judge_validation")
    if len(auto_human_pairs) < 200:
        reasons.append("judge_validation_below_200")
    auto_human_kappa = cohens_kappa(auto_human_pairs)
    if auto_human_kappa is None:
        reasons.append("judge_agreement_not_computable")
    return {
        "human_evaluation_complete": not reasons,
        "reasons": reasons,
        "counts": [
            {"task_type": task, "system": system, "overlapping_blind_items": count}
            for (task, system), count in sorted(counts.items())
        ],
        "agreement": agreement,
        "automatic_judge_validation": {
            "n_overlapping_blind_items": judge_count,
            "n_resolved_auto_human_pairs": len(auto_human_pairs),
            "n_missing_or_unresolved_pairs": unresolved_judge_units,
            "cohen_kappa": auto_human_kappa,
            "consensus_rule": "unanimous human label or explicitly supplied adjudicated_label",
        },
        "response_rating_dimensions": ["correctness", "helpfulness", "premise", "grade"],
        "response_items_with_incomplete_dimensions": incomplete_dimensions,
        "ratings_required_per_item": 2,
    }


def build_research_report(
    runs: Sequence[RunEvidence],
    *,
    resamples: int = DEFAULT_RESAMPLES,
    seed: int = 42,
    comparison_metrics: Sequence[str] = COMPARISON_METRICS,
    human_units: Sequence[Mapping[str, Any]] = (),
) -> dict:
    """Combine real snapshots, paired comparisons and separate human readiness."""
    if not runs:
        raise ValueError("Select at least one completed experiment.")
    if resamples < 1:
        raise ValueError("At least one bootstrap resample is required.")
    if not comparison_metrics or len(set(comparison_metrics)) != len(comparison_metrics):
        raise ValueError("Select at least one distinct comparison metric.")
    if len({run.experiment_id for run in runs}) != len(runs):
        raise ValueError("Experiments cannot be included twice.")
    by_system: dict[str, list[RunEvidence]] = defaultdict(list)
    reasons = []
    for run in runs:
        if run.status != "succeeded" or not run.items:
            raise ValueError(f"Experiment {run.experiment_id} is not a completed, nonempty run.")
        by_system[run.system].append(run)
        if not run.provenance.get("research_ready"):
            reasons.append(f"development_only:{run.experiment_id}")
        released = {key for key, item in run.items.items() if not item.abstained}
        if not released <= set(run.judges) or any(
            run.judges.get(key) not in {"nli", "llm"}
            and run.judge_labels.get(key) not in {"normalized-exact", "structural-unanswerable"}
            for key in released
        ):
            reasons.append(f"independent_judgements_missing:{run.experiment_id}")
        if any(item.is_correct is None and not item.abstained for item in run.items.values()):
            reasons.append(f"unscored_items:{run.experiment_id}")
    for system, selected in by_system.items():
        if len({run.seed for run in selected}) != len(selected):
            raise ValueError(f"System {system}: more than one experiment uses the same seed.")
    # Ablations run on the dev split; their evidence never mixes with test results.
    scopes = {run.provenance.get("evidence_scope", "test") for run in runs}
    if len(scopes) > 1:
        reasons.append("mixed_test_and_dev_evidence")
    evidence_scope = scopes.pop() if len(scopes) == 1 else "mixed"
    comparisons, p_values = [], {}
    for left_name, right_name in combinations(sorted(by_system), 2):
        left, right = by_system[left_name], by_system[right_name]
        pairs = _aligned_runs(left, right)
        mcnemar = []
        for a, b in pairs:
            if any(
                item.is_correct is None and not item.abstained
                for run in (a, b)
                for item in run.items.values()
            ):
                mcnemar.append({"seed": a.seed, "not_computable": "unscored_items"})
                continue
            result = exact_mcnemar(
                [not a.items[key].abstained and a.items[key].is_correct is True for key in sorted(a.items)],
                [not b.items[key].abstained and b.items[key].is_correct is True for key in sorted(a.items)],
            )
            hypothesis = f"{left_name}:{right_name}:seed={a.seed}"
            p_values[hypothesis] = result["p_value"]
            mcnemar.append(
                {
                    "seed": a.seed,
                    "hypothesis": hypothesis,
                    "endpoint": "unconditional_correct_release",
                    "endpoint_definition": "released AND is_correct; all deferrals are false",
                    **result,
                }
            )
        comparisons.append(
            {
                "left": left_name,
                "right": right_name,
                "mcnemar_per_seed": mcnemar,
                "paired_bootstrap": [
                    paired_bootstrap(left, right, metric=metric, resamples=resamples, seed=seed)
                    for metric in comparison_metrics
                ],
            }
        )
    adjusted = holm_adjust(p_values)
    for comparison in comparisons:
        for result in comparison["mcnemar_per_seed"]:
            if "hypothesis" in result:
                result["p_value_holm"] = adjusted[result["hypothesis"]]
    human = human_evaluation_summary(human_units)
    return {
        "schema_version": 1,
        "evidence_scope": evidence_scope,
        "runtime_evidence_ready": not reasons,
        "runtime_evidence_reasons": sorted(set(reasons)),
        "human_evaluation": human,
        "statistical_requirements_complete": resamples >= DEFAULT_RESAMPLES,
        "paper_evidence_complete": evidence_scope == "test"
        and not reasons
        and human["human_evaluation_complete"]
        and resamples >= DEFAULT_RESAMPLES,
        # The ablation table (proposal section 7.2): dev-split runs, no human study.
        "ablation_evidence_complete": evidence_scope == "dev"
        and not reasons
        and resamples >= DEFAULT_RESAMPLES,
        "statistics": {
            "bootstrap_resamples": resamples,
            "bootstrap_seed": seed,
            "confidence": 0.95,
            "p_value_correction": "Holm over all per-seed McNemar system comparisons",
        },
        "systems": [
            {"system": name, "seeds": sorted(run.seed for run in selected), "n_seeds": len(selected)}
            for name, selected in sorted(by_system.items())
        ],
        "runs": [
            {
                "experiment_id": run.experiment_id,
                "system": run.system,
                "seed": run.seed,
                "n_items": len(run.items),
                "metrics": run.metrics,
                "provenance": run.provenance,
            }
            for run in runs
        ],
        "comparisons": comparisons,
    }


#: The CSV tables of a report and their columns, in order.
REPORT_TABLE_COLUMNS = {
    "summary": [
        "evidence_scope",
        "runtime_evidence_ready",
        "paper_evidence_complete",
        "ablation_evidence_complete",
        "statistical_requirements_complete",
        "human_evaluation_complete",
        "bootstrap_resamples",
        "bootstrap_seed",
        "reasons",
    ],
    "run_metrics": [
        "experiment_id",
        "system",
        "seed",
        "evidence_scope",
        "research_ready",
        "n_items",
        "slice",
        "metric",
        "value",
        "ci_low",
        "ci_high",
    ],
    "comparisons": [
        "left",
        "right",
        "left_experiments",
        "right_experiments",
        "metric",
        "metric_definition",
        "left_minus_right",
        "ci_low",
        "ci_high",
        "confidence",
        "n_seeds",
        "resamples_defined",
        "method",
        "not_computable",
    ],
    "mcnemar": [
        "left",
        "right",
        "left_experiments",
        "right_experiments",
        "seed",
        "endpoint",
        "n_pairs",
        "left_only_correct",
        "right_only_correct",
        "p_value",
        "p_value_holm",
        "not_computable",
    ],
    "human_agreement": ["task_type", "system", "dimension", "value", "method", "n_items"],
}


def _metric_value(value: Any) -> dict | None:
    """A metric as value and interval; None for anything that is not a number."""
    if isinstance(value, Mapping) and "value" in value:
        return {"value": value["value"], "ci_low": value.get("ci_low"), "ci_high": value.get("ci_high")}
    if isinstance(value, int | float) and not isinstance(value, bool):
        return {"value": value, "ci_low": None, "ci_high": None}
    return None


def _row(table: str, values: Mapping[str, Any]) -> dict:
    return {column: values.get(column) for column in REPORT_TABLE_COLUMNS[table]}


def report_tables(report: Mapping[str, Any]) -> dict[str, list[dict]]:
    """Flatten a report into the CSV tables of REPORT_TABLE_COLUMNS.

    Every row names the experiment UUIDs it was computed from, so each number
    in a paper table traces back to an experiment in the app.
    """
    experiments: dict[str, list[str]] = defaultdict(list)
    run_rows = []
    for run in report["runs"]:
        experiments[run["system"]].append(run["experiment_id"])
        provenance = run.get("provenance") or {}
        common = {
            "experiment_id": run["experiment_id"],
            "system": run["system"],
            "seed": run["seed"],
            "evidence_scope": provenance.get("evidence_scope", "test"),
            "research_ready": bool(provenance.get("research_ready")),
            "n_items": run["n_items"],
        }
        metrics = run.get("metrics") or {}
        breakdowns = [("", metrics)] + [
            (str(row.get("slice", "")), row)
            for row in metrics.get("per_slice") or []
            if isinstance(row, Mapping)
        ]
        for slice_name, values in breakdowns:
            for name, value in sorted(values.items()):
                number = _metric_value(value) if name != "slice" else None
                if number is not None:
                    run_rows.append(
                        _row("run_metrics", {**common, "slice": slice_name, "metric": name, **number})
                    )

    comparison_rows, mcnemar_rows = [], []
    for comparison in report["comparisons"]:
        pair = {
            "left": comparison["left"],
            "right": comparison["right"],
            "left_experiments": ";".join(sorted(experiments[comparison["left"]])),
            "right_experiments": ";".join(sorted(experiments[comparison["right"]])),
        }
        for result in comparison["paired_bootstrap"]:
            comparison_rows.append(_row("comparisons", {**pair, **result}))
        for result in comparison["mcnemar_per_seed"]:
            mcnemar_rows.append(_row("mcnemar", {**pair, **result}))

    human = report.get("human_evaluation") or {}
    human_rows = [_row("human_agreement", row) for row in human.get("agreement", [])]
    judge = human.get("automatic_judge_validation") or {}
    if judge:
        human_rows.append(
            _row(
                "human_agreement",
                {
                    "task_type": "judge_validation",
                    "system": "",
                    "dimension": "automatic_vs_human",
                    "value": judge.get("cohen_kappa"),
                    "method": "cohen_kappa",
                    "n_items": judge.get("n_resolved_auto_human_pairs"),
                },
            )
        )
    statistics = report.get("statistics") or {}
    summary = _row(
        "summary",
        {
            **report,
            "human_evaluation_complete": human.get("human_evaluation_complete"),
            "bootstrap_resamples": statistics.get("bootstrap_resamples"),
            "bootstrap_seed": statistics.get("bootstrap_seed"),
            "reasons": "; ".join([*report.get("runtime_evidence_reasons", []), *human.get("reasons", [])]),
        },
    )
    return {
        "summary": [summary],
        "run_metrics": run_rows,
        "comparisons": comparison_rows,
        "mcnemar": mcnemar_rows,
        "human_agreement": human_rows,
    }
