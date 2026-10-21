"""B6 - CRAG, corpus-only.

CRAG evaluates the retrieved documents and then acts: *correct* (answer),
*ambiguous* (refine the query and try again) or *incorrect* (the retrieval
failed).  CRAG's third action is a web search; in a classroom that would
import unvetted sources, so the corpus-only variant re-retrieves from the
textbook instead (proposal Table 4).

The evaluation is the same 3B model that wrote the answer, prompted to judge
the retrieved passages - CRAG's retrieval evaluator is a separate model, and
using the project's own generator keeps the comparison on one GPU.
"""

from __future__ import annotations

import time

from edutriage_core.contract.schemas import PipelineInput, PipelineOutput, TraceSink, null_sink
from edutriage_core.generation import prompts
from edutriage_core.generation.schemas import DRAFT_SCHEMA, SELF_CRITIQUE_SCHEMA

from ..pipeline.common import (
    Runtime,
    deferral_output,
    emit,
    generate,
    output_from_draft,
    retrieve,
    runtime_for_input,
)
from .common import CallCounter, retrieve_stage

MAX_EVALUATIONS = 2


def run_b6_crag(
    pipeline_input: PipelineInput,
    trace_sink: TraceSink = null_sink,
    fast: bool = False,
    runtime: Runtime | None = None,
) -> PipelineOutput:
    """Evaluate the retrieval, refine it when it is ambiguous, then answer."""
    runtime = runtime_for_input(pipeline_input, runtime)
    counter = CallCounter()
    question = pipeline_input.question

    passages = retrieve(pipeline_input, runtime, bm25_weight=0.5, dense_weight=0.5)
    retrieve_stage(trace_sink, pipeline_input.run_id, 1, passages, note="CRAG: first retrieval.")

    order = 1
    verdict = "ambiguous"
    for evaluation in range(1, MAX_EVALUATIONS + 1):
        started = time.perf_counter()
        data, completion = generate(
            runtime,
            prompts.build_self_critique_messages(question, passages, {"short_answer": "", "explanation": []}),
            SELF_CRITIQUE_SCHEMA,
        )
        counter.record(completion)
        order += 1
        verdict = "correct" if data.get("is_correct") else "ambiguous"
        emit(
            trace_sink,
            pipeline_input.run_id,
            order,
            "verify",
            f"Retrieval evaluator: {verdict}.",
            int((time.perf_counter() - started) * 1000),
            signals={"retrieval_verdict": 1.0 if verdict == "correct" else 0.0},
            payload={"critique": (data.get("critique") or "")[:280]},
        )
        if verdict == "correct" or evaluation == MAX_EVALUATIONS:
            break
        # Ambiguous: refine the query and retrieve again, corpus-only.
        refined = f"{question} {' '.join(passage['text'][:120] for passage in passages[:2])}"
        passages = retrieve(pipeline_input, runtime, query=refined)
        retrieve_stage(
            trace_sink,
            pipeline_input.run_id,
            order + 1,
            passages,
            note="CRAG: re-retrieved with a refined query.",
        )
        order += 1

    if verdict != "correct" and not passages:
        order += 1
        emit(trace_sink, pipeline_input.run_id, order, "output", "The corpus cannot answer this.", 5)
        return deferral_output(
            reason="out_of_syllabus",
            message="This topic is not covered in the chapters you have studied so far.",
            nearest_lesson_id=None,
            reliability=0.1,
            lambda_hat=0.0,
            cost=counter.cost(),
            failure_type="out_of_syllabus",
        )

    started = time.perf_counter()
    draft, completion = generate(runtime, prompts.build_draft_messages(question, passages), DRAFT_SCHEMA)
    counter.record(completion)
    order += 1
    emit(
        trace_sink,
        pipeline_input.run_id,
        order,
        "draft",
        "Drafted the answer.",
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


__all__ = ["run_b6_crag"]
