"""B2 - Naive RAG (Lewis et al.).

Dense top-5 retrieval, single pass, no verification.  This isolates basic
grounding (proposal Table 4).

The dense half of this build is a hashing-trick lexical proxy rather than
real embeddings (decision P2 of the Phase 8 plan), so the retrieval is
``bm25_weight=0`` and ``dense_weight=1``.
"""

from __future__ import annotations

from edutriage_core.contract.schemas import PipelineInput, PipelineOutput, TraceSink, null_sink

from ..pipeline.common import Runtime, runtime_for_input
from .common import single_pass

TOP_K = 5


def run_b2_naive_rag(
    pipeline_input: PipelineInput,
    trace_sink: TraceSink = null_sink,
    fast: bool = False,
    runtime: Runtime | None = None,
) -> PipelineOutput:
    """Retrieve the top five chunks and answer once."""
    runtime = runtime_for_input(pipeline_input, runtime)
    output, _, _ = single_pass(
        pipeline_input,
        trace_sink,
        runtime,
        use_retrieval=True,
        bm25_weight=0.0,
        dense_weight=1.0,
        rerank=False,
        top_k=TOP_K,
        note="Naive RAG: dense top-5, single pass.",
    )
    return output


__all__ = ["run_b2_naive_rag"]
