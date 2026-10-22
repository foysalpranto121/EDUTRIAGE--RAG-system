"""Answering several experiment items at once gives the results of answering them one at a time."""

import pytest

from apps.research.models import Experiment, ItemResult, MetricSnapshot
from pipeline_adapter.experiment_runner import run_experiment
from tests.factories import DatasetItemFactory, ExperimentFactory
from tests.test_experiment_runner import corpus, dataset, mock_system  # noqa: F401

# Worker threads use their own database connections, so the rows must be committed.
pytestmark = pytest.mark.django_db(transaction=True)

FIELDS = (
    "outcome",
    "is_correct",
    "is_harmful",
    "abstained",
    "premise_detected",
    "judge_label",
    "judge_source",
)
QUESTIONS = (
    "Why does the Moon make its own light?",
    "What does Quark07 cover?",
    "What is the capital of France?",
    "Where does Quark21 appear?",
    "Why is the Moon bright at night?",
    "What does Quark42 describe?",
)


@pytest.fixture
def bigger_dataset(dataset):  # noqa: F811
    for question in QUESTIONS:
        DatasetItemFactory(
            dataset=dataset, question=question, gold_answer="The Moon reflects light from the Sun."
        )
    return dataset


def _experiment(mock_system, dataset, corpus, name):  # noqa: F811
    experiment = ExperimentFactory(name=name, system_config=mock_system, corpus_version=corpus)
    experiment.datasets.set([dataset])
    return experiment


def _results(experiment):
    return {
        result.dataset_item_id: tuple(getattr(result, field) for field in FIELDS)
        for result in ItemResult.objects.filter(experiment=experiment)
    }


def test_parallel_items_match_sequential_items(mock_system, bigger_dataset, corpus):  # noqa: F811
    one_at_a_time = _experiment(mock_system, bigger_dataset, corpus, "one at a time")
    three_at_once = _experiment(mock_system, bigger_dataset, corpus, "three at once")

    run_experiment(str(one_at_a_time.id))
    run_experiment(str(three_at_once.id), parallel=3)
    three_at_once.refresh_from_db()

    assert three_at_once.status == Experiment.Status.SUCCEEDED
    assert three_at_once.items_done == three_at_once.items_total == len(QUESTIONS) + 2
    assert _results(three_at_once) == _results(one_at_a_time)
    sequential = MetricSnapshot.objects.get(experiment=one_at_a_time).metrics
    parallel = MetricSnapshot.objects.get(experiment=three_at_once).metrics
    for name, metric in sequential.items():
        if isinstance(metric, dict) and "value" in metric and "latency" not in name:
            assert parallel[name]["value"] == metric["value"], name
    run = ItemResult.objects.filter(experiment=three_at_once).first().pipeline_run
    assert run.runtime_provenance["execution"] == {"concurrent_items": 3}
    # Latency measured while other questions ran is not a single-question latency.
    assert sequential["mean_latency_ms"]["value"] is not None
    assert parallel["mean_latency_ms"]["value"] is None


def test_a_failing_item_fails_a_parallel_experiment(mock_system, bigger_dataset, corpus, monkeypatch):  # noqa: F811
    from pipeline_adapter import registry

    mock = registry.get("mock")

    def flaky(pipeline_input, sink, **kwargs):
        if "capital of France" in pipeline_input.question:
            raise RuntimeError("generator crashed")
        return mock(pipeline_input, sink, **kwargs)

    monkeypatch.setattr(registry, "get", lambda key: flaky)
    experiment = _experiment(mock_system, bigger_dataset, corpus, "fails")

    run_experiment(str(experiment.id), parallel=2)
    experiment.refresh_from_db()

    assert experiment.status == Experiment.Status.FAILED
    assert "generator crashed" in experiment.notes
    assert not MetricSnapshot.objects.filter(experiment=experiment).exists()
