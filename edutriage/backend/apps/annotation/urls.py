"""URL patterns for the annotation app (plan §7.3 annotation endpoints)."""

from django.urls import include, path
from rest_framework.routers import DefaultRouter

from .views import AnnotationItemViewSet, AnnotationTaskViewSet

router = DefaultRouter()
router.register("annotation-tasks", AnnotationTaskViewSet, basename="annotation-task")
router.register("annotation-items", AnnotationItemViewSet, basename="annotation-item")

urlpatterns = [
    path("", include(router.urls)),
]
