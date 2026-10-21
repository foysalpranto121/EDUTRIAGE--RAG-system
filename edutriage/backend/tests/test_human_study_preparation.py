"""Fixture-only study preparation tests: no production ratings or evidence are created."""

from __future__ import annotations

import json
from io import StringIO

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from edutriage_core.datasets.release import freeze_release
from edutriage_core.retrieval.semantic import document_fingerprint

from apps.annotation.models import Annotation, AnnotationItem, AnnotationTask, Assignment
from apps.curriculum.models import CorpusVersion
from apps.curriculum.retrieval import documents_for_corpus, save_index_artifact
from apps.research.models import DatasetItem, ItemResult, MetricSnapshot
from apps.tutor.models import PipelineRun, Response, TraceStep
from tests.factories import (
    ChapterFactory,
    ChunkFactory,
    DatasetFactory,
    ExperimentFactory,
    LessonFactory,
    SystemConfigFactory,
    UserFactory,
)

pytestmark = pytest.mark.django_db


@pytest.fixture
def actual_run_fixtures(settings, tmp_path):
    """Synthetic fixtures emulate recorded evidence; they are never real study results."""
    from django.utils import timezone

    settings.DATA_DIR = tmp_path / "data"
    chapter = ChapterFactory(number=2)
    lesson = LessonFactory(chapter=chapter)
    chunk = ChunkFactory(lesson=lesson, text="A frozen factual passage used only by these tests.")
    corpus = CorpusVersion.objects.create(name="Fixture corpus", status="ready")
    corpus.textbooks.add(chapter.textbook)
    documents = documents_for_corpus(corpus)
    save_index_artifact(corpus, documents)
    corpus_hash = document_fingerprint(documents)
    records = [
        {
            "external_id": str(index),
            "question": f"Fixture research question {index}?",
            "gold_answer": "A reference answer",
            "gold_option": "",
            "slice": "S1",
            "source": "local",
            "split": "test",
            "group_id": f"lesson:{index}",
            "is_answerable": True,
            "has_false_premise": False,
            "options": [],
        }
        for index in range(205)
    ]
    release = freeze_release(
        records,
        name="fixture-release",
        source="local",
        source_revision="fixture-v1",
        license_note="Unit-test fixture, not publication data",
        source_sha256="f" * 64,
    )
    directory = tmp_path / "release"
    release.write(directory)
    content_hash = release.manifest["splits"]["test"]["sha256"]
    dataset = DatasetFactory(
        split="test",
        source="local",
        content_sha256=content_hash,
        item_count=len(records),
        corpus_version=corpus,
    )
    items = DatasetItem.objects.bulk_create(
        [
            DatasetItem(
                dataset=dataset,
                question=record["question"],
                gold_answer=record["gold_answer"],
                scope_max_chapter=chapter,
                external_id=record["external_id"],
                metadata={
                    "release_directory": str(directory),
                    "release_manifest_sha256": release.manifest["manifest_sha256"],
                    "source_record_id": record["external_id"],
                    "original_source": "local",
                    "group_key": f"local:lesson:{index}",
                },
            )
            for index, record in enumerate(records)
        ]
    )
    experiments = []
    for system in ("B3", "B9", "edutriage"):
        experiment = ExperimentFactory(
            system_config=SystemConfigFactory(key=system),
            status="succeeded",
            generator_model="fixture-real-model",
            corpus_version=corpus,
            seed=42,
            items_total=len(items),
            items_done=len(items),
        )
        experiment.datasets.set([dataset])
        runs = PipelineRun.objects.bulk_create(
            [
                PipelineRun(
                    system_key=system,
                    status="succeeded",
                    corpus_version=corpus,
                    llm_calls=1,
                    runtime_provenance={
                        "pipeline_mode": "real",
                        "research_strict": True,
                        "research_purpose": "test",
                        "generator_artifact": {"sha256": "a" * 64},
                        "generator_server": {"bound_to_artifact": True, "sha256": "a" * 64},
                        "generator": {"seed": 42, "models_reported_by_server": ["fixture-real-model"]},
                        "retrieval": {
                            "semantic_executed": True,
                            "embedding": {"model_sha256": "fixture-embedding"},
                            "rrf_executed": True,
                            "reranker_executed": True,
                            "reranker": {"model_sha256": "fixture-reranker"},
                        },
                        "verifier": {
                            "neural_inference_checks": ["claim_support", "answer_support", "premise_check"],
                            "executed_checks": ["claim_support", "answer_support", "premise_check"],
                            "available_checks": ["scope_check"],
                            "scope": {"executed": True},
                        },
                        "triage_policy": {
                            "model_type": "lightgbm_multiclass",
                            "artifact_sha256": "fixture-policy",
                            "training": {
                                "split": "train",
                                "missing_actions": [],
                                "label_method": "counterfactual_all_repairs",
                                "source": {"variant": "generic" if system == "B9" else "full"},
                            },
                            "cv_metrics": {"n_folds": 5},
                        },
                        "reliability_calibrator": {
                            "variant": "generic" if system == "B9" else "full",
                            "fit": {"purpose": "platt_fit"},
                        },
                        "gate_calibration": {"certified": True, "method": "joint_harm_crc_v1"},
                        "evaluation": {
                            "faithfulness_evaluator": {
                                "independent": True,
                                "validated_against_official": True,
                                "validation": {"passed": True},
                            }
                        },
                        "gpu_measurement": {"available": True},
                        "configuration_identity": {
                            "system_key": system,
                            "generator_model": "fixture-real-model",
                            "generator_sha256": "a" * 64,
                            "corpus_content_sha256": corpus_hash,
                        },
                        "dataset_snapshot": {
                            "id": dataset.id,
                            "split": "test",
                            "content_sha256": content_hash,
                            "metadata": item.metadata,
                        },
                    },
                )
                for item in items
            ]
        )
        Response.objects.bulk_create(
            [
                Response(
                    run=run,
                    outcome="deferred" if index < 80 else "answered",
                    short_answer="" if index < 80 else f"Observed answer {index}",
                    deferral_message="Please ask your teacher." if index < 80 else "",
                    released=index >= 80,
                    explanation=[]
                    if index < 80
                    else [{"text": "Actual recorded explanation", "citations": [{"chunk_id": chunk.pk}]}],
                )
                for index, run in enumerate(runs)
            ]
        )
        TraceStep.objects.bulk_create(
            [
                TraceStep(
                    run=run,
                    stage="retrieve",
                    order=1,
                    started_at=timezone.now(),
                    payload={"chunk_ids": [chunk.pk]},
                )
                for run in runs
            ]
        )
        ItemResult.objects.bulk_create(
            [
                ItemResult(
                    experiment=experiment,
                    dataset_item=item,
                    pipeline_run=run,
                    abstained=index < 80,
                    outcome="deferred" if index < 80 else "answered",
                    is_correct=None if index < 80 else index % 2 == 0,
                    judge_source="nli",
                    judge_label="independent-nli-entailment",
                )
                for index, (item, run) in enumerate(zip(items, runs, strict=True))
            ]
        )
        MetricSnapshot.objects.create(experiment=experiment, metrics={"provenance": {"research_ready": True}})
        experiments.append(experiment)
    return experiments, items


def run_command(experiments, **options):
    output = StringIO()
    call_command(
        "prepare_human_study",
        *[argument for experiment in experiments for argument in ("--experiment", str(experiment.pk))],
        stdout=output,
        **options,
    )
    return json.loads(output.getvalue())


def test_plan_only_is_deterministic_paired_and_writes_nothing(actual_run_fixtures):
    experiments, _ = actual_run_fixtures
    first = run_command(experiments, seed=19)
    second = run_command(experiments, seed=19)
    assert first["selection_sha256"] == second["selection_sha256"]
    assert first["response_result_ids"] == second["response_result_ids"]
    assert len(first["response_result_ids"]) == 450
    assert len(first["judge_result_ids"]) == 200
    assert first["state"] == "plan_only" and first["human_evaluation_complete"] is False
    selected = ItemResult.objects.filter(pk__in=first["response_result_ids"]).select_related(
        "experiment__system_config"
    )
    question_sets = {
        key: {row.dataset_item_id for row in selected if row.experiment.system_config.key == key}
        for key in ("B3", "B9", "edutriage")
    }
    assert len(question_sets["B3"]) == 150
    assert question_sets["B3"] == question_sets["B9"] == question_sets["edutriage"]
    assert any(row.abstained for row in selected), (
        "Deferrals cannot be filtered out to cherry-pick successful responses"
    )
    assert not AnnotationTask.objects.exists() and not Annotation.objects.exists()


def test_create_defaults_to_draft_unassigned_and_blinded(actual_run_fixtures):
    experiments, _ = actual_run_fixtures
    plan = run_command(experiments, create=True)
    assert plan["state"] == "draft_pending_human_annotations"
    assert AnnotationTask.objects.count() == 2
    assert AnnotationItem.objects.count() == 650
    assert not Assignment.objects.exists() and not Annotation.objects.exists()
    assert set(AnnotationTask.objects.values_list("status", flat=True)) == {"draft"}
    for task in AnnotationTask.objects.all():
        assert task.blind is True
        assert all(system not in task.title for system in ("B3", "B9", "edutriage"))
    for item in AnnotationItem.objects.select_related("source_item_result"):
        assert item.source_item_result_id is not None
        assert item.payload["response"]["system_label"] is None
        assert "automatic_judge_label" not in item.payload
        assert "system_key" not in item.payload
        assert "experiment_id" not in item.payload
    rating = AnnotationTask.objects.get(type="response_rating")
    assert {scale["key"] for scale in rating.label_schema["scales"]} == {
        "correctness",
        "helpfulness",
        "premise",
        "grade",
    }
    judge = AnnotationTask.objects.get(type="judge_validation")
    assert (
        judge.label_schema["study_protocol"]["automatic_judgements_sha256"]
        == plan["automatic_judgements_sha256"]
    )
    with pytest.raises(CommandError, match="already exists"):
        run_command(experiments, create=True)
    assert AnnotationTask.objects.count() == 2


def test_only_explicit_two_or_three_real_accounts_receive_overlapping_assignments(actual_run_fixtures):
    experiments, _ = actual_run_fixtures
    annotators = [UserFactory(role="annotator") for _ in range(2)]
    plan = run_command(experiments, create=True, annotator=[user.email for user in annotators])
    assert plan["human_evaluation_complete"] is False and not Annotation.objects.exists()
    assert Assignment.objects.count() == 4
    assert set(Assignment.objects.values_list("target_count", flat=True)) == {450, 200}
    assert set(Assignment.objects.values_list("annotator_id", flat=True)) == {user.pk for user in annotators}
    assert all(task.status == "draft" for task in AnnotationTask.objects.all())


def test_demo_or_development_sources_are_refused(actual_run_fixtures):
    experiments, _ = actual_run_fixtures
    snapshot = experiments[0].metric_snapshots.get()
    snapshot.metrics = {"provenance": {"research_ready": False}}
    snapshot.save(update_fields=["metrics"])
    with pytest.raises(CommandError, match="Demo/development"):
        run_command(experiments, create=True)
    assert not AnnotationTask.objects.exists()


def test_source_text_cannot_be_changed_after_frozen_execution(actual_run_fixtures):
    experiments, items = actual_run_fixtures
    items[0].question = "Changed after evaluation"
    items[0].save(update_fields=["question"])
    with pytest.raises(CommandError, match="Frozen source field changed"):
        run_command(experiments)


def test_missing_pairs_and_invalid_annotators_are_refused(actual_run_fixtures):
    experiments, _ = actual_run_fixtures
    with pytest.raises(CommandError, match="all three"):
        run_command(experiments[:2])
    single = UserFactory(role="annotator")
    with pytest.raises(CommandError, match="two or three"):
        run_command(experiments, create=True, annotator=[single.email])
    with pytest.raises(CommandError, match="Activation requires"):
        run_command(experiments, create=True, activate=True)


def test_invalid_experiment_id_gets_a_clear_error():
    with pytest.raises(CommandError):
        call_command("prepare_human_study", experiment=["not-a-uuid"])


def test_stale_ready_snapshot_cannot_hide_missing_persisted_evidence(actual_run_fixtures):
    experiments, _ = actual_run_fixtures
    result = experiments[0].item_results.select_related("pipeline_run").first()
    run = result.pipeline_run
    run.runtime_provenance["evaluation"]["faithfulness_evaluator"] = {"independent": True}
    run.save(update_fields=["runtime_provenance"])
    # Make this released so the fidelity gate must apply.
    result.abstained = False
    result.save(update_fields=["abstained"])
    with pytest.raises(CommandError, match="faithfulness_fidelity_validation_missing"):
        run_command(experiments, create=True)
    assert not AnnotationTask.objects.exists()
