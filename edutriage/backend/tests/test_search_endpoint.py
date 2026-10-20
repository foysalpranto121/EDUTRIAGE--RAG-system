"""The search endpoint scores real chunks – no mocked core in these tests."""

import pytest
from django.urls import reverse

from tests.factories import ChunkFactory

pytestmark = pytest.mark.django_db


def test_search_requires_corpus_and_query(client_for):
    client = client_for("student")

    assert client.get("/api/v1/search/").status_code == 400
    assert client.get("/api/v1/search/", {"corpus_id": 1}).status_code == 400
    assert client.get("/api/v1/search/", {"corpus_id": 1, "q": ""}).status_code == 400
    assert client.get("/api/v1/search/", {"corpus_id": "abc", "q": "moon"}).status_code == 400


def test_search_ranks_the_matching_chunk_first(client_for, corpus):
    client = client_for("student")

    res = client.get("/api/v1/search/", {"corpus_id": corpus.id, "q": "moon light"})

    assert res.status_code == 200
    body = res.json()
    assert body["count"] >= 1
    first = body["results"][0]
    assert first["score"] > 0
    # The chunk that actually talks about the Moon outranks the phases chunk.
    assert first["chunk_id"] == corpus.textbooks.first().chapters.first().lessons.first().chunks.first().id


def test_search_scores_descend(client_for, corpus):
    client = client_for("student")

    res = client.get("/api/v1/search/", {"corpus_id": corpus.id, "q": "moon"})

    scores = [row["score"] for row in res.json()["results"]]
    assert scores == sorted(scores, reverse=True)


def test_search_uses_the_configured_weights(client_for, corpus, settings, monkeypatch):
    """The BM25/dense weights reach the core from the settings."""
    captured: dict = {}

    class RecordingRetriever:
        def __init__(self, documents):
            self.documents = documents

        def search(self, query, top_k=10, bm25_weight=0.5, dense_weight=0.5):
            captured.update(query=query, top_k=top_k, bm25=bm25_weight, dense=dense_weight)
            return [(doc.chunk_id, 0.5) for doc in self.documents]

    monkeypatch.setattr("apps.curriculum.retrieval.Retriever", RecordingRetriever)
    settings.SEARCH_BM25_WEIGHT = 0.7
    settings.SEARCH_DENSE_WEIGHT = 0.3

    client = client_for("student")
    res = client.get("/api/v1/search/", {"corpus_id": corpus.id, "q": "moon"})

    assert res.status_code == 200
    assert captured["query"] == "moon"
    assert captured["bm25"] == 0.7
    assert captured["dense"] == 0.3


def test_search_pagination(client_for, corpus):
    lesson = corpus.textbooks.first().chapters.first().lessons.first()
    for order in range(2, 16):
        ChunkFactory(lesson=lesson, order=order, text="The Moon reflects light, round after round.")

    client = client_for("student")
    url = reverse("search")

    res = client.get(url, {"corpus_id": corpus.id, "q": "moon", "page": 1, "page_size": 10})
    assert res.status_code == 200
    first_page = res.json()
    assert first_page["count"] >= 15
    assert len(first_page["results"]) == 10
    assert first_page["next"] is not None

    res = client.get(url, {"corpus_id": corpus.id, "q": "moon", "page": 2, "page_size": 10})
    second_page = res.json()
    assert len(second_page["results"]) == 5
    first_ids = {row["chunk_id"] for row in first_page["results"]}
    second_ids = {row["chunk_id"] for row in second_page["results"]}
    assert not (first_ids & second_ids)
