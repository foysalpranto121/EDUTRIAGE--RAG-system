from rest_framework.routers import SimpleRouter

from .views import ChunkViewSet, CorpusVersionViewSet, IngestionJobViewSet, LessonViewSet, TextbookViewSet

router = SimpleRouter()
router.register("textbooks", TextbookViewSet, basename="textbook")
router.register("lessons", LessonViewSet, basename="lesson")
router.register("chunks", ChunkViewSet, basename="chunk")
router.register("ingestion-jobs", IngestionJobViewSet, basename="ingestion-job")
router.register("corpus-versions", CorpusVersionViewSet, basename="corpus-version")

urlpatterns = router.urls
