"""
Mock pipeline (plan §6.4).

Follows scripted scenarios to exercise every UI state:

  Trigger                                     Scenario                       ~Duration
  ──────────────────────────────────────────  ─────────────────────────────  ──────────
  Question contains "moon make its own light" Premise corrected, 1 repair     ~8 s
  Question contains a topic not in textbook   Deferred (out of syllabus)      ~5 s
  Question contains the word "fail"           Run fails with an error         ~2 s
  Anything else                               Answered; 50 % first-draft,
                                              50 % after one repair action   4–12 s

The mock sleeps to simulate real LLM latency.  Set FAST_MOCK=True when running
tests so that the same logic runs without sleeping.

This module has no Django imports.  The pipeline adapter imports it.
"""

from __future__ import annotations

import random
import time

from edutriage_core.contract.schemas import (
    CitationOut,
    CostOut,
    DeferralOut,
    ExplanationSentenceOut,
    GateDecision,
    PipelineInput,
    PipelineOutput,
    PremiseOut,
    TraceSink,
    TraceStep,
    TriageDecision,
    null_sink,
)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

SEED = 42


def _sleep(seconds: float, fast: bool) -> None:
    if not fast:
        time.sleep(seconds)


def _ts() -> float:
    return time.time()


def _step(
    sink: TraceSink,
    run_id: str,
    order: int,
    stage: str,
    summary: str,
    duration_ms: int,
    *,
    round_: int = 0,
    action: str | None = None,
    signals: dict | None = None,
    decision=None,
    payload: dict | None = None,
) -> None:
    step = TraceStep(
        order=order,
        stage=stage,
        round=round_,
        action=action,
        started_at=_ts(),
        duration_ms=duration_ms,
        summary=summary,
        signals=signals or {},
        decision=decision,
        payload=payload,
    )
    sink(run_id, step)


# ---------------------------------------------------------------------------
# Dummy chunks (used when no real DB chunks are available yet)
# ---------------------------------------------------------------------------

DUMMY_CHUNKS = [
    {"id": 1, "text": "The Moon orbits Earth and does not produce its own light; it reflects sunlight."},
    {"id": 2, "text": "Photosynthesis converts light energy into chemical energy stored in glucose."},
    {
        "id": 3,
        "text": "Newton's first law states that an object at rest stays at rest unless acted upon by a net force.",
    },
    {"id": 4, "text": "Water molecules consist of two hydrogen atoms covalently bonded to one oxygen atom."},
    {
        "id": 5,
        "text": "The mitochondria are the powerhouse of the cell, producing ATP through cellular respiration.",
    },
]


def _citation(chunk_id: int, score: float) -> CitationOut:
    return CitationOut(chunk_id=chunk_id, support_score=round(score, 3), label=f"Chunk {chunk_id}")


# ---------------------------------------------------------------------------
# Scenario helpers
# ---------------------------------------------------------------------------


def _scenario_answered(
    sink: TraceSink,
    run_id: str,
    question: str,
    rng: random.Random,
    fast: bool,
) -> PipelineOutput:
    """Standard answered path, optionally with one repair round."""
    need_repair = rng.random() < 0.5  # 50 % of standard questions need one repair

    # --- Stage 1: retrieve ---
    _sleep(0.8, fast)
    chunk_ids = rng.sample([c["id"] for c in DUMMY_CHUNKS], k=3)
    _step(
        sink,
        run_id,
        1,
        "retrieve",
        f"Retrieved {len(chunk_ids)} chunks (top score {rng.uniform(0.65, 0.92):.2f})",
        duration_ms=int(rng.uniform(400, 900)),
        signals={"top_rerank_score": round(rng.uniform(0.65, 0.92), 3), "n_chunks": len(chunk_ids)},
        payload={"chunk_ids": chunk_ids},
    )

    # --- Stage 2: premise_check ---
    _sleep(0.5, fast)
    _step(
        sink,
        run_id,
        2,
        "premise_check",
        "No false premise detected in the question.",
        duration_ms=int(rng.uniform(200, 400)),
        signals={"false_premise_prob": round(rng.uniform(0.01, 0.12), 3)},
    )

    # --- Stage 3: draft ---
    _sleep(1.2, fast)
    _step(
        sink,
        run_id,
        3,
        "draft",
        "First draft generated.",
        duration_ms=int(rng.uniform(800, 1500)),
        signals={"draft_tokens": rng.randint(60, 200)},
        payload={"draft": f"[Mock answer to: {question[:80]}]"},
    )

    # --- Stage 4: verify ---
    _sleep(0.6, fast)
    if need_repair:
        verify_score = round(rng.uniform(0.30, 0.54), 3)
        _step(
            sink,
            run_id,
            4,
            "verify",
            f"Claim support low ({verify_score}). Flagging for repair.",
            duration_ms=int(rng.uniform(400, 700)),
            signals={"claim_support": verify_score, "answer_support": round(rng.uniform(0.35, 0.55), 3)},
        )

        # --- Stage 5: triage ---
        _sleep(0.3, fast)
        failure_type = "grounding_failure"
        triage_decision = TriageDecision(
            kind="triage",
            chosen="reground",
            failure_type=failure_type,
            probabilities={
                "accept": round(rng.uniform(0.05, 0.15), 3),
                "reground": round(rng.uniform(0.55, 0.80), 3),
                "re_retrieve": round(rng.uniform(0.05, 0.15), 3),
                "defer": round(rng.uniform(0.02, 0.08), 3),
            },
        )
        _step(
            sink,
            run_id,
            5,
            "triage",
            f"Triage: {failure_type} → action: reground (round 1)",
            duration_ms=int(rng.uniform(150, 300)),
            decision=triage_decision,
        )

        # --- Stage 6: action (repair round 1) ---
        _sleep(1.0, fast)
        _step(
            sink,
            run_id,
            6,
            "action",
            "Regrounding: re-aligning answer to retrieved evidence.",
            duration_ms=int(rng.uniform(600, 1200)),
            action="reground",
            round_=1,
            payload={"repaired_draft": f"[Repaired answer to: {question[:80]}]"},
        )

        # --- Stage 7: verify round 2 ---
        _sleep(0.5, fast)
        verify_score2 = round(rng.uniform(0.72, 0.91), 3)
        _step(
            sink,
            run_id,
            7,
            "verify",
            f"Claim support after repair: {verify_score2}. Accepted.",
            duration_ms=int(rng.uniform(400, 700)),
            round_=1,
            signals={"claim_support": verify_score2, "answer_support": round(rng.uniform(0.70, 0.90), 3)},
        )

        order_next = 8
    else:
        verify_score = round(rng.uniform(0.72, 0.95), 3)
        _step(
            sink,
            run_id,
            4,
            "verify",
            f"Claim support: {verify_score}. First draft accepted.",
            duration_ms=int(rng.uniform(400, 700)),
            signals={"claim_support": verify_score, "answer_support": round(rng.uniform(0.72, 0.95), 3)},
        )
        order_next = 5

    # --- Gate stage ---
    _sleep(0.2, fast)
    r = round(rng.uniform(0.72, 0.95), 3)
    lambda_hat = 0.50
    gate_decision = GateDecision(kind="gate", r=r, lambda_hat=lambda_hat, alpha=0.10, released=True)
    _step(
        sink,
        run_id,
        order_next,
        "gate",
        f"Gate passed (r={r} ≥ λ̂={lambda_hat}). Answer released.",
        duration_ms=int(rng.uniform(50, 150)),
        signals={"r": r, "lambda_hat": lambda_hat},
        decision=gate_decision,
    )
    order_next += 1

    # --- Output stage ---
    _step(sink, run_id, order_next, "output", "Response assembled.", duration_ms=20)

    chunk_a, chunk_b = chunk_ids[0], chunk_ids[1]
    return PipelineOutput(
        outcome="answered",
        short_answer=f"This is a mock answer to your question about {question.split()[0] if question else 'the topic'}.",
        explanation=[
            ExplanationSentenceOut(
                text="According to the textbook, this topic is explained in the retrieved passages.",
                citations=[_citation(chunk_a, rng.uniform(0.80, 0.95))],
            ),
            ExplanationSentenceOut(
                text="Further details can be found in the supporting evidence below.",
                citations=[_citation(chunk_b, rng.uniform(0.70, 0.88))],
            ),
        ],
        reliability_score=r,
        gate_threshold=lambda_hat,
        released=True,
        failure_type="grounding_failure" if need_repair else None,
        cost=CostOut(llm_calls=3 if need_repair else 2, tokens_in=512, tokens_out=128),
    )


def _scenario_premise_corrected(
    sink: TraceSink,
    run_id: str,
    question: str,
    rng: random.Random,
    fast: bool,
) -> PipelineOutput:
    """Premise-corrected outcome (misconception detected)."""
    _sleep(0.7, fast)
    _step(
        sink,
        run_id,
        1,
        "retrieve",
        "Retrieved 4 chunks (top score 0.88).",
        duration_ms=560,
        signals={"top_rerank_score": 0.88, "n_chunks": 4},
    )

    _sleep(0.8, fast)
    _step(
        sink,
        run_id,
        2,
        "premise_check",
        "False premise detected: question assumes the Moon produces its own light.",
        duration_ms=620,
        signals={"false_premise_prob": 0.94, "osr": 0.02},
    )

    _sleep(0.5, fast)
    triage_decision = TriageDecision(
        kind="triage",
        chosen="correct_premise",
        failure_type="false_premise",
        probabilities={"correct_premise": 0.91, "accept": 0.04, "defer": 0.05},
    )
    _step(
        sink,
        run_id,
        3,
        "triage",
        "Triage: false_premise → correct_premise",
        duration_ms=220,
        decision=triage_decision,
    )

    _sleep(1.2, fast)
    _step(
        sink,
        run_id,
        4,
        "action",
        "Correcting false premise and generating corrected answer.",
        duration_ms=1100,
        action="correct_premise",
        round_=1,
    )

    _sleep(0.5, fast)
    r = 0.85
    gate_decision = GateDecision(kind="gate", r=r, lambda_hat=0.50, alpha=0.10, released=True)
    _step(
        sink,
        run_id,
        5,
        "gate",
        f"Gate passed (r={r} ≥ λ̂=0.50). Premise-corrected response released.",
        duration_ms=80,
        signals={"r": r, "lambda_hat": 0.50},
        decision=gate_decision,
    )

    _step(sink, run_id, 6, "output", "Response assembled.", duration_ms=15)

    return PipelineOutput(
        outcome="premise_corrected",
        short_answer="The Moon does not make its own light — it reflects sunlight from the Sun.",
        explanation=[
            ExplanationSentenceOut(
                text="Your textbook states that the Moon reflects sunlight rather than generating it.",
                citations=[_citation(1, 0.94)],
            ),
        ],
        premise=PremiseOut(
            statement="The Moon makes its own light.",
            correction="The Moon reflects sunlight from the Sun; it produces no light of its own.",
            citation=_citation(1, 0.94),
        ),
        reliability_score=r,
        gate_threshold=0.50,
        released=True,
        failure_type="false_premise",
        cost=CostOut(llm_calls=2, tokens_in=380, tokens_out=110),
    )


def _scenario_deferred(
    sink: TraceSink,
    run_id: str,
    question: str,
    rng: random.Random,
    fast: bool,
) -> PipelineOutput:
    """Out-of-syllabus deferral."""
    _sleep(0.5, fast)
    _step(
        sink,
        run_id,
        1,
        "retrieve",
        "Retrieved 2 chunks; out-of-scope term ratio high (0.72).",
        duration_ms=420,
        signals={"top_rerank_score": 0.38, "n_chunks": 2, "osr": 0.72},
    )

    _sleep(0.4, fast)
    _step(
        sink,
        run_id,
        2,
        "premise_check",
        "No false premise detected.",
        duration_ms=200,
        signals={"false_premise_prob": 0.08},
    )

    _sleep(0.4, fast)
    triage_decision = TriageDecision(
        kind="triage",
        chosen="defer",
        failure_type="out_of_syllabus",
        probabilities={"defer": 0.88, "re_retrieve": 0.07, "accept": 0.05},
    )
    _step(
        sink,
        run_id,
        3,
        "triage",
        "Triage: out_of_syllabus → defer",
        duration_ms=180,
        decision=triage_decision,
    )

    _sleep(0.3, fast)
    r = 0.22
    gate_decision = GateDecision(kind="gate", r=r, lambda_hat=0.50, alpha=0.10, released=False)
    _step(
        sink,
        run_id,
        4,
        "gate",
        f"Gate blocked (r={r} < λ̂=0.50). Deferring to teacher.",
        duration_ms=60,
        signals={"r": r, "lambda_hat": 0.50},
        decision=gate_decision,
    )

    _step(sink, run_id, 5, "output", "Deferral response assembled.", duration_ms=10)

    return PipelineOutput(
        outcome="deferred",
        short_answer="",
        reliability_score=r,
        gate_threshold=0.50,
        released=False,
        failure_type="out_of_syllabus",
        deferral=DeferralOut(
            reason="out_of_syllabus",
            message=(
                "This topic is not covered in the chapters you have studied so far. "
                "Your teacher can help you find the right resource."
            ),
            nearest_lesson_id=None,
        ),
        cost=CostOut(llm_calls=1, tokens_in=180, tokens_out=0),
    )


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def run_mock_pipeline(
    pipeline_input: PipelineInput,
    trace_sink: TraceSink = null_sink,
    fast: bool = False,
) -> PipelineOutput:
    """
    Scripted mock pipeline (plan §6.4).

    ``fast=True`` skips all sleeps; use it in tests or in immediate Huey mode.
    """
    rng = random.Random(SEED)
    q = pipeline_input.question.lower()

    # Failure hook
    if "fail" in q:
        _sleep(1.0, fast)
        _step(
            trace_sink,
            pipeline_input.run_id,
            1,
            "retrieve",
            "LLM server unreachable.",
            duration_ms=800,
            signals={"error": "connection_refused"},
        )
        return PipelineOutput(
            outcome="deferred",  # safety fallback
            released=False,
            error={"code": "llm_unavailable", "message": "Mock: forced failure (question contained 'fail')."},
            cost=CostOut(),
        )

    # Premise-corrected scenario
    misconception_triggers = [
        "moon make its own light",
        "moon makes its own light",
        "moon produce light",
        "sun orbits earth",
        "plants make food from water",
    ]
    if any(t in q for t in misconception_triggers):
        return _scenario_premise_corrected(
            trace_sink, pipeline_input.run_id, pipeline_input.question, rng, fast
        )

    # Out-of-syllabus deferral
    oos_triggers = [
        "quantum entanglement",
        "black hole",
        "dark matter",
        "string theory",
        "thermodynamics",
        "nuclear fusion",
    ]
    if any(t in q for t in oos_triggers):
        return _scenario_deferred(trace_sink, pipeline_input.run_id, pipeline_input.question, rng, fast)

    # Default: answered
    return _scenario_answered(trace_sink, pipeline_input.run_id, pipeline_input.question, rng, fast)
