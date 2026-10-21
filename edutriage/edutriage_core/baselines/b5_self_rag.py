"""B5 - Self-RAG.

Reflection-token style critique: the same 3B model reflects on every retrieved
passage - is it relevant, does it support the answer, is the answer useful -
and the answer is drafted again when the reflection says the evidence is not
good enough (proposal Table 4).

The official Self-RAG checkpoint is a 7B model; proposal section 7.1 runs it
on a 300-question subset as a reference point.  That is a Phase 9 experiment,
so this build uses the reflection protocol with the project's own generator.
"""

from __future__ import annotations

import time

from edutriage_core.contract.schemas import PipelineInput, PipelineOutput, TraceSink, null_sink
from edutriage_core.generation import prompts
from edutriage_core.generation.schemas import DRAFT_SCHEMA, REFLECTION_SCHEMA

from ..pipeline.common import Runtime, emit, generate, output_from_draft, runtime_for_input
from .common import single_pass

REFLECTED_CHUNKS = 3


def run_b5_self_rag(
    pipeline_input: PipelineInput,
    trace_sink: TraceSink = null_sink,
    fast: bool = False,
    runtime: Runtime | None = None,
) -> PipelineOutput:
    """Draft, reflect on the passages, and re-draft when the reflection is negative."""
    runtime = runtime_for_input(pipeline_input, runtime)
    output, passages, counter = single_pass(
        pipeline_input,
        trace_sink,
        runtime,
        use_retrieval=True,
        bm25_weight=0.5,
        dense_weight=0.5,
        note="Self-RAG: hybrid retrieval, single draft.",
    )
    draft = {"short_answer": output.short_answer, "explanation": []}
    for sentence in output.explanation:
        draft["explanation"].append(
            {
                "text": sentence.text,
                "citations": [
                    {"chunk_id": citation.chunk_id, "support_score": citation.support_score}
                    for citation in sentence.citations
                ],
            }
        )

    order = 3
    useful = True
    for passage in passages[:REFLECTED_CHUNKS]:
        started = time.perf_counter()
        data, completion = generate(
            runtime,
            prompts.build_reflection_messages(pipeline_input.question, passage, draft),
            REFLECTION_SCHEMA,
        )
        counter.record(completion)
        order += 1
        emit(
            trace_sink,
            pipeline_input.run_id,
            order,
            "verify",
            f"Reflected on chunk {passage['chunk_id']}.",
            int((time.perf_counter() - started) * 1000),
            signals={
                "relevant": 1.0 if data.get("relevant") else 0.0,
                "support": 1.0 if data.get("support") else 0.0,
                "useful": 1.0 if data.get("useful") else 0.0,
            },
            payload={"reason": (data.get("reason") or "")[:200]},
        )
        if not (data.get("relevant") and data.get("support") and data.get("useful")):
            useful = False

    if not useful:
        started = time.perf_counter()
        data, completion = generate(
            runtime,
            prompts.build_draft_messages(pipeline_input.question, passages),
            DRAFT_SCHEMA,
        )
        counter.record(completion)
        order += 1
        emit(
            trace_sink,
            pipeline_input.run_id,
            order,
            "action",
            "Re-drafted the answer after the reflection tokens.",
            int((time.perf_counter() - started) * 1000),
            action="redraft",
        )
        draft = data

    order += 1
    emit(trace_sink, pipeline_input.run_id, order, "output", "Response assembled.", 5)
    return output_from_draft(
        draft,
        passages=passages,
        reliability=1.0,
        lambda_hat=0.0,
        cost=counter.cost(),
    )


__all__ = ["run_b5_self_rag"]
