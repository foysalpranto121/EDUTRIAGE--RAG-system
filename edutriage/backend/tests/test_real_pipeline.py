"""
The real EduTriage control loop (proposal §5.3).

The loop is driven against the stub generator, so these tests check the
control logic, the trace and the generator-call budget without a GPU.
"""

from __future__ import annotations

import pytest
from edutriage_core.contract.schemas import PipelineInput, PipelineScope, PipelineSystem
from edutriage_core.generation.client import LlamaClient
from edutriage_core.pipeline.common import Runtime
from edutriage_core.pipeline.edu import run_edu_pipeline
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


def make_input(
    question: str = "Why do plants need sunlight?", system_key: str = "edutriage"
) -> PipelineInput:
    return PipelineInput(
        run_id="run-1",
        question=question,
        scope=PipelineScope(textbook_id=1, max_chapter=3),
        system=PipelineSystem(key=system_key, params={"budget": 2}),
        documents=DOCUMENTS,
    )


def collect_steps() -> tuple[list, callable]:
    steps: list = []

    def sink(run_id, step):
        steps.append(step)

    return steps, sink


def test_the_loop_emits_the_stages_in_order(runtime):
    steps, sink = collect_steps()
    output = run_edu_pipeline(make_input(), sink, runtime=runtime)

    stages = [step.stage for step in steps]
    assert stages[0] == "retrieve"
    assert "premise_check" in stages
    assert "draft" in stages
    assert "verify" in stages
    assert "triage" in stages
    assert stages[-2:] == ["gate", "output"]
    assert output.outcome in {"answered", "premise_corrected", "deferred"}


def test_the_generator_call_budget_is_respected(runtime, server):
    steps, sink = collect_steps()
    output = run_edu_pipeline(make_input(), sink, runtime=runtime)

    # 2 + B, with B = 2.
    assert output.cost.llm_calls <= 4
    assert server.call_count == output.cost.llm_calls


def test_the_answer_carries_real_citations(runtime):
    steps, sink = collect_steps()
    output = run_edu_pipeline(make_input(), sink, runtime=runtime)

    assert output.explanation
    chunk_ids = {citation.chunk_id for sentence in output.explanation for citation in sentence.citations}
    assert chunk_ids
    assert chunk_ids <= {document.chunk_id for document in DOCUMENTS}


def test_the_gate_releases_a_supported_answer(runtime):
    steps, sink = collect_steps()
    output = run_edu_pipeline(make_input(), sink, runtime=runtime)

    assert output.released is True
    assert output.reliability_score >= output.gate_threshold
    gate_steps = [step for step in steps if step.stage == "gate"]
    assert gate_steps
    assert gate_steps[0].decision.kind == "gate"
    assert gate_steps[0].decision.released is True
    assert gate_steps[0].signals["lambda_hat"] == pytest.approx(output.gate_threshold, abs=0.01)


def test_the_gate_blocks_an_unsupported_answer(runtime):
    """A high threshold means nothing is reliable enough, so the run defers."""
    runtime.lambda_hat = 0.99
    steps, sink = collect_steps()
    output = run_edu_pipeline(make_input(), sink, runtime=runtime)

    assert output.released is False
    assert output.outcome == "deferred"
    assert output.deferral is not None
    assert output.deferral.reason == "low_reliability"


def test_the_trace_carries_real_signals(runtime):
    steps, sink = collect_steps()
    run_edu_pipeline(make_input(), sink, runtime=runtime)

    retrieve_steps = [step for step in steps if step.stage == "retrieve"]
    assert retrieve_steps[0].signals["n_chunks"] == 2
    assert retrieve_steps[0].signals["top_rerank_score"] > 0
    assert retrieve_steps[0].payload["chunk_ids"]

    verify_steps = [step for step in steps if step.stage == "verify"]
    assert "answer_support" in verify_steps[0].signals
    assert "osr" in verify_steps[0].signals


def test_a_broken_generator_fails_the_run_cleanly():
    client = LlamaClient(base_url="http://127.0.0.1:1", model="stub-model", timeout=2)
    verifier, _ = build_verifier("lexical")
    runtime = Runtime(
        client=client,
        verifier=verifier,
        policy=TriagePolicy.rule_based(),
        lambda_hat=0.3,
    )
    steps, sink = collect_steps()
    output = run_edu_pipeline(make_input(), sink, runtime=runtime)

    assert output.released is False
    assert output.error is not None
    assert output.error["code"] == "llm_unavailable"


def test_a_shorter_budget_costs_fewer_calls(runtime, server):
    """B = 0 leaves no room for a repair round."""
    first_call_count = server.call_count
    steps, sink = collect_steps()
    run_edu_pipeline(make_input(), sink, runtime=runtime)
    with_repairs = server.call_count - first_call_count

    runtime.budget = 0
    second_call_count = server.call_count
    steps, sink = collect_steps()
    output = run_edu_pipeline(make_input(), sink, runtime=runtime)
    without_repairs = server.call_count - second_call_count

    assert without_repairs <= 2
    assert without_repairs < with_repairs
    assert output.cost.llm_calls == without_repairs
