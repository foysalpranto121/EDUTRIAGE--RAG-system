# Search endpoint for tutor app – uses the Django side of the retrieval layer.

from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import serializers, viewsets
from rest_framework.decorators import action
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response as DRFResponse

from apps.curriculum.models import Chunk
from apps.curriculum.retrieval import search_corpus


class SearchPagination(PageNumberPagination):
    page_size = 10
    page_size_query_param = "page_size"
    max_page_size = 100


# How many matches the endpoint scores before it paginates.  The count in the
# response is the number of chunks that matched, so it must see the whole set.
MAX_RESULTS = 500


class SearchHitSerializer(serializers.Serializer):
    """One scored chunk."""

    chunk_id = serializers.IntegerField()
    score = serializers.FloatField()


class SearchViewSet(viewsets.GenericViewSet):
    """GET /search/?corpus_id=<id>&q=<query>
    Returns a list of matching chunk IDs with scores.
    """

    permission_classes = [IsAuthenticated]
    pagination_class = SearchPagination
    serializer_class = SearchHitSerializer
    queryset = Chunk.objects.none()

    @extend_schema(
        parameters=[
            OpenApiParameter("corpus_id", int, description="The corpus version to search."),
            OpenApiParameter("q", str, description="The query text."),
            OpenApiParameter("page", int, description="Page number."),
            OpenApiParameter("page_size", int, description="Results per page (max 100)."),
        ],
        responses={200: SearchHitSerializer(many=True)},
    )
    @action(detail=False, methods=["get"], url_path="search")
    def search(self, request):
        corpus_id = request.query_params.get("corpus_id")
        query = request.query_params.get("q")
        if not corpus_id or not query:
            return DRFResponse({"error": "corpus_id and q parameters required"}, status=400)
        try:
            corpus_id = int(corpus_id)
        except ValueError:
            return DRFResponse({"error": "corpus_id must be integer"}, status=400)
        results = search_corpus(corpus_id, query, top_k=MAX_RESULTS)
        # results is list of (chunk_id, score)
        payload = [{"chunk_id": cid, "score": score} for cid, score in results]
        page = self.paginate_queryset(payload)
        if page is not None:
            return self.get_paginated_response(page)
        return DRFResponse({"results": payload})
