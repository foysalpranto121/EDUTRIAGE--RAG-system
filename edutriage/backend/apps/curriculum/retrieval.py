"""Django side of the retrieval layer.

Loads chunks from PostgreSQL, hands them to the Django-free core in
``edutriage_core.retrieval`` and caches the built index per corpus version.

A corpus version's index artifact (``data/index/corpus_<id>.json``) is a
snapshot of the documents that belong to it.  It exists so experiments stay
reproducible: the same corpus version always searches the same text.
"""

from __future__ import annotations

import hashlib
import json
import logging
from functools import lru_cache
from pathlib import Path

from django.conf import settings
from edutriage_core.retrieval.documents import Document
from edutriage_core.retrieval.search import Retriever
from edutriage_core.retrieval.semantic import (
    LocalCrossEncoder,
    LocalSentenceEncoder,
    SemanticBackendUnavailable,
    SemanticRetriever,
    clear_semantic_cache,
    document_fingerprint,
    preload_vectors,
    text_sha256,
)

from .models import Chunk, CorpusVersion, Textbook

logger = logging.getLogger(__name__)

# In-process cache: corpus id -> (content/config fingerprint, retriever).
_retriever_cache: dict[int, tuple[tuple, Retriever | SemanticRetriever]] = {}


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
        "content_sha256": document_fingerprint(documents),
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


@lru_cache(maxsize=2)
def _embedding_model(path: str, device: str, instruction: str) -> LocalSentenceEncoder:
    return LocalSentenceEncoder(path, device=device, query_instruction=instruction)


@lru_cache(maxsize=2)
def _reranker_model(path: str, device: str) -> LocalCrossEncoder:
    return LocalCrossEncoder(path, device=device)


def configured_embedder() -> LocalSentenceEncoder:
    device = str(getattr(settings, "RETRIEVAL_DEVICE", "cpu"))
    default_models = Path(getattr(settings, "VERIFIER_MODEL_DIR", Path(settings.DATA_DIR) / "models"))
    embedding_path = str(getattr(settings, "EMBEDDING_MODEL_PATH", default_models / "embedding"))
    instruction = str(
        getattr(
            settings,
            "EMBEDDING_QUERY_INSTRUCTION",
            "Represent this sentence for searching relevant passages: ",
        )
    )
    return _embedding_model(embedding_path, device, instruction)


def configured_retriever(
    documents: list[Document], *, strict: bool = False, corpus_version_id: int | None = None
) -> Retriever | SemanticRetriever:
    """Construct the selected backend over already-filtered learner documents.

    Research callers set ``strict=True``. A missing semantic stack then raises
    instead of silently producing lexical results under a semantic label, and
    every in-scope chunk must come from the corpus's precomputed semantic
    index, so results never depend on which question encoded a chunk first.
    """
    backend = getattr(settings, "RETRIEVAL_BACKEND", "lexical")
    if backend not in {"lexical", "semantic"}:
        raise ValueError(f"Unknown retrieval backend: {backend}")
    if backend == "lexical":
        if strict:
            raise SemanticBackendUnavailable("Research retrieval requires RETRIEVAL_BACKEND=semantic")
        return Retriever(documents)
    device = str(getattr(settings, "RETRIEVAL_DEVICE", "cpu"))
    default_models = Path(getattr(settings, "VERIFIER_MODEL_DIR", Path(settings.DATA_DIR) / "models"))
    reranker_path = str(getattr(settings, "RERANKER_MODEL_PATH", default_models / "reranker"))
    try:
        embedder = configured_embedder()
        index = load_semantic_index(corpus_version_id, embedder) if corpus_version_id else None
        return SemanticRetriever(
            documents,
            embedder,
            _reranker_model(reranker_path, device),
            candidate_k=int(getattr(settings, "RETRIEVAL_CANDIDATE_K", 20)),
            rrf_k=int(getattr(settings, "RETRIEVAL_RRF_K", 60)),
            strict=strict,
            require_precomputed=strict,
            precomputed_index=index,
        )
    except SemanticBackendUnavailable:
        if strict:
            raise
        logger.warning("Semantic retrieval is unavailable; using explicitly attested lexical retrieval")
        retriever = Retriever(documents)
        retriever.fallbacks.append("semantic_backend_unavailable")
        return retriever


def get_retriever(corpus_id: int, documents: list[Document]) -> Retriever | SemanticRetriever:
    """A cached retriever for a corpus version. The fingerprint invalidates it."""
    strict = bool(getattr(settings, "RESEARCH_STRICT", False))
    fingerprint = (
        document_fingerprint(documents),
        str(getattr(settings, "RETRIEVAL_BACKEND", "lexical")),
        str(getattr(settings, "EMBEDDING_MODEL_PATH", "")),
        str(getattr(settings, "RERANKER_MODEL_PATH", "")),
        int(getattr(settings, "RETRIEVAL_CANDIDATE_K", 20)),
        int(getattr(settings, "RETRIEVAL_RRF_K", 60)),
        strict,
    )
    cached = _retriever_cache.get(corpus_id)
    if cached is not None and cached[0] == fingerprint:
        return cached[1]
    retriever = configured_retriever(documents, strict=strict, corpus_version_id=corpus_id)
    _retriever_cache[corpus_id] = (fingerprint, retriever)
    return retriever


def clear_retriever_cache() -> None:
    _retriever_cache.clear()
    _loaded_semantic_indexes.clear()
    _loaded_scope_indexes.clear()
    clear_semantic_cache()
    _embedding_model.cache_clear()
    _reranker_model.cache_clear()


# ---------------------------------------------------------------------------
# Precomputed semantic index (one embedding per chunk text, per model)
# ---------------------------------------------------------------------------

#: Loaded index files, by content hash, so a worker loads each one once.
_loaded_semantic_indexes: dict[str, dict] = {}
SEMANTIC_INDEX_BATCH = 256


def semantic_index_paths(corpus_id: int, model_sha256: str) -> tuple[Path, Path]:
    stem = f"semantic_{corpus_id}_{model_sha256[:16]}"
    return index_dir() / f"{stem}.npz", index_dir() / f"{stem}.json"


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def load_semantic_index(corpus_id: int, embedder) -> dict | None:
    """Load a corpus's precomputed vectors into the shared per-text cache, when built."""
    model_sha256 = getattr(embedder, "model_sha256", None)
    if not model_sha256:
        return None
    vectors_path, sidecar_path = semantic_index_paths(corpus_id, model_sha256)
    if not vectors_path.is_file() or not sidecar_path.is_file():
        return None
    meta = json.loads(sidecar_path.read_text(encoding="utf-8"))
    digest = _file_sha256(vectors_path)
    if meta.get("vectors_sha256") != digest or meta.get("model_sha256") != model_sha256:
        raise SemanticBackendUnavailable(f"The semantic index {vectors_path} changed after it was built")
    if digest not in _loaded_semantic_indexes:
        import numpy

        with numpy.load(vectors_path, allow_pickle=False) as data:
            preload_vectors(model_sha256, [str(value) for value in data["text_sha256"]], data["vectors"])
        _loaded_semantic_indexes[digest] = {
            "path": str(vectors_path),
            "sha256": digest,
            "model_sha256": model_sha256,
            "corpus_version_id": corpus_id,
            "corpus_content_sha256": meta.get("corpus_content_sha256"),
            "texts": meta.get("texts"),
        }
    return _loaded_semantic_indexes[digest]


#: Loaded scope indexes, by file stem.
_loaded_scope_indexes: dict[str, object] = {}


def scope_index_stem(corpus_id: int, embedding_sha256: str, nlp_sha256: str) -> str:
    return f"scope_{corpus_id}_{embedding_sha256[:12]}_{nlp_sha256[:12]}"


def load_scope_index(corpus_id: int, embedding_sha256: str, nlp_sha256: str):
    """The corpus's precomputed scope index for these models, or None when not built."""
    from edutriage_core.verification.scope_index import ScopeIndex

    stem = scope_index_stem(corpus_id, embedding_sha256, nlp_sha256)
    if stem not in _loaded_scope_indexes:
        if not (index_dir() / f"{stem}.json").is_file():
            return None
        try:
            _loaded_scope_indexes[stem] = ScopeIndex.load(index_dir(), stem)
        except ValueError as exc:
            raise SemanticBackendUnavailable(str(exc)) from exc
    return _loaded_scope_indexes[stem]


def build_scope_index(corpus_id: int, *, progress=None) -> dict:
    """Parse, lemmatise and embed the scope check's references once for a corpus."""
    import spacy
    from edutriage_core.retrieval.semantic import checkpoint_fingerprint
    from edutriage_core.retrieval.tokenize import tokenize
    from edutriage_core.verification.scope_index import ScopeIndex

    from .models import GlossaryTerm

    corpus = CorpusVersion.objects.get(pk=corpus_id)
    documents = sorted(corpus_documents(corpus_id), key=lambda doc: doc.chunk_id)
    nlp_path = Path(settings.SCOPE_NLP_MODEL_PATH)
    nlp = spacy.load(nlp_path, exclude=["ner"])
    nlp_sha256 = checkpoint_fingerprint(nlp_path)
    embedder = configured_embedder()
    terms: set[str] = set()
    for doc in documents:
        terms.update(tokenize(doc.text))
    terms.update(
        GlossaryTerm.objects.filter(textbook__in=corpus.textbooks.all()).values_list("term", flat=True)
    )
    strings, lemmas, vectors, text_ids = ScopeIndex.build(
        [doc.text for doc in documents],
        nlp=nlp,
        encode=lambda texts: embedder.encode(texts),
        extra_terms=sorted(terms),
        progress=progress,
    )
    stem = scope_index_stem(corpus_id, embedder.model_sha256, nlp_sha256)
    _loaded_scope_indexes.pop(stem, None)
    return ScopeIndex.save(
        index_dir(),
        stem,
        strings=strings,
        lemmas=lemmas,
        vectors=vectors,
        text_ids=text_ids,
        meta={
            "corpus_version_id": corpus_id,
            "corpus_content_sha256": document_fingerprint(documents),
            "embedding_sha256": embedder.model_sha256,
            "scope_nlp_sha256": nlp_sha256,
            "embedding_device": settings.RETRIEVAL_DEVICE,
            "glossary_terms_included": True,
            "corpus_tokens_included": True,
        },
    )


def build_semantic_index(corpus_id: int, *, progress=None) -> dict:
    """Embed every distinct chunk text of a corpus once, in chunk-id order, and save it."""
    import numpy

    embedder = configured_embedder()
    documents = sorted(corpus_documents(corpus_id), key=lambda doc: doc.chunk_id)
    texts: dict[str, str] = {}
    for doc in documents:
        texts.setdefault(text_sha256(doc.text), doc.text)
    hashes, values = list(texts), list(texts.values())
    batches = []
    for start in range(0, len(values), SEMANTIC_INDEX_BATCH):
        batches.append(numpy.asarray(embedder.encode(values[start : start + SEMANTIC_INDEX_BATCH])))
        if progress is not None:
            progress(min(start + SEMANTIC_INDEX_BATCH, len(values)), len(values))
    vectors = numpy.vstack(batches).astype(numpy.float32) if batches else numpy.zeros((0, 0), numpy.float32)
    vectors_path, sidecar_path = semantic_index_paths(corpus_id, embedder.model_sha256)
    vectors_path.parent.mkdir(parents=True, exist_ok=True)
    partial = vectors_path.with_name(vectors_path.stem + ".partial.npz")
    numpy.savez(partial, text_sha256=numpy.asarray(hashes), vectors=vectors)
    partial.replace(vectors_path)
    meta = {
        "schema_version": 1,
        "corpus_version_id": corpus_id,
        "corpus_content_sha256": document_fingerprint(documents),
        "chunks": len(documents),
        "texts": len(hashes),
        "dimensions": int(vectors.shape[1]) if vectors.size else 0,
        "model_sha256": embedder.model_sha256,
        "model_path": embedder.model_path,
        "encode_order": "distinct chunk texts in ascending chunk id, batches of 256",
        "vectors_sha256": _file_sha256(vectors_path),
    }
    sidecar_path.write_text(json.dumps(meta, indent=2), encoding="utf-8")
    _loaded_semantic_indexes.pop(meta["vectors_sha256"], None)
    return {**meta, "path": str(vectors_path)}


def corpus_documents(corpus_id: int, max_chapter: int | None = None) -> list[Document]:
    """The documents of a corpus version: the artifact if it is current, else the database."""
    corpus = CorpusVersion.objects.get(pk=corpus_id)
    payload = read_index_artifact(corpus_id)
    if payload is not None:
        documents = [Document.from_dict(entry) for entry in payload.get("documents", [])]
        current_documents = documents_for_corpus(corpus)
        # Content hashes detect equal-length edits and changed hold-out sets;
        # legacy count/max-id/length fingerprints cannot detect those changes.
        if document_fingerprint(documents) == document_fingerprint(current_documents):
            if max_chapter is None:
                return documents
            return [doc for doc in documents if doc.chapter_number <= max_chapter]
        logger.info("Index artifact for corpus %s is stale; using the database", corpus_id)
        if getattr(settings, "RESEARCH_STRICT", False):
            raise SemanticBackendUnavailable(
                "The stored corpus artifact differs from current text; rebuild or freeze the corpus first"
            )
        if max_chapter is None:
            return current_documents
        return [doc for doc in current_documents if doc.chapter_number <= max_chapter]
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
