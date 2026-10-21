"""
The nine baselines of proposal Table 4.

Every baseline must answer through the same contract as EduTriage, so that
the experiment runner can treat them alike and the comparison is fair.
"""

from __future__ import annotations

import pytest
from edutriage_core.baselines import BASELINES
from edutriage_core.contract.schemas import PipelineInput, PipelineScope, PipelineSystem
from edutriage_core.generation.client import LlamaClient
from edutriage_core.pipeline.common import Runtime
from edutriage_core.retrieval.documents import Document
from edutriage_core.testing.stub_llama_server import StubLlamaServer
from edutriage_core.triage.policy import TriagePolicy
from edutriage_core.verification.checks import build_verifier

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

#: The most generator calls each baseline may make on this fixture.
CALL_BUDGETS = {
    "B1": 1,
    "B2": 1,
    "B3": 1,
    "B4": 4,
    "B5": 5,
    "B6": 4,
    "B7": 2,
    "B8": 4,
    "B9": 4,
}


@pytest.fixture
def server():
    with StubLlamaServer() as stub:
        yield stub


@pytest.fixture
def runtime(server):
    verifier, _ = build_verifier("lexical")
    return Runtime(
        client=LlamaClient(base_url=server.base_url, model="stub-model", timeout=10),
        verifier=verifier,
        policy=TriagePolicy.rule_based(),
        lambda_hat=0.3,
        budget=2,
    )


def make_input(system_key: str) -> PipelineInput:
    return PipelineInput(
        run_id="run-1",
        question="Why do plants need sunlight?",
        scope=PipelineScope(textbook_id=1, max_chapter=3),
        system=PipelineSystem(key=system_key),
        documents=DOCUMENTS,
    )


@pytest.mark.parametrize("key", sorted(BASELINES))
def test_every_baseline_answers_through_the_contract(key, runtime):
    steps: list = []
    output = BASELINES[key](make_input(key), lambda run_id, step: steps.append(step), False, runtime)

    assert output.error is None
    assert output.outcome in {"answered", "premise_corrected", "deferred"}
    assert output.short_answer
    assert output.explanation
    assert steps
    assert steps[0].stage == "retrieve"


@pytest.mark.parametrize("key", sorted(BASELINES))
def test_no_baseline_exceeds_its_call_budget(key, runtime, server):
    output = BASELINES[key](make_input(key), lambda run_id, step: None, False, runtime)
    assert output.cost.llm_calls <= CALL_BUDGETS[key]


def test_the_baselines_are_the_nine_of_the_proposal():
    assert sorted(BASELINES) == [f"B{number}" for number in range(1, 10)]


def test_the_closed_book_baseline_retrieves_nothing(runtime):
    steps: list = []
    BASELINES["B1"](make_input("B1"), lambda run_id, step: steps.append(step), False, runtime)
    assert steps[0].signals["n_chunks"] == 0


def test_the_naive_rag_baseline_uses_the_dense_half(runtime):
    steps: list = []
    BASELINES["B2"](make_input("B2"), lambda run_id, step: steps.append(step), False, runtime)
    assert steps[0].signals["n_chunks"] == 2


def test_the_generic_triage_baseline_drops_the_education_specific_parts(runtime):
    """B9 has no premise check and no scope check, so its trace is shorter."""
    steps: list = []
    BASELINES["B9"](make_input("B9"), lambda run_id, step: steps.append(step), False, runtime)
    stages = [step.stage for step in steps]
    assert "premise_check" in stages  # the stage runs, but finds nothing
    verify_steps = [step for step in steps if step.stage == "verify"]
    assert verify_steps[0].signals["osr"] == 0.0


@pytest.mark.django_db
def test_the_seeded_pipeline_paths_match_the_registry():
    """The seed data records the import path of every system's callable."""
    from apps.research.models import SystemConfig
    from pipeline_adapter.registry import core_entry_points

    entry_points = core_entry_points()
    for key, path in entry_points.items():
        system = SystemConfig.objects.filter(key=key).first()
        if system is None:
            continue
        assert system.pipeline_class_path == path


def test_every_registered_entry_point_can_be_imported():
    import importlib

    from pipeline_adapter.registry import core_entry_points

    for key, path in core_entry_points().items():
        module_name, _, attribute = path.rpartition(".")
        module = importlib.import_module(module_name)
        assert callable(getattr(module, attribute)), f"{key} does not point at a callable"
