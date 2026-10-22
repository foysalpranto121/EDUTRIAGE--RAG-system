"""Research integration regressions; tiny fixtures are not benchmark evidence."""

from io import StringIO
from types import SimpleNamespace

import pytest
from django.core.management import call_command
from django.utils import timezone
from edutriage_core.artifacts import ResearchConfigurationError
from edutriage_core.gate.release import lambda_hat_from_reliability, release_decision
from edutriage_core.retrieval.documents import Document

from apps.research.models import ItemResult
from apps.research.protocol import certify_gate, validate_active_gate
from apps.tutor.models import PipelineRun, TraceStep
from pipeline_adapter.experiment_runner import _evaluate, _pipeline_input, run_experiment
from tests.factories import (
    ChapterFactory,
    DatasetFactory,
    DatasetItemFactory,
    ExperimentFactory,
    SystemConfigFactory,
)


def test_score_one_can_be_fully_abstained():
    threshold, _ = lambda_hat_from_reliability([1.0], [True], 0.1)
    assert threshold > 1.0
    assert release_decision(1.0, threshold) == (False, "below_threshold")


def test_generator_server_must_match_hashed_artifact(tmp_path):
    from edutriage_core.artifacts import attest_local_server

    first = tmp_path / "first.gguf"
    second = tmp_path / "second.gguf"
    first.write_bytes(b"GGUF-test-one")
    second.write_bytes(b"GGUF-test-two")
    matching = SimpleNamespace(props=lambda: {"model_path": str(first), "build_info": "test-build"})
    assert attest_local_server(matching, first)["bound_to_artifact"] is True
    different = SimpleNamespace(props=lambda: {"model_path": str(second)})
    with pytest.raises(ResearchConfigurationError, match="does not match"):
        attest_local_server(different, first)
    relative = SimpleNamespace(props=lambda: {"model_path": "relative.gguf"})
    with pytest.raises(ResearchConfigurationError, match="absolute"):
        attest_local_server(relative, first)


@pytest.mark.parametrize("score", [float("nan"), float("inf"), -0.1, 1.1])
def test_crc_rejects_invalid_probabilities(score):
    with pytest.raises(ValueError):
        lambda_hat_from_reliability([score], [False], 0.1)


@pytest.mark.django_db
def test_runner_filters_before_retrieval_and_passes_seed():
    chapter = ChapterFactory(number=2)
    item = DatasetItemFactory(scope_max_chapter=chapter)
    experiment = ExperimentFactory(seed=123)
    documents = [
        Document(1, "allowed", 1, 1, chapter.textbook_id),
        Document(2, "future", 2, 3, chapter.textbook_id),
        Document(3, "other book", 3, 1, chapter.textbook_id + 1),
    ]
    result = _pipeline_input(experiment, item, None, documents)
    assert result.seed == 123
    assert [doc.chunk_id for doc in result.documents] == [1]


@pytest.mark.django_db
def test_failed_execution_does_not_become_safe_abstention(monkeypatch):
    from pipeline_adapter import registry

    def explode(*args, **kwargs):
        raise ValueError("model failed")

    monkeypatch.setitem(registry._registry, "mock", explode)
    dataset = DatasetFactory()
    DatasetItemFactory(dataset=dataset)
    experiment = ExperimentFactory(system_config=SystemConfigFactory(key="mock"))
    experiment.datasets.set([dataset])
    run_experiment(str(experiment.pk))
    experiment.refresh_from_db()
    assert experiment.status == "failed"
    assert not experiment.item_results.exists()
    assert PipelineRun.objects.get().status == "failed"


@pytest.mark.django_db
def test_uncensored_candidate_is_judged_even_when_deferred(monkeypatch):
    from pipeline_adapter import evaluation

    monkeypatch.setattr(
        evaluation, "evaluate_correctness", lambda *a, **kw: (False, "nli", "independent-nli-entailment")
    )
    monkeypatch.setattr(
        evaluation,
        "evaluate_response",
        lambda *a, **kw: {"claim_support_rate": 1.0, "faithfulness_evaluator": {"independent": True}},
    )
    run = PipelineRun.objects.create(system_key="edutriage")
    TraceStep.objects.create(
        run=run,
        order=1,
        stage="gate",
        started_at=timezone.now(),
        signals={"r": 0.95},
        payload={
            "candidate": {"short_answer": "wrong", "explanation": []},
            "reliability_features": {"answer_support": 0.9},
            "chunk_ids": [],
        },
    )
    response = SimpleNamespace(
        short_answer="",
        outcome="deferred",
        released=False,
        reliability_score=0.95,
        premise_correction="",
        explanation=[],
    )
    item = DatasetItemFactory()
    correct, _, _, harmful, _ = _evaluate(run, response, item, [], strict=True)
    run.refresh_from_db()
    candidate = run.runtime_provenance["candidate_evaluation"]
    assert correct is None and harmful is False
    assert candidate["correct"] is False and candidate["harmful"] is True
    assert candidate["independent"] is True and candidate["reliability"] == 0.95


def make_calibration(n=9, *, overlapping=False):
    dataset = DatasetFactory(split="calibration", content_sha256="a" * 64)
    experiment = ExperimentFactory(status="succeeded")
    experiment.datasets.set([dataset])
    for index in range(n):
        item = DatasetItemFactory(dataset=dataset, metadata={"group_key": f"crc:{index}"})
        run = PipelineRun.objects.create(
            system_key="edutriage",
            status="succeeded",
            runtime_provenance={
                "research_purpose": "gate_calibration",
                "dataset_snapshot": {"split": "calibration", "content_sha256": dataset.content_sha256},
                "configuration_identity": {"generator_sha256": "frozen", "corpus_content_sha256": "fixed"},
                "candidate_evaluation": {"independent": True, "harmful": True, "reliability": 1.0},
                "reliability_calibrator": {
                    "fit": {
                        "purpose": "platt_fit",
                        "groups": ["crc:0" if overlapping else "fit:1"],
                        "source": {"dataset_ids": [9999]},
                    }
                },
            },
        )
        # Existing gate hid every bad answer. Certification must not treat
        # these censored final-result labels as harmless candidates.
        ItemResult.objects.create(
            experiment=experiment,
            dataset_item=item,
            pipeline_run=run,
            abstained=True,
            outcome="deferred",
            is_harmful=False,
            reliability=1.0,
        )
    return experiment, dataset


@pytest.mark.django_db
def test_crc_uses_uncensored_labels_and_all_questions():
    experiment, dataset = make_calibration()
    gate = certify_gate(experiment, dataset, alpha=0.1, strict=True)
    assert gate.lambda_hat > 1.0
    assert gate.provenance["certified"] is True
    assert gate.provenance["corrected_risk_bound"] == pytest.approx(0.1)
    validate_active_gate(gate, gate.provenance["configuration_identity"], alpha=0.1)
    with pytest.raises(ResearchConfigurationError, match="changed"):
        validate_active_gate(gate, {"generator_sha256": "different"}, alpha=0.1)


@pytest.mark.django_db
def test_crc_refuses_platt_source_group_overlap():
    experiment, dataset = make_calibration(overlapping=True)
    with pytest.raises(ResearchConfigurationError, match="platt_fit_and_crc_calibration_overlap"):
        certify_gate(experiment, dataset, alpha=0.1, strict=True)


@pytest.mark.django_db
def test_small_calibration_is_not_certified():
    experiment, dataset = make_calibration(n=2)
    with pytest.raises(ResearchConfigurationError, match="insufficient_samples"):
        certify_gate(experiment, dataset, alpha=0.1, strict=True)


@pytest.mark.django_db
def test_crc_pools_all_supplied_slices():
    first, dataset_a = make_calibration(n=5)
    second, dataset_b = make_calibration(n=5)
    second.item_results.update(experiment=first)
    first.datasets.add(dataset_b)
    gate = certify_gate(first, [dataset_a, dataset_b], alpha=0.1, strict=True)
    assert gate.n == 10
    assert gate.provenance["dataset_ids"] == sorted([dataset_a.pk, dataset_b.pk])


@pytest.mark.django_db
def test_preflight_does_not_pretend_to_execute_models(settings, tmp_path):
    import json

    settings.GENERATOR_MODEL_PATH = tmp_path / "missing.gguf"
    output = StringIO()
    call_command("research_preflight", stdout=output)
    result = json.loads(output.getvalue())
    assert result["research_ready"] is False
    assert result["execution_status"] == "not_executed_by_preflight"
    assert "missing_artifact:generator" in result["reasons"]


@pytest.mark.django_db
def test_readiness_uses_execution_snapshots_not_current_settings(settings):
    from apps.curriculum.models import CorpusVersion
    from apps.research.readiness import assess_experiment

    dataset = DatasetFactory(content_sha256="a" * 64)
    item = DatasetItemFactory(dataset=dataset)
    corpus = CorpusVersion.objects.create(name="Frozen for readiness")
    experiment = ExperimentFactory(system_config=SystemConfigFactory(key="edutriage"), corpus_version=corpus)
    provenance = {
        "pipeline_mode": "real",
        "research_strict": True,
        "research_purpose": "test",
        "configuration_identity": {
            "corpus_version_id": corpus.id,
            "generator_model": "real",
            "generator_sha256": "c" * 64,
        },
        "dataset_snapshot": {
            "id": dataset.id,
            "split": "test",
            "content_sha256": "a" * 64,
            "metadata": {"release_manifest_sha256": "b" * 64, "group_key": "heldout:1"},
        },
        "generator": {"models_reported_by_server": ["real"], "seed": experiment.seed},
        "generator_artifact": {"sha256": "c" * 64},
        "generator_server": {"bound_to_artifact": True, "sha256": "c" * 64},
        "retrieval": {
            "semantic_executed": True,
            "embedding": {"model_sha256": "embed"},
            "rrf_executed": True,
            "reranker_executed": True,
            "reranker": {"model_sha256": "rank"},
        },
        "verifier": {
            "neural_inference_checks": ["claim_support", "answer_support", "premise_check"],
            "executed_checks": ["claim_support", "answer_support", "premise_check"],
            "available_checks": ["scope_check"],
            "scope": {"executed": True},
        },
        "triage_policy": {
            "model_type": "lightgbm_multiclass",
            "artifact_sha256": "policy",
            "training": {
                "split": "train",
                "missing_actions": [],
                "label_method": "counterfactual_all_repairs",
            },
            "cv_metrics": {"n_folds": 5},
        },
        "reliability_calibrator": {"fit": {"purpose": "platt_fit"}},
        "gate_calibration": {"certified": True, "method": "joint_harm_crc_v1"},
        "evaluation": {
            "faithfulness_evaluator": {
                "independent": True,
                "validated_against_official": True,
                "validation": {"passed": True},
            }
        },
        "gpu_measurement": {"available": True},
    }
    run = PipelineRun.objects.create(
        system_key="edutriage", status="succeeded", runtime_provenance=provenance
    )
    ItemResult.objects.create(
        experiment=experiment,
        dataset_item=item,
        pipeline_run=run,
        is_correct=True,
        judge_source="rule",
        judge_label="normalized-exact",
    )
    settings.PIPELINE_MODE = "mock"
    settings.VERIFIER_BACKEND = "lexical"
    assessment = assess_experiment(experiment, judge_sources=["rule"])
    assert assessment.research_ready, assessment.reasons
    assert assessment.provenance["assessment_basis"] == "persisted_per_run_execution_only"
    provenance["research_strict"] = False
    run.runtime_provenance = provenance
    run.save(update_fields=["runtime_provenance"])
    assert "strict_research_execution_not_attested" in assess_experiment(experiment).reasons
    provenance["research_strict"] = True
    provenance["generator_server"]["sha256"] = "different"
    run.runtime_provenance = provenance
    run.save(update_fields=["runtime_provenance"])
    assert "real_generator_artifact_not_attested" in assess_experiment(experiment).reasons
    provenance["generator_server"]["sha256"] = "c" * 64
    provenance["evaluation"]["faithfulness_evaluator"]["validated_against_official"] = False
    run.runtime_provenance = provenance
    run.save(update_fields=["runtime_provenance"])
    assert "faithfulness_fidelity_validation_missing" in assess_experiment(experiment).reasons
    provenance["evaluation"]["faithfulness_evaluator"]["validated_against_official"] = True
    provenance["dataset_snapshot"]["metadata"]["requires_slice_review"] = True
    run.runtime_provenance = provenance
    run.save(update_fields=["runtime_provenance"])
    assert "curriculum_scope_and_slice_review_required" in assess_experiment(experiment).reasons


@pytest.mark.django_db
def test_runtime_resolves_separate_active_generic_policy(monkeypatch):
    from apps.research.models import TriageModel
    from pipeline_adapter import runtime

    full = TriageModel.objects.create(
        version="full-runtime", file_path="full.json", is_active=True, cv_metrics={"variant": "full"}
    )
    generic = TriageModel.objects.create(
        version="generic-runtime", file_path="generic.json", is_active=True, cv_metrics={"variant": "generic"}
    )
    assert runtime._registered_policy_path("edutriage") == full.file_path
    assert runtime._registered_policy_path("B9") == generic.file_path
    monkeypatch.setattr(runtime, "_registered_policy_path", lambda key: None)
    runtime.reset_cache()
    try:
        assert runtime.get_policy("B9").provenance()["variant"] == "generic"
        assert runtime.get_policy("edutriage").provenance()["variant"] == "full"
    finally:
        runtime.reset_cache()


def test_generic_reliability_excludes_education_features():
    from edutriage_core.gate.reliability import default_calibrator, fit_reliability
    from edutriage_core.triage.policy import EDUCATION_SIGNALS

    assert not set(default_calibrator("generic")["weights"]) & EDUCATION_SIGNALS
    with pytest.raises(ValueError, match="Unknown feature"):
        fit_reliability([{"osr": 1.0}], [True], split="calibration", variant="generic")


def test_strict_exact_match_does_not_need_a_model():
    from pipeline_adapter.evaluation import evaluate_correctness

    item = SimpleNamespace(gold_answer="The Sun", gold_option="", options=[], is_answerable=True)
    assert evaluate_correctness("the sun", item, strict=True) == (True, "rule", "normalized-exact")


def test_strict_nli_disagreement_requires_offline_adjudication(monkeypatch, settings):
    from pipeline_adapter import nli
    from pipeline_adapter.evaluation import evaluate_correctness

    settings.EVALUATION_JUDGE_URL = ""
    # The answer does not contain "The Sun", but the NLI says it entails it: a disagreement.
    monkeypatch.setattr(nli, "get_nli_entailment", lambda: lambda premise, hypotheses: [(0.9, True)])
    item = SimpleNamespace(gold_answer="The Sun", gold_option="", options=[], is_answerable=True)
    with pytest.raises(ResearchConfigurationError, match="offline LLM judge"):
        evaluate_correctness("Our nearest star", item, strict=True)


def test_new_metrics_support_paired_bootstrap():
    from edutriage_core.metrics.metrics import MetricInput
    from edutriage_core.research.report import RunEvidence, paired_bootstrap

    items = {
        "1": MetricInput(is_correct=True, extra={"tokens_out": 5}),
        "2": MetricInput(is_correct=False, extra={"tokens_out": 9}),
    }
    a = RunEvidence("a", "B3", 42, items, {})
    b = RunEvidence("b", "edutriage", 42, items, {})
    result = paired_bootstrap([a], [b], metric="mean_tokens_out", resamples=20)
    assert result["left_minus_right"] == 0


def test_calibration_roles_keep_source_groups_disjoint():
    from edutriage_core.datasets.release import freeze_release

    rows = [
        {
            "external_id": str(i),
            "question": f"Q{i}",
            "gold_answer": "A",
            "slice": "S1",
            "group_id": "same",
            "split": "calibration",
            "metadata": {"calibration_role": role},
        }
        for i, role in enumerate(["platt_fit", "gate_calibration"])
    ]
    with pytest.raises(ValueError, match="source group"):
        freeze_release(
            rows,
            name="roles",
            source="local",
            source_revision="v1",
            license_note="local",
            source_sha256="a" * 64,
        )


def test_counterfactual_actions_all_start_from_same_draft(monkeypatch):
    from edutriage_core.triage import collection
    from edutriage_core.triage.training import REPAIR_ACTIONS

    observed = []
    monkeypatch.setattr(collection, "retrieve", lambda *a: [])
    monkeypatch.setattr(collection, "_presuppositions", lambda *a: [])
    monkeypatch.setattr(
        collection,
        "generate",
        lambda *a: ({"short_answer": "original", "explanation": []}, SimpleNamespace(mean_logprob=-0.2)),
    )
    monkeypatch.setattr(
        collection, "_verify", lambda *a: ([], SimpleNamespace(score=0.5), SimpleNamespace(osr=0))
    )

    def repair(action, **kwargs):
        observed.append(kwargs["draft"]["short_answer"])
        kwargs["draft"]["short_answer"] = action
        return SimpleNamespace(draft=kwargs["draft"], passages=None, changed=True)

    monkeypatch.setattr(collection, "apply_action", repair)
    runtime = SimpleNamespace(
        client=SimpleNamespace(calls=0),
        provenance={},
        verifier=SimpleNamespace(premise_check=lambda *a: None),
    )
    result = collection.collect_counterfactual(
        SimpleNamespace(question="q"),
        runtime,
        lambda *a: {"independent": True, "correct": False, "harmful": True},
    )
    assert observed == ["original"] * len(REPAIR_ACTIONS)
    assert {row["action"] for row in result["counterfactual"]["candidates"]} == set(REPAIR_ACTIONS)
    assert result["triage_action"] == "defer"
