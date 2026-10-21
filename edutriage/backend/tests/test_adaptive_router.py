"""B7 learned-routing regressions; fixtures are not benchmark evidence."""

from __future__ import annotations

import copy
import json
from types import SimpleNamespace

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from edutriage_core.artifacts import ResearchConfigurationError
from edutriage_core.baselines import b7_adaptive_rag as b7
from edutriage_core.baselines.routing import (
    ROUTES,
    FixedRouter,
    LearnedRouter,
    _fit,
    collect_router_outcomes,
    silver_label,
    train_router,
)
from edutriage_core.contract.schemas import PipelineInput, PipelineScope, PipelineSystem
from edutriage_core.pipeline.common import Runtime
from edutriage_core.triage.training import canonical_sha256, write_artifact

from tests.factories import DatasetFactory, DatasetItemFactory


def outcomes(target):
    return [
        {
            "route": route,
            "correct": ROUTES.index(route) >= ROUTES.index(target),
            "harmful": False,
            "independent": True,
            "judge_source": "nli",
            "judge_label": "independent-nli-entailment",
            "cost": float(index + 1),
            "runtime": {"configuration_identity": {"generator_sha256": "fixed"}},
        }
        for index, route in enumerate(ROUTES)
    ]


def rows():
    prefixes = {
        ROUTES[0]: "Known basic planet",
        ROUTES[1]: "Read sunlight reference passage",
        ROUTES[2]: "Combine multi connection evidence",
    }
    return [
        {
            "question": f"{prefixes[route]} example {group}",
            "group": f"lesson:{group}",
            "outcomes": outcomes(route),
        }
        for group in range(10)
        for route in ROUTES
    ]


@pytest.fixture(scope="module")
def artifact():
    pytest.importorskip("sklearn")
    return train_router(rows(), split="train", seed=7)


@pytest.mark.parametrize("route", ROUTES)
def test_silver_label_uses_independent_actual_outcomes(route):
    assert silver_label(outcomes(route)) == route


def test_all_failed_strategies_are_excluded_not_mislabeled_multi():
    unsuccessful = outcomes(ROUTES[-1])
    for outcome in unsuccessful:
        outcome["correct"] = False
    assert silver_label(unsuccessful) is None


def test_missing_or_heuristic_outcomes_are_rejected():
    with pytest.raises(ValueError, match="every routing"):
        silver_label(outcomes(ROUTES[0])[:2])
    invalid = outcomes(ROUTES[0])
    invalid[0]["independent"] = False
    with pytest.raises(ValueError, match="independent"):
        silver_label(invalid)
    invalid[0]["independent"] = True
    invalid[0]["judge_source"] = "rule"
    invalid[0]["judge_label"] = "rule-overlap-0.6"
    with pytest.raises(ValueError, match="Heuristic"):
        silver_label(invalid)


def test_training_refuses_test_split_and_source_leakage():
    with pytest.raises(ValueError, match="train split"):
        train_router(rows(), split="test")
    duplicate = rows()
    duplicate.append({**duplicate[0], "group": "different-lesson"})
    with pytest.raises(ValueError, match="Duplicate"):
        train_router(duplicate, split="train")


def test_trained_artifact_retains_grouped_cv_and_all_classes(artifact):
    assert artifact["question_only"] is True
    assert artifact["exact_upstream_reproduction"] is False
    assert artifact["training"]["label_method"] == "independent_three_route_silver"
    assert artifact["cv_metrics"]["n_folds"] == 5
    assert artifact["cv_metrics"]["n_oof"] == 30
    assert len(artifact["training"]["groups"]) == 10
    assert set(artifact["training"]["label_counts"]) == set(ROUTES)
    assert artifact["cv_metrics"]["macro_f1"] > 0.9


def test_safe_json_prediction_matches_fitted_sklearn(artifact):
    source_rows = rows()
    questions = [row["question"] for row in source_rows]
    labels = [silver_label(row["outcomes"]) for row in source_rows]
    vectorizer, classifier = _fit(questions, labels, seed=7, max_features=4096)
    router = LearnedRouter(artifact)
    for question in (questions[0], questions[7], "Unseen orthogonal vocabulary", "étoile sunlight light"):
        expected = classifier.predict_proba(vectorizer.transform([question]))[0]
        actual = router.probabilities(question)
        assert [actual[str(label)] for label in classifier.classes_] == pytest.approx(expected, abs=1e-10)


def test_artifact_roundtrip_and_tampering(artifact, tmp_path):
    path = write_artifact(tmp_path / "router.json", artifact)
    router = LearnedRouter.load(path)
    assert router.route("Known basic planet example 99") == ROUTES[0]
    assert router.provenance()["executed"] is True
    assert router.provenance()["artifact_sha256"] == artifact["artifact_sha256"]
    invalid = copy.deepcopy(artifact)
    invalid["intercepts"][0] += 1
    with pytest.raises(ValueError, match="checksum"):
        LearnedRouter(invalid)
    invalid["artifact_sha256"] = canonical_sha256(
        {k: v for k, v in invalid.items() if k != "artifact_sha256"}
    )
    invalid["training"]["split"] = "test"
    invalid["artifact_sha256"] = canonical_sha256(
        {k: v for k, v in invalid.items() if k != "artifact_sha256"}
    )
    with pytest.raises(ValueError, match="train-only"):
        LearnedRouter(invalid)


def make_input():
    return PipelineInput(
        "b7-test", "Known basic planet example 99", PipelineScope(1, 2), PipelineSystem("B7")
    )


def test_strict_inference_rejects_heuristic_and_training_override():
    runtime = Runtime(strict_research=True)
    with pytest.raises(ResearchConfigurationError, match="trained question-only"):
        b7.run_b7_adaptive_rag(make_input(), runtime=runtime)
    with pytest.raises(ResearchConfigurationError, match="trained question-only"):
        b7.run_b7_adaptive_rag(make_input(), runtime=runtime, router=FixedRouter(ROUTES[0]))


def test_b7_uses_loaded_router_and_records_actual_execution(artifact, monkeypatch):
    completion = SimpleNamespace(tokens_in=2, tokens_out=3, mean_logprob=-0.1)
    monkeypatch.setattr(
        b7, "generate", lambda *a: ({"short_answer": "answer", "explanation": []}, completion)
    )
    runtime = Runtime(strict_research=True)
    runtime.router = LearnedRouter(artifact)
    output = b7.run_b7_adaptive_rag(make_input(), runtime=runtime)
    assert output.short_answer == "answer"
    assert runtime.provenance["adaptive_router"]["learned"] is True
    assert runtime.provenance["adaptive_router"]["executed"] is True
    assert runtime.provenance["adaptive_router"]["exact_upstream_reproduction"] is False


def test_collection_replays_all_three_without_router_gold_input(monkeypatch):
    completion = SimpleNamespace(tokens_in=2, tokens_out=3, mean_logprob=-0.1)

    def generate(runtime, messages, schema):
        if "sub_questions" in schema.get("properties", {}):
            return {"sub_questions": ["sub one", "sub two"]}, completion
        return {"short_answer": "answer", "explanation": []}, completion

    monkeypatch.setattr(b7, "generate", generate)
    monkeypatch.setattr(b7, "retrieve", lambda *a, **kw: [])
    created = []

    def factory():
        runtime = Runtime(
            strict_research=True,
            provenance={"research_purpose": "train", "configuration_identity": {"generator_sha256": "fixed"}},
        )
        runtime.client = SimpleNamespace(provenance=lambda: {"llm_calls": 1})
        created.append(runtime)
        return runtime

    collected = collect_router_outcomes(
        make_input(),
        factory,
        lambda output: {
            "correct": True,
            "harmful": False,
            "independent": True,
            "judge_source": "rule",
            "judge_label": "normalized-exact",
        },
    )
    assert [outcome["route"] for outcome in collected] == list(ROUTES)
    assert len({id(runtime) for runtime in created}) == 3
    assert all(outcome["cost"] >= 0 for outcome in collected)


@pytest.mark.django_db
def test_train_router_command_only_accepts_train(tmp_path):
    dataset = DatasetFactory(split="test", content_sha256="a" * 64)
    with pytest.raises(CommandError, match="TRAIN"):
        call_command("train_router", dataset=[dataset.pk], output=tmp_path / "router.json")


@pytest.mark.django_db
def test_train_router_command_uses_frozen_metadata(artifact, tmp_path):
    dataset = DatasetFactory(split="train", content_sha256="a" * 64)
    for index, row in enumerate(rows()):
        DatasetItemFactory(
            dataset=dataset,
            question=row["question"],
            metadata={
                "group_key": row["group"],
                "release_manifest_sha256": "b" * 64,
                "routing_outcomes": row["outcomes"],
            },
            external_id=str(index),
        )
    output = tmp_path / "router.json"
    call_command("train_router", dataset=[dataset.pk], output=output)
    trained = LearnedRouter.load(output)
    assert trained.provenance()["training"]["source"]["dataset_ids"] == [dataset.pk]
    assert json.loads(output.read_text())["question_only"] is True
