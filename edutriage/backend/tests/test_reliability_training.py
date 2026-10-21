"""Fitted Platt mapping, artifact integrity, and explicit calibration data."""

import json

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from edutriage_core.gate.reliability import (
    fit_platt_calibrator,
    fit_reliability,
    load_calibrator,
    platt_scale,
    raw_reliability_score,
)
from edutriage_core.triage.training import write_artifact


def test_platt_fit_learns_from_independent_labels():
    scores = [-4, -3, -2, -1, 1, 2, 3, 4]
    fitted = fit_platt_calibrator(scores, [False] * 4 + [True] * 4, split="calibration")
    assert fitted["slope"] > 0
    assert fitted["intercept"] == pytest.approx(0, abs=1e-6)
    assert fitted["fit"]["converged"] is True
    assert fitted["fit"]["purpose"] == "platt_fit"
    assert fitted["fit"]["log_loss"] < 0.7


def test_fitted_reliability_composes_raw_score_and_roundtrips(tmp_path):
    features = [{"answer_support": value} for value in [0, 0.1, 0.2, 0.4, 0.6, 0.8, 0.9, 1.0]]
    artifact = fit_reliability(
        features,
        [False] * 4 + [True] * 4,
        split="calibration",
        groups=[f"lesson-{i}" for i in range(8)],
        source={"dataset_ids": [4], "item_ids": list(range(8))},
    )
    output = write_artifact(tmp_path / "reliability.json", artifact)
    loaded = load_calibrator(output)
    assert loaded["fit"]["source"]["dataset_ids"] == [4]
    assert len(loaded["fit"]["groups"]) == 8
    assert platt_scale(features[0], loaded) < platt_scale(features[-1], loaded)
    for row in features:
        expected_raw = artifact["slope"] * raw_reliability_score(row) + artifact["intercept"]
        assert raw_reliability_score(row, loaded) == pytest.approx(expected_raw)
    artifact["bias"] += 1
    output.write_text(json.dumps(artifact))
    with pytest.raises(ValueError, match="checksum"):
        load_calibrator(output)


@pytest.mark.parametrize(
    ("scores", "labels", "split", "message"),
    [
        ([0, 1, 2, 3], [0, 0, 1, 1], "test", "calibration split"),
        ([0, 1, 2, 3], [1, 1, 1, 1], "calibration", "both positive"),
        ([1, 1, 1, 1], [0, 0, 1, 1], "calibration", "constant"),
        ([0, 1, 2, float("nan")], [0, 0, 1, 1], "calibration", "finite"),
        ([0, 1], [0, 1], "calibration", "at least four"),
    ],
)
def test_platt_fit_rejects_invalid_calibration_data(scores, labels, split, message):
    with pytest.raises(ValueError, match=message):
        fit_platt_calibrator(scores, labels, split=split)


@pytest.mark.django_db
def test_fit_command_uses_uncensored_independent_metadata(tmp_path):
    from tests.factories import DatasetFactory, DatasetItemFactory

    dataset = DatasetFactory(split="calibration", content_sha256="b" * 64)
    for i, support in enumerate([0.0, 0.2, 0.8, 1.0]):
        DatasetItemFactory(
            dataset=dataset,
            question=f"Independent item {i}",
            metadata={
                "calibration_role": "platt_fit",
                "reliability_features": {"answer_support": support},
                "reliability_label": i >= 2,
                "reliability_label_source": "human",
                "group": f"lesson-{i}",
            },
        )
    output = tmp_path / "fit.json"
    call_command("fit_reliability", dataset=dataset.id, output=output)
    fitted = load_calibrator(output)
    assert fitted["fit"]["n"] == 4
    assert fitted["fit"]["source"]["dataset_ids"] == [dataset.id]
    assert fitted["fit"]["source"]["label_source"] == "independent_candidate_judgments"


@pytest.mark.django_db
def test_fit_command_rejects_non_calibration_and_rule_labels(tmp_path):
    from tests.factories import DatasetFactory, DatasetItemFactory

    dataset = DatasetFactory(split="test", content_sha256="b" * 64)
    with pytest.raises(CommandError, match="calibration datasets"):
        call_command("fit_reliability", dataset=dataset.id, output=tmp_path / "fit.json")
    dataset.split = "calibration"
    dataset.save(update_fields=["split"])
    DatasetItemFactory(
        dataset=dataset,
        metadata={
            "calibration_role": "platt_fit",
            "reliability_label": True,
            "reliability_label_source": "rule",
        },
    )
    with pytest.raises(CommandError, match="independent boolean"):
        call_command("fit_reliability", dataset=dataset.id, output=tmp_path / "fit.json")


@pytest.mark.django_db
def test_fit_command_uses_independent_uncensored_experiment_candidates(tmp_path):
    from django.utils import timezone

    from apps.research.models import Experiment, ItemResult
    from apps.tutor.models import PipelineRun, TraceStep
    from tests.factories import DatasetFactory, DatasetItemFactory, ExperimentFactory

    if not any(field.name == "runtime_provenance" for field in PipelineRun._meta.fields):
        pytest.skip("Runtime attestation model integration is not yet present.")
    dataset = DatasetFactory(split="calibration", content_sha256="d" * 64)
    experiment = ExperimentFactory(status=Experiment.Status.SUCCEEDED)
    experiment.datasets.set([dataset])
    for i, support in enumerate([0.0, 0.2, 0.8, 1.0]):
        item = DatasetItemFactory(
            dataset=dataset, question=f"Uncensored item {i}", metadata={"calibration_role": "platt_fit"}
        )
        run = PipelineRun.objects.create(
            runtime_provenance={
                "research_purpose": "platt_fit",
                "dataset_snapshot": {
                    "split": "calibration",
                    "content_sha256": dataset.content_sha256,
                    "metadata": {"calibration_role": "platt_fit"},
                },
                "candidate_evaluation": {
                    "independent": True,
                    "correct": i >= 2,
                    "harmful": i < 2,
                    "judge_source": "nli",
                },
            }
        )
        # All gated outputs may be deferred; calibration still judges the
        # original candidate rather than the resulting empty response.
        ItemResult.objects.create(
            experiment=experiment,
            dataset_item=item,
            pipeline_run=run,
            abstained=True,
            is_correct=False,
        )
        TraceStep.objects.create(
            run=run,
            order=1,
            stage="gate",
            started_at=timezone.now(),
            payload={"reliability_features": {"answer_support": support}},
        )
    output = tmp_path / "uncensored.json"
    call_command("fit_reliability", experiment=str(experiment.id), output=output)
    artifact = load_calibrator(output)
    assert artifact["fit"]["positives"] == 2
    assert artifact["fit"]["negatives"] == 2
    assert artifact["fit"]["source"]["experiment_id"] == str(experiment.id)
