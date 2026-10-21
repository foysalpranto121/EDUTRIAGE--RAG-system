"""Semantic ranking semantics, model isolation, and fail-closed research mode."""

from __future__ import annotations

import math
import sys
from types import SimpleNamespace

import pytest
from edutriage_core.retrieval.documents import Document
from edutriage_core.retrieval.semantic import (
    LocalCrossEncoder,
    LocalSentenceEncoder,
    SemanticBackendUnavailable,
    SemanticRetriever,
    checkpoint_fingerprint,
    clear_semantic_cache,
    document_fingerprint,
    reciprocal_rank_fusion,
)


class Encoder:
    def __init__(self, vectors, identity=None):
        self.vectors = vectors
        self.calls = []
        self.model_sha256 = identity

    def encode(self, texts, *, query=False):
        self.calls.append((tuple(texts), query))
        return [self.vectors[text] for text in texts]


class Reranker:
    def __init__(self, scores):
        self.scores = scores
        self.calls = []

    def predict(self, pairs):
        self.calls.append(list(pairs))
        return [self.scores[text] for _, text in pairs]


@pytest.fixture(autouse=True)
def no_shared_vectors():
    clear_semantic_cache()
    yield
    clear_semantic_cache()


def test_rrf_fuses_independent_ranks_not_raw_score_magnitudes():
    ranked = reciprocal_rank_fusion([[1, 2], [2, 3]], k=60)

    assert ranked[0] == (2, pytest.approx(1 / 62 + 1 / 61))
    assert [chunk_id for chunk_id, _ in ranked] == [2, 1, 3]


def test_rrf_deduplicates_and_rejects_invalid_weights():
    assert reciprocal_rank_fusion([[1, 1]], k=60) == [(1, 1 / 61)]
    assert reciprocal_rank_fusion([[1], [2]], weights=[0, 1]) == [(2, 1 / 61)]
    with pytest.raises(ValueError):
        reciprocal_rank_fusion([[1]], weights=[-1])
    with pytest.raises(ValueError):
        reciprocal_rank_fusion([[1]], weights=[math.nan])


def test_reranker_receives_union_before_final_top_k():
    documents = [Document(1, "moon light"), Document(2, "lunar illumination")]
    encoder = Encoder({"moon": [1, 0], "moon light": [0, 1], "lunar illumination": [1, 0]})
    reranker = Reranker({"moon light": -2, "lunar illumination": 2})
    retriever = SemanticRetriever(documents, encoder, reranker, candidate_k=1)

    result = retriever.rank_documents("moon", top_k=1)

    assert result[0]["chunk_id"] == 2
    assert {text for _, text in reranker.calls[0]} == {"moon light", "lunar illumination"}
    assert result[0]["score"] == pytest.approx(1 / (1 + math.exp(-2)))
    assert retriever.provenance()["reranker_executed"] is True


def test_dense_only_baseline_bypasses_bm25_rrf_and_reranker():
    documents = [Document(1, "moon light"), Document(2, "lunar illumination")]
    encoder = Encoder({"moon": [1, 0], "moon light": [0, 1], "lunar illumination": [1, 0]})
    reranker = Reranker({"moon light": 20, "lunar illumination": -20})
    retriever = SemanticRetriever(documents, encoder, reranker)

    result = retriever.rank_documents("moon", top_k=1, dense_only=True)

    assert result[0]["chunk_id"] == 2
    assert reranker.calls == []
    assert retriever.provenance()["fusion"] == "dense_only"
    assert retriever.provenance()["rrf_executed"] is False


def test_scope_and_holdout_filtering_happens_before_any_encoding():
    documents = [
        Document(1, "allowed", lesson_id=1, chapter_number=1, textbook_id=1),
        Document(2, "held out", lesson_id=2, chapter_number=1, textbook_id=1),
        Document(3, "future chapter", lesson_id=3, chapter_number=2, textbook_id=1),
        Document(4, "other textbook", lesson_id=4, chapter_number=1, textbook_id=2),
    ]
    encoder = Encoder({"question": [1, 0], "allowed": [1, 0]})
    retriever = SemanticRetriever(
        documents,
        encoder,
        Reranker({"allowed": 1}),
        textbook_id=1,
        max_chapter=1,
        held_out_lesson_ids={2},
    )

    assert retriever.rank_documents("question")[0]["chunk_id"] == 1
    assert encoder.calls == [(("question",), True), (("allowed",), False)]


def test_same_length_content_edit_changes_cache_key():
    encoder = Encoder({"q": [1, 0], "moon": [1, 0], "star": [0, 1]}, identity="model-sha")
    first = SemanticRetriever([Document(1, "moon")], encoder, strict=False)
    same = SemanticRetriever([Document(1, "moon")], encoder, strict=False)
    changed = SemanticRetriever([Document(1, "star")], encoder, strict=False)

    first.rank_documents("q", dense_only=True)
    same.rank_documents("q", dense_only=True)
    changed.rank_documents("q", dense_only=True)

    document_calls = [texts for texts, query in encoder.calls if not query]
    assert document_calls == [("moon",), ("star",)]
    assert document_fingerprint(first.documents) != document_fingerprint(changed.documents)


def test_missing_models_fail_closed_without_download(tmp_path):
    with pytest.raises(SemanticBackendUnavailable, match="missing"):
        LocalSentenceEncoder(tmp_path / "not-installed")
    with pytest.raises(SemanticBackendUnavailable, match="empty"):
        LocalSentenceEncoder(tmp_path)
    with pytest.raises(SemanticBackendUnavailable, match="encoder and reranker"):
        SemanticRetriever([], None, None)


def test_model_fingerprint_detects_same_length_weight_change(tmp_path):
    model_file = tmp_path / "weights.bin"
    model_file.write_bytes(b"aaaa")
    original = checkpoint_fingerprint(tmp_path)
    model_file.write_bytes(b"bbbb")
    assert checkpoint_fingerprint(tmp_path) != original


def test_local_embedding_adapter_disallows_downloads_and_only_instructs_queries(tmp_path, monkeypatch):
    (tmp_path / "config.json").write_text("{}", encoding="utf-8")
    calls = []

    class FakeModel:
        def __init__(self, path, **kwargs):
            calls.append((path, kwargs))

        def encode(self, inputs, **kwargs):
            calls.append((inputs, kwargs))
            return [[1, 0] for _ in inputs]

    monkeypatch.setitem(sys.modules, "sentence_transformers", SimpleNamespace(SentenceTransformer=FakeModel))
    encoder = LocalSentenceEncoder(tmp_path)
    encoder.encode(["question"], query=True)
    encoder.encode(["passage"])

    assert calls[0][1]["local_files_only"] is True
    assert calls[0][1]["trust_remote_code"] is False
    assert calls[1][0] == ["Represent this sentence for searching relevant passages: question"]
    assert calls[2][0] == ["passage"]
    assert encoder.provenance()["model_sha256"] == checkpoint_fingerprint(tmp_path)


def test_local_reranker_adapter_requests_raw_logits_without_downloads(tmp_path, monkeypatch):
    (tmp_path / "config.json").write_text("{}", encoding="utf-8")
    calls = []
    identity = object()

    class FakeModel:
        def __init__(self, path, **kwargs):
            calls.append(kwargs)

        def predict(self, pairs, **kwargs):
            calls.append(kwargs)
            return [2.5]

    monkeypatch.setitem(sys.modules, "sentence_transformers", SimpleNamespace(CrossEncoder=FakeModel))
    monkeypatch.setitem(sys.modules, "torch", SimpleNamespace(nn=SimpleNamespace(Identity=lambda: identity)))
    reranker = LocalCrossEncoder(tmp_path)

    assert reranker.predict([("query", "passage")]) == [2.5]
    assert calls[0]["local_files_only"] is True
    assert calls[0]["trust_remote_code"] is False
    assert calls[1]["activation_fn"] is identity


def test_invalid_vectors_cannot_silently_become_lexical_results():
    encoder = Encoder({"q": [math.nan, 0], "moon": [1, 0]})
    retriever = SemanticRetriever([Document(1, "moon")], encoder, strict=False)
    with pytest.raises(SemanticBackendUnavailable, match="nonfinite"):
        retriever.rank_documents("q")


def test_development_reranker_fallback_is_attested():
    encoder = Encoder({"q": [1, 0], "moon": [1, 0]})
    retriever = SemanticRetriever([Document(1, "moon")], encoder, strict=False)

    assert retriever.rank_documents("q")
    assert retriever.provenance()["fallbacks"] == ["reranker_unavailable"]
    assert retriever.provenance()["reranker_executed"] is False


def test_reranker_failure_is_fatal_in_research_mode():
    class BrokenReranker:
        def predict(self, pairs):
            return [math.nan] * len(pairs)

    encoder = Encoder({"q": [1, 0], "moon": [1, 0]})
    retriever = SemanticRetriever([Document(1, "moon")], encoder, BrokenReranker())
    with pytest.raises(SemanticBackendUnavailable, match="invalid scores"):
        retriever.rank_documents("q")


def test_configured_research_retriever_rejects_lexical(settings):
    from apps.curriculum.retrieval import configured_retriever

    settings.RETRIEVAL_BACKEND = "lexical"
    with pytest.raises(SemanticBackendUnavailable, match="RETRIEVAL_BACKEND=semantic"):
        configured_retriever([], strict=True)


@pytest.mark.django_db
def test_equal_length_database_edit_invalidates_stored_artifact():
    from apps.curriculum.models import CorpusVersion
    from apps.curriculum.retrieval import corpus_documents, documents_for_corpus, save_index_artifact
    from tests.factories import ChunkFactory

    chunk = ChunkFactory(text="Moonlight")
    corpus = CorpusVersion.objects.create(name="Semantic fingerprint")
    corpus.textbooks.set([chunk.lesson.chapter.textbook])
    save_index_artifact(corpus, documents_for_corpus(corpus))
    chunk.text = "Sunlights"
    chunk.save(update_fields=["text"])

    assert corpus_documents(corpus.id)[0].text == "Sunlights"
