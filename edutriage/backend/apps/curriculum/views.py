from django.db.models import Count, Prefetch
from drf_spectacular.utils import extend_schema
from rest_framework import mixins, viewsets
from rest_framework.decorators import action
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from apps.accounts.models import User
from apps.common.permissions import role_required

from .models import Chapter, Chunk, CorpusVersion, IngestionJob, Lesson, Textbook
from .serializers import (
    ChunkSerializer,
    CorpusVersionCreateSerializer,
    CorpusVersionSerializer,
    GlossaryTermSerializer,
    IngestionJobSerializer,
    LessonDetailSerializer,
    SuggestedQuestionSerializer,
    TextbookSerializer,
    TextbookStructureSerializer,
)

Role = User.Role
CanManageCurriculum = role_required(Role.TEACHER, Role.RESEARCHER)


def can_manage_curriculum(user) -> bool:
    return user.is_authenticated and user.has_role(Role.TEACHER, Role.RESEARCHER)


def visible_textbooks(user):
    """Students and annotators only see textbooks that are ready to use."""
    textbooks = Textbook.objects.all()
    if not can_manage_curriculum(user):
        textbooks = textbooks.filter(status=Textbook.Status.READY)
    return textbooks


class TextbookViewSet(
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    mixins.CreateModelMixin,
    mixins.UpdateModelMixin,
    viewsets.GenericViewSet,
):
    serializer_class = TextbookSerializer
    parser_classes = [MultiPartParser, FormParser, JSONParser]
    http_method_names = ["get", "post", "patch", "head", "options"]

    @action(detail=True, methods=["post"], url_path="ingest")
    def ingest(self, request, pk=None):
        """Start an ingestion job for this textbook.
        Returns 202 Accepted and creates an IngestionJob.
        """
        textbook = self.get_object()
        # Create a job record
        job = IngestionJob.objects.create(textbook=textbook, status=IngestionJob.Status.QUEUED)
        # Enqueue background task (Huey) – actual implementation in tasks.py
        from .tasks import ingest_textbook_task

        ingest_textbook_task.schedule((job.id,))
        return Response(IngestionJobSerializer(job).data, status=202)

    pagination_class = None  # the frontend expects a plain list of textbooks

    def get_queryset(self):
        return visible_textbooks(self.request.user).with_stats()

    def get_permissions(self):
        if self.action in ("create", "partial_update"):
            return [CanManageCurriculum()]
        return [IsAuthenticated()]

    def _reload(self, serializer):
        serializer.instance = Textbook.objects.with_stats().get(pk=serializer.instance.pk)

    def perform_create(self, serializer):
        serializer.save(created_by=self.request.user)
        self._reload(serializer)

    def perform_update(self, serializer):
        serializer.save()
        self._reload(serializer)

    @extend_schema(responses=TextbookStructureSerializer)
    @action(detail=True)
    def structure(self, request, pk=None):
        """Chapters and lessons tree, used by the scope selector."""
        textbook = self.get_object()
        lessons = Lesson.objects.annotate(chunk_count=Count("chunks")).order_by("order", "id")
        chapters = (
            Chapter.objects.filter(textbook=textbook)
            .order_by("order", "number")
            .prefetch_related(Prefetch("lessons", queryset=lessons))
        )
        return Response(TextbookStructureSerializer({"textbook": textbook, "chapters": chapters}).data)

    @extend_schema(responses=GlossaryTermSerializer(many=True))
    @action(detail=True)
    def glossary(self, request, pk=None):
        terms = self.get_object().glossary_terms.select_related("lesson")
        return Response(GlossaryTermSerializer(terms, many=True).data)

    @extend_schema(responses=SuggestedQuestionSerializer(many=True))
    @action(detail=True, url_path="suggested-questions")
    def suggested_questions(self, request, pk=None):
        """Example questions for the Ask page, tagged by the outcome they demonstrate."""
        questions = self.get_object().suggested_questions.all()
        return Response(SuggestedQuestionSerializer(questions, many=True).data)


class LessonViewSet(mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    """A lesson with all of its chunks."""

    serializer_class = LessonDetailSerializer

    def get_queryset(self):
        return (
            Lesson.objects.filter(chapter__textbook__in=visible_textbooks(self.request.user))
            .select_related("chapter__textbook")
            .prefetch_related("chunks")
        )


class ChunkViewSet(mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    """One chunk with its breadcrumb (opened from a citation)."""

    serializer_class = ChunkSerializer

    def get_queryset(self):
        return Chunk.objects.filter(
            lesson__chapter__textbook__in=visible_textbooks(self.request.user)
        ).select_related("lesson__chapter__textbook")


class IngestionJobViewSet(mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    serializer_class = IngestionJobSerializer
    permission_classes = [CanManageCurriculum]
    queryset = IngestionJob.objects.all()


class CorpusVersionViewSet(
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    mixins.CreateModelMixin,
    viewsets.GenericViewSet,
):
    """Index snapshots. Teachers can look; only researchers create them."""

    queryset = CorpusVersion.objects.prefetch_related("textbooks", "held_out_lessons")
    pagination_class = None  # the frontend expects a plain list

    def get_serializer_class(self):
        return CorpusVersionCreateSerializer if self.action == "create" else CorpusVersionSerializer

    @action(detail=True, methods=["post"], url_path="build-index")
    def build_index(self, request, pk=None):
        """Trigger building of the index for this corpus version.
        Returns 202 Accepted and updates status to BUILDING.
        """
        corpus = self.get_object()
        # Mark as building
        corpus.status = CorpusVersion.Status.BUILDING
        corpus.build_progress = 0
        corpus.save(update_fields=["status", "build_progress"])
        from .tasks import build_corpus_index_task

        build_corpus_index_task.schedule((corpus.id,))
        return Response(CorpusVersionSerializer(corpus).data, status=202)

    def get_permissions(self):
        if self.action == "create":
            return [role_required(Role.RESEARCHER)()]
        return [CanManageCurriculum()]

    def perform_create(self, serializer):
        serializer.save(created_by=self.request.user)

    @extend_schema(request=CorpusVersionCreateSerializer, responses={201: CorpusVersionSerializer})
    def create(self, request, *args, **kwargs):
        return super().create(request, *args, **kwargs)
