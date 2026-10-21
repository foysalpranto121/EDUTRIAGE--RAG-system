"""
Pipeline contract – typed dataclasses for PipelineInput, PipelineOutput and TraceStep.

Every pipeline (mock, real EduTriage, baselines B1-B9) must:
  • Accept PipelineInput
  • Return PipelineOutput
  • Report progress by calling trace_sink(run_id, TraceStep)

All fields mirror the implementation plan §6 and the frontend types.ts.
No Django imports anywhere in this package.

Contract v1.3 adds ``PipelineInput.documents``: the retrievable text travels
with the input, so a pipeline can search without importing Django.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Literal

from edutriage_core.retrieval.documents import Document

# ---------------------------------------------------------------------------
# Shared constants (also used in serializers / migration choices)
# ---------------------------------------------------------------------------

CONTRACT_VERSION = "1.3"

STAGES = Literal["retrieve", "premise_check", "draft", "verify", "triage", "action", "gate", "output"]

ACTIONS = Literal[
    "re_retrieve",
    "reground",
    "decompose",
    "repair_claims",
    "correct_premise",
    "rescope",
    "defer",
]

FAILURE_TYPES = Literal[
    "retrieval_miss",
    "grounding_failure",
    "compositional_gap",
    "partial_hallucination",
    "false_premise",
    "scope_drift",
    "out_of_syllabus",
]

OUTCOMES = Literal["answered", "premise_corrected", "deferred"]

DEFERRAL_REASONS = Literal["out_of_syllabus", "low_reliability", "budget_exhausted"]

RUN_STATUSES = Literal["queued", "running", "succeeded", "failed", "cancelled"]


# ---------------------------------------------------------------------------
# Input
# ---------------------------------------------------------------------------


@dataclass
class PipelineScope:
    textbook_id: int
    max_chapter: int  # chapter.number of the last chapter the student has studied


@dataclass
class PipelineSystem:
    key: str  # "mock", "edutriage", "B1" … "B9", or an ablation key
    params: dict[str, Any] = field(default_factory=dict)


@dataclass
class PipelineInput:
    """Everything the pipeline needs.  run_id lets it write trace steps."""

    run_id: str  # UUID string of the PipelineRun
    question: str
    scope: PipelineScope
    system: PipelineSystem
    corpus_version_id: int | None = None
    options: list[str] | None = None  # public MCQ choices, never gold labels or correctness hints
    # Contract v1.3: the retrievable text travels with the input, so the pipeline
    # never imports Django.  The caller fills the learner's scope and the
    # held-out lessons are already excluded.
    documents: list[Document] = field(default_factory=list)
    seed: int = 42


# ---------------------------------------------------------------------------
# Output sub-objects
# ---------------------------------------------------------------------------


@dataclass
class CitationOut:
    chunk_id: int
    support_score: float
    label: str = ""  # e.g. "Chunk 1"


@dataclass
class ExplanationSentenceOut:
    text: str
    citations: list[CitationOut] = field(default_factory=list)


@dataclass
class PremiseOut:
    statement: str  # the false assumption detected in the question
    correction: str  # the textbook-correct fact
    citation: CitationOut | None = None


@dataclass
class DeferralOut:
    reason: str  # one of DEFERRAL_REASONS
    message: str  # human-readable explanation
    nearest_lesson_id: int | None = None


@dataclass
class CostOut:
    llm_calls: int = 0
    tokens_in: int = 0
    tokens_out: int = 0
    latency_ms: int = 0
    peak_vram_mb: int = 0
    stage_latency_ms: dict[str, int] = field(default_factory=dict)


# ---------------------------------------------------------------------------
# Output
# ---------------------------------------------------------------------------


@dataclass
class PipelineOutput:
    outcome: str  # one of OUTCOMES
    short_answer: str = ""
    explanation: list[ExplanationSentenceOut] = field(default_factory=list)
    premise: PremiseOut | None = None
    deferral: DeferralOut | None = None
    reliability_score: float = 1.0
    gate_threshold: float = 0.5
    released: bool = True
    failure_type: str | None = None  # one of FAILURE_TYPES or None
    cost: CostOut = field(default_factory=CostOut)
    error: dict[str, str] | None = None  # {"code": …, "message": …}
    provenance: dict[str, Any] = field(default_factory=dict)


# ---------------------------------------------------------------------------
# Trace
# ---------------------------------------------------------------------------


@dataclass
class TriageDecision:
    kind: str = "triage"
    chosen: str = "accept"  # "accept" | one of ACTIONS
    failure_type: str | None = None
    probabilities: dict[str, float] = field(default_factory=dict)


@dataclass
class GateDecision:
    kind: str = "gate"
    r: float = 1.0
    lambda_hat: float = 0.5
    alpha: float = 0.1
    released: bool = True


@dataclass
class TraceStep:
    """One stage in the pipeline run (plan §6.3)."""

    order: int
    stage: str  # one of STAGES
    round: int = 0
    action: str | None = None  # one of ACTIONS, only for "action" steps
    started_at: float = field(default_factory=time.time)  # Unix timestamp
    duration_ms: int = 0
    summary: str = ""
    signals: dict[str, Any] = field(default_factory=dict)
    decision: TriageDecision | GateDecision | None = None
    payload: dict[str, Any] | None = None


# ---------------------------------------------------------------------------
# Trace sink type
# ---------------------------------------------------------------------------

TraceSink = Callable[[str, TraceStep], None]
"""A callable that receives (run_id, step) and persists the trace step."""


def null_sink(run_id: str, step: TraceStep) -> None:  # noqa: ARG001
    """A no-op sink used during standalone testing of edutriage_core."""
    pass
