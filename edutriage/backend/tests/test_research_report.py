"""Statistical pairing, multiplicity and human-evidence reporting."""

import io
import json

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from edutriage_core.metrics.metrics import MetricInput
from edutriage_core.research.report import (
    RunEvidence,
    build_research_report,
    exact_mcnemar,
    holm_adjust,
    human_evaluation_summary,
    paired_bootstrap,
)

from apps.research.models import Experiment, ItemResult, MetricSnapshot
from tests.factories import DatasetFactory, DatasetItemFactory, ExperimentFactory


def run(system="B3", seed=42, answers=(True, False), ready=True):
    return RunEvidence(
        experiment_id=f"{system}-{seed}",
        system=system,
        seed=seed,
        items={
            str(i): MetricInput(is_correct=correct, is_harmful=not correct)
            for i, correct in enumerate(answers)
        },
        judges={str(i): "nli" for i in range(len(answers))},
        provenance={"research_ready": ready},
    )


def test_exact_mcnemar_uses_only_discordant_paired_verdicts():
    result = exact_mcnemar([True] * 8, [False] * 8)
    assert result["left_only_correct"] == 8
    assert result["p_value"] == pytest.approx(2 / 256)
    assert exact_mcnemar([True, False], [True, False])["p_value"] == 1
    with pytest.raises(ValueError, match="boolean"):
        exact_mcnemar([None], [False])


def test_holm_correction_is_monotone_and_familywise():
    assert holm_adjust({"a": 0.01, "b": 0.04, "c": 0.03}) == pytest.approx({"a": 0.03, "b": 0.06, "c": 0.06})


def test_paired_bootstrap_is_reproducible_and_labels_single_seed_scope():
    result = paired_bootstrap(
        [run()], [run("edutriage", answers=(False, False))], metric="accuracy", resamples=100
    )
    assert result["left_minus_right"] == 0.5
    assert result["method"] == "paired_item_bootstrap"
    assert "not seed variation" in result["ci_scope"]
    assert result == paired_bootstrap(
        [run()], [run("edutriage", answers=(False, False))], metric="accuracy", resamples=100
    )


def test_multiple_seeds_are_hierarchically_resampled():
    result = paired_bootstrap(
        [run(seed=1), run(seed=2)],
        [run("edutriage", seed=1), run("edutriage", seed=2)],
        metric="accuracy",
        resamples=20,
    )
    assert result["method"] == "paired_hierarchical_seed_item_bootstrap"
    assert result["ci_low"] == result["ci_high"] == 0
    assert result["n_seeds"] == 2


def test_pairs_never_silently_intersect_mismatched_questions_or_seeds():
    with pytest.raises(ValueError, match="matching, nonempty item IDs"):
        paired_bootstrap([run()], [run("edutriage", answers=(True,))], metric="accuracy", resamples=20)
    with pytest.raises(ValueError, match="matching seed"):
        paired_bootstrap([run(seed=1)], [run("edutriage", seed=2)], metric="accuracy", resamples=20)


def test_unscored_accuracy_is_explicitly_not_computable():
    result = paired_bootstrap(
        [run(answers=(None, False))], [run("edutriage")], metric="accuracy", resamples=20
    )
    assert result["not_computable"] == "unscored_items"


def test_mock_or_missing_judgements_cannot_become_paper_evidence():
    report = build_research_report([run(ready=False)], resamples=10)
    assert not report["runtime_evidence_ready"]
    assert not report["human_evaluation"]["human_evaluation_complete"]
    assert not report["paper_evidence_complete"]
    assert not report["statistical_requirements_complete"]


def test_mcnemar_tests_receive_holm_adjustment_in_multisystem_report():
    report = build_research_report([run(), run("B9"), run("edutriage")], resamples=10)
    assert len(report["comparisons"]) == 3
    assert all(pair["mcnemar_per_seed"][0]["p_value_holm"] == 1 for pair in report["comparisons"])


def test_human_readiness_counts_only_complete_overlapping_blinded_ratings():
    ratings = {"correctness": 4, "helpfulness": 4, "premise": 4, "grade": 4}
    units = [
        {
            "task_type": "response_rating",
            "source_id": f"{system}-{i}",
            "system": system,
            "blind": True,
            "ratings_by_rater": {"a": ratings, "b": ratings},
        }
        for system in ("B3", "B9", "edutriage")
        for i in range(150)
    ]
    units += [
        {
            "task_type": "judge_validation",
            "source_id": str(i),
            "system": "edutriage",
            "blind": True,
            "automatic_label": str(i % 2),
            "ratings_by_rater": {"a": {"label": str(i % 2)}, "b": {"label": str(i % 2)}},
        }
        for i in range(200)
    ]
    result = human_evaluation_summary(units)
    assert result["human_evaluation_complete"]
    assert result["automatic_judge_validation"]["n_resolved_auto_human_pairs"] == 200
    assert result["automatic_judge_validation"]["cohen_kappa"] == 1
    units[-1]["blind"] = False
    assert not human_evaluation_summary(units)["human_evaluation_complete"]


def test_human_judge_disagreement_requires_adjudication():
    result = human_evaluation_summary(
        [
            {
                "task_type": "judge_validation",
                "source_id": "q1",
                "system": "edutriage",
                "blind": True,
                "automatic_label": "correct",
                "ratings_by_rater": {"a": {"label": "correct"}, "b": {"label": "incorrect"}},
            }
        ]
    )
    assert result["automatic_judge_validation"]["n_resolved_auto_human_pairs"] == 0
    assert result["automatic_judge_validation"]["n_missing_or_unresolved_pairs"] == 1


@pytest.mark.django_db
def test_report_command_preserves_snapshot_provenance_and_blocks_paper_export(tmp_path):
    dataset = DatasetFactory()
    item = DatasetItemFactory(dataset=dataset)
    experiment = ExperimentFactory(status=Experiment.Status.SUCCEEDED)
    experiment.datasets.set([dataset])
    ItemResult.objects.create(
        experiment=experiment, dataset_item=item, is_correct=True, judge_source="rule", outcome="answered"
    )
    MetricSnapshot.objects.create(
        experiment=experiment, metrics={"provenance": {"research_ready": False, "reasons": ["mock_pipeline"]}}
    )
    output = io.StringIO()
    call_command("export_research_report", experiment=[str(experiment.pk)], resamples=10, stdout=output)
    result = json.loads(output.getvalue())
    assert result["runs"][0]["provenance"]["reasons"] == ["mock_pipeline"]
    assert not result["runtime_evidence_ready"]
    target = tmp_path / "paper.json"
    with pytest.raises(CommandError, match="Paper-ready export refused"):
        call_command(
            "export_research_report",
            experiment=[str(experiment.pk)],
            output=str(target),
            paper_ready=True,
            resamples=10,
        )
    assert not target.exists()


def test_response_ratings_report_ordinal_krippendorff_alpha():
    units = [
        {
            "task_type": "response_rating",
            "source_id": f"edutriage-{i}",
            "system": "edutriage",
            "blind": True,
            "ratings_by_rater": {
                rater: dict.fromkeys(("correctness", "helpfulness", "premise", "grade"), 1 + (i + shift) % 5)
                for rater, shift in (("a", 0), ("b", 1))
            },
        }
        for i in range(20)
    ]
    agreement = human_evaluation_summary(units)["agreement"]
    assert {row["method"] for row in agreement} == {"krippendorff_alpha_ordinal"}
    assert len(agreement) == 4
