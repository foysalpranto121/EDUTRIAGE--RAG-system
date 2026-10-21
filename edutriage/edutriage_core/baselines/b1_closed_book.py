"""B1 - Closed-book.

The generator answers from its parameters, with no retrieval at all.  This
isolates parametric knowledge and training-data contamination (proposal
Table 4).
"""

from __future__ import annotations

from edutriage_core.contract.schemas import PipelineInput, PipelineOutput, TraceSink, null_sink

from ..pipeline.common import Runtime, runtime_for_input
from .common import single_pass


def run_b1_closed_book(
    pipeline_input: PipelineInput,
    trace_sink: TraceSink = null_sink,
    fast: bool = False,
    runtime: Runtime | None = None,
) -> PipelineOutput:
    """Answer without retrieving anything."""
    runtime = runtime_for_input(pipeline_input, runtime)
    output, _, _ = single_pass(
        pipeline_input,
        trace_sink,
        runtime,
        use_retrieval=False,
        note="Closed-book: no retrieval.",
    )
    return output


__all__ = ["run_b1_closed_book"]
