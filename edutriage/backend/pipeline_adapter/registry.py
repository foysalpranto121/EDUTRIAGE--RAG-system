"""
System registry: maps a system key to a callable that runs the pipeline.

Each registered callable must accept (PipelineInput, trace_sink, fast=False)
and return PipelineOutput.

Only "mock" is registered here.  Real pipelines and baselines are added in Phase 8.
"""

from __future__ import annotations

from collections.abc import Callable

from edutriage_core.contract.schemas import PipelineInput, PipelineOutput, TraceSink

PipelineCallable = Callable[[PipelineInput, TraceSink, bool], PipelineOutput]

_registry: dict[str, PipelineCallable] = {}


def register(key: str, fn: PipelineCallable) -> None:
    _registry[key] = fn


def get(key: str) -> PipelineCallable:
    if key not in _registry:
        raise KeyError(f"No pipeline registered for system key '{key}'.")
    return _registry[key]


def keys() -> list[str]:
    return list(_registry.keys())


# ---------------------------------------------------------------------------
# Register the mock pipeline on import
# ---------------------------------------------------------------------------

from edutriage_core.mock.pipeline import run_mock_pipeline  # noqa: E402

register("mock", run_mock_pipeline)
