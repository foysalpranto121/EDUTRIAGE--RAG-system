"""Local semantic retrieval, reciprocal-rank fusion, and cross-encoder ranking.

Optional ML packages are imported only by the two local model adapters. The
ranker itself accepts small duck-typed encoders, so ranking/scope isolation can
be tested without a GPU, model downloads, or a Django process.
"""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
from typing import Any

from edutriage_core.concurrency import MODEL_LOCK

from .bm25 import Bm25Index
from .documents import Document
from .tokenize import tokenize


class SemanticBackendUnavailable(RuntimeError):
    """A requested research retrieval component cannot execute."""


def checkpoint_fingerprint(path: str | Path) -> str:
    """Hash model contents, not a mutable model name or a file timestamp."""
    root = Path(path).resolve()
    if not root.is_dir():
        raise SemanticBackendUnavailable(f"Local model directory is missing: {root}")
    digest = hashlib.sha256()
    files = sorted(item for item in root.rglob("*") if item.is_file())
    if not files:
        raise SemanticBackendUnavailable(f"Local model directory is empty: {root}")
    for item in files:
        digest.update(item.relative_to(root).as_posix().encode("utf-8"))
        digest.update(b"\0")
        with item.open("rb") as stream:
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(block)
        digest.update(b"\0")
    return digest.hexdigest()


def document_fingerprint(documents: list[Document]) -> str:
    payload = [document.to_dict() for document in sorted(documents, key=lambda d: d.chunk_id)]
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


def normalise_vectors(raw: Any, *, expected_count: int) -> tuple[tuple[float, ...], ...]:
    """Validate the shape and finite values before normalising every vector."""
    if hasattr(raw, "tolist"):
        raw = raw.tolist()
    if len(raw) != expected_count:
        raise SemanticBackendUnavailable("Encoder returned the wrong number of vectors")
    vectors: list[tuple[float, ...]] = []
    dimensions: int | None = None
    for row in raw:
        vector = tuple(float(value) for value in row)
        if not vector or any(not math.isfinite(value) for value in vector):
            raise SemanticBackendUnavailable("Encoder returned an empty or nonfinite vector")
        if dimensions is not None and len(vector) != dimensions:
            raise SemanticBackendUnavailable("Encoder returned inconsistent vector dimensions")
        dimensions = len(vector)
        norm = math.sqrt(sum(value * value for value in vector))
        if norm <= 0:
            raise SemanticBackendUnavailable("Encoder returned a zero vector")
        vectors.append(tuple(value / norm for value in vector))
    return tuple(vectors)


def cosine(left: tuple[float, ...], right: tuple[float, ...]) -> float:
    if len(left) != len(right):
        raise SemanticBackendUnavailable("Query and document vector dimensions differ")
    return max(-1.0, min(1.0, sum(a * b for a, b in zip(left, right, strict=True))))


class LocalSentenceEncoder:
    """A CPU-first SentenceTransformer that can never fetch remote weights."""

    def __init__(
        self,
        path: str | Path,
        *,
        device: str = "cpu",
        query_instruction: str = "Represent this sentence for searching relevant passages: ",
    ) -> None:
        self.model_path = str(Path(path).resolve())
        self.model_sha256 = checkpoint_fingerprint(self.model_path)
        self.query_instruction = query_instruction
        try:
            from sentence_transformers import SentenceTransformer

            self.model = SentenceTransformer(
                self.model_path, device=device, local_files_only=True, trust_remote_code=False
            )
        except Exception as exc:
            raise SemanticBackendUnavailable(f"Local embedding model could not load: {exc}") from exc

    def encode(self, texts: list[str], *, query: bool = False) -> Any:
        inputs = [self.query_instruction + text if query else text for text in texts]
        try:
            with MODEL_LOCK:
                return self.model.encode(
                    inputs, batch_size=16, normalize_embeddings=True, show_progress_bar=False
                )
        except Exception as exc:
            raise SemanticBackendUnavailable(f"Embedding inference failed: {exc}") from exc

    def provenance(self) -> dict[str, Any]:
        return {
            "backend": "sentence_transformers",
            "model_path": self.model_path,
            "model_sha256": self.model_sha256,
            "query_instruction": self.query_instruction,
        }


class LocalCrossEncoder:
    """Score query/passage pairs with a pinned local CrossEncoder checkpoint."""

    def __init__(self, path: str | Path, *, device: str = "cpu") -> None:
        self.model_path = str(Path(path).resolve())
        self.model_sha256 = checkpoint_fingerprint(self.model_path)
        try:
            from sentence_transformers import CrossEncoder

            self.model = CrossEncoder(
                self.model_path,
                device=device,
                local_files_only=True,
                trust_remote_code=False,
                max_length=512,
            )
        except Exception as exc:
            raise SemanticBackendUnavailable(f"Local reranker could not load: {exc}") from exc

    def predict(self, pairs: list[tuple[str, str]]) -> list[float]:
        try:
            import torch

            with MODEL_LOCK:
                scores = self.model.predict(
                    pairs,
                    batch_size=16,
                    activation_fn=torch.nn.Identity(),
                    show_progress_bar=False,
                    convert_to_numpy=True,
                )
            if hasattr(scores, "tolist"):
                scores = scores.tolist()
            return [float(score) for score in scores]
        except Exception as exc:
            raise SemanticBackendUnavailable(f"Cross-encoder inference failed: {exc}") from exc

    def provenance(self) -> dict[str, Any]:
        return {
            "backend": "cross_encoder",
            "model_path": self.model_path,
            "model_sha256": self.model_sha256,
        }


def reciprocal_rank_fusion(
    rankings: list[list[int]], *, k: int = 60, weights: list[float] | None = None
) -> list[tuple[int, float]]:
    """Fuse independent ranks; repeated ids in one list never double-count."""
    if k < 1:
        raise ValueError("RRF k must be positive")
    weights = weights if weights is not None else [1.0] * len(rankings)
    if len(weights) != len(rankings) or any(not math.isfinite(w) or w < 0 for w in weights):
        raise ValueError("RRF weights must be finite, nonnegative, and match the rankings")
    combined: dict[int, float] = {}
    for ranking, weight in zip(rankings, weights, strict=True):
        if weight == 0:
            continue
        seen: set[int] = set()
        for rank, chunk_id in enumerate(ranking, start=1):
            if chunk_id in seen:
                continue
            seen.add(chunk_id)
            combined[chunk_id] = combined.get(chunk_id, 0.0) + weight / (k + rank)
    return sorted(combined.items(), key=lambda pair: (-pair[1], pair[0]))


# An embedding depends only on the model and the text, so vectors are cached
# per (model digest, text digest): a chunk shared by many learner scopes is
# encoded once.  A precomputed corpus index fills the same cache, so strict
# runs never depend on which question happened to encode a chunk first.
# Per-run execution records remain on each retriever.
_text_vectors: dict[tuple[str, str], Any] = {}


def clear_semantic_cache() -> None:
    _text_vectors.clear()


def text_sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _numpy():
    try:
        import numpy
    except ImportError:  # pragma: no cover - the semantic stack installs numpy
        return None
    return numpy


def _store(vector: tuple[float, ...]) -> Any:
    """Keep a normalised vector compactly: a float64 array when numpy is available."""
    numpy = _numpy()
    return numpy.asarray(vector, dtype=numpy.float64) if numpy is not None else vector


def preload_vectors(model_sha256: str, text_hashes: list[str], vectors: Any) -> int:
    """Load normalised vectors computed elsewhere (a precomputed corpus index)."""
    rows = normalise_vectors(vectors, expected_count=len(text_hashes))
    for digest, vector in zip(text_hashes, rows, strict=True):
        _text_vectors[(model_sha256, digest)] = _store(vector)
    return len(rows)


class SemanticRetriever:
    """BM25 + cosine candidates → RRF → cross-encoder → final top-k.

    Filtering occurs before either index or model sees a document. The Django
    adapter also prefilters held-out lessons; these optional filters defend
    direct notebook/core use of the same ranker.
    """

    def __init__(
        self,
        documents: list[Document],
        embedder: Any,
        reranker: Any = None,
        *,
        candidate_k: int = 20,
        rrf_k: int = 60,
        strict: bool = True,
        max_chapter: int | None = None,
        textbook_id: int | None = None,
        held_out_lesson_ids: set[int] | None = None,
        require_precomputed: bool = False,
        precomputed_index: dict[str, Any] | None = None,
    ) -> None:
        if candidate_k < 1 or rrf_k < 1:
            raise ValueError("Candidate count and RRF constant must be positive")
        if embedder is None or (strict and reranker is None):
            raise SemanticBackendUnavailable("Semantic retrieval requires an encoder and reranker")
        held_out = held_out_lesson_ids or set()
        self.documents = sorted(
            (
                doc
                for doc in documents
                if doc.lesson_id not in held_out
                and (max_chapter is None or doc.chapter_number <= max_chapter)
                and (textbook_id is None or doc.textbook_id == textbook_id)
            ),
            key=lambda doc: doc.chunk_id,
        )
        if len({doc.chunk_id for doc in self.documents}) != len(self.documents):
            raise ValueError("Chunk ids must be unique")
        self.embedder = embedder
        self.reranker = reranker
        self.candidate_k = candidate_k
        self.rrf_k = rrf_k
        self.strict = strict
        self.bm25 = Bm25Index.build(self.documents)
        self.content_sha256 = document_fingerprint(self.documents)
        self.executed = False
        self.fusion_executed = False
        self.reranker_executed = False
        self.fallbacks: list[str] = []
        self.require_precomputed = require_precomputed
        self.precomputed_index = precomputed_index
        self.vectors_encoded_on_demand = 0
        self._vectors: list[Any] | None = None
        self._matrix: Any = None

    def __len__(self) -> int:
        return len(self.documents)

    def _document_vectors(self) -> list[Any]:
        if self._vectors is not None:
            return self._vectors
        identity = getattr(self.embedder, "model_sha256", None)
        if not identity:
            # Unattested/fake encoders are never shared globally between instances.
            self._vectors = list(
                normalise_vectors(
                    self.embedder.encode([doc.text for doc in self.documents]),
                    expected_count=len(self.documents),
                )
            )
            return self._vectors
        keys = [(str(identity), text_sha256(doc.text)) for doc in self.documents]
        missing: dict[tuple[str, str], str] = {}
        for key, doc in zip(keys, self.documents, strict=True):
            if key not in _text_vectors and key not in missing:
                missing[key] = doc.text
        if missing and self.require_precomputed:
            raise SemanticBackendUnavailable(
                f"{len(missing)} in-scope chunks have no precomputed vector; build the semantic index "
                "for this corpus (manage.py build_semantic_index) before a research run"
            )
        if missing:
            texts = list(missing.values())
            encoded = normalise_vectors(self.embedder.encode(texts), expected_count=len(texts))
            for key, vector in zip(missing, encoded, strict=True):
                _text_vectors[key] = _store(vector)
            self.vectors_encoded_on_demand += len(missing)
        self._vectors = [_text_vectors[key] for key in keys]
        return self._vectors

    def _dense_scores(self, query_vector: tuple[float, ...]) -> list[float]:
        """Cosine similarity of the query with every in-scope chunk (vectors are unit length)."""
        vectors = self._document_vectors()
        numpy = _numpy()
        if numpy is None or not vectors or not isinstance(vectors[0], numpy.ndarray):
            return [cosine(query_vector, vector) for vector in vectors]
        if self._matrix is None:
            self._matrix = numpy.vstack(vectors)
        if self._matrix.shape[1] != len(query_vector):
            raise SemanticBackendUnavailable("Query and document vector dimensions differ")
        scores = self._matrix @ numpy.asarray(query_vector, dtype=numpy.float64)
        return [max(-1.0, min(1.0, float(score))) for score in scores]

    def rank_documents(
        self,
        query: str,
        top_k: int = 5,
        *,
        rerank: bool = True,
        bm25_weight: float = 1.0,
        dense_weight: float = 1.0,
        dense_only: bool = False,
    ) -> list[dict[str, Any]]:
        if top_k < 1 or not query.strip() or not self.documents:
            return []
        candidate_k = max(top_k, self.candidate_k)
        try:
            query_vector = normalise_vectors(self.embedder.encode([query], query=True), expected_count=1)[0]
            dense = sorted(
                (
                    (doc.chunk_id, score)
                    for doc, score in zip(self.documents, self._dense_scores(query_vector), strict=True)
                ),
                key=lambda pair: (-pair[1], pair[0]),
            )
        except SemanticBackendUnavailable:
            raise
        except Exception as exc:
            raise SemanticBackendUnavailable(f"Semantic retrieval failed: {exc}") from exc
        self.executed = True
        if dense_only:
            by_id = {doc.chunk_id: doc for doc in self.documents}
            return [
                {
                    **by_id[chunk_id].to_dict(),
                    "score": max(0.0, score),
                    "dense_score": score,
                    "relevance": max(0.0, score),
                    "bm25": 0.0,
                }
                for chunk_id, score in dense[:top_k]
            ]
        bm25 = self.bm25.search(tokenize(query), top_k=candidate_k)
        fused = reciprocal_rank_fusion(
            [[chunk_id for chunk_id, _ in bm25], [chunk_id for chunk_id, _ in dense[:candidate_k]]],
            k=self.rrf_k,
            weights=[bm25_weight, dense_weight],
        )
        self.fusion_executed = True
        # Re-rank the complete union of the independently retrieved candidates,
        # not just the already-truncated final top-k.
        by_id = {doc.chunk_id: doc for doc in self.documents}
        bm25_scores = dict(bm25)
        dense_scores = dict(dense)
        rows = [
            {
                **by_id[chunk_id].to_dict(),
                "score": score,
                "rrf_score": score,
                "bm25": bm25_scores.get(chunk_id, 0.0),
                "dense_score": dense_scores[chunk_id],
                "relevance": max(0.0, dense_scores[chunk_id]),
            }
            for chunk_id, score in fused
        ]
        if rerank and rows:
            if self.reranker is None:
                if self.strict:
                    raise SemanticBackendUnavailable("Cross-encoder reranking is unavailable")
                self.fallbacks.append("reranker_unavailable")
            else:
                try:
                    scores = self.reranker.predict([(query, row["text"]) for row in rows])
                    if len(scores) != len(rows) or any(not math.isfinite(float(v)) for v in scores):
                        raise SemanticBackendUnavailable("Reranker returned invalid scores")
                    for row, raw in zip(rows, scores, strict=True):
                        value = float(raw)
                        row["reranker_score"] = value
                        row["score"] = 1.0 / (1.0 + math.exp(-max(-700.0, min(700.0, value))))
                    rows.sort(key=lambda row: (-row["reranker_score"], -row["rrf_score"], row["chunk_id"]))
                    self.reranker_executed = True
                except Exception as exc:
                    if self.strict:
                        raise SemanticBackendUnavailable(f"Cross-encoder reranking failed: {exc}") from exc
                    self.fallbacks.append("reranker_inference_failed")
        return rows[:top_k]

    def search(self, query: str, top_k: int = 10, **kwargs: Any) -> list[tuple[int, float]]:
        return [(row["chunk_id"], row["score"]) for row in self.rank_documents(query, top_k, **kwargs)]

    def provenance(self) -> dict[str, Any]:
        return {
            "dense_backend": "sentence_transformers_cosine",
            "fusion": "reciprocal_rank_fusion" if self.fusion_executed else "dense_only",
            "rrf_k": self.rrf_k,
            "candidate_k": self.candidate_k,
            "corpus_content_sha256": self.content_sha256,
            "embedding": _model_provenance(self.embedder),
            "reranker": _model_provenance(self.reranker),
            "semantic_executed": self.executed,
            "rrf_executed": self.fusion_executed,
            "reranker_executed": self.reranker_executed,
            "precomputed_index": self.precomputed_index,
            "require_precomputed": self.require_precomputed,
            "vectors_encoded_on_demand": self.vectors_encoded_on_demand,
            "fallbacks": list(self.fallbacks),
        }


def _model_provenance(model: Any) -> dict[str, Any] | None:
    if model is None:
        return None
    method = getattr(model, "provenance", None)
    return method() if callable(method) else {"backend": "unattested_encoder", "model_sha256": None}
