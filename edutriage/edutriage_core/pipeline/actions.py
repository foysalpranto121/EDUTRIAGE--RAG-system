"""
The seven corrective actions of EduTriage (proposal Table 2).

Each action is *local*: it changes one thing, and it costs at most one
generator call.  That is what keeps the LLM-call budget at ``2 + B`` for the
whole run (proposal section 5.3).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from edutriage_core.generation import prompts
from edutriage_core.generation.schemas import CLAIM_REPAIR_SCHEMA, DECOMPOSITION_SCHEMA, REPAIR_SCHEMA
from edutriage_core.retrieval.tokenize import tokenize

from .common import Runtime, generate, is_sentence, retrieve, runtime_for_input

ACTION_RE_RETRIEVE = "re_retrieve"
ACTION_REGROUND = "reground"
ACTION_DECOMPOSE = "decompose"
ACTION_REPAIR_CLAIMS = "repair_claims"
ACTION_CORRECT_PREMISE = "correct_premise"
ACTION_RESCOPE = "rescope"
ACTION_DEFER = "defer"

ACTIONS = (
    ACTION_RE_RETRIEVE,
    ACTION_REGROUND,
    ACTION_DECOMPOSE,
    ACTION_REPAIR_CLAIMS,
    ACTION_CORRECT_PREMISE,
    ACTION_RESCOPE,
    ACTION_DEFER,
)


@dataclass
class ActionOutcome:
    """What an action did."""

    draft: dict[str, Any] | None = None
    passages: list[dict] | None = None
    summary: str = ""
    llm_calls: int = 0
    changed: bool = False
    extra: dict[str, Any] = field(default_factory=dict)


def apply_action(
    action: str,
    *,
    question: str,
    passages: list[dict],
    draft: dict[str, Any] | None,
    premise: Any = None,
    claim_scores: list[Any] | None = None,
    runtime: Runtime,
    pipeline_input: Any = None,
    corrected_draft: dict[str, Any] | None = None,
    claim_repair: str = "claims",
) -> ActionOutcome:
    """Apply one corrective action and return what changed.

    ``draft`` may be None (there was nothing to repair); the action then
    reports ``changed=False`` so the control loop can accept the current state.
    ``claim_repair="whole"`` turns claim repair into whole-answer regeneration
    (the claim-repair ablation).
    """
    if pipeline_input is not None:
        runtime = runtime_for_input(pipeline_input, runtime)
    if action == ACTION_RE_RETRIEVE:
        return _re_retrieve(
            question=question,
            passages=passages,
            draft=draft,
            runtime=runtime,
            pipeline_input=pipeline_input,
            claim_scores=claim_scores,
        )
    if action == ACTION_REGROUND:
        return _reground(question=question, passages=passages, draft=draft, runtime=runtime)
    if action == ACTION_DECOMPOSE:
        return _decompose(
            question=question, passages=passages, runtime=runtime, pipeline_input=pipeline_input
        )
    if action == ACTION_REPAIR_CLAIMS and claim_repair == "whole":
        return _regenerate_whole(question=question, passages=passages, draft=draft, runtime=runtime)
    if action == ACTION_REPAIR_CLAIMS:
        return _repair_claims(
            question=question, passages=passages, draft=draft, claim_scores=claim_scores, runtime=runtime
        )
    if action == ACTION_CORRECT_PREMISE:
        return _correct_premise(
            question=question,
            passages=passages,
            draft=draft,
            premise=premise,
            corrected_draft=corrected_draft,
            runtime=runtime,
        )
    if action == ACTION_RESCOPE:
        return _rescope(question=question, passages=passages, draft=draft, runtime=runtime)
    if action == ACTION_DEFER:
        return ActionOutcome(summary="Deferred to the teacher.", changed=True)
    return ActionOutcome(summary=f"Unknown action '{action}'.", changed=False)


# ---------------------------------------------------------------------------
# The actions
# ---------------------------------------------------------------------------


def _re_retrieve(
    *,
    question: str,
    passages: list[dict],
    draft: dict[str, Any] | None,
    runtime: Runtime,
    pipeline_input: Any,
    claim_scores: list[Any] | None = None,
) -> ActionOutcome:
    """Map the student's words to glossary terms and search again.

    The unsupported claim is used as an extra query, which is what turns a
    vocabulary mismatch ("plant food making" for "photosynthesis") into a hit.
    """
    query = _expanded_query(question, draft=draft, claim_scores=claim_scores, runtime=runtime)
    if pipeline_input is None:
        return ActionOutcome(summary="Re-retrieval is not available here.", changed=False)

    new_passages = retrieve(pipeline_input, runtime, query=query)
    if not new_passages:
        return ActionOutcome(summary="The expanded query found no new passage.", changed=False)
    data, _ = generate(runtime, prompts.build_draft_messages(question, new_passages), REPAIR_SCHEMA)
    return ActionOutcome(
        draft=data,
        passages=new_passages,
        summary=f"Re-retrieved with the expanded query '{query}'.",
        changed=True,
        llm_calls=1,
        extra={"query": query},
    )


def _reground(
    *,
    question: str,
    passages: list[dict],
    draft: dict[str, Any] | None,
    runtime: Runtime,
) -> ActionOutcome:
    """Answer again from the supporting sentences only."""
    if not draft:
        return ActionOutcome(summary="There is no draft to reground.", changed=False)
    data, _ = generate(
        runtime, prompts.build_repair_messages("reground", question, passages, draft), REPAIR_SCHEMA
    )
    return ActionOutcome(
        draft=data, summary="Regrounded the answer to the supporting sentences.", llm_calls=1, changed=True
    )


def _decompose(
    *,
    question: str,
    passages: list[dict],
    runtime: Runtime,
    pipeline_input: Any,
) -> ActionOutcome:
    """Split the question into at most two sub-questions and answer each."""
    data, _ = generate(runtime, prompts.build_decomposition_messages(question), DECOMPOSITION_SCHEMA)
    sub_questions = [str(item) for item in (data.get("sub_questions") or [])][:2]
    if not sub_questions:
        return ActionOutcome(summary="The question could not be decomposed.", changed=False)

    collected: list[dict] = []
    for sub_question in sub_questions:
        if pipeline_input is None:
            break
        collected.extend(retrieve(pipeline_input, runtime, query=sub_question, top_k=2))
    if not collected:
        collected = passages

    # Compose extractively: the best sentence of each sub-question's passage.
    sentences: list[dict[str, Any]] = []
    seen: set[int] = set()
    for passage in collected:
        if passage["chunk_id"] in seen:
            continue
        seen.add(passage["chunk_id"])
        best = _best_sentence(passage["text"], sub_questions)
        if best:
            sentences.append(
                {
                    "text": best,
                    "citations": [{"chunk_id": passage["chunk_id"], "support_score": 0.8}],
                }
            )
        if len(sentences) >= 3:
            break

    if not sentences:
        return ActionOutcome(summary="The sub-questions found no supporting passage.", changed=False)

    new_draft = {
        "short_answer": sentences[0]["text"],
        "explanation": sentences,
    }
    return ActionOutcome(
        draft=new_draft,
        passages=collected,
        summary=f"Decomposed into {len(sub_questions)} sub-questions and answered each.",
        llm_calls=1,
        changed=True,
        extra={"sub_questions": sub_questions},
    )


def _repair_claims(
    *,
    question: str,
    passages: list[dict],
    draft: dict[str, Any] | None,
    claim_scores: list[Any] | None,
    runtime: Runtime,
) -> ActionOutcome:
    """Rewrite or delete the sentences that the evidence does not support."""
    if not draft:
        return ActionOutcome(summary="There is no draft to repair.", changed=False)
    unsupported = (
        sorted({score.sentence_index for score in claim_scores if not score.supported})
        if claim_scores is not None
        else None
    )
    messages = prompts.build_repair_messages("repair_claims", question, passages, draft, unsupported)
    if unsupported:
        data, _ = generate(runtime, messages, CLAIM_REPAIR_SCHEMA)
        data = merge_claim_repair(draft, unsupported, data.get("rewrites") or [])
    else:
        data, _ = generate(runtime, messages, REPAIR_SCHEMA)
    return ActionOutcome(
        draft=data,
        summary=(
            f"Repaired the unsupported sentences {unsupported}."
            if unsupported
            else "Repaired the unsupported sentences."
        ),
        llm_calls=1,
        changed=True,
    )


def merge_claim_repair(draft: dict[str, Any], unsupported: list[int], rewrites: list[dict]) -> dict[str, Any]:
    """Replace or drop only the flagged sentences; every other sentence stays as it was.

    ``rewrites`` number sentences from 1. A flagged sentence without a usable
    rewrite (deleted, missing, or not a sentence) is dropped.
    """
    flagged = set(unsupported)
    chosen: dict[int, dict] = {}
    for rewrite in rewrites:
        try:
            index = int(rewrite.get("sentence", 0)) - 1
        except (TypeError, ValueError):
            continue
        if index in flagged and index not in chosen:
            chosen[index] = rewrite
    explanation, removed = [], []
    for index, sentence in enumerate(draft.get("explanation") or []):
        if index not in flagged:
            explanation.append(sentence)
            continue
        rewrite = chosen.get(index) or {}
        text = str(rewrite.get("text", "")).strip()
        if rewrite.get("action") == "rewrite" and is_sentence(text):
            explanation.append({"text": text, "citations": list(rewrite.get("citations") or [])})
        else:
            removed.append(index)
    return {**draft, "explanation": explanation, "removed_sentence_indexes": removed}


def _regenerate_whole(
    *,
    question: str,
    passages: list[dict],
    draft: dict[str, Any] | None,
    runtime: Runtime,
) -> ActionOutcome:
    """The claim-repair ablation: rewrite the whole answer, with no pointer to the bad claims."""
    if not draft:
        return ActionOutcome(summary="There is no draft to regenerate.", changed=False)
    data, _ = generate(
        runtime, prompts.build_repair_messages("regenerate", question, passages, draft), REPAIR_SCHEMA
    )
    return ActionOutcome(
        draft=data,
        summary="Regenerated the whole answer.",
        llm_calls=1,
        changed=True,
    )


def _correct_premise(
    *,
    question: str,
    passages: list[dict],
    draft: dict[str, Any] | None,
    premise: Any,
    corrected_draft: dict[str, Any] | None,
    runtime: Runtime,
) -> ActionOutcome:
    """Name the misconception, give the textbook fact, answer the fixed question.

    When the premise check already produced a correction, it is reused, so the
    action costs no extra generator call.
    """
    if corrected_draft:
        return ActionOutcome(
            draft=corrected_draft,
            summary="Corrected the false premise using the premise check.",
            changed=True,
        )
    if not draft:
        return ActionOutcome(summary="There is no draft to correct.", changed=False)
    data, _ = generate(
        runtime, prompts.build_repair_messages("correct_premise", question, passages, draft), REPAIR_SCHEMA
    )
    return ActionOutcome(draft=data, summary="Corrected the false premise.", llm_calls=1, changed=True)


def _rescope(
    *,
    question: str,
    passages: list[dict],
    draft: dict[str, Any] | None,
    runtime: Runtime,
) -> ActionOutcome:
    """Rewrite the answer with in-scope evidence and simple words."""
    if not draft:
        return ActionOutcome(summary="There is no draft to rescope.", changed=False)
    data, _ = generate(
        runtime, prompts.build_repair_messages("rescope", question, passages, draft), REPAIR_SCHEMA
    )
    return ActionOutcome(
        draft=data, summary="Rewrote the answer inside the learner's scope.", llm_calls=1, changed=True
    )


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _expanded_query(
    question: str,
    *,
    draft: dict[str, Any] | None,
    claim_scores: list[Any] | None,
    runtime: Runtime,
) -> str:
    """The question plus the glossary terms it points at and the unsupported claim."""
    parts = [question]
    question_terms = set(tokenize(question))

    for term in runtime.glossary_terms:
        term_terms = set(tokenize(term))
        if term_terms and term_terms & question_terms:
            parts.append(term)

    if draft and claim_scores:
        unsupported = {
            score.sentence_index for score in claim_scores if not getattr(score, "supported", True)
        }
        for index, sentence in enumerate(draft.get("explanation") or []):
            if index in unsupported:
                text = (sentence.get("text") or "").strip()
                if text:
                    parts.append(text)
    return " ".join(parts)


def _best_sentence(text: str, queries: list[str]) -> str:
    """The sentence of the passage that shares the most content words with the queries."""
    query_terms: set[str] = set()
    for query in queries:
        query_terms |= set(tokenize(query))
    if not query_terms:
        return (text or "").strip()[:240]

    best = ""
    best_score = -1.0
    for sentence in _split_sentences(text):
        terms = set(tokenize(sentence))
        if not terms:
            continue
        score = len(terms & query_terms) / max(1, len(query_terms))
        if score > best_score:
            best_score = score
            best = sentence
    return best


def _split_sentences(text: str) -> list[str]:
    import re

    parts = re.split(r"(?<=[.!?])\s+", (text or "").strip())
    return [part.strip() for part in parts if part.strip()]


def supporting_passages(passages: list[dict], claim_scores: list[Any] | None) -> list[dict]:
    """The passages that at least one claim cites."""
    if not claim_scores:
        return passages
    cited = {getattr(score, "chunk_id", 0) for score in claim_scores if getattr(score, "supported", True)}
    if not cited:
        return passages
    selected = [passage for passage in passages if passage["chunk_id"] in cited]
    return selected or passages


__all__ = [
    "ACTIONS",
    "ACTION_CORRECT_PREMISE",
    "ACTION_DECOMPOSE",
    "ACTION_DEFER",
    "ACTION_RE_RETRIEVE",
    "ACTION_REGROUND",
    "ACTION_REPAIR_CLAIMS",
    "ACTION_RESCOPE",
    "ActionOutcome",
    "apply_action",
    "supporting_passages",
]
