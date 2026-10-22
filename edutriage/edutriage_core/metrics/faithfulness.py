"""Independent claim and citation scoring; no internal verifier scores reused."""

from __future__ import annotations

import math
import re
from collections.abc import Callable, Mapping, Sequence


def score_faithfulness(
    explanation: Sequence[dict],
    documents: Mapping[int, str],
    scorer: Callable[[str, str], float],
    threshold: float = 0.5,
    evidence: Callable[[str], Mapping[int, str]] | None = None,
) -> dict:
    """Score each claim against its citations and the available evidence pool.

    Citation precision is individual citation support (invalid IDs count as
    incorrect); recall is the share of claims supported by their cited pool.
    The definition is recorded explicitly rather than labelled full ALCE.

    A claim is supported when any document of its evidence pool supports it:
    every document, or ``evidence(claim)`` plus the claim's citations when a
    candidate selector is given (thousands of in-scope chunks per claim are
    intractable for a large cross-encoder).
    """
    claims = [sentence for sentence in explanation if str(sentence.get("text", "")).strip()]
    if not claims:
        return {
            "claim_support_rate": None,
            "citation_precision": None,
            "citation_recall": None,
            "n_claims": 0,
            "n_citations": 0,
        }

    def supports(context, claim):
        value = float(scorer(context, claim))
        if not math.isfinite(value) or not 0 <= value <= 1:
            raise ValueError("Independent verifier must return a finite probability")
        return value >= threshold

    supported_claims = cited_claims = valid_citations = n_citations = 0
    for sentence in claims:
        text = sentence["text"]
        citations = sentence.get("citations") or []
        contexts = []
        for citation in citations:
            n_citations += 1
            context = documents.get(citation.get("chunk_id"))
            if context:
                contexts.append(context)
                valid_citations += supports(context, text)
        pool = documents if evidence is None else {**evidence(text), **cited_documents(citations, documents)}
        supported_claims += any(supports(context, text) for context in pool.values())
        cited_claims += bool(contexts) and supports("\n".join(contexts), text)
    return {
        "claim_support_rate": supported_claims / len(claims),
        "citation_precision": valid_citations / n_citations if n_citations else None,
        "citation_recall": cited_claims / len(claims),
        "n_claims": len(claims),
        "n_citations": n_citations,
        "citation_definition": "individual_support_precision_and_cited_pool_claim_recall",
    }


def cited_documents(citations: Sequence[dict], documents: Mapping[int, str]) -> dict[int, str]:
    """The cited chunks that exist in the document set."""
    return {
        citation.get("chunk_id"): documents[citation.get("chunk_id")]
        for citation in citations
        if citation.get("chunk_id") in documents
    }


def flesch_kincaid_grade(text: str) -> float | None:
    """FK grade with a documented vowel-group syllable approximation."""
    words = re.findall(r"[A-Za-z]+(?:'[A-Za-z]+)?", text)
    if not words:
        return None
    sentences = max(1, len(re.findall(r"[.!?]+(?:\s|$)", text)))
    syllables = 0
    for word in words:
        lowered = word.lower()
        count = len(re.findall(r"[aeiouy]+", lowered))
        if lowered.endswith("e") and not lowered.endswith(("le", "ye")) and count > 1:
            count -= 1
        syllables += max(1, count)
    return 0.39 * len(words) / sentences + 11.8 * syllables / len(words) - 15.59
