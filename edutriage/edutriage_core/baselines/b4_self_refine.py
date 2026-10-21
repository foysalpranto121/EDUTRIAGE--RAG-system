"""B4 - Self-Refine + RAG.

Three rounds of self-feedback: the 3B model critiques its own answer and
revises it, with no external verifier (proposal Table 4).  This is the
intrinsic self-correction arm of RQ2 - the experiment that shows why an
external verifier is needed.
"""

from __future__ import annotations

import time

from edutriage_core.contract.schemas import PipelineInput, PipelineOutput, TraceSink, null_sink
from edutriage_core.generation import prompts
from edutriage_core.generation.schemas import SELF_CRITIQUE_SCHEMA

from ..pipeline.common import Runtime, emit, generate, runtime_for_input
from .common import single_pass

ROUNDS = 3


def run_b4_self_refine(
    pipeline_input: PipelineInput,
    trace_sink: TraceSink = null_sink,
    fast: bool = False,
    runtime: Runtime | None = None,
) -> PipelineOutput:
    """Answer, then let the model critique and revise its own answer three times."""
    runtime = runtime_for_input(pipeline_input, runtime)
    output, passages, counter = single_pass(
        pipeline_input,
        trace_sink,
        runtime,
        use_retrieval=True,
        bm25_weight=0.5,
        dense_weight=0.5,
        note="Self-Refine + RAG: hybrid retrieval, single draft.",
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

    for round_ in range(1, ROUNDS + 1):
        started = time.perf_counter()
        data, completion = generate(
            runtime,
            prompts.build_self_critique_messages(pipeline_input.question, passages, draft),
            SELF_CRITIQUE_SCHEMA,
        )
        counter.record(completion)
        emit(
            trace_sink,
            pipeline_input.run_id,
            3 + round_,
            "action",
            (
                f"Self-critique round {round_}: the model judged its own answer "
                f"{'correct' if data.get('is_correct') else 'wrong'}."
            ),
            int((time.perf_counter() - started) * 1000),
            round_=round_,
            action="self_refine",
            signals={"is_correct": 1.0 if data.get("is_correct") else 0.0},
            payload={"critique": (data.get("critique") or "")[:280]},
        )
        if data.get("is_correct"):
            break
        revised = (data.get("revised_short_answer") or "").strip()
        if revised:
            draft["short_answer"] = revised

    emit(trace_sink, pipeline_input.run_id, 4 + ROUNDS, "output", "Response assembled.", 5)
    from ..pipeline.common import output_from_draft

    final = output_from_draft(
        draft,
        passages=passages,
        reliability=1.0,
        lambda_hat=0.0,
        cost=counter.cost(),
    )
    return final


__all__ = ["run_b4_self_refine"]
