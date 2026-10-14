# BM25 search utilities using Whoosh (pure python).
# This is a lightweight implementation that builds an in‑memory index
# from Chunk objects of a given CorpusVersion and provides a simple
# `search(query, top_k=10)` function.

import logging
from typing import List, Tuple

from whoosh.analysis import StemmingAnalyzer
from whoosh.fields import ID, NUMERIC, TEXT, Schema
from whoosh.index import create_in, open_dir
from whoosh.qparser import MultifieldParser

from django.conf import settings
from django.db import connections

from ..apps.curriculum.models import Chunk, CorpusVersion

logger = logging.getLogger(__name__)

INDEX_ROOT = getattr(settings, "BM25_INDEX_ROOT", "bm25_index")

def _build_schema() -> Schema:
    return Schema(
        id=ID(stored=True, unique=True),
        text=TEXT(analyzer=StemmingAnalyzer(), stored=True),
        lesson_id=NUMERIC(stored=True),
    )

def _get_index_path(corpus_id: int) -> str:
    import os
    return os.path.join(INDEX_ROOT, f"corpus_{corpus_id}")

def build_bm25_index(corpus_id: int) -> None:
    """Create (or rebuild) a Whoosh BM25 index for the given ``corpus_id``.
    The index lives under ``BM25_INDEX_ROOT`` and is recreated from all
    ``Chunk`` rows that belong to textbooks linked to the ``CorpusVersion``.
    ``held_out_lessons`` are omitted automatically via the ``Chunk`` query.
    """
    import os
    index_path = _get_index_path(corpus_id)
    os.makedirs(index_path, exist_ok=True)
    schema = _build_schema()
    ix = create_in(index_path, schema)
    writer = ix.writer()
    corpus = CorpusVersion.objects.get(pk=corpus_id)
    # Exclude held‑out lessons
    held_out = corpus.held_out_lessons.values_list("id", flat=True)
    chunks = Chunk.objects.filter(
        lesson__in=corpus.textbooks.all().prefetch_related("chapters__lessons__chunks").values_list("chapters__lessons__id", flat=True)
    ).exclude(lesson_id__in=held_out)
    for c in chunks.iterator():
        writer.add_document(id=str(c.id), text=c.text, lesson_id=c.lesson_id)
    writer.commit()
    logger.info("BM25 index built for corpus %s (%d chunks)", corpus_id, chunks.count())

def search_bm25(corpus_id: int, query: str, top_k: int = 10) -> List[Tuple[int, float]]:
    """Search the BM25 index for *query* returning a list of ``(chunk_id, score)``.
    If the index does not exist we build it on‑the‑fly (best‑effort).
    """
    index_path = _get_index_path(corpus_id)
    if not os.path.isdir(index_path):
        logger.warning("BM25 index missing for corpus %s – building on‑demand", corpus_id)
        build_bm25_index(corpus_id)
    ix = open_dir(index_path)
    qp = MultifieldParser(["text"], schema=ix.schema)
    q = qp.parse(query)
    with ix.searcher() as searcher:
        results = searcher.search(q, limit=top_k)
        return [(int(r["id"]), r.score) for r in results]
