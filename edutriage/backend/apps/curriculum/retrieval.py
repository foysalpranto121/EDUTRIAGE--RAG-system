"""Django side of the retrieval layer.

Loads chunks from PostgreSQL, hands them to the Django-free core in
``edutriage_core.retrieval`` and caches the built index per corpus version.

A corpus version's index artifact (``data/index/corpus_<id>.json``) is a
snapshot of the documents that belong to it.  It exists so experiments stay
reproducible: the same corpus version always searches the same text.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

from django.conf import settings
from edutriage_core.retrieval.documents import Document
from edutriage_core.retrieval.search import Retriever

from .models import Chunk, CorpusVersion, Textbook

logger = logging.getLogger(__name__)

# In-process cache: corpus id -> (fingerprint, retriever).  The fingerprint is a
# cheap signal that the corpus changed, so a rebuilt index is not served stale.
_retriever_cache: dict[int, tuple[tuple[int, int, int], Retriever]] = {}


# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------


def index_dir() -> Path:
    return Path(settings.DATA_DIR) / "index"


def index_path_for(corpus_id: int) -> Path:
    return index_dir() / f"corpus_{corpus_id}.json"


# ---------------------------------------------------------------------------
# Documents
# ---------------------------------------------------------------------------


def _documents_from_queryset(queryset) -> list[Document]:
    return [
        Document(
            chunk_id=chunk.id,
            text=chunk.text,
            lesson_id=chunk.lesson_id,
            chapter_number=chunk.lesson.chapter.number,
            textbook_id=chunk.lesson.chapter.textbook_id,
        )
        for chunk in queryset
    ]


def documents_for_corpus(corpus: CorpusVersion, max_chapter: int | None = None) -> list[Document]:
    """Chunks of the corpus's textbooks, minus the held-out lessons, within the learner scope."""
    queryset = (
        Chunk.objects.filter(lesson__chapter__textbook__in=corpus.textbooks.all())
        .exclude(lesson__in=corpus.held_out_lessons.all())
        .select_related("lesson__chapter")
        .order_by("lesson__chapter__number", "lesson__order", "order", "id")
    )
    if max_chapter is not None:
        queryset = queryset.filter(lesson__chapter__number__lte=max_chapter)
    return _documents_from_queryset(queryset)


def documents_for_textbook(textbook: Textbook, max_chapter: int | None = None) -> list[Document]:
    """Chunks of one textbook, within the learner scope."""
    queryset = (
        Chunk.objects.filter(lesson__chapter__textbook=textbook)
        .select_related("lesson__chapter")
        .order_by("lesson__chapter__number", "lesson__order", "order", "id")
    )
    if max_chapter is not None:
        queryset = queryset.filter(lesson__chapter__number__lte=max_chapter)
    return _documents_from_queryset(queryset)


def documents_for_scope(
    corpus: CorpusVersion | None,
    textbook: Textbook | None,
    max_chapter: int | None = None,
) -> list[Document]:
    """The documents a pipeline run may search: the corpus, or the plain textbook.

    A tutor question is always about one textbook, so a corpus is narrowed to
    that textbook; the held-out lessons are already excluded by the corpus.
    """
    if corpus is not None:
        documents = documents_for_corpus(corpus, max_chapter=max_chapter)
        if textbook is not None:
            documents = [doc for doc in documents if doc.textbook_id == textbook.id]
        return documents
    if textbook is not None:
        return documents_for_textbook(textbook, max_chapter=max_chapter)
    return []


# ---------------------------------------------------------------------------
# Index artifact
# ---------------------------------------------------------------------------


def load_index_artifact(corpus_id: int) -> list[Document] | None:
    """Read the stored documents of a corpus version, or None when there is no artifact."""
    payload = read_index_artifact(corpus_id)
    if payload is None:
        return None
    documents = [Document.from_dict(entry) for entry in payload.get("documents", [])]
    logger.info("Loaded index artifact for corpus %s (%d chunks)", corpus_id, len(documents))
    return documents


def read_index_artifact(corpus_id: int) -> dict | None:
    """The raw artifact of a corpus version, or None when there is none."""
    path = index_path_for(corpus_id)
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        logger.warning("Index artifact for corpus %s is unreadable; rebuilding", corpus_id)
        return None


def corpus_fingerprint(corpus: CorpusVersion) -> tuple[int, int, int]:
    """A cheap change signal for the chunks of a corpus version.

    The index artifact stores this fingerprint, so a corpus that gained, lost
    or changed a chunk is rebuilt from the database instead of being searched
    with a stale snapshot.
    """
    from django.db.models import Count, Max, Sum
    from django.db.models.functions import Length

    totals = (
        Chunk.objects.filter(lesson__chapter__textbook__in=corpus.textbooks.all())
        .exclude(lesson__in=corpus.held_out_lessons.all())
        .aggregate(count=Count("id"), max_id=Max("id"), text_length=Sum(Length("text")))
    )
    return (totals["count"] or 0, totals["max_id"] or 0, totals["text_length"] or 0)


def save_index_artifact(corpus: CorpusVersion, documents: list[Document]) -> Path:
    """Store the documents of a corpus version so later runs search the same text."""
    path = index_path_for(corpus.id)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "corpus_id": corpus.id,
        "name": corpus.name,
        "chunk_count": len(documents),
        "fingerprint": list(corpus_fingerprint(corpus)),
        "documents": [doc.to_dict() for doc in documents],
    }
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return path


# ---------------------------------------------------------------------------
# Retrievers
# ---------------------------------------------------------------------------


def _fingerprint(documents: list[Document]) -> tuple[int, int, int]:
    """A cheap change signal for a document collection.

    Chunk count alone is not enough: a corpus can be rebuilt with the same
    number of chunks but different text, and the old index would then be
    served.  The highest chunk id and the total text length catch that.
    """
    if not documents:
        return (0, 0, 0)
    return (
        len(documents),
        max(doc.chunk_id for doc in documents),
        sum(len(doc.text) for doc in documents),
    )


def get_retriever(corpus_id: int, documents: list[Document]) -> Retriever:
    """A cached retriever for a corpus version. The fingerprint invalidates it."""
    fingerprint = _fingerprint(documents)
    cached = _retriever_cache.get(corpus_id)
    if cached is not None and cached[0] == fingerprint:
        return cached[1]
    retriever = Retriever(documents)
    _retriever_cache[corpus_id] = (fingerprint, retriever)
    return retriever


def clear_retriever_cache() -> None:
    _retriever_cache.clear()


def corpus_documents(corpus_id: int, max_chapter: int | None = None) -> list[Document]:
    """The documents of a corpus version: the artifact if it is current, else the database."""
    corpus = CorpusVersion.objects.get(pk=corpus_id)
    payload = read_index_artifact(corpus_id)
    if payload is not None:
        stored = payload.get("fingerprint")
        if stored is None or tuple(stored) == corpus_fingerprint(corpus):
            documents = [Document.from_dict(entry) for entry in payload.get("documents", [])]
            if max_chapter is None:
                return documents
            return [doc for doc in documents if doc.chapter_number <= max_chapter]
        logger.info("Index artifact for corpus %s is stale; using the database", corpus_id)
    return documents_for_corpus(corpus, max_chapter=max_chapter)


def search_corpus(corpus_id: int, query: str, top_k: int = 10) -> list[tuple[int, float]]:
    """Search a corpus version. Returns ``(chunk_id, score)`` pairs."""
    documents = corpus_documents(corpus_id)
    if not documents:
        return []
    retriever = get_retriever(corpus_id, documents)
    return retriever.search(
        query,
        top_k=top_k,
        bm25_weight=getattr(settings, "SEARCH_BM25_WEIGHT", 0.5),
        dense_weight=getattr(settings, "SEARCH_DENSE_WEIGHT", 0.5),
    )
