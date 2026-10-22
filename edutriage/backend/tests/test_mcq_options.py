"""Tiny in-process fixtures exercise public choices, never benchmark evidence."""

import json
from types import SimpleNamespace

import pytest
from edutriage_core.baselines import BASELINES
from edutriage_core.baselines.b7_adaptive_rag import run_b7_adaptive_rag
from edutriage_core.baselines.routing import MULTI_STEP, FixedRouter
from edutriage_core.contract.schemas import PipelineInput, PipelineScope, PipelineSystem
from edutriage_core.generation.client import Completion
from edutriage_core.generation.prompts import answer_options, with_answer_options
from edutriage_core.pipeline.actions import apply_action
from edutriage_core.pipeline.common import Runtime, generate, runtime_for_input
from edutriage_core.pipeline.edu import run_edu_pipeline
from edutriage_core.retrieval.documents import Document
from edutriage_core.testing.stub_llama_server import _response_for
from edutriage_core.triage.collection import collect_counterfactual
from edutriage_core.triage.policy import TriagePolicy

CHOICES = ["Sunlight", "Moonlight", "Starlight"]
PRIVATE_REFERENCE = "PRIVATE_REFERENCE_SENTINEL"
DOCUMENT = Document(1, "Plants use sunlight to make sugar. This process is photosynthesis.", 1, 1, 1)
PASSAGE = {"chunk_id": 1, "text": DOCUMENT.text, "lesson_id": 1, "score": 0.9, "bm25": 0.8}


class RecordingClient:
    def __init__(self):
        self.messages = []
        self.calls = 0

    def chat(self, messages, *, json_schema, **kwargs):
        self.calls += 1
        self.messages.append(messages)
        prompt = "\n".join(message["content"] for message in messages)
        data = _response_for(prompt, json_schema)
        return Completion(json.dumps(data), data, 5, 5, -0.1, 1, "in-process-fixture")


class Retriever:
    def __init__(self):
        self.queries = []

    def rank_documents(self, query, **kwargs):
        self.queries.append(query)
        return [dict(PASSAGE)]


def make_input(key="edutriage"):
    value = PipelineInput(
        "fixture",
        "What do plants use to make sugar?",
        PipelineScope(1, 1),
        PipelineSystem(key),
        options=list(CHOICES),
        documents=[DOCUMENT],
    )
    # These fields do not belong to the pipeline contract. Even if an adapter
    # accidentally attaches them, binding must consume only public choices.
    value.gold_answer = PRIVATE_REFERENCE
    value.gold_option = "PRIVATE_GOLD_OPTION"
    return value


def make_runtime(show_answer_options=True):
    # These tests cover the declared "options shown" mode; research runs hide options.
    return Runtime(
        client=RecordingClient(),
        policy=TriagePolicy.rule_based(),
        lambda_hat=0.0,
        retriever=Retriever(),
        show_answer_options=show_answer_options,
    )


@pytest.mark.parametrize("key", [*sorted(BASELINES), "edutriage"])
def test_by_default_no_system_sees_the_answer_options(key):
    runtime = Runtime(
        client=RecordingClient(), policy=TriagePolicy.rule_based(), lambda_hat=0.0, retriever=Retriever()
    )
    entry = run_edu_pipeline if key == "edutriage" else BASELINES[key]
    output = entry(make_input(key), runtime=runtime)
    assert output.error is None
    assert runtime.client.messages
    for messages in runtime.client.messages:
        prompt = "\n".join(message["content"] for message in messages)
        assert "Public answer choices" not in prompt
        assert not any(choice in prompt for choice in CHOICES)


def test_research_runtimes_hide_options_unless_configured(settings, db):
    from pipeline_adapter.runtime import build_runtime

    assert build_runtime(system_key="B3", params={}).show_answer_options is False
    assert (
        build_runtime(system_key="B3", params={}).provenance["configuration_identity"]["answer_options_shown"]
        is False
    )
    settings.GENERATION_SHOW_ANSWER_OPTIONS = True
    assert build_runtime(system_key="B3", params={}).show_answer_options is True


def assert_public_choices_only(runtime):
    assert runtime.client.messages
    for messages in runtime.client.messages:
        prompt = "\n".join(message["content"] for message in messages)
        assert prompt.count("Public answer choices (JSON data") == 1
        assert all(choice in prompt for choice in CHOICES)
        assert PRIVATE_REFERENCE not in prompt
        assert "PRIVATE_GOLD_OPTION" not in prompt
    assert all("Public answer choices" not in query for query in runtime.retriever.queries)
    assert runtime.generation_options == ()


@pytest.mark.parametrize("key", [*sorted(BASELINES), "edutriage"])
def test_every_system_receives_choices_without_gold_or_cross_run_mutation(key):
    runtime = make_runtime()
    entry = run_edu_pipeline if key == "edutriage" else BASELINES[key]
    output = entry(make_input(key), runtime=runtime)
    assert output.error is None
    assert_public_choices_only(runtime)


def test_adaptive_multistep_decomposition_and_draft_both_receive_choices():
    runtime = make_runtime()
    output = run_b7_adaptive_rag(make_input("B7"), runtime=runtime, router=FixedRouter(MULTI_STEP))
    assert output.error is None
    assert runtime.client.calls == 2
    assert_public_choices_only(runtime)


@pytest.mark.parametrize(
    "action", ["re_retrieve", "reground", "decompose", "repair_claims", "correct_premise", "rescope"]
)
def test_repair_entrypoint_binds_public_options(action):
    runtime = make_runtime()
    outcome = apply_action(
        action,
        question="What do plants use to make sugar?",
        passages=[dict(PASSAGE)],
        draft={"short_answer": "Sunlight", "explanation": []},
        runtime=runtime,
        pipeline_input=make_input(),
    )
    assert outcome.changed
    assert_public_choices_only(runtime)


def test_counterfactual_draft_and_repairs_bind_public_options():
    runtime = make_runtime()
    result = collect_counterfactual(
        make_input(),
        runtime,
        lambda *args: {"independent": True, "correct": True, "harmful": False},
    )
    assert result["triage_action"] == "accept"
    assert_public_choices_only(runtime)


def test_binding_preserves_duck_typed_runtime_and_missing_options_compatibility():
    runtime = SimpleNamespace(client=object(), provenance={})
    bound = runtime_for_input(SimpleNamespace(question="Q"), runtime)
    assert bound is not runtime
    assert bound.client is runtime.client
    assert bound.provenance is runtime.provenance
    assert bound.generation_options == ()
    assert not hasattr(runtime, "generation_options")


def test_generator_selection_normalization_precedes_support_checks_without_mutating_raw_completion():
    raw = Completion('{"short_answer":"B"}', {"short_answer": "B"}, 1, 1, -0.1, 1, "fixture")
    runtime = Runtime(
        client=SimpleNamespace(chat=lambda *args, **kwargs: raw), generation_options=tuple(CHOICES)
    )
    data, completion = generate(runtime, [{"role": "user", "content": "Question"}], {})
    assert data["short_answer"] == "Moonlight"
    assert completion is raw and raw.data["short_answer"] == "B"
    assert runtime.provenance["answer_option_selections"] == [
        {"raw_selection": "B", "option_text": "Moonlight"}
    ]


def test_choice_formatter_copies_messages_and_no_choice_prompts_remain_unchanged():
    messages = [{"role": "user", "content": "Question"}]
    bound = with_answer_options(messages, CHOICES)
    assert bound is not messages and bound[0] is not messages[0]
    assert messages[0]["content"] == "Question"
    assert with_answer_options(messages, None) is messages
    assert json.dumps({"label": "A", "text": "Sunlight"}) in bound[0]["content"]


@pytest.mark.parametrize("options", [[""], [None], "Sunlight", ["x"] * 27, ["x" * 2049]])
def test_oversized_or_malformed_choices_are_rejected_not_silently_clipped(options):
    with pytest.raises(ValueError):
        answer_options(options)


@pytest.mark.parametrize("prediction", ["A", "(A)", "A.", "A)", "option A", "Answer: a", "Sunlight"])
def test_strict_evaluator_resolves_entire_public_mcq_selections(prediction):
    from pipeline_adapter.evaluation import evaluate_correctness

    item = SimpleNamespace(gold_answer="Sunlight", gold_option="A", options=CHOICES, is_answerable=True)
    assert evaluate_correctness(prediction, item, strict=True) == (True, "rule", "normalized-exact")


@pytest.mark.parametrize("prediction", ["A tree", "A because I think so", "AB", "Z", "I choose A"])
def test_option_mapping_does_not_guess_from_initial_letters_or_invalid_labels(prediction):
    from pipeline_adapter.evaluation import _mcq_prediction_text

    assert _mcq_prediction_text(prediction, CHOICES) == prediction


def test_legacy_option_objects_resolve_text_without_using_object_gold_hints():
    from pipeline_adapter.evaluation import evaluate_correctness

    item = SimpleNamespace(
        gold_answer="",
        gold_option="B",
        is_answerable=True,
        options=[{"text": "Moonlight", "correct": True}, {"text": "Sunlight", "correct": False}],
    )
    assert evaluate_correctness("B", item, strict=True) == (True, "rule", "normalized-exact")


def test_multi_character_gold_option_cannot_accidentally_select_its_first_letter():
    from pipeline_adapter.evaluation import evaluate_correctness

    item = SimpleNamespace(gold_answer="Sunlight", gold_option="Banana", options=CHOICES, is_answerable=True)
    assert evaluate_correctness("Sunlight", item, strict=True) == (True, "rule", "normalized-exact")
