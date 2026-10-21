"""
Building blocks shared by the baselines.

The baselines differ in their control logic, not in how they call the
generator.  These helpers keep that part in one place.
"""

from __future__ import annotations

import time
from typing import Any

from edutriage_core.contract.schemas import (
    CostOut,
    PipelineInput,
    PipelineOutput,
    TraceSink,
)
from edutriage_core.generation import prompts
from edutriage_core.generation.schemas import DRAFT_SCHEMA

from ..pipeline.common import Runtime, emit, generate, output_from_draft, retrieve, runtime_for_input


class CallCounter:
    """Counts the generator calls and the tokens they cost."""

    def __init__(self) -> None:
        self.calls = 0
        self.tokens_in = 0
        self.tokens_out = 0
        self.confidences: list[float] = []

    def record(self, completion: Any) -> None:
        self.calls += 1
        self.tokens_in += completion.tokens_in
        self.tokens_out += completion.tokens_out
        if completion.mean_logprob is not None:
            self.confidences.append(completion.mean_logprob)

    @property
    def mean_confidence(self) -> float | None:
        if not self.confidences:
            return None
        return sum(self.confidences) / len(self.confidences)

    def cost(self) -> CostOut:
        return CostOut(
            llm_calls=self.calls,
            tokens_in=self.tokens_in,
            tokens_out=self.tokens_out,
            latency_ms=0,
            peak_vram_mb=0,
        )


def retrieve_stage(
    sink: TraceSink,
    run_id: str,
    order: int,
    passages: list[dict],
    *,
    note: str = "",
) -> None:
    """The retrieve trace step every baseline shares."""
    top = passages[0]["score"] if passages else 0.0
    emit(
        sink,
        run_id,
        order,
        "retrieve",
        note
        or (
            f"Retrieved {len(passages)} chunks (top score {top:.2f})." if passages else "Retrieved 0 chunks."
        ),
        10,
        signals={
            "top_rerank_score": round(top, 3),
            "top_bm25_score": round(passages[0]["bm25"], 3) if passages else 0.0,
            "n_chunks": len(passages),
        },
        payload={"chunk_ids": [passage["chunk_id"] for passage in passages]},
    )


def single_pass(
    pipeline_input: PipelineInput,
    trace_sink: TraceSink,
    runtime: Runtime,
    *,
    use_retrieval: bool = True,
    bm25_weight: float = 0.5,
    dense_weight: float = 0.5,
    rerank: bool = True,
    top_k: int | None = None,
    note: str = "",
    reliability: float = 1.0,
) -> tuple[PipelineOutput, list[dict], CallCounter]:
    """Retrieve (optionally), draft once and answer.

    This is the shape of B1, B2 and B3, and it is the first draft that the
    more elaborate baselines start from.
    """
    runtime = runtime_for_input(pipeline_input, runtime)
    counter = CallCounter()
    question = pipeline_input.question
    run_id = pipeline_input.run_id

    started = time.perf_counter()
    passages = (
        retrieve(
            pipeline_input,
            runtime,
            top_k=top_k,
            bm25_weight=bm25_weight,
            dense_weight=dense_weight,
            rerank=rerank,
        )
        if use_retrieval
        else []
    )
    retrieve_stage(trace_sink, run_id, 1, passages, note=note)

    started = time.perf_counter()
    data, completion = generate(runtime, prompts.build_draft_messages(question, passages), DRAFT_SCHEMA)
    counter.record(completion)
    emit(
        trace_sink,
        run_id,
        2,
        "draft",
        "Drafted the answer.",
        int((time.perf_counter() - started) * 1000),
        signals={
            "draft_tokens": len((data.get("short_answer") or "").split()),
            "n_citations": sum(len(s.get("citations") or []) for s in data.get("explanation") or []),
        },
        payload={"draft": (data.get("short_answer") or "")[:280]},
    )

    emit(trace_sink, run_id, 3, "output", "Response assembled.", 5)
    output = output_from_draft(
        data,
        passages=passages,
        reliability=reliability,
        lambda_hat=0.0,
        cost=counter.cost(),
    )
    return output, passages, counter


__all__ = ["CallCounter", "retrieve_stage", "single_pass"]
