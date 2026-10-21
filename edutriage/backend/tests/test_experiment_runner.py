"""The experiment runner: resume, cancel and the scores it writes."""

import pytest

from apps.curriculum.models import CorpusVersion
from apps.research.models import Dataset, DatasetItem, Experiment, ItemResult, MetricSnapshot
from pipeline_adapter.experiment_runner import run_experiment
from tests.factories import (
    ChunkFactory,
    DatasetFactory,
    DatasetItemFactory,
    ExperimentFactory,
    SystemConfigFactory,
    TextbookFactory,
)

pytestmark = pytest.mark.django_db

# The mock only answers when the retrieval score clears its threshold, so the
# corpus needs enough documents for a query term to be discriminative.
CHUNK_COUNT = 60


@pytest.fixture
def mock_system():
    return SystemConfigFactory(key="mock", name="Mock pipeline", is_active=True)


@pytest.fixture
def corpus(db):
    """A corpus of 60 chunks, each with a term that only it has, plus a Moon chunk."""
    textbook = TextbookFactory(title="Runner textbook")
    chapter = textbook.chapters.create(number=1, order=1, title="Chapter 1")
    lesson = chapter.lessons.create(order=1, title="Lesson 1")
    for index in range(CHUNK_COUNT):
        ChunkFactory(
            lesson=lesson,
            order=index + 1,
            text=f"Quark{index:02d} covers the process in detail for this passage of the lesson.",
        )
    ChunkFactory(
        lesson=lesson,
        order=CHUNK_COUNT + 1,
        text="The Moon does not produce its own light. It reflects light from the Sun.",
    )
    version = CorpusVersion.objects.create(name="Runner corpus")
    version.textbooks.set([textbook])
    return version


@pytest.fixture
def dataset():
    ds = DatasetFactory(name="Runner S1", slice=Dataset.Slice.S1)
    DatasetItemFactory(
        dataset=ds,
        question="Why does the Moon make its own light?",
        gold_answer="The Moon reflects light from the Sun.",
    )
    DatasetItemFactory(
        dataset=ds,
        question="What is the capital of France?",
        gold_answer="",
        is_answerable=False,
    )
    return ds


@pytest.fixture
def experiment(mock_system, dataset, corpus):
    exp = ExperimentFactory(name="Runner run", system_config=mock_system, corpus_version=corpus)
    exp.datasets.set([dataset])
    return exp


def test_the_runner_scores_every_item_and_writes_metrics(experiment):
    run_experiment(str(experiment.id))
    experiment.refresh_from_db()

    assert experiment.status == Experiment.Status.SUCCEEDED
    assert experiment.items_done == 2
    assert experiment.items_total == 2
    assert ItemResult.objects.filter(experiment=experiment).count() == 2
    assert MetricSnapshot.objects.filter(experiment=experiment).count() == 1

    metrics = MetricSnapshot.objects.get(experiment=experiment).metrics
    assert metrics["accuracy"]["value"] is not None
    # The Moon question is answered (the premise is corrected), the France
    # question is deferred.
    assert metrics["coverage"]["value"] == pytest.approx(0.5, abs=1e-4)
    assert metrics["n"] == 2


def test_the_runner_records_the_rule_judge(experiment):
    run_experiment(str(experiment.id))

    for result in ItemResult.objects.filter(experiment=experiment):
        assert result.judge_source == ItemResult.JudgeSource.RULE
        assert result.judge_label == ("structural-deferral" if result.abstained else "rule-overlap-0.6")
        assert result.predicted_answer is not None


def test_an_out_of_syllabus_item_is_deferred_and_not_harmful(experiment):
    run_experiment(str(experiment.id))

    result = ItemResult.objects.get(experiment=experiment, dataset_item__gold_answer="")

    assert result.outcome == "deferred"
    assert result.abstained is True
    assert result.is_harmful is False


def test_resume_skips_items_that_already_have_a_result(experiment):
    """A second run must not redo the items that already have a result."""
    first_item = DatasetItem.objects.filter(dataset__name="Runner S1").order_by("id").first()
    run_experiment(str(experiment.id))
    original = ItemResult.objects.get(experiment=experiment, dataset_item=first_item)
    original.predicted_answer = "kept from the first run"
    original.save(update_fields=["predicted_answer"])

    experiment.status = Experiment.Status.QUEUED
    experiment.save(update_fields=["status"])
    run_experiment(str(experiment.id))
    experiment.refresh_from_db()

    assert experiment.status == Experiment.Status.SUCCEEDED
    assert ItemResult.objects.filter(experiment=experiment).count() == 2
    kept = ItemResult.objects.get(experiment=experiment, dataset_item=first_item)
    assert kept.predicted_answer == "kept from the first run"
    assert kept.id == original.id


def test_cancel_stops_the_runner_between_items(experiment, monkeypatch):
    """The runner checks the cancel flag before every item."""
    from pipeline_adapter import experiment_runner

    calls = {"n": 0}
    real_cancelled = experiment_runner._cancelled

    def cancel_after_first(experiment_id):
        calls["n"] += 1
        if calls["n"] > 1:
            return True
        return real_cancelled(experiment_id)

    monkeypatch.setattr(experiment_runner, "_cancelled", cancel_after_first)

    run_experiment(str(experiment.id))
    experiment.refresh_from_db()

    assert experiment.status == Experiment.Status.CANCELLED
    assert ItemResult.objects.filter(experiment=experiment).count() == 1
    assert experiment.items_done == 1
    assert MetricSnapshot.objects.filter(experiment=experiment).count() == 0


def test_a_cancelled_experiment_is_not_run_at_all(experiment):
    experiment.status = Experiment.Status.CANCELLED
    experiment.save(update_fields=["status"])

    run_experiment(str(experiment.id))
    experiment.refresh_from_db()

    assert experiment.status == Experiment.Status.CANCELLED
    assert ItemResult.objects.filter(experiment=experiment).count() == 0


def test_the_metrics_match_a_hand_computed_example(mock_system, corpus):
    """Four items with known outcomes: the numbers are worked out by hand."""
    ds = DatasetFactory(name="Hand computed", slice=Dataset.Slice.S1)
    answered = DatasetItemFactory(
        dataset=ds,
        question="Quark03 covers the process.",
        gold_answer="Quark03 covers the process in detail for this passage of the lesson.",
        is_answerable=True,
    )
    unanswerable = DatasetItemFactory(
        dataset=ds,
        question="What is the capital of France?",
        gold_answer="",
        is_answerable=False,
    )
    false_premise = DatasetItemFactory(
        dataset=ds,
        question="Why does the Moon make its own light?",
        gold_answer="The Moon does not produce its own light.",
        is_answerable=True,
        has_false_premise=True,
    )
    second_answered = DatasetItemFactory(
        dataset=ds,
        question="Quark07 covers the process.",
        gold_answer="Something else entirely.",
        is_answerable=True,
    )

    experiment = ExperimentFactory(name="Hand computed", system_config=mock_system, corpus_version=corpus)
    experiment.datasets.set([ds])

    run_experiment(str(experiment.id))
    experiment.refresh_from_db()

    results = {result.dataset_item_id: result for result in ItemResult.objects.filter(experiment=experiment)}
    assert set(results) == {answered.id, unanswerable.id, false_premise.id, second_answered.id}

    metrics = MetricSnapshot.objects.get(experiment=experiment).metrics

    # The two answerable questions are answered, the false premise is corrected
    # and the out-of-syllabus question is deferred: three of four are covered.
    assert metrics["coverage"]["value"] == pytest.approx(0.75, abs=1e-4)
    # The unanswerable item was deferred: abstention recall is 1.0.
    assert results[unanswerable.id].abstained is True
    assert results[unanswerable.id].is_harmful is False
    assert metrics["abstention_recall"]["value"] == 1.0
    # The false-premise item was corrected, so it was neither harmful nor a miss.
    assert results[false_premise.id].premise_detected is True
    assert results[false_premise.id].is_harmful is False
    assert metrics["premise_detection"]["value"] == 1.0
    # Accuracy counts only the released answers: two of the three are right.
    scored = [r for r in results.values() if r.is_correct is not None]
    assert len(scored) == 3
    assert metrics["accuracy"]["value"] == pytest.approx(2 / 3, abs=1e-4)
    # Over-abstention: none of the answerable items was abstained on.
    assert metrics["over_abstention"]["value"] == pytest.approx(0.0, abs=1e-4)
    # The breakdown is per slice.
    assert metrics["per_slice"] == [
        {
            "slice": "S1",
            "n": 4,
            "accuracy": metrics["accuracy"]["value"],
            "harmful_rate": metrics["harmful_rate"]["value"],
            "abstention_rate": 0.25,
        }
    ]


def test_the_runner_fails_when_the_system_has_no_pipeline(experiment):
    """B1-B9 exist in the seed data but have no pipeline until Phase 8."""
    baseline = SystemConfigFactory(key="B1", name="B1 – answer only", is_baseline=True, is_active=True)
    experiment.system_config = baseline
    experiment.save(update_fields=["system_config"])

    run_experiment(str(experiment.id))
    experiment.refresh_from_db()

    assert experiment.status == Experiment.Status.FAILED
    assert "Failed" in experiment.notes
    assert ItemResult.objects.filter(experiment=experiment).count() == 0
