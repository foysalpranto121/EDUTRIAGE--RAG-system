"""Triage signals extracted from a pipeline step."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from edutriage_core.retrieval.tokenize import tokenize

SIGNAL_NAMES: tuple[str, ...] = (
    "top_rerank_score",
    "top_bm25_score",
    "top_margin",
    "bm25_dense_agreement",
    "n_retrieved",
    "in_scope_evidence_share",
    "cited_chunk_in_scope",
    "claim_support_min",
    "claim_support_mean",
    "unsupported_claim_share",
    "answer_support",
    "false_premise_prob",
    "osr",
    "generator_confidence",
    "question_length",
    "evidence_coverage",
    "n_citations",
    "scope_evidence_share",
)


@dataclass(frozen=True)
class TriageSignals:
    values: Mapping[str, float]

    def as_dict(self) -> dict[str, float]:
        return {k: float(v) for k, v in self.values.items()}

    def get(self, name: str, default: float = 0.0) -> float:
        return float(self.values.get(name, default))

    def __getitem__(self, name: str) -> float:
        return float(self.values[name])


def extract_signals(
    *,
    question: str,
    retrieved: list[dict],
    draft: dict | None,
    claim_scores: list,
    answer_support: float,
    premise,
    scope,
    confidence: float | None,
    in_scope_chunk_ids: set[int] | None = None,
) -> TriageSignals:
    values: dict[str, float] = {n: 0.0 for n in SIGNAL_NAMES}

    if retrieved:
        scores = [r.get("score", 0.0) for r in retrieved]
        best = max(scores)
        second = sorted(scores, reverse=True)[1] if len(scores) >= 2 else None
        values["top_rerank_score"] = float(best)
        values["top_bm25_score"] = float(max(r.get("bm25", 0.0) for r in retrieved))
        values["top_margin"] = (
            float(best - (second if second is not None else best)) if second is not None else 0.0
        )
        values["bm25_dense_agreement"] = float(
            sum(1 for r in retrieved if r.get("relevance", 0.0) >= 0.5) / len(retrieved)
        )
        values["n_retrieved"] = float(len(retrieved))
        values["evidence_coverage"] = float(sum(r.get("relevance", 0.0) for r in retrieved) / len(retrieved))
        if in_scope_chunk_ids is None:
            values["in_scope_evidence_share"] = 1.0
            max_ch = max((r.get("chapter_number", 0) for r in retrieved), default=0)
            in_scope = [r for r in retrieved if r.get("chapter_number", 0) <= max_ch]
            values["scope_evidence_share"] = float(len(in_scope) / len(retrieved))
        else:
            ids = {r.get("chunk_id") for r in retrieved}
            values["in_scope_evidence_share"] = float(
                len(ids & in_scope_chunk_ids) / len(ids) if ids else 0.0
            )
            values["scope_evidence_share"] = float(len(ids & in_scope_chunk_ids) / len(ids) if ids else 0.0)

    # citations
    citations: list[dict] = []
    if draft:
        for s in draft.get("explanation", []):
            citations.extend(s.get("citations", []))
    values["n_citations"] = float(len(citations))
    if citations:
        if in_scope_chunk_ids is None:
            values["cited_chunk_in_scope"] = 1.0
        else:
            ok = sum(1 for c in citations if c.get("chunk_id") in in_scope_chunk_ids)
            values["cited_chunk_in_scope"] = float(ok / len(citations))
    else:
        values["cited_chunk_in_scope"] = 1.0

    # claim scores
    if claim_scores:
        ss = [getattr(c, "support_score", 0.0) for c in claim_scores]
        values["claim_support_min"] = float(min(ss) if ss else 0.0)
        values["claim_support_mean"] = float(sum(ss) / len(ss) if ss else 0.0)
        unsupported = sum(1 for c in claim_scores if not getattr(c, "supported", False))
        values["unsupported_claim_share"] = float(unsupported / len(claim_scores))
    values["answer_support"] = float(answer_support)

    # premise
    if premise is not None:
        contradicted = bool(getattr(premise, "contradicted", False))
        conf = float(getattr(premise, "confidence", 0.0))
        values["false_premise_prob"] = conf if contradicted else 0.0
    # scope
    if scope is not None:
        values["osr"] = float(getattr(scope, "osr", 0.0))

    values["generator_confidence"] = float(confidence) if confidence is not None else 0.0
    values["question_length"] = float(len(tokenize(question)))

    return TriageSignals(values=values)
