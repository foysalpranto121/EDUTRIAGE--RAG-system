"""
The EduTriage control loop (proposal section 5.3).

    E <- GatedRetrieve(q, g, C)
    P <- PremiseCheck(q, E)
    y <- CorrectPremise(q, E) if P.contradicted else Draft(q, E)
    for t = 1 .. B:
        s <- Signals(q, E, y, P)
        a <- Triage(s)
        break if a = ACCEPT
        return Defer(q, E) if a = DEFER
        (E, y) <- Act(a, q, E, y)
    r <- Reliability(Signals(q, E, y, P))
    return y if r >= lambda_hat else Defer(q, E)

The loop emits one trace step per stage, so the inspector shows the real
signals, the real triage decision and the real gate score.  The number of
generator calls is bounded by ``2 + B``: one for the presupposition rewrite,
one for the draft, and at most one per repair round.
"""

from __future__ import annotations

import time
from dataclasses import replace
from typing import Any

from edutriage_core.contract.schemas import (
    CostOut,
    GateDecision,
    PipelineInput,
    PipelineOutput,
    PremiseOut,
    TraceSink,
    null_sink,
)
from edutriage_core.gate.release import release_decision
from edutriage_core.gate.reliability import platt_scale
from edutriage_core.generation import prompts
from edutriage_core.generation.errors import LLMError, LLMUnavailable
from edutriage_core.generation.schemas import (
    DRAFT_SCHEMA,
    PRESUPPOSITION_SCHEMA,
    REPAIR_SCHEMA,
    SELF_VERIFY_SCHEMA,
)
from edutriage_core.triage.policy import GENERIC_SIGNAL_NAMES
from edutriage_core.triage.signals import TriageSignals, extract_signals
from edutriage_core.verification.types import AnswerSupport, ClaimScore, PremiseVerdict, ScopeCheck

from .actions import (
    ACTION_CORRECT_PREMISE,
    ACTION_DEFER,
    apply_action,
    supporting_passages,
)
from .common import (
    Runtime,
    Variant,
    chunk_text_for,
    deferral_output,
    emit,
    evidence_pairs,
    evidence_texts,
    generate,
    nearest_lesson,
    output_from_draft,
    retrieve,
    runtime_for_input,
)


def run_edu_pipeline(
    pipeline_input: PipelineInput,
    trace_sink: TraceSink = null_sink,
    fast: bool = False,
    runtime: Runtime | None = None,
    variant: Variant | None = None,
) -> PipelineOutput:
    """Run the real EduTriage pipeline.

    ``runtime`` carries the generator client, the verifiers, the triage policy
    and the gate configuration.  The Django side builds it; the tests build it
    around the stub server.

    ``variant`` selects the parts of the method the run uses.  The default is
    the full method; the ``B9 generic triage`` baseline passes
    :data:`GENERIC_VARIANT`, which drops the premise check, the scope check
    and the two education-specific actions.
    """
    runtime = runtime_for_input(pipeline_input, runtime)
    variant = variant or Variant()
    run_id = pipeline_input.run_id
    # When a stage fails, its step reports the time since the previous step.
    last_step = [time.perf_counter()]
    outer_sink = trace_sink

    def trace_sink(run_id_: str, step) -> None:
        last_step[0] = time.perf_counter()
        outer_sink(run_id_, step)

    def since_last_step() -> int:
        return int((time.perf_counter() - last_step[0]) * 1000)

    question = pipeline_input.question
    params = pipeline_input.system.params or {}

    budget = int(params.get("budget", runtime.budget))
    top_k = int(params.get("top_k", runtime.top_k))
    lambda_hat = float(params.get("lambda_hat", runtime.lambda_hat))
    alpha = float(params.get("alpha", runtime.alpha))

    calls = 0
    tokens_in = 0
    tokens_out = 0
    confidences: list[float] = []
    order = 0

    def cost() -> CostOut:
        return CostOut(
            llm_calls=calls,
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            latency_ms=0,
            peak_vram_mb=0,
        )

    try:
        # ---------------------------------------------------------------
        # Stage 1: retrieve
        # ---------------------------------------------------------------
        started = time.perf_counter()
        passages = retrieve(pipeline_input, runtime, top_k=top_k)
        order += 1
        top_score = passages[0]["score"] if passages else 0.0
        emit(
            trace_sink,
            run_id,
            order,
            "retrieve",
            (
                f"Retrieved {len(passages)} chunks (top score {top_score:.2f})."
                if passages
                else "Retrieved 0 chunks."
            ),
            int((time.perf_counter() - started) * 1000),
            signals={
                "top_rerank_score": round(top_score, 3),
                "top_bm25_score": round(passages[0]["bm25"], 3) if passages else 0.0,
                "n_chunks": len(passages),
            },
            payload={"chunk_ids": [passage["chunk_id"] for passage in passages]},
        )

        vocabulary = runtime.in_scope_vocabulary or _vocabulary_from(passages)

        # ---------------------------------------------------------------
        # Stage 2: premise check
        # ---------------------------------------------------------------
        started = time.perf_counter()
        if variant.premise_check:
            statements = _presuppositions(runtime, question, passages)
            calls += 1
            premise: PremiseVerdict = runtime.verifier.premise_check(statements, evidence_pairs(passages))
        else:
            statements = []
            premise = PremiseVerdict(
                contradicted=False,
                statements=(),
                contradicting_chunk_id=None,
                confidence=0.0,
            )
        order += 1
        emit(
            trace_sink,
            run_id,
            order,
            "premise_check",
            (
                f"False premise detected ({premise.confidence:.2f})."
                if premise.contradicted
                else "No false premise detected."
            ),
            int((time.perf_counter() - started) * 1000),
            signals={
                "false_premise_prob": round(premise.confidence, 3),
                "n_presuppositions": len(statements),
            },
            payload={"statements": list(statements)},
        )

        # ---------------------------------------------------------------
        # Stage 3: draft (or premise correction)
        # ---------------------------------------------------------------
        started = time.perf_counter()
        corrected_draft: dict[str, Any] | None = None
        premise_out: PremiseOut | None = None
        if premise.contradicted:
            draft, completion = generate(
                runtime,
                prompts.build_repair_messages(
                    ACTION_CORRECT_PREMISE,
                    question,
                    passages,
                    {"short_answer": "", "explanation": []},
                ),
                REPAIR_SCHEMA,
            )
            corrected_draft = draft
            calls += 1
            tokens_in += completion.tokens_in
            tokens_out += completion.tokens_out
            if completion.mean_logprob is not None:
                confidences.append(completion.mean_logprob)
            premise_out = PremiseOut(
                statement=(
                    statements[0] if statements else "The question takes a false assumption for granted."
                ),
                correction=(draft.get("short_answer") or "").strip(),
                citation=_premise_citation(draft, passages),
            )
            order += 1
            emit(
                trace_sink,
                run_id,
                order,
                "draft",
                "Drafted the corrected answer.",
                int((time.perf_counter() - started) * 1000),
                signals={"draft_tokens": len((draft.get("short_answer") or "").split())},
                payload={"corrected": (draft.get("short_answer") or "")[:280]},
            )
        else:
            draft, completion = generate(
                runtime, prompts.build_draft_messages(question, passages), DRAFT_SCHEMA
            )
            calls += 1
            tokens_in += completion.tokens_in
            tokens_out += completion.tokens_out
            if completion.mean_logprob is not None:
                confidences.append(completion.mean_logprob)
            order += 1
            emit(
                trace_sink,
                run_id,
                order,
                "draft",
                "Drafted the answer from the retrieved passages.",
                int((time.perf_counter() - started) * 1000),
                signals={
                    "draft_tokens": len((draft.get("short_answer") or "").split()),
                    "n_citations": _n_citations(draft),
                },
                payload={"draft": (draft.get("short_answer") or "")[:280]},
            )

        # ---------------------------------------------------------------
        # Stage 4: verify
        # ---------------------------------------------------------------
        started = time.perf_counter()
        claim_scores, answer_support, scope = _verify(
            runtime,
            question,
            draft,
            passages,
            vocabulary,
            scope_check=variant.scope_check,
            verifier=variant.verifier,
        )
        order += 1
        emit(
            trace_sink,
            run_id,
            order,
            "verify",
            f"Claim support {min((s.support_score for s in claim_scores), default=0.0):.2f}, "
            f"answer support {answer_support.score:.2f}.",
            int((time.perf_counter() - started) * 1000),
            signals={
                "claim_support": round(min((s.support_score for s in claim_scores), default=0.0), 3),
                "claim_support_mean": round(
                    sum(s.support_score for s in claim_scores) / len(claim_scores) if claim_scores else 0.0, 3
                ),
                "answer_support": round(answer_support.score, 3),
                "osr": round(scope.osr, 3),
            },
        )

        # ---------------------------------------------------------------
        # The repair loop
        # ---------------------------------------------------------------
        failure_type: str | None = None
        for round_ in range(1, budget + 1):
            triage_started = time.perf_counter()
            signals = extract_signals(
                question=question,
                retrieved=passages,
                draft=draft,
                claim_scores=claim_scores,
                answer_support=answer_support.score,
                premise=premise,
                scope=scope,
                confidence=_mean(confidences),
                in_scope_chunk_ids={doc.chunk_id for doc in pipeline_input.documents},
            )
            if not variant.education_specific:
                signals = TriageSignals(
                    {key: value for key, value in signals.as_dict().items() if key in GENERIC_SIGNAL_NAMES}
                )
            decision = runtime.policy.decide(signals, question)
            if decision.chosen not in variant.allowed_actions:
                # The variant does not allow this action; accept what we have.
                decision = replace(decision, chosen="accept", failure_type=None)
            order += 1
            emit(
                trace_sink,
                run_id,
                order,
                "triage",
                f"Triage: {decision.failure_type or 'none'} -> {decision.chosen} (round {round_}).",
                int((time.perf_counter() - triage_started) * 1000),
                round_=round_ - 1,
                decision=decision,
                signals={name: round(value, 3) for name, value in signals.as_dict().items()},
            )

            if decision.chosen == "accept":
                break

            if decision.chosen == ACTION_DEFER:
                failure_type = decision.failure_type
                order += 1
                emit(
                    trace_sink,
                    run_id,
                    order,
                    "output",
                    "Triage deferred the question to the teacher.",
                    5,
                    round_=round_ - 1,
                    action=ACTION_DEFER,
                )
                return deferral_output(
                    reason="out_of_syllabus" if failure_type == "out_of_syllabus" else "low_reliability",
                    message=(
                        "This topic is not covered in the chapters you have studied so far. "
                        "Your teacher can help you find the right resource."
                    ),
                    nearest_lesson_id=nearest_lesson(passages),
                    reliability=0.2,
                    lambda_hat=lambda_hat,
                    cost=cost(),
                    failure_type=failure_type,
                )

            if calls >= runtime.call_budget():
                # The generator-call budget is spent; accept what we have.
                order += 1
                emit(
                    trace_sink,
                    run_id,
                    order,
                    "action",
                    "The repair budget is spent; keeping the current answer.",
                    5,
                    round_=round_ - 1,
                    action=decision.chosen,
                )
                break

            action_started = time.perf_counter()
            outcome = apply_action(
                decision.chosen,
                question=question,
                passages=passages,
                draft=draft,
                premise=premise,
                claim_scores=claim_scores,
                runtime=runtime,
                pipeline_input=pipeline_input,
                corrected_draft=corrected_draft,
                claim_repair=variant.claim_repair,
            )
            calls += outcome.llm_calls
            order += 1
            emit(
                trace_sink,
                run_id,
                order,
                "action",
                outcome.summary,
                int((time.perf_counter() - action_started) * 1000),
                round_=round_ - 1,
                action=decision.chosen,
                payload={"sub_questions": outcome.extra.get("sub_questions")} if outcome.extra else None,
            )
            if not outcome.changed:
                break

            if outcome.passages is not None:
                passages = outcome.passages
                vocabulary = runtime.in_scope_vocabulary or _vocabulary_from(passages)
            if outcome.draft is not None:
                draft = outcome.draft

            failure_type = decision.failure_type

            verify_started = time.perf_counter()
            claim_scores, answer_support, scope = _verify(
                runtime,
                question,
                draft,
                passages,
                vocabulary,
                scope_check=variant.scope_check,
                verifier=variant.verifier,
            )
            order += 1
            emit(
                trace_sink,
                run_id,
                order,
                "verify",
                f"Claim support after the repair: "
                f"{min((s.support_score for s in claim_scores), default=0.0):.2f}.",
                int((time.perf_counter() - verify_started) * 1000),
                round_=round_,
                signals={
                    "claim_support": round(min((s.support_score for s in claim_scores), default=0.0), 3),
                    "answer_support": round(answer_support.score, 3),
                    "osr": round(scope.osr, 3),
                },
            )

        # ---------------------------------------------------------------
        # Stage 8: the conformal release gate
        # ---------------------------------------------------------------
        gate_started = time.perf_counter()
        final_signals = extract_signals(
            question=question,
            retrieved=passages,
            draft=draft,
            claim_scores=claim_scores,
            answer_support=answer_support.score,
            premise=premise,
            scope=scope,
            confidence=_mean(confidences),
            in_scope_chunk_ids={doc.chunk_id for doc in pipeline_input.documents},
        )
        final_features = final_signals.as_dict()
        if not variant.education_specific:
            final_features = {
                key: value for key, value in final_features.items() if key in GENERIC_SIGNAL_NAMES
            }
        reliability = platt_scale(final_features, runtime.calibrator)
        if not variant.gate:
            # The no-gate ablation: every final candidate is released.
            lambda_hat = 0.0
        released, reason = release_decision(reliability, lambda_hat)
        order += 1
        gate_decision = GateDecision(
            kind="gate",
            r=round(reliability, 4),
            lambda_hat=round(lambda_hat, 4),
            alpha=alpha,
            released=released,
        )
        emit(
            trace_sink,
            run_id,
            order,
            "gate",
            (
                f"Gate disabled for this ablation (r={reliability:.2f}). Answer released."
                if not variant.gate
                else f"Gate passed (r={reliability:.2f} >= lambda={lambda_hat:.2f}). Answer released."
                if released
                else (
                    f"Gate blocked (r={reliability:.2f} < lambda={lambda_hat:.2f}). Deferring to the teacher."
                )
            ),
            int((time.perf_counter() - gate_started) * 1000),
            signals={"r": round(reliability, 4), "lambda_hat": round(lambda_hat, 4)},
            decision=gate_decision,
            payload={
                "reliability_features": final_features,
                "reliability": reliability,
                "candidate": draft,
                "candidate_premise_corrected": premise_out is not None,
                "chunk_ids": [passage["chunk_id"] for passage in passages],
            },
        )

        if not released:
            order += 1
            emit(trace_sink, run_id, order, "output", "Deferral response assembled.", 5)
            return deferral_output(
                reason="low_reliability",
                message=(
                    "The passage in your textbook does not answer this clearly enough. "
                    "Your teacher can help you find the right section."
                ),
                nearest_lesson_id=nearest_lesson(passages),
                reliability=reliability,
                lambda_hat=lambda_hat,
                cost=cost(),
                failure_type=failure_type,
            )

        order += 1
        emit(trace_sink, run_id, order, "output", "Response assembled.", 5)
        return output_from_draft(
            draft,
            passages=passages,
            reliability=reliability,
            lambda_hat=lambda_hat,
            cost=cost(),
            failure_type=failure_type,
            premise=premise_out,
        )

    except LLMUnavailable as exc:
        order += 1
        emit(
            trace_sink,
            run_id,
            order,
            "output",
            "The generator is not reachable.",
            since_last_step(),
            signals={"error": "llm_unavailable"},
        )
        return PipelineOutput(
            outcome="deferred",
            released=False,
            error={"code": "llm_unavailable", "message": exc.message},
            cost=cost(),
        )
    except LLMError as exc:
        order += 1
        emit(
            trace_sink,
            run_id,
            order,
            "output",
            "The generator returned an unusable answer.",
            since_last_step(),
            signals={"error": "llm_error"},
            payload={"message": exc.message},
        )
        return PipelineOutput(
            outcome="deferred",
            released=False,
            error={"code": "llm_error", "message": exc.message},
            cost=cost(),
        )


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _presuppositions(runtime: Runtime, question: str, passages: list[dict]) -> list[str]:
    """The question's presuppositions, as declarative statements."""
    data, _ = generate(runtime, prompts.build_presupposition_messages(question), PRESUPPOSITION_SCHEMA)
    statements = [str(item).strip() for item in (data.get("statements") or []) if str(item).strip()]
    return statements[:3]


def _verify(
    runtime: Runtime,
    question: str,
    draft: dict,
    passages: list[dict],
    vocabulary: set[str],
    *,
    scope_check: bool = True,
    verifier: str = "external",
) -> tuple[list[Any], Any, Any]:
    """Run the four verifiers over a draft.

    ``verifier="self_critique"`` is the RQ2 ablation: the generator judges its
    own claims and answer instead of the external verifiers.  That call is a
    verification, not a repair, so it does not count against the repair
    budget; the measured client still records its cost.
    """
    answer_text = (draft.get("short_answer") or "").strip()
    if verifier == "self_critique":
        claim_scores, answer_support = _self_verify(runtime, question, draft, passages)
    else:
        claim_scores = []
        for index, sentence in enumerate(draft.get("explanation") or []):
            text = (sentence.get("text") or "").strip()
            if not text:
                continue
            citations = sentence.get("citations") or []
            cited_ids = [int(citation.get("chunk_id", 0)) for citation in citations]
            cited_texts = [chunk_text_for(passages, chunk_id) for chunk_id in cited_ids]
            chunk_id = next((chunk_id for chunk_id in cited_ids if chunk_text_for(passages, chunk_id)), 0)
            chunk_text = "\n".join(text for text in cited_texts if text)
            claim_scores.append(runtime.verifier.claim_support(text, chunk_text, chunk_id, index))

        answer_support = runtime.verifier.answer_support(
            question,
            answer_text,
            evidence_texts(supporting_passages(passages, claim_scores)) or evidence_texts(passages),
        )
    if scope_check:
        scope = runtime.verifier.scope_check(answer_text, vocabulary, runtime.glossary_terms)
    else:
        scope = ScopeCheck(osr=0.0, out_of_scope_terms=(), in_scope_vocabulary_size=len(vocabulary))
    return claim_scores, answer_support, scope


def _self_verify(
    runtime: Runtime, question: str, draft: dict, passages: list[dict]
) -> tuple[list[ClaimScore], AnswerSupport]:
    """The generator's own verdict on its answer and on each explanation sentence."""
    data, _ = generate(
        runtime, prompts.build_self_verify_messages(question, passages, draft), SELF_VERIFY_SCHEMA
    )
    unsupported = {
        index for index in (data.get("unsupported_sentence_indexes") or []) if isinstance(index, int)
    }
    claim_scores = []
    for index, sentence in enumerate(draft.get("explanation") or []):
        if not (sentence.get("text") or "").strip():
            continue
        cited_ids = [int(citation.get("chunk_id", 0)) for citation in sentence.get("citations") or []]
        chunk_id = next((chunk_id for chunk_id in cited_ids if chunk_text_for(passages, chunk_id)), 0)
        supported = index not in unsupported
        claim_scores.append(
            ClaimScore(
                sentence_index=index,
                chunk_id=chunk_id,
                supported=supported,
                support_score=1.0 if supported else 0.0,
            )
        )
    correct = data.get("answer_correct") is True
    answer_support = AnswerSupport(
        score=1.0 if correct else 0.0,
        hypothesis="self-critique: the generator judged its own answer",
        supported=correct,
    )
    return claim_scores, answer_support


def _vocabulary_from(passages: list[dict]) -> set[str]:
    """The in-scope vocabulary, taken from the retrieved passages."""
    from edutriage_core.retrieval.tokenize import tokenize

    vocabulary: set[str] = set()
    for passage in passages:
        vocabulary.update(tokenize(passage["text"]))
    return vocabulary


def _n_citations(draft: dict) -> int:
    total = 0
    for sentence in draft.get("explanation") or []:
        total += len(sentence.get("citations") or [])
    return total


def _mean(values: list[float]) -> float | None:
    if not values:
        return None
    return sum(values) / len(values)


def _premise_citation(draft: dict, passages: list[dict]) -> Any:
    from edutriage_core.contract.schemas import CitationOut

    for sentence in draft.get("explanation") or []:
        for citation in sentence.get("citations") or []:
            chunk_id = citation.get("chunk_id")
            if chunk_id is None:
                continue
            return CitationOut(
                chunk_id=int(chunk_id),
                support_score=round(float(citation.get("support_score", 0.8)), 3),
                label=f"Chunk {chunk_id}",
            )
    return None


__all__ = ["run_edu_pipeline"]
