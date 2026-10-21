"""Regression tests for truthful experiment provenance."""

import csv
import io

import pytest

from apps.research.models import Dataset, Experiment, MetricSnapshot
from pipeline_adapter.experiment_runner import run_experiment
from tests.factories import DatasetFactory, DatasetItemFactory, ExperimentFactory, SystemConfigFactory

pytestmark = pytest.mark.django_db


@pytest.fixture
def mock_experiment():
    system = SystemConfigFactory(key="mock", name="Mock pipeline", is_active=True)
    dataset = DatasetFactory(name="Development data", split=Dataset.Split.TEST)
    DatasetItemFactory(
        dataset=dataset,
        question="What is outside this curriculum?",
        gold_answer="",
        is_answerable=False,
    )
    experiment = ExperimentFactory(system_config=system, generator_model="mock")
    experiment.datasets.set([dataset])
    return experiment


def test_mock_metrics_are_explicitly_development_only(mock_experiment):
    run_experiment(str(mock_experiment.id))

    provenance = MetricSnapshot.objects.get(experiment=mock_experiment).metrics["provenance"]

    assert provenance["status"] == "development_only"
    assert provenance["research_ready"] is False
    assert {
        "mock_pipeline",
        "pipeline_mode_is_not_real",
        "rule_based_judge_used",
        "semantic_retrieval_not_implemented",
        "rrf_reranker_not_implemented",
        "semantic_scope_check_not_implemented",
        "dataset_content_hash_missing",
    } <= set(provenance["reasons"])
    assert provenance["judge_sources"] == ["rule"]
    assert provenance["datasets"][0]["split"] == Dataset.Split.TEST
    assert provenance["retrieval"]["dense_backend"] == "hashing_tfidf_cosine"
    assert provenance["scope_check"]["semantic_similarity"] is False
    assert provenance["datasets"][0]["content_sha256"] is None


def test_csv_export_carries_the_evidence_status(client_for, mock_experiment):
    run_experiment(str(mock_experiment.id))

    response = client_for("researcher").get(f"/api/v1/experiments/{mock_experiment.id}/export/")

    assert response.status_code == 200
    rows = list(csv.DictReader(io.StringIO(response.content.decode())))
    assert rows
    assert rows[0]["evidence_status"] == "development_only"
    assert "mock_pipeline" in rows[0]["evidence_readiness_reasons"]


def test_calibration_rejects_a_test_split(client_for):
    system = SystemConfigFactory(key="mock", name="Mock pipeline", is_active=True)
    dataset = DatasetFactory(name="Test data", split=Dataset.Split.TEST)

    response = client_for("researcher").post(
        "/api/v1/calibrations/",
        {"system_key": system.key, "calibration_dataset": dataset.id, "alpha": 0.1},
    )

    assert response.status_code == 400
    assert "split is 'calibration'" in response.json()["calibration_dataset"]


def test_calibration_split_is_accepted_after_results_exist(client_for):
    system = SystemConfigFactory(key="mock", name="Mock pipeline", is_active=True)
    dataset = DatasetFactory(name="Calibration data", split=Dataset.Split.CALIBRATION)
    DatasetItemFactory(dataset=dataset, is_answerable=False, gold_answer="")
    experiment = ExperimentFactory(system_config=system, status=Experiment.Status.DRAFT)
    experiment.datasets.set([dataset])
    run_experiment(str(experiment.id))

    response = client_for("researcher").post(
        "/api/v1/calibrations/",
        {"system_key": system.key, "calibration_dataset": dataset.id, "alpha": 0.1},
    )

    assert response.status_code == 201, response.json()
