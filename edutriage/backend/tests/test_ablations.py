"""
The ablations of proposal section 7.2.

Each ablation is the full method with one part removed, so the tests check
two things: the part is really gone from the run, and nothing else changed -
the ablation inherits the full method's parameters, policy and gate.
"""

from __future__ import annotations

import pytest

from edutriage_core.contract.schemas import PipelineInput, PipelineScope, PipelineSystem
from edutriage_core.generation import prompts
from edutriage_core.generation.client import LlamaClient
from edutriage_core.pipeline.ablations import ABLATIONS, family_base_key, method_family
from edutriage_core.pipeline.actions import apply_action
from edutriage_core.pipeline.common import Runtime
from edutriage_core.pipeline.edu import run_edu_pipeline
from edutriage_core.retrieval.documents import Document
from edutriage_core.testing.stub_llama_server import StubLlamaServer
from edutriage_core.triage.policy import TriagePolicy
from edutriage_core.verification.checks import build_verifier
from edutriage_core.verification.types import ClaimScore

DOCUMENTS = [
    Document(
        chunk_id=1,
        text=(
            "Plants use sunlight to make sugar from water and carbon dioxide. "
            "This process is called photosynthesis."
        ),
        lesson_id=7,
        chapter_number=2,
        textbook_id=1,
    ),
    Document(
        chunk_id=2,
        text="The Moon does not make its own light. It reflects sunlight from the Sun.",
        lesson_id=9,
        chapter_number=3,
        textbook_id=1,
    ),
]


@pytest.fixture
def server():
    with StubLlamaServer() as stub:
        yield stub


def make_runtime(server, policy=None, lambda_hat=0.3, budget=2):
    verifier, _ = build_verifier("lexical")
    return Runtime(
        client=LlamaClient(base_url=server.base_url, model="stub-model", timeout=10),
        verifier=verifier,
        policy=policy or TriagePolicy.rule_based(),
        lambda_hat=lambda_hat,
        budget=budget,
    )


def make_input(question="Why do plants need sunlight?", key="edutriage"):
    return PipelineInput(
        run_id="run-1",
        question=question,
        scope=PipelineScope(textbook_id=1, max_chapter=3),
        system=PipelineSystem(key=key, params={}),
        documents=DOCUMENTS,
    )


def run(key, runtime, question="Why do plants need sunlight?"):
    steps = []
    output = run_edu_pipeline(
        make_input(question, key),
        lambda run_id, step: steps.append(step),
        runtime=runtime,
        variant=ABLATIONS[key].variant,
    )
    return output, steps


def schemas_sent(server) -> list[set[str]]:
    sent = []
    for request in server.requests:
        response_format = request.get("response_format") or {}
        schema = (response_format.get("json_schema") or {}).get("schema") or {}
        sent.append(set((schema.get("properties") or {}).keys()))
    return sent


# ---------------------------------------------------------------------------
# The catalogue
# ---------------------------------------------------------------------------


def test_the_ablations_are_the_ten_seeded_systems():
    from apps.system.management.commands.seed_demo import DEMO_SYSTEMS

    seeded = {row[0] for row in DEMO_SYSTEMS if row[0].startswith("abl_")}
    assert seeded == set(ABLATIONS)


def test_every_ablation_belongs_to_the_full_method_family():
    for key in ABLATIONS:
        assert method_family(key) == "full"
        assert family_base_key(key) == "edutriage"
    assert method_family("edutriage") == "full"
    assert method_family("B9") == "generic"
    assert method_family("B3") is None


def test_every_ablation_is_registered_with_the_edutriage_entry_point():
    from pipeline_adapter.registry import _registry, core_entry_points

    entry_points = core_entry_points()
    for key in ABLATIONS:
        assert entry_points[key] == "edutriage_core.pipeline.edu.run_edu_pipeline"
        assert key in _registry


def test_each_ablation_removes_exactly_one_part():
    removed = {key: ablation.removes for key, ablation in ABLATIONS.items()}
    assert removed["abl_no_premise"] == "premise_check"
    assert "correct_premise" not in ABLATIONS["abl_no_premise"].variant.allowed_actions
    assert "rescope" not in ABLATIONS["abl_no_scope"].variant.allowed_actions
    assert ABLATIONS["abl_no_gate"].variant.gate is False
    assert ABLATIONS["abl_rules_triage"].triage == "rules"
    assert ABLATIONS["abl_llm_triage"].triage == "llm"
    assert ABLATIONS["abl_self_critique"].variant.verifier == "self_critique"
    assert ABLATIONS["abl_whole_regen"].variant.claim_repair == "whole"
    assert [ABLATIONS[key].budget for key in ("abl_b0", "abl_b1", "abl_b3")] == [0, 1, 3]


def test_required_inference_follows_the_removed_part():
    assert "premise_check" not in ABLATIONS["abl_no_premise"].required_inference
    assert ABLATIONS["abl_self_critique"].required_inference == {"premise_check"}
    assert ABLATIONS["abl_no_gate"].required_inference == {"claim_support", "answer_support", "premise_check"}


# ---------------------------------------------------------------------------
# The control loop
# ---------------------------------------------------------------------------


def test_without_the_premise_check_no_presupposition_call_is_made(server):
    output, steps = run("abl_no_premise", make_runtime(server))
    assert {"statements"} not in schemas_sent(server)
    premise = next(step for step in steps if step.stage == "premise_check")
    assert premise.signals["n_presuppositions"] == 0
    assert output.premise is None


def test_without_the_scope_check_the_out_of_scope_ratio_is_zero(server):
    _, steps = run("abl_no_scope", make_runtime(server))
    verify = next(step for step in steps if step.stage == "verify")
    assert verify.signals["osr"] == 0.0


def test_without_the_gate_a_low_reliability_answer_is_released(server):
    # A threshold no answer can reach blocks the full method ...
    full = run_edu_pipeline(make_input(), runtime=make_runtime(server, lambda_hat=1.5))
    assert full.released is False
    # ... and the no-gate ablation releases the same candidate.
    output, steps = run("abl_no_gate", make_runtime(server, lambda_hat=1.5))
    gate = next(step for step in steps if step.stage == "gate")
    assert output.released is True
    assert gate.decision.lambda_hat == 0.0
    assert "disabled" in gate.summary


def test_self_critique_replaces_the_external_verifier(server):
    _, steps = run("abl_self_critique", make_runtime(server))
    assert any("unsupported_sentence_indexes" in keys for keys in schemas_sent(server))
    verify = next(step for step in steps if step.stage == "verify")
    # The stub judges every sentence supported, so support is exactly 1.
    assert verify.signals["claim_support"] == 1.0
    assert verify.signals["answer_support"] == 1.0


def test_self_critique_calls_do_not_spend_the_repair_budget(server):
    runtime = make_runtime(server, budget=0)
    run("abl_self_critique", runtime)
    kinds = schemas_sent(server)
    # presupposition + draft count against 2 + B; the verification call is extra.
    assert sum("unsupported_sentence_indexes" in keys for keys in kinds) == 1
    assert len(kinds) == 3


def test_whole_regeneration_rewrites_without_pointing_at_claims(server):
    always_repair = TriagePolicy.from_weights({}, {"repair_claims": 10.0}, name="always_repair")
    run("abl_whole_regen", make_runtime(server, policy=always_repair, budget=1))
    repair_prompts = [
        message["content"]
        for request in server.requests
        for message in request.get("messages", [])
        if "Task:" in message.get("content", "")
    ]
    assert repair_prompts
    assert all("completely new answer" in prompt for prompt in repair_prompts)
    assert not any("are not supported by the passages they cite" in prompt for prompt in repair_prompts)


# ---------------------------------------------------------------------------
# Targeted claim repair
# ---------------------------------------------------------------------------


def test_claim_repair_names_the_unsupported_sentences():
    draft = {
        "short_answer": "Sunlight.",
        "explanation": [
            {"text": "Plants make sugar.", "citations": [{"chunk_id": 1}]},
            {"text": "Plants eat soil.", "citations": [{"chunk_id": 1}]},
        ],
    }
    messages = prompts.build_repair_messages("repair_claims", "Why?", [], draft, [1])
    content = messages[-1]["content"]
    assert "do not support explanation sentence 2." in content
    assert "Sentence 1: Plants make sugar." in content and "Sentence 2: Plants eat soil." in content
    assert "the other sentences stay as they are" in content
    generic = prompts.build_repair_messages("repair_claims", "Why?", [], draft)[-1]["content"]
    assert "Some explanation sentences are not supported" in generic


def test_the_repair_action_passes_the_verifier_verdicts(server):
    draft = {
        "short_answer": "Sunlight.",
        "explanation": [
            {"text": "Plants make sugar.", "citations": [{"chunk_id": 1}]},
            {"text": "Plants eat soil.", "citations": [{"chunk_id": 1}]},
        ],
    }
    scores = [
        ClaimScore(sentence_index=0, chunk_id=1, supported=True, support_score=0.9),
        ClaimScore(sentence_index=1, chunk_id=1, supported=False, support_score=0.1),
    ]
    passages = [{"chunk_id": 1, "text": DOCUMENTS[0].text, "score": 1.0, "bm25": 1.0}]
    outcome = apply_action(
        "repair_claims",
        question="Why do plants need sunlight?",
        passages=passages,
        draft=draft,
        claim_scores=scores,
        runtime=make_runtime(server),
    )
    assert outcome.changed and outcome.llm_calls == 1
    prompt = server.requests[-1]["messages"][-1]["content"]
    assert "do not support explanation sentence 2." in prompt
    # The supported sentence is kept verbatim; only the flagged one is replaced.
    assert outcome.draft["explanation"][0] == draft["explanation"][0]
    assert outcome.draft["explanation"][1]["text"] != "Plants eat soil."


def test_claim_repair_merge_keeps_supported_sentences_and_drops_bad_rewrites():
    from edutriage_core.pipeline.actions import merge_claim_repair

    draft = {
        "short_answer": "Sunlight.",
        "explanation": [
            {"text": "Plants make sugar.", "citations": [{"chunk_id": 1}]},
            {"text": "Plants eat soil.", "citations": [{"chunk_id": 1}]},
            {"text": "Leaves are blue.", "citations": [{"chunk_id": 2}]},
        ],
    }
    rewrites = [
        {"sentence": 2, "action": "rewrite", "text": "[1]", "citations": []},  # a marker, not a sentence
        {"sentence": 3, "action": "rewrite", "text": "Leaves are green.", "citations": [{"chunk_id": 2}]},
        {"sentence": 1, "action": "delete", "text": "", "citations": []},  # not flagged: ignored
    ]
    merged = merge_claim_repair(draft, [1, 2], rewrites)
    assert [s["text"] for s in merged["explanation"]] == ["Plants make sugar.", "Leaves are green."]
    assert merged["removed_sentence_indexes"] == [1]
    assert merged["short_answer"] == "Sunlight."


def test_generated_markers_are_not_kept_as_sentences():
    from edutriage_core.pipeline.common import is_sentence

    assert not is_sentence("[0]") and not is_sentence("[chunk 37753]") and not is_sentence("")
    assert is_sentence("Plants make sugar.")


def test_copied_passage_labels_are_removed():
    from edutriage_core.pipeline.common import strip_passage_labels

    assert strip_passage_labels("[chunk 5] Photosynthesis makes food.") == "Photosynthesis makes food."
    assert strip_passage_labels("Leaves are green [chunks: 3, 4].") == "Leaves are green."
    assert strip_passage_labels("No labels here.") == "No labels here."
    assert (
        strip_passage_labels("Clouds form when air cools, as stated in chunk 35630.")
        == "Clouds form when air cools."
    )
    assert (
        strip_passage_labels("Chunk 35630 states 'Clouds form when air cools.'")
        == "Clouds form when air cools."
    )
    assert strip_passage_labels("According to chunk 12, plants make sugar.") == "Plants make sugar."
    # Ordinary uses of the word stay.
    assert strip_passage_labels("A chunk of granite shows crystals.") == "A chunk of granite shows crystals."


# ---------------------------------------------------------------------------
# The runtime: inheritance from the full method
# ---------------------------------------------------------------------------


@pytest.fixture
def systems(db):
    from apps.research.models import SystemConfig

    SystemConfig.objects.create(key="edutriage", name="EduTriage", params={"budget": 2, "top_k": 4})
    for key in ABLATIONS:
        SystemConfig.objects.create(key=key, name=key, params={"est_seconds_per_question": 10})


@pytest.mark.django_db
def test_an_ablation_inherits_the_full_method_parameters(systems):
    from pipeline_adapter.runtime import build_runtime, reset_cache

    reset_cache()
    runtime = build_runtime(system_key="abl_no_premise", params={"est_seconds_per_question": 10})
    assert runtime.top_k == 4
    assert runtime.budget == 2
    ablation = runtime.provenance["ablation"]
    assert ablation["base_system_key"] == "edutriage"
    assert ablation["family_identity"]["system_key"] == "edutriage"
    assert ablation["family_identity"]["algorithm_params"] == {"budget": 2, "top_k": 4}


@pytest.mark.django_db
def test_a_budget_ablation_overrides_only_the_budget(systems):
    from pipeline_adapter.runtime import build_runtime

    runtime = build_runtime(system_key="abl_b0", params={})
    assert runtime.budget == 0
    assert runtime.top_k == 4
    assert runtime.provenance["configuration_identity"]["budget"] == 0
    assert runtime.provenance["ablation"]["family_identity"]["budget"] == 2


@pytest.mark.django_db
def test_triage_ablations_swap_the_policy(systems):
    from pipeline_adapter.runtime import build_runtime

    from edutriage_core.triage.llm import LlmTriagePolicy

    rules = build_runtime(system_key="abl_rules_triage", params={})
    assert rules.policy.provenance()["name"] == "rule_based"
    llm = build_runtime(system_key="abl_llm_triage", params={})
    assert isinstance(llm.policy, LlmTriagePolicy)
    # The LLM triager uses the measured client, so its calls are costed.
    assert llm.policy._client is llm.client


@pytest.mark.django_db
def test_an_ablation_uses_the_full_method_release_threshold(systems):
    from apps.research.models import GateCalibration, SystemConfig
    from pipeline_adapter.runtime import build_runtime

    from tests.factories import DatasetFactory

    GateCalibration.objects.create(
        system_config=SystemConfig.objects.get(key="edutriage"),
        calibration_dataset=DatasetFactory(split="calibration"),
        alpha=0.1,
        lambda_hat=0.73,
        n=500,
        is_active=True,
        provenance={},
    )
    assert build_runtime(system_key="abl_no_scope", params={}).lambda_hat == pytest.approx(0.73)


def test_the_dev_purpose_is_a_research_purpose():
    from pipeline_adapter.runtime import RESEARCH_PURPOSES

    assert "dev" in RESEARCH_PURPOSES


# ---------------------------------------------------------------------------
# The LLM triager in research mode
# ---------------------------------------------------------------------------


class _Resp:
    def __init__(self, data):
        self.data = data


class _Client:
    def __init__(self, data=None, error=None):
        self.data, self.error = data, error

    def chat(self, messages, *, json_schema=None, **kwargs):
        if self.error:
            raise self.error
        return _Resp(self.data)


def _signals():
    from edutriage_core.triage.signals import TriageSignals

    return TriageSignals({"false_premise_prob": 0.0, "osr": 0.0})


def test_strict_llm_triage_never_falls_back_to_the_rules():
    from edutriage_core.triage.llm import LlmTriagePolicy

    policy = LlmTriagePolicy(_Client(data={"action": "teleport"}), strict=True)
    decision = policy.decide(_signals())
    assert decision.chosen == "accept"
    assert policy.invalid_decisions == 1
    assert policy.provenance()["fallback"] is None


def test_strict_llm_triage_fails_when_the_server_is_down():
    from edutriage_core.generation.errors import LLMUnavailable
    from edutriage_core.triage.llm import LlmTriagePolicy

    policy = LlmTriagePolicy(_Client(error=LLMUnavailable("down")), strict=True)
    with pytest.raises(LLMUnavailable):
        policy.decide(_signals())


# ---------------------------------------------------------------------------
# Readiness: an ablation run is dev evidence, never test evidence
# ---------------------------------------------------------------------------

TRAINED_POLICY = {
    "model_type": "lightgbm_multiclass",
    "artifact_sha256": "policy",
    "training": {"split": "train", "missing_actions": [], "label_method": "counterfactual_all_repairs"},
    "cv_metrics": {"n_folds": 5},
}


def _ablation_run(key, *, split="dev", purpose="dev", checks=None, ran_policy=None, gate=True):
    from apps.curriculum.models import CorpusVersion
    from apps.research.models import ItemResult, SystemConfig
    from apps.tutor.models import PipelineRun

    from tests.factories import DatasetFactory, DatasetItemFactory, ExperimentFactory

    dataset = DatasetFactory(content_sha256="a" * 64, split=split)
    item = DatasetItemFactory(dataset=dataset)
    corpus = CorpusVersion.objects.create(name=f"Frozen for {key} {dataset.id}")
    system, _ = SystemConfig.objects.get_or_create(key=key, defaults={"name": key})
    experiment = ExperimentFactory(system_config=system, corpus_version=corpus)
    checks = checks if checks is not None else ["claim_support", "answer_support", "premise_check"]
    provenance = {
        "pipeline_mode": "real",
        "research_strict": True,
        "research_purpose": purpose,
        "configuration_identity": {
            "corpus_version_id": corpus.id,
            "generator_model": "real",
            "generator_sha256": "c" * 64,
        },
        "dataset_snapshot": {
            "id": dataset.id,
            "split": split,
            "content_sha256": "a" * 64,
            "metadata": {"release_manifest_sha256": "b" * 64, "group_key": "dev:1"},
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
            "neural_inference_checks": checks,
            "executed_checks": checks,
            "available_checks": ["scope_check"],
            "scope": {"executed": True},
        },
        "triage_policy": ran_policy or TRAINED_POLICY,
        "ablation": {"key": key, "inherited_triage_policy": TRAINED_POLICY},
        "reliability_calibrator": {"fit": {"purpose": "platt_fit"}},
        "gate_calibration": {"certified": True, "method": "joint_harm_crc_v1"} if gate else None,
        "evaluation": {
            "faithfulness_evaluator": {
                "independent": True,
                "validated_against_official": True,
                "validation": {"passed": True},
            }
        },
        "gpu_measurement": {"available": True},
    }
    run = PipelineRun.objects.create(system_key=key, status="succeeded", runtime_provenance=provenance)
    ItemResult.objects.create(
        experiment=experiment,
        dataset_item=item,
        pipeline_run=run,
        is_correct=True,
        judge_source="rule",
        judge_label="normalized-exact",
    )
    return experiment


@pytest.mark.django_db
def test_a_complete_ablation_dev_run_is_dev_evidence():
    from apps.research.readiness import assess_experiment

    experiment = _ablation_run("abl_no_premise", checks=["claim_support", "answer_support"])
    assessment = assess_experiment(experiment)
    assert assessment.research_ready, assessment.reasons
    assert assessment.provenance["evidence_scope"] == "dev"


@pytest.mark.django_db
def test_a_dev_purpose_on_the_test_split_is_refused():
    from apps.research.readiness import assess_experiment

    experiment = _ablation_run("abl_b1", split="test")
    assert "dev_purpose_on_non_dev_split" in assess_experiment(experiment).reasons


@pytest.mark.django_db
def test_the_rules_ablation_must_actually_run_the_rules():
    from apps.research.readiness import assess_experiment

    ran_trained = _ablation_run("abl_rules_triage")
    assert "ablation_triage_policy_not_attested" in assess_experiment(ran_trained).reasons
    ran_rules = _ablation_run("abl_rules_triage", ran_policy={"name": "rule_based", "model_type": "linear"})
    assert assess_experiment(ran_rules).research_ready


@pytest.mark.django_db
def test_the_llm_triage_ablation_must_not_fall_back_to_rules():
    from apps.research.readiness import assess_experiment

    lenient = _ablation_run("abl_llm_triage", ran_policy={"model_type": "llm_triage", "strict": False})
    assert "ablation_triage_policy_not_attested" in assess_experiment(lenient).reasons
    strict = _ablation_run("abl_llm_triage", ran_policy={"model_type": "llm_triage", "strict": True})
    assert assess_experiment(strict).research_ready


@pytest.mark.django_db
def test_the_no_gate_ablation_needs_no_certified_gate():
    from apps.research.readiness import assess_experiment

    assert assess_experiment(_ablation_run("abl_no_gate", gate=False)).research_ready
    assert (
        "certified_gate_not_attested" in assess_experiment(_ablation_run("abl_no_scope", gate=False)).reasons
    )


def test_a_report_refuses_to_mix_dev_and_test_evidence():
    from edutriage_core.metrics.metrics import MetricInput
    from edutriage_core.research.report import RunEvidence, build_research_report

    def evidence(experiment_id, system, scope):
        item = MetricInput(is_correct=True, abstained=False)
        return RunEvidence(
            experiment_id=experiment_id,
            system=system,
            seed=42,
            items={"q1": item},
            judges={"q1": "nli"},
            provenance={"research_ready": True, "evidence_scope": scope},
        )

    mixed = build_research_report(
        [evidence("a", "edutriage", "test"), evidence("b", "abl_b0", "dev")], resamples=10
    )
    assert "mixed_test_and_dev_evidence" in mixed["runtime_evidence_reasons"]
    dev = build_research_report(
        [evidence("a", "edutriage", "dev"), evidence("b", "abl_b0", "dev")], resamples=10
    )
    assert dev["evidence_scope"] == "dev"
    assert dev["paper_evidence_complete"] is False


@pytest.mark.django_db
def test_the_corpus_hash_is_cached_until_the_corpus_changes(monkeypatch):
    from apps.curriculum.models import CorpusVersion
    from pipeline_adapter import runtime

    from tests.factories import ChunkFactory

    chunk = ChunkFactory(text="Plants make sugar.")
    corpus = CorpusVersion.objects.create(name="hash cache")
    corpus.textbooks.add(chunk.lesson.chapter.textbook)
    runtime.reset_cache()
    calls = []
    original = runtime.document_fingerprint
    monkeypatch.setattr(runtime, "document_fingerprint", lambda docs: calls.append(1) or original(docs))
    first = runtime._corpus_content_sha256(corpus.pk)
    assert runtime._corpus_content_sha256(corpus.pk) == first and len(calls) == 1
    ChunkFactory(lesson=chunk.lesson, text="The Moon reflects light.")
    assert runtime._corpus_content_sha256(corpus.pk) != first and len(calls) == 2
