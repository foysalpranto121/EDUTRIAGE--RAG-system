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


def _entailment(table):
    """A fake NLI: P(entailment) per hypothesis substring; top label when above 0.5."""

    def entailment(premise, hypotheses):
        rows = []
        for hypothesis in hypotheses:
            probability = next((p for key, p in table.items() if key in hypothesis), 0.01)
            rows.append((probability, probability > 0.5))
        return rows

    return entailment


def _item(**fields):
    from types import SimpleNamespace

    base = {
        "question": "What fills a cell?",
        "options": [],
        "gold_option": "",
        "gold_answer": "",
        "is_answerable": True,
    }
    return SimpleNamespace(**{**base, **fields})


def test_match_and_nli_agreement_needs_no_judge(monkeypatch):
    from pipeline_adapter import nli

    monkeypatch.setattr(nli, "get_nli_entailment", lambda: _entailment({"cytosol": 0.98, "nucleus": 0.02}))
    item = _item(options=["cytosol", "nucleus"], gold_option="A")

    verdict = evaluation.evaluate_correctness(
        "A jelly-like fluid called cytosol fills it.", item, strict=True
    )
    stages = evaluation._correctness_evidence.get()

    assert verdict == (True, "nli", "independent-match-and-nli-agree")
    assert stages["normalized_match"] is True
    assert stages["nli"]["method"] == "option_mapping" and stages["nli"]["mapped_option"] == 0


def test_answer_mapped_to_another_option_is_wrong(monkeypatch):
    from pipeline_adapter import nli

    monkeypatch.setattr(nli, "get_nli_entailment", lambda: _entailment({"nucleus": 0.95}))
    item = _item(options=["cytosol", "nucleus"], gold_option="A")
    assert evaluation.evaluate_correctness("The nucleus fills it.", item, strict=True) == (
        False,
        "nli",
        "independent-match-and-nli-agree",
    )


def test_a_match_nli_disagreement_goes_to_the_judge(monkeypatch, settings):
    from pipeline_adapter import nli

    settings.EVALUATION_JUDGE_URL = ""
    # "cytosol" appears in the answer, but the NLI maps it to "nucleus".
    monkeypatch.setattr(nli, "get_nli_entailment", lambda: _entailment({"nucleus": 0.9}))
    item = _item(options=["cytosol", "nucleus"], gold_option="A")
    with pytest.raises(ResearchConfigurationError, match="offline LLM judge"):
        evaluation.evaluate_correctness("Not cytosol: the nucleus fills it.", item, strict=True)


def test_without_options_the_gold_statement_is_tested_directly(monkeypatch):
    from pipeline_adapter import nli

    seen = []

    def entailment(premise, hypotheses):
        seen.append((premise, hypotheses))
        return [(0.03, False)]

    monkeypatch.setattr(nli, "get_nli_entailment", lambda: entailment)
    gold = "It is not true that the Moon makes its own light."
    item = _item(question="Why does the Moon make its own light?", gold_answer=gold)

    assert evaluation.evaluate_correctness("Because it burns.", item, strict=True)[0] is False
    premise, hypotheses = seen[0]
    assert premise.startswith("Question: Why does the Moon") and hypotheses == [gold]
