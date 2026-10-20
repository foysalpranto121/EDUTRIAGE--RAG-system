"""URL patterns for the tutor app (plan §7.3 tutor section)."""

from django.urls import include, path
from rest_framework.routers import DefaultRouter

from .insights import InsightsViewSet
from .search_views import SearchViewSet
from .views import (
    ConversationViewSet,
    HistoryViewSet,
    PipelineRunViewSet,
    ResponseActionViewSet,
    TeacherReviewViewSet,
)

router = DefaultRouter()
router.register("conversations", ConversationViewSet, basename="conversation")
router.register("runs", PipelineRunViewSet, basename="run")
router.register("responses", ResponseActionViewSet, basename="response")
router.register("reviews", TeacherReviewViewSet, basename="review")
router.register("insights", InsightsViewSet, basename="insight")

urlpatterns = [
    path("", include(router.urls)),
    # /history/ is a list-only view not a ViewSet detail, so wire it up separately
    path("history/", HistoryViewSet.as_view({"get": "list"}), name="history"),
    # Search endpoint
    path("search/", SearchViewSet.as_view({"get": "search"}), name="search"),
]
