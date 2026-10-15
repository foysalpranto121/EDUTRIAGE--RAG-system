from unittest.mock import patch

import pytest
from django.urls import reverse
from rest_framework.test import APIClient


@pytest.mark.django_db
def test_search_default_weights(client_for):
    # Mock core search to return known scores
    mock_results = [(1, 0.8), (2, 0.5), (3, 0.3)]
    with patch("apps.tutor.search_views.core_search", return_value=mock_results):
        client: APIClient = client_for("student")
        response = client.get("/api/v1/search/", {"corpus_id": 1, "q": "test"})
        assert response.status_code == 200
        data = response.json()
        # Should return all results (no pagination by default page_size=10)
        assert data["results"] == [
            {"chunk_id": 1, "score": 0.8},
            {"chunk_id": 2, "score": 0.5},
            {"chunk_id": 3, "score": 0.3},
        ]
        # Default weights are 0.5 each, but since mock returns merged scores already, we just verify pass‑through


@pytest.mark.django_db
def test_search_custom_weights(client_for, settings):
    settings.SEARCH_BM25_WEIGHT = 1.0
    settings.SEARCH_DENSE_WEIGHT = 0.0
    # BM25 returns higher scores, dense returns lower – we simulate both separately
    with (
        patch(
            "edutriage_core.retrieval.search.search_bm25",
            return_value=[(1, 0.9), (2, 0.4)],
        ),
        patch(
            "edutriage_core.retrieval.search.search_dense",
            return_value=[(1, 0.2), (3, 0.7)],
        ),
    ):
        client: APIClient = client_for("student")
        response = client.get("/api/v1/search/", {"corpus_id": 1, "q": "test"})
        assert response.status_code == 200
        data = response.json()
        # With BM25 weight 1.0 and dense weight 0.0, only BM25 scores should dominate
        expected = [
            {"chunk_id": 1, "score": 0.9},
            {"chunk_id": 2, "score": 0.4},
            {"chunk_id": 3, "score": 0.0},
        ]
        assert data["results"] == expected


@pytest.mark.django_db
def test_search_pagination(client_for):
    # Create many dummy results via patch
    many_results = [(i, 1.0 / i) for i in range(1, 31)]  # 30 items
    with patch("apps.tutor.search_views.core_search", return_value=many_results):
        client: APIClient = client_for("student")
        url = reverse("search")
        response = client.get(url, {"corpus_id": 1, "q": "test", "page": 2, "page_size": 10})
        assert response.status_code == 200
        data = response.json()
        # Should contain next page of 10 items (items 11‑20)
        expected = [{"chunk_id": i, "score": 1.0 / i} for i in range(11, 21)]
        assert data["results"] == expected
        # Pagination links exist
        assert "next" in data and "previous" in data
