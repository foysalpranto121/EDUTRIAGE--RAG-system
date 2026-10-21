"""
Mock pipeline (plan §6.4).

Follows scripted scenarios to exercise every UI state:

  Trigger                                     Scenario                       ~Duration
  ──────────────────────────────────────────  ─────────────────────────────  ──────────
  Question contains "moon make its own light" Premise corrected, 1 repair     ~8 s
  Question matches no textbook passage       Deferred (out of syllabus)      ~5 s
  Question contains the word "fail"           Run fails with an error         ~2 s
  Anything else                               Answered; 50 % first-draft,
                                               50 % after one repair action   4–12 s

The retrieval step is real: the pipeline searches the documents it was given
(contract v1.3) with BM25 + dense fusion, so every citation points at a chunk
that exists in the database.

The mock sleeps to simulate real LLM latency.  Set ``fast=True`` (or
HUEY_FAST_MOCK=1) to run the same logic without sleeping.

This module has no Django imports.  The pipeline adapter imports it.
"""

from __future__ import annotations

import random
import re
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
from edutriage_core.retrieval.search import Retriever
from edutriage_core.retrieval.tokenize import tokenize

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

SEED = 42
GATE_THRESHOLD = 0.50
ALPHA = 0.10

# A question matches a passage when at least one content word is shared.
MIN_BM25_SCORE = 3.0
TOP_K = 5

# Misconceptions the mock recognises: (trigger, false statement, correction cues)
MISCONCEPTIONS = [
    (
        ("moon make its own light", "moon makes its own light", "moon make its own lights"),
        "The Moon makes its own light.",
        ("reflect", "sunlight", "does not", "not produce"),
    ),
    (
        ("sun orbits earth", "sun orbit earth"),
        "The Sun orbits the Earth.",
        ("orbits", "revolves", "sun", "earth"),
    ),
    (
        ("plants make food from water", "plant make food from water"),
        "Plants make food from water alone.",
        ("photosynthesis", "sunlight", "carbon dioxide", "glucose"),
    ),
]

# Topics that are simply not in the demo textbooks.
OUT_OF_SYLLABUS_TRIGGERS = [
    "quantum entanglement",
    "black hole",
    "dark matter",
    "string theory",
    "thermodynamics",
    "nuclear fusion",
    "capital of france",
    "world war",
]

_SENTENCE_RE = re.compile(r"(?<=[.!?])\s+")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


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


def _citation(chunk_id: int, score: float) -> CitationOut:
    return CitationOut(
        chunk_id=chunk_id, support_score=round(max(0.0, min(1.0, score)), 3), label=f"Chunk {chunk_id}"
    )


def _split_sentences(text: str) -> list[str]:
    sentences = [part.strip() for part in _SENTENCE_RE.split(text or "") if part.strip()]
    return sentences or ([text.strip()] if text and text.strip() else [])


def _best_sentence(text: str, query_terms: set[str]) -> tuple[str, float]:
    """The sentence that shares the most content words with the question."""
    sentences = _split_sentences(text)
    if not sentences:
        return "", 0.0
    best = sentences[0]
    best_score = -1.0
    for sentence in sentences:
        terms = set(tokenize(sentence))
        if not terms:
            continue
        overlap = len(terms & query_terms)
        score = overlap / max(1, len(query_terms))
        if score > best_score:
            best_score = score
            best = sentence
    if best_score < 0:
        return best, 0.0
    return best, best_score


def _trim(text: str, limit: int = 260) -> str:
    text = " ".join((text or "").split())
    if len(text) <= limit:
        return text
    return text[: limit - 1].rstrip() + "…"


def _relevance(query_terms: set[str], text: str) -> float:
    """Share of the question's content words that appear in the passage."""
    if not query_terms:
        return 0.0
    terms = set(tokenize(text))
    return len(terms & query_terms) / len(query_terms)


# ---------------------------------------------------------------------------
# Retrieval
# ---------------------------------------------------------------------------


def _retrieve(pipeline_input: PipelineInput, top_k: int = TOP_K) -> list[dict]:
    """Search the documents the caller supplied. Returns ranked dicts."""
    documents = pipeline_input.documents
    if not documents:
        return []
    retriever = Retriever(documents)
    query_terms = set(tokenize(pipeline_input.question))
    ranked = retriever.search(pipeline_input.question, top_k=top_k)
    if not ranked:
        return []
    scores = dict(retriever.bm25.search(tokenize(pipeline_input.question), top_k=retriever.bm25.n_docs))
    by_id = {doc.chunk_id: doc for doc in documents}
    results = []
    for chunk_id, score in ranked:
        doc = by_id.get(chunk_id)
        if doc is None:
            continue
        results.append(
            {
                "chunk_id": chunk_id,
                "text": doc.text,
                "lesson_id": doc.lesson_id,
                "chapter_number": doc.chapter_number,
                "score": score,
                "bm25": scores.get(chunk_id, 0.0),
                "relevance": _relevance(query_terms, doc.text),
            }
        )
    return results


# ---------------------------------------------------------------------------
# Scenarios
# ---------------------------------------------------------------------------


def _scenario_answered(
    sink: TraceSink,
    run_id: str,
    pipeline_input: PipelineInput,
    rng: random.Random,
    fast: bool,
    retrieved: list[dict],
) -> PipelineOutput:
    """Standard answered path, optionally with one repair round."""
    need_repair = rng.random() < 0.5  # 50 % of standard questions need one repair
    query_terms = set(tokenize(pipeline_input.question))
    top = retrieved[0]
    second = retrieved[1] if len(retrieved) > 1 else None

    # --- Stage 1: retrieve ---
    _sleep(0.8, fast)
    _step(
        sink,
        run_id,
        1,
        "retrieve",
        f"Retrieved {len(retrieved)} chunks from Chapter {top['chapter_number']} "
        f"(top score {top['score']:.2f})",
        duration_ms=int(rng.uniform(400, 900)),
        signals={
            "top_rerank_score": round(top["score"], 3),
            "top_bm25_score": round(top["bm25"], 3),
            "n_chunks": len(retrieved),
        },
        payload={"chunk_ids": [r["chunk_id"] for r in retrieved]},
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
    sentence, relevance = _best_sentence(top["text"], query_terms)
    _step(
        sink,
        run_id,
        3,
        "draft",
        "First draft generated from the retrieved passage.",
        duration_ms=int(rng.uniform(800, 1500)),
        signals={"draft_tokens": len(sentence.split()), "relevance": round(relevance, 3)},
        payload={"draft": _trim(sentence)},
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
            payload={"repaired_draft": _trim(sentence)},
        )

        # --- Stage 7: verify round 2 ---
        _sleep(0.5, fast)
        verify_score2 = round(min(0.95, relevance + rng.uniform(0.15, 0.35)), 3)
        _step(
            sink,
            run_id,
            7,
            "verify",
            f"Claim support after repair: {verify_score2}. Accepted.",
            duration_ms=int(rng.uniform(400, 700)),
            round_=1,
            signals={"claim_support": verify_score2, "answer_support": round(relevance, 3)},
        )

        order_next = 8
    else:
        verify_score = round(min(0.95, relevance + 0.2), 3)
        _step(
            sink,
            run_id,
            4,
            "verify",
            f"Claim support: {verify_score}. First draft accepted.",
            duration_ms=int(rng.uniform(400, 700)),
            signals={"claim_support": verify_score, "answer_support": round(relevance, 3)},
        )
        order_next = 5

    # --- Gate stage ---
    _sleep(0.2, fast)
    r = round(min(0.95, 0.35 + 0.6 * relevance), 3)
    released = r >= GATE_THRESHOLD
    gate_decision = GateDecision(kind="gate", r=r, lambda_hat=GATE_THRESHOLD, alpha=ALPHA, released=released)
    _step(
        sink,
        run_id,
        order_next,
        "gate",
        (
            f"Gate passed (r={r} ≥ λ̂={GATE_THRESHOLD}). Answer released."
            if released
            else f"Gate blocked (r={r} < λ̂={GATE_THRESHOLD}). Deferring to the teacher."
        ),
        duration_ms=int(rng.uniform(50, 150)),
        signals={"r": r, "lambda_hat": GATE_THRESHOLD},
        decision=gate_decision,
    )
    order_next += 1

    if not released:
        # The gate turned the answer into a deferral.
        _step(sink, run_id, order_next, "output", "Deferral response assembled.", duration_ms=20)
        return PipelineOutput(
            outcome="deferred",
            short_answer="",
            reliability_score=r,
            gate_threshold=GATE_THRESHOLD,
            released=False,
            failure_type="grounding_failure",
            deferral=DeferralOut(
                reason="low_reliability",
                message=(
                    "The passage in your textbook does not answer this clearly enough. "
                    "Your teacher can help you find the right section."
                ),
                nearest_lesson_id=top["lesson_id"] or None,
            ),
            cost=CostOut(llm_calls=2, tokens_in=512, tokens_out=128),
        )

    # --- Output stage ---
    _step(sink, run_id, order_next, "output", "Response assembled.", duration_ms=20)

    explanation = [
        ExplanationSentenceOut(
            text=_trim(sentence),
            citations=[_citation(top["chunk_id"], max(0.2, relevance))],
        )
    ]
    if second is not None:
        second_sentence, second_relevance = _best_sentence(second["text"], query_terms)
        if second_sentence:
            explanation.append(
                ExplanationSentenceOut(
                    text=_trim(second_sentence),
                    citations=[_citation(second["chunk_id"], max(0.15, second_relevance))],
                )
            )

    return PipelineOutput(
        outcome="answered",
        short_answer=_trim(sentence),
        explanation=explanation,
        reliability_score=r,
        gate_threshold=GATE_THRESHOLD,
        released=True,
        failure_type="grounding_failure" if need_repair else None,
        cost=CostOut(llm_calls=3 if need_repair else 2, tokens_in=512, tokens_out=128),
    )


def _scenario_premise_corrected(
    sink: TraceSink,
    run_id: str,
    pipeline_input: PipelineInput,
    rng: random.Random,
    fast: bool,
    retrieved: list[dict],
    statement: str,
    cues: tuple[str, ...],
) -> PipelineOutput:
    """Premise-corrected outcome (misconception detected)."""
    query_terms = set(tokenize(pipeline_input.question))

    # --- Stage 1: retrieve ---
    _sleep(0.7, fast)
    top = retrieved[0] if retrieved else None
    _step(
        sink,
        run_id,
        1,
        "retrieve",
        f"Retrieved {len(retrieved)} chunks (top score {top['score']:.2f})."
        if top
        else "Retrieved 0 chunks.",
        duration_ms=560,
        signals={
            "top_rerank_score": round(top["score"], 3) if top else 0.0,
            "n_chunks": len(retrieved),
        },
        payload={"chunk_ids": [r["chunk_id"] for r in retrieved]},
    )

    # Find the passage that states the textbook-correct fact.
    support = None
    for item in retrieved:
        lowered = item["text"].lower()
        if any(cue in lowered for cue in cues):
            support = item
            break
    if support is None and retrieved:
        support = retrieved[0]

    correction = ""
    chunk_id = 0
    if support is not None:
        for sentence in _split_sentences(support["text"]):
            lowered = sentence.lower()
            if any(cue in lowered for cue in cues):
                correction = sentence
                break
        if not correction:
            correction, _ = _best_sentence(support["text"], query_terms)
        chunk_id = support["chunk_id"]

    # --- Stage 2: premise_check ---
    _sleep(0.8, fast)
    _step(
        sink,
        run_id,
        2,
        "premise_check",
        f"False premise detected: the question assumes '{statement.rstrip('.')}'.",
        duration_ms=620,
        signals={"false_premise_prob": 0.94, "osr": 0.02},
    )

    # --- Stage 3: triage ---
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

    # --- Stage 4: action ---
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
        payload={"corrected": _trim(correction)},
    )

    # --- Stage 5: gate ---
    _sleep(0.5, fast)
    r = 0.85
    gate_decision = GateDecision(kind="gate", r=r, lambda_hat=GATE_THRESHOLD, alpha=ALPHA, released=True)
    _step(
        sink,
        run_id,
        5,
        "gate",
        f"Gate passed (r={r} ≥ λ̂={GATE_THRESHOLD}). Premise-corrected response released.",
        duration_ms=80,
        signals={"r": r, "lambda_hat": GATE_THRESHOLD},
        decision=gate_decision,
    )

    _step(sink, run_id, 6, "output", "Response assembled.", duration_ms=15)

    return PipelineOutput(
        outcome="premise_corrected",
        short_answer=_trim(correction) or "Your textbook states this differently.",
        explanation=[
            ExplanationSentenceOut(
                text=_trim(correction) or "Your textbook states this differently.",
                citations=[_citation(chunk_id, 0.94)] if chunk_id else [],
            )
        ],
        premise=PremiseOut(
            statement=statement,
            correction=_trim(correction) or "Your textbook states this differently.",
            citation=_citation(chunk_id, 0.94) if chunk_id else None,
        ),
        reliability_score=r,
        gate_threshold=GATE_THRESHOLD,
        released=True,
        failure_type="false_premise",
        cost=CostOut(llm_calls=2, tokens_in=380, tokens_out=110),
    )


def _scenario_deferred(
    sink: TraceSink,
    run_id: str,
    pipeline_input: PipelineInput,
    rng: random.Random,
    fast: bool,
    retrieved: list[dict],
    reason: str = "out_of_syllabus",
) -> PipelineOutput:
    """Out-of-syllabus deferral."""
    top = retrieved[0] if retrieved else None
    nearest_lesson_id = top["lesson_id"] if top else None

    _sleep(0.5, fast)
    _step(
        sink,
        run_id,
        1,
        "retrieve",
        (
            f"Retrieved {len(retrieved)} chunks; out-of-scope term ratio high (0.72)."
            if top
            else "No passage in the textbook matches this question."
        ),
        duration_ms=420,
        signals={
            "top_rerank_score": round(top["score"], 3) if top else 0.0,
            "n_chunks": len(retrieved),
            "osr": 0.72,
        },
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
    gate_decision = GateDecision(kind="gate", r=r, lambda_hat=GATE_THRESHOLD, alpha=ALPHA, released=False)
    _step(
        sink,
        run_id,
        4,
        "gate",
        f"Gate blocked (r={r} < λ̂={GATE_THRESHOLD}). Deferring to teacher.",
        duration_ms=60,
        signals={"r": r, "lambda_hat": GATE_THRESHOLD},
        decision=gate_decision,
    )

    _step(sink, run_id, 5, "output", "Deferral response assembled.", duration_ms=10)

    return PipelineOutput(
        outcome="deferred",
        short_answer="",
        reliability_score=r,
        gate_threshold=GATE_THRESHOLD,
        released=False,
        failure_type="out_of_syllabus",
        deferral=DeferralOut(
            reason=reason,
            message=(
                "This topic is not covered in the chapters you have studied so far. "
                "Your teacher can help you find the right resource."
            ),
            nearest_lesson_id=nearest_lesson_id,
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

    retrieved = _retrieve(pipeline_input)

    # Premise-corrected scenario
    for triggers, statement, cues in MISCONCEPTIONS:
        if any(trigger in q for trigger in triggers):
            return _scenario_premise_corrected(
                trace_sink, pipeline_input.run_id, pipeline_input, rng, fast, retrieved, statement, cues
            )

    # Out-of-syllabus deferral: an explicit trigger, or nothing in the textbook matches
    if any(trigger in q for trigger in OUT_OF_SYLLABUS_TRIGGERS):
        return _scenario_deferred(trace_sink, pipeline_input.run_id, pipeline_input, rng, fast, retrieved)
    if not retrieved or retrieved[0]["bm25"] < MIN_BM25_SCORE:
        return _scenario_deferred(trace_sink, pipeline_input.run_id, pipeline_input, rng, fast, retrieved)

    # Default: answered
    return _scenario_answered(trace_sink, pipeline_input.run_id, pipeline_input, rng, fast, retrieved)
