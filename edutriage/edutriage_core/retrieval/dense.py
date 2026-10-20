"""Dense retrieval stand-in: cosine similarity over hashed token vectors.

This is the placeholder for a real embedding index (FAISS + bge-small, plan §4).
It uses the hashing trick, so it is deterministic, needs no model download and
keeps the research core dependency-free.  The interface matches what a FAISS
backend will expose, so it can be swapped without touching the caller.
"""

from __future__ import annotations

import hashlib
import math
from collections import Counter
from dataclasses import dataclass, field

from .documents import Document
from .tokenize import tokenize

DIMENSIONS = 4096


def _bucket(token: str) -> int:
    """Map a token to a fixed vector dimension (hashing trick)."""
    digest = hashlib.blake2b(token.encode("utf-8"), digest_size=8).digest()
    return int.from_bytes(digest, "big") % DIMENSIONS


@dataclass
class DenseIndex:
    """Sparse tf-idf vectors hashed into DIMENSIONS buckets."""

    chunk_ids: list[int] = field(default_factory=list)
    vectors: list[dict[int, float]] = field(default_factory=list)
    doc_freq: Counter = field(default_factory=Counter)

    @classmethod
    def build(cls, documents: list[Document]) -> "DenseIndex":
        index = cls()
        tokenised = []
        for doc in documents:
            tokens = tokenize(doc.text)
            tokenised.append(tokens)
            index.doc_freq.update(set(tokens))
        n_docs = len(documents)
        for doc, tokens in zip(documents, tokenised, strict=True):
            counts = Counter(tokens)
            vector: dict[int, float] = {}
            for term, freq in counts.items():
                df = index.doc_freq.get(term, 0) or 1
                idf = math.log((n_docs + 1) / (df + 1)) + 1.0
                weight = (1.0 + math.log(freq)) * idf
                bucket = _bucket(term)
                vector[bucket] = vector.get(bucket, 0.0) + weight
            index.chunk_ids.append(doc.chunk_id)
            index.vectors.append(_normalise(vector))
        return index

    @property
    def n_docs(self) -> int:
        return len(self.chunk_ids)

    def search(self, query_terms: list[str], top_k: int = 10) -> list[tuple[int, float]]:
        if not query_terms:
            return []
        query_vector = self._query_vector(query_terms)
        if not query_vector:
            return []
        scored = []
        for chunk_id, vector in zip(self.chunk_ids, self.vectors, strict=True):
            score = _dot(query_vector, vector)
            if score > 0:
                scored.append((chunk_id, score))
        scored.sort(key=lambda pair: (-pair[1], pair[0]))
        return scored[:top_k]

    def _query_vector(self, query_terms: list[str]) -> dict[int, float]:
        counts = Counter(query_terms)
        vector: dict[int, float] = {}
        for term, freq in counts.items():
            weight = 1.0 + math.log(freq)
            bucket = _bucket(term)
            vector[bucket] = vector.get(bucket, 0.0) + weight
        return _normalise(vector)


def _normalise(vector: dict[int, float]) -> dict[int, float]:
    norm = math.sqrt(sum(value * value for value in vector.values()))
    if norm == 0:
        return {}
    return {bucket: value / norm for bucket, value in vector.items()}


def _dot(left: dict[int, float], right: dict[int, float]) -> float:
    if len(left) > len(right):
        left, right = right, left
    return sum(value * right.get(bucket, 0.0) for bucket, value in left.items())


def build_dense_index(documents: list[Document]) -> DenseIndex:
    return DenseIndex.build(documents)


def search_dense(documents: list[Document], query: str, top_k: int = 10) -> list[tuple[int, float]]:
    """Search a document collection with the dense stand-in."""
    return DenseIndex.build(documents).search(tokenize(query), top_k)
