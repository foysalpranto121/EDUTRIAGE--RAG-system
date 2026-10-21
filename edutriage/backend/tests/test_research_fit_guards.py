"""Direct training/fitting cannot bypass the public-label review and split protocol."""

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from apps.research.models import ItemResult, TriageModel
from apps.tutor.models import PipelineRun
from tests.factories import DatasetFactory, DatasetItemFactory, ExperimentFactory

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize("variant", ["full", "generic"])
def test_direct_triage_training_refuses_provisional_public_labels(tmp_path, variant):
    dataset = DatasetFactory(split="train", content_sha256="a" * 64)
    DatasetItemFactory(dataset=dataset, metadata={"requires_slice_review": True})
    output = tmp_path / "triage.json"
    with pytest.raises(CommandError, match="requires curriculum scope and slice review"):
        call_command("train_triage", dataset=dataset.pk, output=output, variant=variant, activate=True)
    assert not output.exists() and not TriageModel.objects.exists()


@pytest.mark.parametrize("variant", ["full", "generic"])
def test_direct_human_platt_fitting_refuses_provisional_public_labels(tmp_path, variant):
    dataset = DatasetFactory(split="calibration", content_sha256="a" * 64)
    DatasetItemFactory(
        dataset=dataset,
        metadata={
            "requires_slice_review": True,
            "calibration_role": "platt_fit",
            "reliability_label": True,
            "reliability_label_source": "human",
            "reliability_features": {"answer_support": 0.9},
        },
    )
    output = tmp_path / "platt.json"
    with pytest.raises(CommandError, match="requires curriculum scope and slice review"):
        call_command("fit_reliability", dataset=dataset.pk, output=output, variant=variant)
    assert not output.exists()


@pytest.mark.parametrize("role", [None, "gate_calibration"])
def test_direct_human_fitting_requires_predeclared_platt_role(tmp_path, role):
    dataset = DatasetFactory(split="calibration", content_sha256="a" * 64)
    DatasetItemFactory(dataset=dataset, metadata={"calibration_role": role})
    with pytest.raises(CommandError, match="reserved for calibration_role=platt_fit"):
        call_command("fit_reliability", dataset=dataset.pk, output=tmp_path / "platt.json")


def experiment_candidate(
    *, purpose="platt_fit", split="calibration", recorded_role="platt_fit", review=False
):
    dataset = DatasetFactory(split="calibration", content_sha256="a" * 64)
    item = DatasetItemFactory(dataset=dataset, metadata={"calibration_role": "platt_fit"})
    experiment = ExperimentFactory(status="succeeded")
    experiment.datasets.add(dataset)
    run = PipelineRun.objects.create(
        status="succeeded",
        runtime_provenance={
            "research_purpose": purpose,
            "dataset_snapshot": {
                "split": split,
                "content_sha256": dataset.content_sha256,
                "metadata": {"calibration_role": recorded_role, "requires_slice_review": review},
            },
        },
    )
    ItemResult.objects.create(experiment=experiment, dataset_item=item, pipeline_run=run)
    return experiment


@pytest.mark.parametrize(
    "parameters",
    [
        {"purpose": "gate_calibration"},
        {"purpose": "test"},
        {"split": "train"},
        {"recorded_role": "gate_calibration"},
        {"recorded_role": None},
    ],
)
def test_fit_refuses_wrong_recorded_purpose_split_or_role(tmp_path, parameters):
    experiment = experiment_candidate(**parameters)
    output = tmp_path / "fit.json"
    with pytest.raises(CommandError, match="recorded for platt_fit"):
        call_command("fit_reliability", experiment=str(experiment.pk), output=output)
    assert not output.exists()


def test_current_review_flag_cannot_hide_unreviewed_recorded_candidate(tmp_path):
    experiment = experiment_candidate(review=True)
    with pytest.raises(CommandError, match="was unreviewed when its candidate was generated"):
        call_command("fit_reliability", experiment=str(experiment.pk), output=tmp_path / "fit.json")
