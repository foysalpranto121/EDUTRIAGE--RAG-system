# Search orchestrator that combines BM25 and dense results.
# Configurable weighting (defaults to 0.5 each) read from Django settings.

import logging

from .bm25 import search_bm25
from .dense import search_dense

logger = logging.getLogger(__name__)


def search(corpus_id: int, query: str, top_k: int = 10):
    """Unified search across BM25 and dense indexes.
    We pull configurable weights from Django settings (default 0.5 each).
    """
    from django.conf import settings

    BM25_WEIGHT = getattr(settings, "SEARCH_BM25_WEIGHT", 0.5)
    DENSE_WEIGHT = getattr(settings, "SEARCH_DENSE_WEIGHT", 0.5)

    bm25 = dict(search_bm25(corpus_id, query, top_k))
    dense = dict(search_dense(corpus_id, query, top_k))

    combined = {}
    for cid, score in bm25.items():
        combined[cid] = combined.get(cid, 0) + BM25_WEIGHT * score
    for cid, score in dense.items():
        combined[cid] = combined.get(cid, 0) + DENSE_WEIGHT * score

    # Return top_k sorted results
    sorted_results = sorted(combined.items(), key=lambda x: x[1], reverse=True)[:top_k]
    logger.debug(
        "Unified search results (corpus=%s, query='%s'): %s",
        corpus_id,
        query,
        sorted_results,
    )
    return sorted_results
