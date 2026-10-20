"""URL patterns for the research app (plan §7.3 research endpoints)."""

from django.urls import include, path
from rest_framework.routers import DefaultRouter

from .views import (
    DatasetViewSet,
    ExperimentViewSet,
    GateCalibrationViewSet,
    PlaygroundViewSet,
    SystemConfigViewSet,
    TriageModelViewSet,
)

router = DefaultRouter()
router.register("systems", SystemConfigViewSet, basename="system")
router.register("datasets", DatasetViewSet, basename="dataset")
router.register("experiments", ExperimentViewSet, basename="experiment")
router.register("calibrations", GateCalibrationViewSet, basename="calibration")
router.register("triage-models", TriageModelViewSet, basename="triagemodel")

urlpatterns = [
    path("", include(router.urls)),
    # Playground: not a standard ViewSet resource, POST only
    path(
        "playground/",
        PlaygroundViewSet.as_view({"post": "create"}),
        name="playground",
    ),
]
