"""B9 - Generic triage.

EduTriage without the three education-specific types and actions (proposal
Table 4): no false-premise check, no scope check, and no ``correct_premise``
or ``rescope`` action.  This is the key test of RQ1 - the novelty claim is
that the *pedagogy-aware* taxonomy beats a generic self-correction loop.

The baseline reuses the real control loop with the generic variant, so the
two systems differ in the method and not in the code that runs them.
"""

from __future__ import annotations

from edutriage_core.contract.schemas import PipelineInput, PipelineOutput, TraceSink, null_sink

from ..pipeline.common import GENERIC_VARIANT, Runtime
from ..pipeline.edu import run_edu_pipeline


def run_b9_generic_triage(
    pipeline_input: PipelineInput,
    trace_sink: TraceSink = null_sink,
    fast: bool = False,
    runtime: Runtime | None = None,
) -> PipelineOutput:
    """Run the control loop without the education-specific parts."""
    return run_edu_pipeline(
        pipeline_input,
        trace_sink,
        fast=fast,
        runtime=runtime,
        variant=GENERIC_VARIANT,
    )


__all__ = ["run_b9_generic_triage"]
