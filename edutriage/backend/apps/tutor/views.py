"""Tutor API views (plan §7.3 – tutor endpoints)."""

from __future__ import annotations

import uuid

from django.db import transaction
from django.utils import timezone
from drf_spectacular.utils import extend_schema
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response as DRFResponse

from apps.accounts.models import User
from apps.common.permissions import role_required

from .models import Conversation, Feedback, PipelineRun, Question, Response, TeacherReview
from .serializers import (
    ConversationCreateSerializer,
    ConversationDetailSerializer,
    ConversationSerializer,
    FeedbackCreateSerializer,
    HistoryItemSerializer,
    PipelineRunSerializer,
    QuestionCreateSerializer,
    SendToTeacherSerializer,
    TeacherReviewSerializer,
    TeacherReviewUpdateSerializer,
    TraceSerializer,
)

Role = User.Role
CanTeach = role_required(Role.TEACHER)
CanResearch = role_required(Role.RESEARCHER)


# ---------------------------------------------------------------------------
# Conversations
# ---------------------------------------------------------------------------


def _tutor_system() -> tuple[str, str]:
    """The system that answers students (EduTriage in real mode, else the mock)."""
    from pipeline_adapter.registry import tutor_system

    return tutor_system()


class ConversationViewSet(
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    mixins.CreateModelMixin,
    viewsets.GenericViewSet,
):
    """
    GET  /conversations/         – list own conversations
    GET  /conversations/{id}/    – conversation with questions and responses
    POST /conversations/         – start a conversation
    POST /conversations/{id}/questions/ – ask a question (returns 202)
    """

    permission_classes = [IsAuthenticated]
    pagination_class = None  # the frontend reads conversations as a plain list
    lookup_value_regex = "[0-9]+"

    def get_serializer_class(self):
        if self.action == "create":
            return ConversationCreateSerializer
        if self.action == "retrieve":
            return ConversationDetailSerializer
        return ConversationSerializer

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return Conversation.objects.none()
        return Conversation.objects.filter(student=self.request.user).select_related(
            "textbook", "scope_max_chapter"
        )

    @staticmethod
    def _enqueue(run: PipelineRun) -> None:
        """Hand the run to the worker. Never fails the request."""
        try:
            from pipeline_adapter.jobs import enqueue_question_job

            enqueue_question_job(str(run.id))
        except Exception:
            import logging

            logging.getLogger(__name__).exception("Failed to enqueue question job for run %s", run.id)

    def create(self, request, *args, **kwargs):
        """Start a conversation. The optional first question is answered too."""
        serializer = ConversationCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        with transaction.atomic():
            conv = Conversation.objects.create(
                student=request.user,
                textbook=data["textbook"],
                scope_max_chapter=data["scope_chapter"],
            )
            question_text = (data.get("question") or "").strip()
            run = None
            if question_text:
                question = Question.objects.create(conversation=conv, text=question_text)
                system_key, system_name = _tutor_system()
                run = PipelineRun.objects.create(
                    id=uuid.uuid4(),
                    question=question,
                    system_key=system_key,
                    system_name=system_name,
                )

        # Enqueue outside the transaction so the row is committed before the worker sees it.
        if run is not None:
            self._enqueue(run)

        conv = (
            Conversation.objects.select_related("textbook", "scope_max_chapter")
            .prefetch_related("questions__run", "questions__run__response")
            .get(pk=conv.pk)
        )
        return DRFResponse(ConversationDetailSerializer(conv).data, status=status.HTTP_201_CREATED)

    @extend_schema(
        request=QuestionCreateSerializer,
        responses={202: PipelineRunSerializer},
        description="Ask a question. Returns 202 Accepted with the run ID. Poll GET /runs/{id}/ for status.",
    )
    @action(detail=True, methods=["post"])
    def questions(self, request, pk=None):
        conversation = self.get_object()

        # Ownership check
        if conversation.student_id != request.user.id:
            return DRFResponse(
                {"code": "forbidden", "message": "Not your conversation."},
                status=status.HTTP_403_FORBIDDEN,
            )

        serializer = QuestionCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        with transaction.atomic():
            question = Question.objects.create(
                conversation=conversation,
                text=serializer.validated_data["text"],
            )
            system_key, system_name = _tutor_system()
            run = PipelineRun.objects.create(
                id=uuid.uuid4(),
                question=question,
                system_key=system_key,
                system_name=system_name,
            )

        # Enqueue the Huey job (outside the transaction so the DB row is committed first)
        self._enqueue(run)

        return DRFResponse(PipelineRunSerializer(run).data, status=status.HTTP_202_ACCEPTED)


# ---------------------------------------------------------------------------
# Runs
# ---------------------------------------------------------------------------


class PipelineRunViewSet(mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    """
    GET  /runs/{id}/        – run status, queue position, response when done
    GET  /runs/{id}/trace/  – all trace steps (researcher: full; owner: summary)
    POST /runs/{id}/cancel/ – cancel a queued or running job
    """

    serializer_class = PipelineRunSerializer
    permission_classes = [IsAuthenticated]
    lookup_value_converter = "uuid"

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return PipelineRun.objects.none()
        user = self.request.user
        # The run page polls this while a question runs; the runtime provenance (~10 KB per
        # real run) is research evidence the page never shows, so it stays on disk.
        qs = (
            PipelineRun.objects.select_related(
                "question__conversation__textbook",
                "question__conversation__scope_max_chapter",
                "corpus_version",
            )
            .defer("runtime_provenance")
            .prefetch_related("trace_steps", "response__teacher_reviews", "response__feedback")
        )
        if not user.has_role(Role.RESEARCHER):
            # Students and teachers see only their own runs
            qs = qs.filter(question__conversation__student=user)
        return qs

    @extend_schema(responses={200: TraceSerializer})
    @action(detail=True)
    def trace(self, request, pk=None):
        run = self.get_object()
        steps = run.trace_steps.order_by("order")
        # Non-researchers see only summaries (no payload, no signals detail)
        if not request.user.has_role(Role.RESEARCHER):
            from .serializers import TraceStepSerializer

            slim = [
                {
                    "order": s.order,
                    "stage": s.stage,
                    "action": s.action,
                    "round": s.round,
                    "started_at": s.started_at,
                    "duration_ms": s.duration_ms,
                    "summary": s.summary,
                    "signals": {},
                    "decision": None,
                    "payload": None,
                }
                for s in steps
            ]
            return DRFResponse({"run_id": str(run.id), "steps": slim})
        from .serializers import TraceStepSerializer

        return DRFResponse({"run_id": str(run.id), "steps": TraceStepSerializer(steps, many=True).data})

    @action(detail=True, methods=["post"])
    def cancel(self, request, pk=None):
        run = self.get_object()
        if run.status in (
            PipelineRun.Status.SUCCEEDED,
            PipelineRun.Status.FAILED,
            PipelineRun.Status.CANCELLED,
        ):
            return DRFResponse(
                {"code": "already_final", "message": f"Run is already {run.status}."},
                status=status.HTTP_409_CONFLICT,
            )
        run.status = PipelineRun.Status.CANCELLED
        run.finished_at = timezone.now()
        run.save(update_fields=["status", "finished_at"])
        return DRFResponse(PipelineRunSerializer(run).data)


# ---------------------------------------------------------------------------
# Feedback and send-to-teacher
# ---------------------------------------------------------------------------


class ResponseActionViewSet(viewsets.GenericViewSet):
    """
    POST /responses/{id}/feedback/         – thumbs / flag
    POST /responses/{id}/send-to-teacher/  – escalate a deferred / flagged response
    """

    permission_classes = [IsAuthenticated]
    serializer_class = FeedbackCreateSerializer
    lookup_value_regex = "[0-9]+"

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return Response.objects.none()
        return Response.objects.select_related("run__question__conversation")

    def _get_response(self, pk):
        try:
            return self.get_queryset().get(pk=pk)
        except Response.DoesNotExist:
            return None

    @action(detail=True, methods=["post"])
    def feedback(self, request, pk=None):
        obj = self._get_response(pk)
        if obj is None:
            return DRFResponse({"code": "not_found"}, status=status.HTTP_404_NOT_FOUND)
        # Only the response owner can leave feedback
        if obj.run.question.conversation.student_id != request.user.id:
            return DRFResponse({"code": "forbidden"}, status=status.HTTP_403_FORBIDDEN)

        serializer = FeedbackCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        Feedback.objects.update_or_create(
            response=obj,
            defaults={
                "user": request.user,
                "helpful": data.get("helpful"),
                "flagged": data.get("flagged", False),
                "flag_reason": data.get("flag_reason", ""),
                "comment": data.get("comment", ""),
            },
        )
        return DRFResponse({"status": "ok"})

    @action(detail=True, methods=["post"], url_path="send-to-teacher")
    def send_to_teacher(self, request, pk=None):
        obj = self._get_response(pk)
        if obj is None:
            return DRFResponse({"code": "not_found"}, status=status.HTTP_404_NOT_FOUND)
        if obj.run.question.conversation.student_id != request.user.id:
            return DRFResponse({"code": "forbidden"}, status=status.HTTP_403_FORBIDDEN)

        serializer = SendToTeacherSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        review = TeacherReview.objects.create(
            response=obj,
            requested_by=request.user,
            reason=TeacherReview.Reason.DEFERRED
            if obj.outcome == Response.Outcome.DEFERRED
            else TeacherReview.Reason.FLAGGED,
            student_note=serializer.validated_data.get("student_note", ""),
        )
        return DRFResponse(TeacherReviewSerializer(review).data, status=status.HTTP_201_CREATED)


# ---------------------------------------------------------------------------
# History
# ---------------------------------------------------------------------------


class HistoryViewSet(viewsets.GenericViewSet):
    """GET /history/ – the current user's questions across conversations."""

    permission_classes = [IsAuthenticated]
    serializer_class = HistoryItemSerializer
    queryset = Question.objects.none()

    def list(self, request):
        questions = (
            Question.objects.filter(conversation__student=request.user)
            .select_related(
                "conversation__textbook",
                "run",
                "run__response",
            )
            .order_by("-created_at")
        )

        outcome_filter = request.query_params.get("outcome")
        search = request.query_params.get("search")
        if outcome_filter:
            questions = questions.filter(run__response__outcome=outcome_filter)
        if search:
            questions = questions.filter(text__icontains=search)

        items = []
        for q in questions:
            try:
                run = q.run
                items.append(
                    {
                        "question_id": q.id,
                        "conversation_id": q.conversation_id,
                        "text": q.text,
                        "textbook_title": q.conversation.textbook.title,
                        "status": run.status,
                        "outcome": run.response.outcome
                        if run.status == PipelineRun.Status.SUCCEEDED
                        else None,
                        "latency_ms": run.latency_ms,
                        "created_at": q.created_at,
                    }
                )
            except PipelineRun.DoesNotExist:
                pass

        # Manual pagination
        from apps.common.pagination import StandardPagination

        paginator = StandardPagination()
        paginator.request = request
        page = paginator.paginate_queryset(items, request)
        return paginator.get_paginated_response(HistoryItemSerializer(page, many=True).data)


# ---------------------------------------------------------------------------
# Teacher views (plan §7.3 teacher section)
# ---------------------------------------------------------------------------


class TeacherReviewViewSet(
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    mixins.UpdateModelMixin,
    viewsets.GenericViewSet,
):
    """
    GET   /reviews/         – teacher's review queue
    PATCH /reviews/{id}/    – answer or dismiss
    """

    permission_classes = [CanTeach]
    http_method_names = ["get", "patch", "head", "options"]
    pagination_class = None  # the frontend reads the review queue as a plain list
    lookup_value_regex = "[0-9]+"

    def get_serializer_class(self):
        if self.action == "partial_update":
            return TeacherReviewUpdateSerializer
        return TeacherReviewSerializer

    def get_queryset(self):
        qs = TeacherReview.objects.select_related(
            "requested_by",
            "response__run__question__conversation__textbook",
            "response__nearest_lesson__chapter",
        )
        status_filter = self.request.query_params.get("status")
        if status_filter:
            qs = qs.filter(status=status_filter)
        return qs.order_by("-created_at")

    def partial_update(self, request, pk=None):
        review = self.get_object()
        serializer = TeacherReviewUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        review.status = data["status"]
        review.teacher_answer = data.get("teacher_answer", "")
        review.assigned_teacher = request.user
        if data["status"] in ("answered", "dismissed"):
            review.resolved_at = timezone.now()
        review.save(update_fields=["status", "teacher_answer", "assigned_teacher", "resolved_at"])
        return DRFResponse(TeacherReviewSerializer(review).data)
