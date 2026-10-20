"""Search orchestrator that fuses BM25 and dense results.

Pure Python and free of Django imports: the caller supplies the documents and
the fusion weights.  The Django side owns loading chunks from the database and
passing the settings in.
"""

from __future__ import annotations

import logging

from .bm25 import Bm25Index
from .dense import DenseIndex
from .documents import Document
from .tokenize import tokenize

logger = logging.getLogger(__name__)

DEFAULT_BM25_WEIGHT = 0.5
DEFAULT_DENSE_WEIGHT = 0.5


class Retriever:
    """A BM25 index plus a dense index over the same document collection."""

    def __init__(self, documents: list[Document]):
        self.documents = list(documents)
        self.bm25 = Bm25Index.build(self.documents)
        self.dense = DenseIndex.build(self.documents)

    def __len__(self) -> int:
        return len(self.documents)

    def search(
        self,
        query: str,
        top_k: int = 10,
        bm25_weight: float = DEFAULT_BM25_WEIGHT,
        dense_weight: float = DEFAULT_DENSE_WEIGHT,
    ) -> list[tuple[int, float]]:
        """Return the ``top_k`` best ``(chunk_id, score)`` pairs for ``query``."""
        if not query or not self.documents:
            return []
        terms = tokenize(query)
        if not terms:
            return []

        bm25_scores = dict(self.bm25.search(terms, top_k=self.bm25.n_docs))
        dense_scores = dict(self.dense.search(terms, top_k=self.dense.n_docs))
        bm25_norm = _normalise_scores(bm25_scores)
        dense_norm = _normalise_scores(dense_scores)

        combined: dict[int, float] = {}
        for chunk_id, score in bm25_norm.items():
            combined[chunk_id] = combined.get(chunk_id, 0.0) + bm25_weight * score
        for chunk_id, score in dense_norm.items():
            combined[chunk_id] = combined.get(chunk_id, 0.0) + dense_weight * score

        ranked = sorted(combined.items(), key=lambda pair: (-pair[1], pair[0]))
        return [(chunk_id, round(score, 6)) for chunk_id, score in ranked[:top_k]]


def _normalise_scores(scores: dict[int, float]) -> dict[int, float]:
    """Scale a score map to 0..1 so the two scorers can be weighted against each other."""
    if not scores:
        return {}
    top = max(scores.values())
    if top <= 0:
        return {chunk_id: 0.0 for chunk_id in scores}
    return {chunk_id: score / top for chunk_id, score in scores.items()}


def search(
    documents: list[Document],
    query: str,
    top_k: int = 10,
    bm25_weight: float = DEFAULT_BM25_WEIGHT,
    dense_weight: float = DEFAULT_DENSE_WEIGHT,
) -> list[tuple[int, float]]:
    """One-shot search over a document collection."""
    return Retriever(documents).search(
        query, top_k=top_k, bm25_weight=bm25_weight, dense_weight=dense_weight
    )
