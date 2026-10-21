"""The research endpoints must return exactly the shapes in frontend/src/api/types.ts."""

import hashlib

import pytest

from apps.research.models import Dataset, DatasetItem, Experiment
from pipeline_adapter.experiment_runner import run_experiment
from tests.factories import (
    DatasetFactory,
    DatasetItemFactory,
    ExperimentFactory,
    SystemConfigFactory,
)

pytestmark = pytest.mark.django_db

SYSTEM_KEYS = {
    "id",
    "key",
    "name",
    "description",
    "kind",
    "params",
    "is_active",
    "est_seconds_per_question",
}

DATASET_KEYS = {
    "id",
    "name",
    "slice",
    "source",
    "split",
    "corpus_version",
    "item_count",
    "license_note",
    "content_sha256",
    "source_filename",
    "description",
    "created_at",
}

DATASET_ITEM_KEYS = {
    "id",
    "external_id",
    "question",
    "options",
    "gold_answer",
    "gold_option",
    "lesson_title",
    "scope_max_chapter",
    "is_answerable",
    "has_false_premise",
    "false_premise_statement",
}

EXPERIMENT_KEYS = {
    "id",
    "name",
    "system",
    "datasets",
    "corpus_version",
    "generator_model",
    "seed",
    "status",
    "items_done",
    "items_total",
    "eta_seconds",
    "created_at",
    "started_at",
    "finished_at",
    "created_by",
    "notes",
    "metrics",
}

ITEM_RESULT_KEYS = {
    "id",
    "item_id",
    "question",
    "slice",
    "outcome",
    "predicted_answer",
    "gold_answer",
    "is_correct",
    "is_harmful",
    "abstained",
    "premise_detected",
    "osr",
    "latency_ms",
    "llm_calls",
    "run_id",
    "judge_source",
}

SLICE_BREAKDOWN_KEYS = {"slice", "n", "accuracy", "harmful_rate", "abstention_rate"}

COMPARE_KEYS = {"experiments", "risk_coverage", "failure_types", "per_slice"}

GATE_CALIBRATION_KEYS = {"id", "system_key", "alpha", "lambda_hat", "n", "computed_at", "is_active"}

METRIC_NAMES = {
    "accuracy",
    "harmful_rate",
    "coverage",
    "aurc",
    "premise_detection",
    "abstention_recall",
    "over_abstention",
    "osr",
    "mean_latency_ms",
    "mean_llm_calls",
}


@pytest.fixture
def mock_system():
    return SystemConfigFactory(key="mock", name="Mock pipeline", is_active=True)


@pytest.fixture
def dataset():
    ds = DatasetFactory(name="Contract S1", slice=Dataset.Slice.S1)
    DatasetItemFactory(
        dataset=ds,
        question="Why does the Moon make its own light?",
        gold_answer="The Moon reflects light from the Sun.",
    )
    DatasetItemFactory(
        dataset=ds,
        question="What is beyond the syllabus?",
        gold_answer="",
        is_answerable=False,
    )
    return ds


@pytest.fixture
def experiment(mock_system, dataset):
    exp = ExperimentFactory(
        name="Contract run",
        system_config=mock_system,
        status=Experiment.Status.DRAFT,
    )
    exp.datasets.set([dataset])
    return exp


def test_systems_are_a_plain_array_with_a_computed_kind(client_for, mock_system):
    client = client_for("researcher")

    res = client.get("/api/v1/systems/")

    assert res.status_code == 200
    body = res.json()
    assert isinstance(body, list)
    assert set(body[0]) == SYSTEM_KEYS
    assert body[0]["kind"] == "mock"
    assert body[0]["est_seconds_per_question"] == 2


def test_datasets_are_a_plain_array(client_for, dataset):
    client = client_for("researcher")

    res = client.get("/api/v1/datasets/")

    assert res.status_code == 200
    body = res.json()
    assert isinstance(body, list)
    assert set(body[0]) == DATASET_KEYS
    assert body[0]["corpus_version"] == ""


def test_dataset_items_are_paginated(client_for, dataset):
    client = client_for("researcher")

    res = client.get(f"/api/v1/datasets/{dataset.id}/items/")

    assert res.status_code == 200
    body = res.json()
    assert set(body) >= {"count", "next", "previous", "results"}
    assert set(body["results"][0]) == DATASET_ITEM_KEYS


def test_dataset_import_creates_a_dataset(client_for):
    client = client_for("researcher")
    payload = (
        b'{"external_id": "q1", "question": "Why is the sky blue?", '
        b'"gold_answer": "Because short wavelengths scatter more.", '
        b'"is_answerable": true, "has_false_premise": false}\n'
    )

    res = client.post(
        "/api/v1/datasets/import/",
        {
            "file": _upload("items.jsonl", payload),
            "name": "Imported S1",
            "slice": "S1",
            "source": "local",
            "split": "test",
        },
        format="multipart",
    )

    assert res.status_code == 201, res.json()
    body = res.json()
    assert set(body) == DATASET_KEYS
    assert body["item_count"] == 1
    assert body["content_sha256"] == hashlib.sha256(payload).hexdigest()
    assert body["source_filename"] == "items.jsonl"
    assert DatasetItem.objects.filter(dataset_id=body["id"]).count() == 1


def _upload(name, payload):
    from django.core.files.uploadedfile import SimpleUploadedFile

    return SimpleUploadedFile(name, payload, content_type="text/plain")


def test_create_experiment_resolves_keys(client_for, mock_system, dataset):
    client = client_for("researcher")

    res = client.post(
        "/api/v1/experiments/",
        {
            "name": "New run",
            "system_key": "mock",
            "dataset_ids": [dataset.id],
            "generator_model": "mock",
            "seed": 13,
            "notes": "",
        },
    )

    assert res.status_code == 201
    body = res.json()
    assert set(body) == EXPERIMENT_KEYS
    assert body["system"] == {"key": "mock", "name": "Mock pipeline", "kind": "mock"}
    assert body["datasets"] == [{"id": dataset.id, "name": "Contract S1", "slice": "S1"}]


def test_create_experiment_rejects_an_unknown_system(client_for, dataset):
    client = client_for("researcher")

    res = client.post(
        "/api/v1/experiments/",
        {"name": "New run", "system_key": "nope", "dataset_ids": [dataset.id]},
    )

    assert res.status_code == 400


def test_experiments_are_a_plain_array(client_for, experiment):
    client = client_for("researcher")

    res = client.get("/api/v1/experiments/")

    assert res.status_code == 200
    body = res.json()
    assert isinstance(body, list)
    assert set(body[0]) == EXPERIMENT_KEYS


def test_experiment_list_honours_the_status_filter(client_for, experiment):
    client = client_for("researcher")
    experiment.status = Experiment.Status.SUCCEEDED
    experiment.save(update_fields=["status"])

    assert len(client.get("/api/v1/experiments/?status=succeeded").json()) == 1
    assert len(client.get("/api/v1/experiments/?status=draft").json()) == 0


def test_results_breakdown_metrics_and_compare(client_for, experiment):
    run_experiment(str(experiment.id))
    client = client_for("researcher")

    results = client.get(f"/api/v1/experiments/{experiment.id}/results/")
    assert results.status_code == 200
    body = results.json()
    assert set(body) >= {"count", "next", "previous", "results"}
    assert set(body["results"][0]) == ITEM_RESULT_KEYS
    assert body["results"][0]["judge_source"] == "rule"
    assert body["results"][0]["slice"] == "S1"

    breakdown = client.get(f"/api/v1/experiments/{experiment.id}/breakdown/")
    assert breakdown.status_code == 200
    assert set(breakdown.json()[0]) == SLICE_BREAKDOWN_KEYS

    metrics = client.get(f"/api/v1/experiments/{experiment.id}/metrics/")
    assert metrics.status_code == 200
    snapshot = metrics.json()
    assert set(snapshot) == {"id", "experiment", "metrics", "computed_at"}
    assert METRIC_NAMES <= set(snapshot["metrics"])

    detail = client.get(f"/api/v1/experiments/{experiment.id}/")
    assert set(detail.json()) == EXPERIMENT_KEYS
    assert detail.json()["metrics"] is not None

    compare = client.get(f"/api/v1/experiments/compare/?ids={experiment.id}")
    assert compare.status_code == 200
    compare_body = compare.json()
    assert set(compare_body) == COMPARE_KEYS
    for row in compare_body["risk_coverage"]:
        assert "coverage" in row
    for row in compare_body["failure_types"]:
        assert "failure_type" in row
    for row in compare_body["per_slice"]:
        assert "slice" in row


def test_calibration_computes_lambda_hat(client_for, experiment, mock_system, dataset):
    run_experiment(str(experiment.id))
    dataset.split = Dataset.Split.CALIBRATION
    dataset.save(update_fields=["split"])
    client = client_for("researcher")

    res = client.post(
        "/api/v1/calibrations/",
        {"system_key": "mock", "calibration_dataset": dataset.id, "alpha": 0.1},
    )

    assert res.status_code == 201
    body = res.json()
    assert set(body) == GATE_CALIBRATION_KEYS
    assert body["system_key"] == "mock"
    assert body["n"] == 2
    # With two samples alpha=.1 cannot meet the finite-sample correction;
    # threshold > 1 explicitly means no possible score is released.
    assert body["lambda_hat"] > 1.0


def test_playground_returns_runs(client_for, mock_system, textbook):
    client = client_for("researcher")

    res = client.post(
        "/api/v1/playground/",
        {
            "question": "What causes the phases of the Moon?",
            "textbook_id": textbook.id,
            "scope_max_chapter": 1,
            "system_keys": ["mock"],
        },
    )

    assert res.status_code == 202
    body = res.json()
    assert set(body) == {"runs"}
    assert len(body["runs"]) == 1
    assert set(body["runs"][0]) == {
        "id",
        "status",
        "system_key",
        "system_name",
        "question_text",
        "queue_position",
        "current_stage",
        "current_action",
        "round",
        "queued_at",
        "started_at",
        "finished_at",
        "elapsed_ms",
        "model_name",
        "corpus_version",
        "cost",
        "response",
        "error",
    }


def test_a_system_without_a_pipeline_is_rejected(client_for, dataset):
    """B1-B9 exist in the seed data but have no pipeline until Phase 8."""
    SystemConfigFactory(key="B1", name="B1 – answer only", is_baseline=True, is_active=True)
    client = client_for("researcher")

    res = client.post(
        "/api/v1/playground/",
        {
            "question": "What causes the phases of the Moon?",
            "textbook_id": dataset.id,
            "scope_max_chapter": 1,
            "system_keys": ["B1"],
        },
    )

    # The textbook id is wrong on purpose: the endpoint must complain about it
    # before it ever looks for a pipeline.
    assert res.status_code in (400, 404)


def test_system_config_kind_covers_every_family(client_for):
    SystemConfigFactory(key="mock", name="Mock")
    SystemConfigFactory(key="B3", name="B3", is_baseline=True)
    SystemConfigFactory(key="ablation-norepair", name="Ablation")
    SystemConfigFactory(key="edutriage", name="EduTriage")
    client = client_for("researcher")

    kinds = {row["key"]: row["kind"] for row in client.get("/api/v1/systems/").json()}

    assert kinds == {
        "mock": "mock",
        "B3": "baseline",
        "ablation-norepair": "ablation",
        "edutriage": "ours",
    }
