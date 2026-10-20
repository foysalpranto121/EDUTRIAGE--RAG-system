"""
System registry: maps a system key to a callable that runs the pipeline.

Each registered callable accepts ``(PipelineInput, trace_sink, fast=False)``
and returns a ``PipelineOutput``.  The real pipelines need a
:class:`~edutriage_core.pipeline.common.Runtime` as well, so the entries
below are thin wrappers that build one from the Django configuration before
calling the core.

``PIPELINE_MODE`` decides what is available:

* ``mock``  - only the scripted mock.  The default, so the app always starts.
* ``real``  - the mock plus EduTriage and the nine baselines, all served by
  the local llama-server.
"""

from __future__ import annotations

import logging
from collections.abc import Callable

from django.conf import settings

from edutriage_core.contract.schemas import PipelineInput, PipelineOutput, TraceSink

logger = logging.getLogger(__name__)

PipelineCallable = Callable[[PipelineInput, TraceSink, bool], PipelineOutput]

_registry: dict[str, PipelineCallable] = {}

#: The core callables, keyed by system key.  The seeded ``pipeline_class_path``
#: records the same import paths, and the contract test checks that they agree.
_CORE_ENTRY_POINTS: dict[str, str] = {
    "mock": "edutriage_core.mock.pipeline.run_mock_pipeline",
    "edutriage": "edutriage_core.pipeline.edu.run_edu_pipeline",
    "B1": "edutriage_core.baselines.b1_closed_book.run_b1_closed_book",
    "B2": "edutriage_core.baselines.b2_naive_rag.run_b2_naive_rag",
    "B3": "edutriage_core.baselines.b3_advanced_rag.run_b3_advanced_rag",
    "B4": "edutriage_core.baselines.b4_self_refine.run_b4_self_refine",
    "B5": "edutriage_core.baselines.b5_self_rag.run_b5_self_rag",
    "B6": "edutriage_core.baselines.b6_crag.run_b6_crag",
    "B7": "edutriage_core.baselines.b7_adaptive_rag.run_b7_adaptive_rag",
    "B8": "edutriage_core.baselines.b8_main_rag.run_b8_main_rag",
    "B9": "edutriage_core.baselines.b9_generic_triage.run_b9_generic_triage",
}


def register(key: str, fn: PipelineCallable) -> None:
    _registry[key] = fn


def get(key: str) -> PipelineCallable:
    """The callable for a system key.

    Raises ``KeyError`` when the key is unknown or when the current
    ``PIPELINE_MODE`` does not serve it.
    """
    if key == "mock":
        return _registry["mock"]
    if str(getattr(settings, "PIPELINE_MODE", "mock")) != "real":
        raise KeyError(
            f"The system '{key}' needs the real pipeline. Set PIPELINE_MODE=real "
            f"and start the llama-server to run it."
        )
    if key not in _registry:
        raise KeyError(f"No pipeline is registered for the system key '{key}'.")
    return _registry[key]


def keys() -> list[str]:
    """Every registered key, whether or not the current mode serves it."""
    return list(_registry.keys())


def available_keys() -> list[str]:
    """The keys the current ``PIPELINE_MODE`` serves."""
    if str(getattr(settings, "PIPELINE_MODE", "mock")) != "real":
        return ["mock"]
    return list(_registry.keys())


def core_entry_points() -> dict[str, str]:
    """The import path of every system's core callable."""
    return dict(_CORE_ENTRY_POINTS)


# ---------------------------------------------------------------------------
# The entries
# ---------------------------------------------------------------------------


def _make_entry(key: str, fn) -> PipelineCallable:
    """Wrap a core callable so it receives a runtime built from the settings."""

    def entry(pipeline_input: PipelineInput, trace_sink: TraceSink, fast: bool = False) -> PipelineOutput:
        from pipeline_adapter.runtime import build_runtime

        runtime = build_runtime(
            system_key=key,
            params=_params_for(key),
            textbook_id=getattr(pipeline_input.scope, "textbook_id", None),
        )
        return fn(pipeline_input, trace_sink, fast, runtime)

    entry.__name__ = f"run_{key.lower()}"
    return entry


def _params_for(key: str) -> dict:
    """The system configuration's parameters, when the row exists."""
    try:
        from apps.research.models import SystemConfig

        system = SystemConfig.objects.filter(key=key).first()
    except Exception:  # pragma: no cover - the table may not exist yet
        return {}
    if system is None:
        return {}
    return dict(system.params or {})


def _register_all() -> None:
    """Register the mock, EduTriage and the nine baselines."""
    from edutriage_core.baselines import BASELINES
    from edutriage_core.mock.pipeline import run_mock_pipeline
    from edutriage_core.pipeline.edu import run_edu_pipeline

    register("mock", run_mock_pipeline)
    register("edutriage", _make_entry("edutriage", run_edu_pipeline))
    for key, fn in BASELINES.items():
        register(key, _make_entry(key, fn))


_register_all()
