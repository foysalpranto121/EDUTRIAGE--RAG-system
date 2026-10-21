"""Retrieval package for EduTriage core.

Pure Python, Django-free: the caller hands over the documents and gets ranked
``(chunk_id, score)`` pairs back.
"""

from .bm25 import Bm25Index, build_bm25_index, search_bm25
from .dense import DenseIndex, build_dense_index, search_dense
from .documents import Document
from .search import Retriever, search
from .semantic import SemanticBackendUnavailable, SemanticRetriever, reciprocal_rank_fusion
from .tokenize import tokenize

__all__ = [
    "Bm25Index",
    "DenseIndex",
    "Document",
    "Retriever",
    "SemanticBackendUnavailable",
    "SemanticRetriever",
    "build_bm25_index",
    "build_dense_index",
    "search",
    "search_bm25",
    "search_dense",
    "reciprocal_rank_fusion",
    "tokenize",
]
