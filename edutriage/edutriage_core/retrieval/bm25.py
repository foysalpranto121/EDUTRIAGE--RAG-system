"""Okapi BM25 over plain documents – pure Python, no Django, no third-party deps.

The index is built from the documents handed over by the caller, so the same
code works for the tutor, for an experiment batch and for a notebook.
"""

from __future__ import annotations

import math
from collections import Counter
from dataclasses import dataclass, field

from .documents import Document
from .tokenize import tokenize

K1 = 1.5
B = 0.75


@dataclass
class Bm25Index:
    """Pre-computed BM25 statistics for a document collection."""

    chunk_ids: list[int] = field(default_factory=list)
    doc_tokens: list[list[str]] = field(default_factory=list)
    doc_len: list[int] = field(default_factory=list)
    doc_freq: Counter = field(default_factory=Counter)
    avgdl: float = 0.0

    @classmethod
    def build(cls, documents: list[Document]) -> "Bm25Index":
        index = cls()
        for doc in documents:
            tokens = tokenize(doc.text)
            index.chunk_ids.append(doc.chunk_id)
            index.doc_tokens.append(tokens)
            index.doc_len.append(len(tokens))
            index.doc_freq.update(set(tokens))
        total = sum(index.doc_len)
        index.avgdl = (total / len(index.doc_len)) if index.doc_len else 0.0
        return index

    @property
    def n_docs(self) -> int:
        return len(self.chunk_ids)

    def idf(self, term: str) -> float:
        df = self.doc_freq.get(term, 0)
        if df == 0:
            return 0.0
        return math.log(1.0 + (self.n_docs - df + 0.5) / (df + 0.5))

    def score_document(self, doc_index: int, query_terms: list[str]) -> float:
        if self.avgdl <= 0:
            return 0.0
        tokens = self.doc_tokens[doc_index]
        if not tokens:
            return 0.0
        counts = Counter(tokens)
        dl = self.doc_len[doc_index]
        score = 0.0
        for term in query_terms:
            freq = counts.get(term, 0)
            if not freq:
                continue
            denom = freq + K1 * (1.0 - B + B * dl / self.avgdl)
            score += self.idf(term) * (freq * (K1 + 1.0)) / denom
        return score

    def search(self, query_terms: list[str], top_k: int = 10) -> list[tuple[int, float]]:
        if not query_terms or not self.n_docs:
            return []
        scored = []
        for i in range(self.n_docs):
            score = self.score_document(i, query_terms)
            if score > 0:
                scored.append((self.chunk_ids[i], score))
        scored.sort(key=lambda pair: (-pair[1], pair[0]))
        return scored[:top_k]


def build_bm25_index(documents: list[Document]) -> Bm25Index:
    return Bm25Index.build(documents)


def search_bm25(documents: list[Document], query: str, top_k: int = 10) -> list[tuple[int, float]]:
    """Search a document collection with BM25. Returns ``(chunk_id, score)`` pairs."""
    return Bm25Index.build(documents).search(tokenize(query), top_k)
