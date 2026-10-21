"""B8 - MAIN-RAG.

Training-free multi-agent document filtering: a main agent sends each
retrieved document to its own sub-agent, which extracts the part of that
document that is relevant to the question, and the main agent then synthesises
the answer from the extractions (proposal Table 4).

This build uses the same 3B model for the sub-agents and for the synthesis,
because the proposal's 8 GB machine has room for one generator.
"""

from __future__ import annotations

import time

from edutriage_core.contract.schemas import PipelineInput, PipelineOutput, TraceSink, null_sink
from edutriage_core.generation import prompts
from edutriage_core.generation.schemas import DRAFT_SCHEMA

from ..pipeline.common import Runtime, emit, generate, output_from_draft, retrieve, runtime_for_input
from .common import CallCounter, retrieve_stage

FILTERED_CHUNKS = 3


def run_b8_main_rag(
    pipeline_input: PipelineInput,
    trace_sink: TraceSink = null_sink,
    fast: bool = False,
    runtime: Runtime | None = None,
) -> PipelineOutput:
    """Let one sub-agent read each document, then synthesise."""
    runtime = runtime_for_input(pipeline_input, runtime)
    counter = CallCounter()
    question = pipeline_input.question

    passages = retrieve(pipeline_input, runtime, top_k=FILTERED_CHUNKS)
    retrieve_stage(trace_sink, pipeline_input.run_id, 1, passages, note="MAIN-RAG: retrieved for filtering.")

    order = 1
    for passage in passages:
        started = time.perf_counter()
        messages = [
            {
                "role": "system",
                "content": (
                    "You filter a textbook passage for a student. You return only the "
                    "sentences of the passage that are relevant to the question, and nothing else."
                ),
            },
            {
                "role": "user",
                "content": (
                    f"Question: {question}\n\n"
                    f"Passage: {passage['text']}\n\n"
                    "Return the relevant sentences of the passage, or an empty string."
                ),
            },
        ]
        data, completion = generate(runtime, messages, DRAFT_SCHEMA)
        counter.record(completion)
        order += 1
        emit(
            trace_sink,
            pipeline_input.run_id,
            order,
            "action",
            f"Filtered chunk {passage['chunk_id']} with a document sub-agent.",
            int((time.perf_counter() - started) * 1000),
            action="filter",
        )
        filtered = (data.get("short_answer") or "").strip()
        if filtered:
            passage["text"] = filtered

    started = time.perf_counter()
    draft, completion = generate(runtime, prompts.build_draft_messages(question, passages), DRAFT_SCHEMA)
    counter.record(completion)
    order += 1
    emit(
        trace_sink,
        pipeline_input.run_id,
        order,
        "draft",
        "Main agent synthesised the answer from the filtered documents.",
        int((time.perf_counter() - started) * 1000),
        payload={"draft": (draft.get("short_answer") or "")[:280]},
    )
    order += 1
    emit(trace_sink, pipeline_input.run_id, order, "output", "Response assembled.", 5)
    return output_from_draft(
        draft,
        passages=passages,
        reliability=1.0,
        lambda_hat=0.0,
        cost=counter.cost(),
    )


__all__ = ["run_b8_main_rag"]
