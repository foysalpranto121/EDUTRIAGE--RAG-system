# Dense embedding search utilities (placeholder).
# In a real system this would use a transformer model (e.g. BGE) to embed
# chunk texts and store them in a FAISS index.  For now we provide a very
# lightweight implementation that returns empty results but maintains the
# same API as the BM25 utilities.

import logging
from typing import List, Tuple

logger = logging.getLogger(__name__)

def build_dense_index(corpus_id: int) -> None:
    """Placeholder for building a dense vector index.
    No‑op for now – logs the call so the background task can be wired.
    """
    logger.info("[Dense] build_dense_index called for corpus %s (no‑op)", corpus_id)

def search_dense(corpus_id: int, query: str, top_k: int = 10) -> List[Tuple[int, float]]:
    """Placeholder dense search – always returns an empty list.
    The real implementation would encode *query* and perform a nearest‑neighbor
    lookup against the FAISS index.
    """
    logger.debug("[Dense] search_dense called for corpus %s, query=%s (no‑op)", corpus_id, query)
    return []
