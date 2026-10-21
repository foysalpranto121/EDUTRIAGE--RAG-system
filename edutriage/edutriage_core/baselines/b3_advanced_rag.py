"""B3 - Advanced RAG.

Gated hybrid retrieval (BM25 + dense, fused and reranked) and a single pass,
with no verification and no correction.  This is the strongest non-agentic
pipeline, and it is exactly EduTriage's first draft, so the shared-draft cache
of the proposal (section 8.3) can reuse one generator call for both.
"""

from __future__ import annotations

from edutriage_core.contract.schemas import PipelineInput, PipelineOutput, TraceSink, null_sink

from ..pipeline.common import Runtime, runtime_for_input
from .common import single_pass


def run_b3_advanced_rag(
    pipeline_input: PipelineInput,
    trace_sink: TraceSink = null_sink,
    fast: bool = False,
    runtime: Runtime | None = None,
) -> PipelineOutput:
    """Retrieve with the full stack, then answer once."""
    runtime = runtime_for_input(pipeline_input, runtime)
    output, _, _ = single_pass(
        pipeline_input,
        trace_sink,
        runtime,
        use_retrieval=True,
        bm25_weight=0.5,
        dense_weight=0.5,
        rerank=True,
        note="Advanced RAG: gated hybrid retrieval and reranking, single pass.",
    )
    return output


__all__ = ["run_b3_advanced_rag"]
