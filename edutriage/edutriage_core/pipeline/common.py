"""
Shared pieces of the real pipeline: the runtime, the retrieval and generation
calls, and the conversion of a draft into the contract's output.

Everything here is duck-typed on purpose.  The generator is whatever object
can answer ``client.chat(messages, json_schema=...)`` - the llama.cpp client
in production, the stub server in the tests.  The verifier is whatever object
has the four check methods.  That keeps ``edutriage_core`` free of imports
that would drag a model stack into the Django process.
"""

from __future__ import annotations

import re
import time
from collections.abc import Callable
from copy import copy
from dataclasses import dataclass, field
from typing import Any

from edutriage_core.contract.schemas import (
    CitationOut,
    CostOut,
    DeferralOut,
    ExplanationSentenceOut,
    PipelineInput,
    PipelineOutput,
    PremiseOut,
    TraceSink,
    TraceStep,
)
from edutriage_core.generation import prompts
from edutriage_core.generation.client import Completion, LlamaClient
from edutriage_core.generation.errors import LLMError
from edutriage_core.generation.schemas import with_citable_chunks
from edutriage_core.retrieval.search import rank_documents

# The gate lives in edutriage_core.gate; it is imported lazily inside the
# functions that need it so that a missing optional package cannot break the
# import of this module.
from edutriage_core.verification.checks import VerifierFacade, build_verifier

DEFAULT_TOP_K = 5
DEFAULT_BUDGET = 2
DEFAULT_LAMBDA_HAT = 0.5
DEFAULT_ALPHA = 0.10

#: Every action the pipeline knows.
ALL_ACTIONS = (
    "accept",
    "re_retrieve",
    "reground",
    "decompose",
    "repair_claims",
    "correct_premise",
    "rescope",
    "defer",
)

#: The actions that are specific to education (proposal section 5.1).
EDUCATION_ACTIONS = ("correct_premise", "rescope")


@dataclass(frozen=True)
class Variant:
    """Which parts of the method a run uses.

    The full pipeline, the ``B9 generic triage`` baseline and the ablations of
    proposal section 7.2 share one control loop; the variant says which stages
    and which actions the run may use.  That keeps the comparison honest: the
    systems differ in the method, not in the code that runs them.

    ``gate`` False releases every final candidate (the no-gate ablation).
    ``verifier`` ``"self_critique"`` replaces the external claim and answer
    verifiers with the generator judging its own answer (the RQ2 ablation).
    ``claim_repair`` ``"whole"`` replaces targeted claim repair with
    regenerating the whole answer.
    """

    name: str = "edutriage"
    premise_check: bool = True
    scope_check: bool = True
    allowed_actions: tuple[str, ...] = ALL_ACTIONS
    gate: bool = True
    verifier: str = "external"
    claim_repair: str = "claims"

    @property
    def education_specific(self) -> bool:
        return self.premise_check or self.scope_check


#: The generic baseline: no false-premise check, no scope check, no
#: education-specific actions (proposal Table 4, B9).
GENERIC_VARIANT = Variant(
    name="generic",
    premise_check=False,
    scope_check=False,
    allowed_actions=(
        "accept",
        "re_retrieve",
        "reground",
        "decompose",
        "repair_claims",
        "defer",
    ),
)


@dataclass
class Runtime:
    """Everything the real pipelines need that is not part of the contract."""

    client: Any = None
    verifier: Any = None
    policy: Any = None
    lambda_hat: float = DEFAULT_LAMBDA_HAT
    alpha: float = DEFAULT_ALPHA
    calibrator: dict[str, Any] | None = None
    budget: int = DEFAULT_BUDGET
    top_k: int = DEFAULT_TOP_K
    glossary: dict[str, str] = field(default_factory=dict)
    in_scope_vocabulary: set[str] = field(default_factory=set)
    rerank: Callable[[str, list[dict]], list[dict]] | None = None
    verifier_backend: str = "lexical"
    retriever: Any = None
    seed: int = 42
    strict_research: bool = False
    provenance: dict[str, Any] = field(default_factory=dict)
    router: Any = None
    generation_options: tuple[str, ...] = ()
    #: Proposal §6: systems answer open-form questions; the options are kept for
    #: scoring only.  True shows them to the generator (a declared deviation).
    show_answer_options: bool = False

    def __post_init__(self) -> None:
        if self.client is None:
            self.client = LlamaClient()
        if self.verifier is None:
            self.verifier, self.verifier_backend = build_verifier("lexical")

    # ------------------------------------------------------------------
    # Convenience accessors
    # ------------------------------------------------------------------

    @property
    def glossary_terms(self) -> set[str]:
        return {term.lower() for term in self.glossary}

    def call_budget(self) -> int:
        """The maximum number of generator calls for one run: ``2 + B``."""
        return 2 + max(0, self.budget)


def runtime_for_input(pipeline_input: PipelineInput, runtime: Runtime | None = None) -> Runtime:
    """Bind public choices to this run, never leak them into a reused runtime.

    Only generation consumes this field: retrieval, router and verifier inputs
    retain the original question. Shared model/client objects are not copied.
    Unless the runtime shows answer options, the generator never sees them.
    """
    bound = copy(runtime or Runtime())
    options = (
        getattr(pipeline_input, "options", None) if getattr(bound, "show_answer_options", False) else None
    )
    bound.generation_options = prompts.answer_options(options)
    return bound


# ---------------------------------------------------------------------------
# Trace helper
# ---------------------------------------------------------------------------


def emit(
    sink: TraceSink,
    run_id: str,
    order: int,
    stage: str,
    summary: str,
    duration_ms: int = 0,
    *,
    round_: int = 0,
    action: str | None = None,
    signals: dict[str, Any] | None = None,
    decision: Any = None,
    payload: dict[str, Any] | None = None,
) -> None:
    """Write one trace step."""
    sink(
        run_id,
        TraceStep(
            order=order,
            stage=stage,
            round=round_,
            action=action,
            started_at=time.time(),
            duration_ms=duration_ms,
            summary=summary,
            signals=signals or {},
            decision=decision,
            payload=payload,
        ),
    )


# ---------------------------------------------------------------------------
# Retrieval
# ---------------------------------------------------------------------------


def retrieve(
    pipeline_input: PipelineInput,
    runtime: Runtime,
    *,
    top_k: int | None = None,
    bm25_weight: float = 0.5,
    dense_weight: float = 0.5,
    query: str | None = None,
    rerank: bool = True,
) -> list[dict]:
    """Rank the documents the caller supplied.

    The documents already have the learner's scope and the held-out lessons
    removed (contract v1.3), so the pipeline never has to filter them again.
    """
    if runtime.retriever is not None:
        return runtime.retriever.rank_documents(
            query or pipeline_input.question,
            top_k=top_k or runtime.top_k,
            rerank=rerank,
            dense_only=bm25_weight == 0,
        )
    results = rank_documents(
        pipeline_input.documents,
        query or pipeline_input.question,
        top_k=top_k or runtime.top_k,
        bm25_weight=bm25_weight,
        dense_weight=dense_weight,
    )
    if rerank and runtime.rerank is not None and results:
        results = runtime.rerank(query or pipeline_input.question, results)
    return results


# ---------------------------------------------------------------------------
# Generation
# ---------------------------------------------------------------------------


def generate(
    runtime: Runtime,
    messages: list[dict[str, str]],
    schema: dict[str, Any],
    *,
    max_tokens: int = 768,
) -> tuple[dict[str, Any], Completion]:
    """One generator call with a constrained JSON schema.

    Returns the parsed object and the raw completion, so the caller can count
    the tokens and read the mean log-probability.  The schemas bound every
    array and string, so a complete object fits well inside ``max_tokens``.
    """
    # Citations must name a passage the prompt shows (no-op for prompts without passages).
    schema = with_citable_chunks(schema, prompts.passage_ids(messages))
    completion = runtime.client.chat(
        prompts.with_answer_options(messages, getattr(runtime, "generation_options", ())),
        json_schema=schema,
        temperature=0.0,
        max_tokens=max_tokens,
        seed=runtime.seed,
    )
    data = completion.data
    if data is None:
        choices = (completion.raw or {}).get("choices") or [{}]
        truncated = choices[0].get("finish_reason") == "length"
        raise LLMError(
            f"The generator's answer was cut off at {max_tokens} tokens."
            if truncated
            else "The generator did not return a JSON object.",
            detail=(completion.text or "")[:200],
        )
    short_answer = data.get("short_answer")
    if isinstance(short_answer, str):
        resolved = prompts.resolve_answer_selection(short_answer, getattr(runtime, "generation_options", ()))
        if resolved != short_answer:
            # All downstream support/faithfulness checks must judge the chosen
            # answer text, not an uninterpretable letter. Keep the completion's
            # original data unchanged and retain the public transformation.
            data = {**data, "short_answer": resolved}
            if hasattr(runtime, "provenance"):
                runtime.provenance.setdefault("answer_option_selections", []).append(
                    {"raw_selection": short_answer, "option_text": resolved}
                )
    explanation = data.get("explanation")
    if isinstance(explanation, list):
        # A small model sometimes copies a passage label ("[chunk 12]") into its text, or emits
        # a bare marker ("[0]") as a whole sentence. Citations are structured, so labels go.
        cleaned = [
            {**s, "text": strip_passage_labels(str(s.get("text", "")))}
            for s in explanation
            if isinstance(s, dict)
        ]
        kept = [s for s in cleaned if is_sentence(s["text"])]
        if kept != explanation:
            data = {**data, "explanation": kept}
            if hasattr(runtime, "provenance"):
                dropped = runtime.provenance.get("non_sentences_dropped", 0)
                runtime.provenance["non_sentences_dropped"] = dropped + len(explanation) - len(kept)
    if isinstance(data.get("short_answer"), str):
        data = {**data, "short_answer": strip_passage_labels(data["short_answer"])}
    return data, completion


_PASSAGE_LABEL = re.compile(r"\[\s*chunks?\s*:?\s*[\d,\s]*\]", re.IGNORECASE)
_IDS = r"chunks?\s+\d+(?:\s*(?:,|and)\s*\d+)*"
# References to the prompt's passages written into a sentence ("as stated in chunk 12",
# "Chunk 12 states that", "according to chunk 12,", "(chunk 12)"). The claim checker
# rightly finds such a sentence unsupported: the passage says nothing about "chunk 12".
_CHUNK_REFERENCE = re.compile(
    rf",?\s*\(?\b(?:as\s+)?(?:stated|mentioned|explained|described|noted|shown|said|given)\s+in\s+{_IDS}\)?"
    rf"|\b(?:according\s+to|as\s+per|per|see)\s+{_IDS},?"
    rf"|\b{_IDS}\s+(?:states?|mentions?|explains?|describes?|says?|notes?|shows?|indicates?)"
    r"(?:\s+that)?\s*[:,]?"
    rf"|\(\s*{_IDS}\s*\)",
    re.IGNORECASE,
)


def strip_passage_labels(text: str) -> str:
    """Remove copied prompt labels ("[chunk 12]") and references to chunks from generated text."""
    text = _CHUNK_REFERENCE.sub("", _PASSAGE_LABEL.sub("", text))
    text = re.sub(r"\s{2,}", " ", text)
    text = re.sub(r"\s+([.,;:!?])", r"\1", text).strip()
    # "Chunk 12 states 'Clouds form ...'" leaves a quoted sentence.
    if len(text) > 2 and text[0] in "'\"" and text.rstrip(".")[-1:] == text[0]:
        text = text[1:].rstrip(".").rstrip(text[0]).strip()
        text = text if text.endswith((".", "!", "?")) else text + "."
    return text[:1].upper() + text[1:]


def is_sentence(text: str) -> bool:
    """Has at least two words: not a bare marker such as "[0]" or "[chunk 12]"."""
    return len(re.findall(r"[^\W\d_]{2,}", text)) >= 2


def draft_messages(question: str, passages: list[dict]) -> list[dict[str, str]]:
    return prompts.build_draft_messages(question, passages)


# ---------------------------------------------------------------------------
# Evidence helpers
# ---------------------------------------------------------------------------


def evidence_texts(passages: list[dict]) -> list[str]:
    return [passage["text"] for passage in passages]


def evidence_pairs(passages: list[dict]) -> list[tuple[int, str]]:
    return [(passage["chunk_id"], passage["text"]) for passage in passages]


def passages_by_id(passages: list[dict]) -> dict[int, dict]:
    return {passage["chunk_id"]: passage for passage in passages}


def chunk_text_for(passages: list[dict], chunk_id: int) -> str:
    passage = passages_by_id(passages).get(chunk_id)
    return passage["text"] if passage else ""


# ---------------------------------------------------------------------------
# Output construction
# ---------------------------------------------------------------------------


def _citation(chunk_id: int, score: float) -> CitationOut:
    return CitationOut(
        chunk_id=chunk_id,
        support_score=round(max(0.0, min(1.0, score)), 3),
        label=f"Chunk {chunk_id}",
    )


def explanation_from_draft(draft: dict) -> list[ExplanationSentenceOut]:
    """Turn the generator's explanation into the contract's sentences."""
    sentences: list[ExplanationSentenceOut] = []
    for sentence in draft.get("explanation") or []:
        text = (sentence.get("text") or "").strip()
        if not text:
            continue
        citations = [
            _citation(int(citation.get("chunk_id", 0)), float(citation.get("support_score", 0.0)))
            for citation in sentence.get("citations") or []
            if citation.get("chunk_id") is not None
        ]
        sentences.append(ExplanationSentenceOut(text=text, citations=citations))
    return sentences


def output_from_draft(
    draft: dict,
    *,
    passages: list[dict],
    reliability: float,
    lambda_hat: float,
    cost: CostOut,
    failure_type: str | None = None,
    premise: PremiseOut | None = None,
) -> PipelineOutput:
    """Build an answered output from a draft."""
    short_answer = (draft.get("short_answer") or "").strip()
    return PipelineOutput(
        outcome="premise_corrected" if premise else "answered",
        short_answer=short_answer,
        explanation=explanation_from_draft(draft),
        premise=premise,
        reliability_score=round(reliability, 4),
        gate_threshold=round(lambda_hat, 4),
        released=True,
        failure_type=failure_type,
        cost=cost,
    )


def deferral_output(
    *,
    reason: str,
    message: str,
    nearest_lesson_id: int | None,
    reliability: float,
    lambda_hat: float,
    cost: CostOut,
    failure_type: str | None = None,
) -> PipelineOutput:
    """Build a deferral output."""
    return PipelineOutput(
        outcome="deferred",
        short_answer="",
        reliability_score=round(reliability, 4),
        gate_threshold=round(lambda_hat, 4),
        released=False,
        failure_type=failure_type,
        deferral=DeferralOut(
            reason=reason,
            message=message,
            nearest_lesson_id=nearest_lesson_id or None,
        ),
        cost=cost,
    )


def nearest_lesson(passages: list[dict]) -> int | None:
    for passage in passages:
        if passage.get("lesson_id"):
            return int(passage["lesson_id"])
    return None


__all__ = [
    "ALL_ACTIONS",
    "DEFAULT_ALPHA",
    "DEFAULT_BUDGET",
    "DEFAULT_LAMBDA_HAT",
    "DEFAULT_TOP_K",
    "EDUCATION_ACTIONS",
    "GENERIC_VARIANT",
    "Runtime",
    "Variant",
    "VerifierFacade",
    "build_verifier",
    "chunk_text_for",
    "deferral_output",
    "draft_messages",
    "emit",
    "evidence_pairs",
    "evidence_texts",
    "explanation_from_draft",
    "generate",
    "nearest_lesson",
    "output_from_draft",
    "passages_by_id",
    "retrieve",
    "runtime_for_input",
]
