"""Staged evaluation: generate first, judge, then score, with the same results as inline evaluation."""

import pytest
from edutriage_core.artifacts import ResearchConfigurationError
from edutriage_core.generation.client import Completion

from apps.research.models import Experiment, ItemResult, JudgeVerdict, MetricSnapshot
from pipeline_adapter import evaluation
from pipeline_adapter.experiment_runner import (
    PENDING_EVALUATION,
    _pipeline_input,
    evaluate_experiment,
    run_experiment,
)
from tests.factories import ExperimentFactory
from tests.test_experiment_runner import corpus, dataset, mock_system  # noqa: F401

pytestmark = pytest.mark.django_db

FIELDS = (
    "outcome",
    "is_correct",
    "is_harmful",
    "abstained",
    "premise_detected",
    "judge_label",
    "judge_source",
)


def _experiment(mock_system, dataset, corpus, **run_config):  # noqa: F811
    exp = ExperimentFactory(
        name="Staged", system_config=mock_system, corpus_version=corpus, run_config=run_config
    )
    exp.datasets.set([dataset])
    return exp


def _results(experiment):
    return [
        tuple(getattr(result, field) for field in FIELDS)
        for result in ItemResult.objects.filter(experiment=experiment).order_by("dataset_item_id")
    ]


def test_a_staged_run_only_generates(mock_system, dataset, corpus):  # noqa: F811
    experiment = _experiment(mock_system, dataset, corpus, evaluation_staged=True)
    run_experiment(str(experiment.id))
    experiment.refresh_from_db()

    assert experiment.status == Experiment.Status.AWAITING_EVALUATION
    assert experiment.items_done == 2
    assert not MetricSnapshot.objects.filter(experiment=experiment).exists()
    assert set(ItemResult.objects.filter(experiment=experiment).values_list("judge_label", flat=True)) == {
        PENDING_EVALUATION
    }
    item = dataset.items.first()
    params = _pipeline_input(experiment, item, corpus, []).system.params
    assert "evaluation_staged" not in params


def test_staged_evaluation_matches_inline_evaluation(mock_system, dataset, corpus):  # noqa: F811
    inline = _experiment(mock_system, dataset, corpus)
    run_experiment(str(inline.id))
    staged = _experiment(mock_system, dataset, corpus, evaluation_staged=True)
    run_experiment(str(staged.id))

    judged = evaluate_experiment(str(staged.id), "judge")
    assert judged["pending"] == 2 and judged["evaluated"] == 0
    scored = evaluate_experiment(str(staged.id), "score")
    staged.refresh_from_db()

    assert scored["evaluated"] == 2
    assert staged.status == Experiment.Status.SUCCEEDED
    assert _results(staged) == _results(inline)
    inline_metrics = MetricSnapshot.objects.get(experiment=inline).metrics
    staged_metrics = MetricSnapshot.objects.get(experiment=staged).metrics
    # Every metric except wall-clock latency, which differs between any two runs.
    values = {
        name
        for name, metric in inline_metrics.items()
        if isinstance(metric, dict) and "value" in metric and "latency" not in name
    }
    assert {"accuracy", "coverage"} <= values
    for name in values:
        assert staged_metrics[name]["value"] == inline_metrics[name]["value"], name


def test_only_an_experiment_awaiting_evaluation_can_be_evaluated(mock_system, dataset, corpus):  # noqa: F811
    experiment = _experiment(mock_system, dataset, corpus)
    run_experiment(str(experiment.id))
    with pytest.raises(ValueError, match="not awaiting evaluation"):
        evaluate_experiment(str(experiment.id), "score")


@pytest.fixture
def judge_settings(settings, tmp_path):
    judge_file, generator_file = tmp_path / "judge.gguf", tmp_path / "generator.gguf"
    judge_file.write_bytes(b"judge weights")
    generator_file.write_bytes(b"generator weights")
    settings.EVALUATION_JUDGE_URL = "http://127.0.0.1:8081"
    settings.EVALUATION_JUDGE_MODEL = "judge-alias"
    settings.EVALUATION_JUDGE_MODEL_PATH = judge_file
    settings.GENERATOR_MODEL_PATH = generator_file
    return settings


class JudgeClient:
    calls = 0

    def __init__(self, base_url, model):
        self.model = model

    def chat(self, messages, **kwargs):
        JudgeClient.calls += 1
        return Completion('{"correct": true}', {"correct": True}, 30, 4, None, 1, self.model)


def test_judge_verdicts_are_stored_and_reused_without_the_server(judge_settings, monkeypatch):
    JudgeClient.calls = 0
    monkeypatch.setattr("edutriage_core.generation.client.LlamaClient", JudgeClient)
    monkeypatch.setattr(evaluation, "attest_local_server", lambda client, path: {"model_path": str(path)})

    with (
        evaluation.stored_judge_verdicts_only(),
        pytest.raises(ResearchConfigurationError, match="--stage judge"),
    ):
        evaluation._adjudicate_disagreement("sunlight", "light from the Sun")
    assert evaluation._adjudicate_disagreement("sunlight", "light from the Sun") is True
    assert JudgeClient.calls == 1 and JudgeVerdict.objects.count() == 1

    with evaluation.stored_judge_verdicts_only():
        assert evaluation._adjudicate_disagreement("sunlight", "light from the Sun") is True
    assert JudgeClient.calls == 1
    assert evaluation._correctness_evidence.get()["stored_verdict_id"] == JudgeVerdict.objects.get().pk


def test_a_different_judge_model_does_not_reuse_a_verdict(judge_settings, monkeypatch, tmp_path):
    monkeypatch.setattr("edutriage_core.generation.client.LlamaClient", JudgeClient)
    monkeypatch.setattr(evaluation, "attest_local_server", lambda client, path: {})
    evaluation._adjudicate_disagreement("sunlight", "light from the Sun")
    other = tmp_path / "other-judge.gguf"
    other.write_bytes(b"other judge weights")
    judge_settings.EVALUATION_JUDGE_MODEL_PATH = other

    with evaluation.stored_judge_verdicts_only(), pytest.raises(ResearchConfigurationError):
        evaluation._adjudicate_disagreement("sunlight", "light from the Sun")
