"""Independent all-action counterfactual collection, with measured repair costs."""

from __future__ import annotations

import copy
import math
import time

from edutriage_core.generation import prompts
from edutriage_core.generation.schemas import DRAFT_SCHEMA
from edutriage_core.pipeline.actions import apply_action
from edutriage_core.pipeline.common import evidence_pairs, generate, retrieve, runtime_for_input
from edutriage_core.pipeline.edu import _presuppositions, _verify, _vocabulary_from
from edutriage_core.triage.policy import schema_for_variant
from edutriage_core.triage.signals import extract_signals
from edutriage_core.triage.training import select_counterfactual_label


def collect_counterfactual(pipeline_input, runtime, evaluate=None, *, variant="full"):
    """Replay every repair from the SAME original draft, never chain repairs.

    ``evaluate(draft, chunk_ids, premise_corrected)`` must return independently
    assessed boolean ``correct``/``harmful`` plus its judge provenance. This
    callback is deliberately not the runtime's internal verifier.

    With ``evaluate=None`` nothing is evaluated: the record keeps every draft
    and its evidence chunk ids, and :func:`label_counterfactual` evaluates it
    later. A small machine cannot hold the generator and the independent
    evaluators at once, so research collection runs in these two steps.
    """
    runtime = runtime_for_input(pipeline_input, runtime)
    allowed_actions, feature_names = schema_for_variant(variant)
    repairs = tuple(action for action in allowed_actions if action not in {"accept", "defer"})
    passages = retrieve(pipeline_input, runtime)
    premise = None
    if variant == "full":
        statements = _presuppositions(runtime, pipeline_input.question, passages)
        premise = runtime.verifier.premise_check(statements, evidence_pairs(passages))
    draft, completion = generate(
        runtime, prompts.build_draft_messages(pipeline_input.question, passages), DRAFT_SCHEMA
    )
    if variant == "full":
        claims, answer, scope = _verify(
            runtime, pipeline_input.question, draft, passages, _vocabulary_from(passages)
        )
    else:
        claims, answer, scope = _verify(
            runtime, pipeline_input.question, draft, passages, set(), scope_check=False
        )
    confidence = math.exp(completion.mean_logprob) if completion.mean_logprob is not None else None
    signals = extract_signals(
        question=pipeline_input.question,
        retrieved=passages,
        draft=draft,
        claim_scores=claims,
        answer_support=answer.score,
        premise=premise,
        scope=scope,
        confidence=confidence,
    )
    candidates = []
    for action in repairs:
        started = time.perf_counter()
        calls_before = runtime.client.calls
        outcome = apply_action(
            action,
            question=pipeline_input.question,
            passages=copy.deepcopy(passages),
            draft=copy.deepcopy(draft),
            premise=premise,
            claim_scores=claims,
            runtime=runtime,
            pipeline_input=pipeline_input,
        )
        # Re-retrieval changes E; regenerate y so its counterfactual measures
        # an answer based on that new evidence, not an unchanged old answer.
        new_passages = outcome.passages if outcome.passages is not None else passages
        new_draft = outcome.draft if outcome.draft is not None else draft
        if action == "re_retrieve" and outcome.passages is not None and outcome.draft is None:
            new_draft, _ = generate(
                runtime, prompts.build_draft_messages(pipeline_input.question, new_passages), DRAFT_SCHEMA
            )
        cost = (time.perf_counter() - started) * 1000
        candidates.append(
            {
                "action": action,
                "cost": cost,
                "cost_unit": "repair_latency_ms",
                "llm_calls": runtime.client.calls - calls_before,
                "changed": outcome.changed,
                "draft": new_draft,
                "chunk_ids": [p["chunk_id"] for p in new_passages],
                "premise_corrected": action == "correct_premise" and bool(outcome.changed),
            }
        )
    record = {
        "signals": {name: signals.get(name) for name in feature_names},
        "counterfactual": {
            "variant": variant,
            "draft": draft,
            "draft_chunk_ids": [p["chunk_id"] for p in passages],
            "candidates": candidates,
            "judge_source": "independent_protocol_and_alignscore",
            "configuration_identity": runtime.provenance.get("configuration_identity"),
            "collection_method": "same_draft_all_six_repairs_v1"
            if variant == "full"
            else "same_draft_all_four_generic_repairs_v1",
        },
    }
    if evaluate is None:
        return {**record, "pending_evaluation": True}
    return label_counterfactual(record, evaluate)


def label_counterfactual(record, evaluate):
    """Evaluate a collected draft and each repair independently, then choose the label."""
    counterfactual = record["counterfactual"]
    initial = evaluate(counterfactual["draft"], counterfactual["draft_chunk_ids"], False)
    if not initial.get("independent"):
        raise ValueError("Counterfactual collection requires an independent draft evaluator")
    candidates = []
    for candidate in counterfactual["candidates"]:
        verdict = evaluate(candidate["draft"], candidate["chunk_ids"], candidate["premise_corrected"])
        if not verdict.get("independent"):
            raise ValueError("Every counterfactual requires independent labels")
        candidates.append({**candidate, **verdict})
    label = select_counterfactual_label(
        draft_correct=initial["correct"],
        draft_harmful=initial["harmful"],
        candidates=candidates,
        variant=counterfactual["variant"],
    )
    labelled = {key: value for key, value in record.items() if key != "pending_evaluation"}
    return {
        **labelled,
        "triage_action": label,
        "counterfactual": {
            **counterfactual,
            "draft_correct": initial["correct"],
            "draft_harmful": initial["harmful"],
            "draft_evaluation": initial,
            "candidates": candidates,
        },
    }
