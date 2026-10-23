"""Annotation API views (plan §7.3 annotation endpoints)."""

from __future__ import annotations

import io
import random

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError
from django.db.models import Count
from django.http import HttpResponse
from django.utils import timezone
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import mixins, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied
from rest_framework.pagination import PageNumberPagination
from rest_framework.parsers import MultiPartParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response as DRFResponse

from apps.accounts.models import User
from apps.common.permissions import role_required

from .models import Annotation, AnnotationItem, AnnotationTask, Assignment, DatasetReviewDecision
from .review_compare import accept_agreed_reviews, item_states
from .review_queue import held_item_count, held_slices, without_held
from .review_transfer import archive_review_file, export_review_file, import_review_file, review_file_name
from .review_workbook import XLSX_CONTENT_TYPE, comparison_workbook, read_reviewer_workbook, reviewer_workbook
from .serializers import (
    AcceptAgreedResultSerializer,
    AcceptAgreedSerializer,
    AnnotationTaskSerializer,
    AnnotationTaskWriteSerializer,
    AnnotationWriteSerializer,
    AssignmentCreateSerializer,
    AssignmentSerializer,
    DatasetReviewDecisionSerializer,
    DatasetReviewFinalizeSerializer,
    DatasetReviewHistorySerializer,
    DatasetReviewStatusSerializer,
    NextItemSerializer,
    ReviewImportSerializer,
    ReviewImportSummarySerializer,
)

CanResearch = role_required(User.Role.RESEARCHER)

#: review-status filters: which questions each one keeps.
REVIEW_FILTERS = {
    "agree": lambda state, decided: state == "agree" and not decided,
    "disagree": lambda state, decided: state == "disagree" and not decided,
    "waiting": lambda state, decided: state == "waiting" and not decided,
    "decided": lambda state, decided: decided,
}
#: A reviewer's workbook of 1,635 reviews is well under 2 MB.
MAX_REVIEW_FILE_BYTES = 20 * 1024 * 1024


def _xlsx_response(content: bytes, filename: str) -> HttpResponse:
    response = HttpResponse(content, content_type=XLSX_CONTENT_TYPE)
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    return response


def _next_item_payload(task: AnnotationTask, annotator) -> dict:
    """The next unlabelled item for an annotator, plus their progress."""
    labelled_ids = Annotation.objects.filter(item__task=task, annotator=annotator).values_list(
        "item_id", flat=True
    )
    remaining = AnnotationItem.objects.filter(task=task).exclude(id__in=labelled_ids)
    if task.type == AnnotationTask.TaskType.DATASET_REVIEW:
        remaining = without_held(remaining.filter(review_decision__isnull=True), task)

    if task.blind:
        # Blind mode: a stable per-annotator shuffle.
        ids = list(remaining.values_list("id", flat=True))
        rng = random.Random(f"{task.id}-{annotator.id}")
        rng.shuffle(ids)
        item = AnnotationItem.objects.filter(id=ids[0]).first() if ids else None
    else:
        item = remaining.order_by("display_order", "id").first()

    if item is not None and task.blind and isinstance(item.payload, dict):
        # Blind mode: the system name is hidden from the annotator.
        item.payload = {key: value for key, value in item.payload.items() if key != "system_key"}

    total = task.items.count()
    done = Annotation.objects.filter(item__task=task, annotator=annotator).count()
    return {
        "item": item,
        "done": done,
        "total": total,
        "held_slices": held_slices(task),
        "held": held_item_count(task),
    }


class AnnotationTaskViewSet(
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    mixins.CreateModelMixin,
    mixins.UpdateModelMixin,
    viewsets.GenericViewSet,
):
    """
    GET    /annotation-tasks/            – list tasks (?scope=mine|all)
    GET    /annotation-tasks/{id}/       – task detail
    POST   /annotation-tasks/            – create a task (researcher)
    PATCH  /annotation-tasks/{id}/       – update task status, guidelines etc.
    POST   /annotation-tasks/{id}/items/import/ – fill task from dataset items or experiment results
    POST   /annotation-tasks/{id}/assignments/  – assign an annotator
    GET    /annotation-tasks/{id}/next-item/    – next unlabelled item for the current annotator
    GET    /annotation-tasks/{id}/progress/     – progress per annotator
    GET    /annotation-tasks/{id}/agreement/    – Cohen's κ or Krippendorff's α
    GET    /annotation-tasks/{id}/export/       – CSV export
    GET    /annotation-tasks/{id}/my-reviews-file/  – the current reviewer's reviews as a workbook
    POST   /annotation-tasks/{id}/import-reviews/   – add a reviewer's workbook (researcher)
    GET    /annotation-tasks/{id}/comparison-file/  – all reviews side by side (researcher)
    POST   /annotation-tasks/{id}/accept-agreed/    – final decisions for agreed questions (researcher)
    """

    permission_classes = [IsAuthenticated]
    http_method_names = ["get", "post", "patch", "head", "options"]
    pagination_class = None  # the frontend reads tasks as a plain list

    def get_permissions(self):
        if self.action in {
            "create",
            "partial_update",
            "update",
            "review_status",
            "live_progress",
            "import_reviews",
            "comparison_file",
            "accept_agreed",
        }:
            return [IsAuthenticated(), CanResearch()]
        return super().get_permissions()

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return AnnotationTask.objects.none()
        user = self.request.user
        # A public review campaign can contain 25k evidence snapshots. Never
        # prefetch all payloads simply to render its task-list count.
        qs = AnnotationTask.objects.prefetch_related("assignments__annotator").annotate(
            _item_count=Count("items", distinct=True)
        )
        is_manager = user.has_role(User.Role.RESEARCHER) or user.has_role(User.Role.ADMIN)
        scope = self.request.query_params.get("scope", "mine")

        if scope == "all":
            if not is_manager:
                return qs.none()
            return qs

        # "mine": the tasks this user is assigned to (managers see all).
        if is_manager:
            return qs
        return qs.filter(assignments__annotator=user)

    def get_serializer_class(self):
        if self.action in ("create", "partial_update"):
            return AnnotationTaskWriteSerializer
        return AnnotationTaskSerializer

    def perform_create(self, serializer):
        serializer.save(created_by=self.request.user)

    # --- Import items from dataset items or experiment results ---

    @action(detail=True, methods=["post"], url_path="items/import")
    def import_items(self, request, pk=None):
        task = self.get_object()
        if task.type == AnnotationTask.TaskType.DATASET_REVIEW:
            return DRFResponse(
                {"detail": "Review campaign snapshots are immutable; prepare a new campaign."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if not request.user.has_role(User.Role.RESEARCHER):
            return DRFResponse(
                {"detail": "Only researchers can import items."}, status=status.HTTP_403_FORBIDDEN
            )

        source = request.data.get("source")  # "dataset_items" or "item_results"
        ids = request.data.get("ids", [])

        if source == "dataset_items":
            from apps.research.models import DatasetItem

            items_to_create = []
            for order, item in enumerate(DatasetItem.objects.filter(id__in=ids)):
                items_to_create.append(
                    AnnotationItem(
                        task=task,
                        display_order=order,
                        payload={
                            "question": item.question,
                            "options": item.options,
                            "gold_answer": item.gold_answer,
                        },
                        source_dataset_item=item,
                    )
                )
            AnnotationItem.objects.bulk_create(items_to_create)

        elif source == "item_results":
            from apps.research.models import ItemResult

            items_to_create = []
            for order, result in enumerate(
                ItemResult.objects.filter(id__in=ids).select_related("dataset_item", "pipeline_run__response")
            ):
                payload = {
                    "question": result.dataset_item.question,
                    "predicted_answer": result.predicted_answer,
                    "outcome": result.outcome,
                }
                try:
                    resp = result.pipeline_run.response
                    payload["explanation"] = resp.explanation
                except Exception:
                    pass
                items_to_create.append(
                    AnnotationItem(
                        task=task,
                        display_order=order,
                        payload=payload,
                        source_item_result=result,
                    )
                )
            AnnotationItem.objects.bulk_create(items_to_create)
        else:
            return DRFResponse(
                {"detail": "source must be 'dataset_items' or 'item_results'."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        return DRFResponse({"detail": f"Imported {len(ids)} items."}, status=status.HTTP_201_CREATED)

    # --- Assign an annotator ---

    @action(detail=True, methods=["post"])
    def assignments(self, request, pk=None):
        task = self.get_object()
        if not request.user.has_role(User.Role.RESEARCHER):
            return DRFResponse(
                {"detail": "Only researchers can assign annotators."},
                status=status.HTTP_403_FORBIDDEN,
            )
        serializer = AssignmentCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        annotator = User.objects.filter(pk=serializer.validated_data["annotator"]).first()
        if annotator is None:
            return DRFResponse({"annotator": "Unknown user."}, status=status.HTTP_400_BAD_REQUEST)
        if task.type == AnnotationTask.TaskType.DATASET_REVIEW and (
            not annotator.is_active or not annotator.has_role(User.Role.ANNOTATOR, User.Role.RESEARCHER)
        ):
            return DRFResponse(
                {"annotator": "Use an active annotator/researcher account."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        assignment, created = Assignment.objects.update_or_create(
            task=task,
            annotator=annotator,
            defaults={"target_count": serializer.validated_data["target_count"]},
        )
        return DRFResponse(
            AssignmentSerializer(assignment).data,
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )

    # --- Next unlabelled item for the current annotator ---

    @action(detail=True, url_path="next-item")
    def next_item(self, request, pk=None):
        task = self.get_object()
        if task.type == AnnotationTask.TaskType.DATASET_REVIEW and (
            task.status != AnnotationTask.Status.ACTIVE
            or not task.assignments.filter(annotator=request.user).exists()
        ):
            return DRFResponse(
                {"detail": "Only assigned reviewers can open an active review queue."},
                status=status.HTTP_403_FORBIDDEN,
            )
        payload = _next_item_payload(task, request.user)
        return DRFResponse(NextItemSerializer(payload).data)

    @extend_schema(
        parameters=[
            OpenApiParameter(
                "filter",
                str,
                enum=["all", *REVIEW_FILTERS],
                description="agree/disagree: both reviews in, no final decision; waiting: reviews missing.",
            )
        ],
        responses=DatasetReviewStatusSerializer,
    )
    @action(detail=True, url_path="review-status")
    def review_status(self, request, pk=None):
        task = self.get_object()
        if task.type != AnnotationTask.TaskType.DATASET_REVIEW:
            return DRFResponse({"detail": "Not a dataset-review campaign."}, status=400)
        items = (
            task.items.annotate(_reviews=Count("annotations", distinct=True))
            .select_related("review_decision__adjudicated_by")
            .order_by("display_order", "id")
        )
        approved = DatasetReviewDecision.objects.filter(item__task=task, labels__decision="approve").count()
        rejected = DatasetReviewDecision.objects.filter(item__task=task, labels__decision="reject").count()
        ready = items.filter(_reviews__gte=2, review_decision__isnull=True).count()
        total = task.items.count()
        states = item_states(task)
        decided = set(DatasetReviewDecision.objects.filter(item__task=task).values_list("item_id", flat=True))
        keep = REVIEW_FILTERS.get(request.query_params.get("filter", "all"))
        if keep is not None:
            items = items.filter(
                pk__in=[
                    item_id for item_id, state in states.items() if keep(state["state"], item_id in decided)
                ]
            )
        open_states = [state["state"] for item_id, state in states.items() if item_id not in decided]
        pager = PageNumberPagination()
        pager.page_size, pager.page_size_query_param, pager.max_page_size = 20, "page_size", 100
        selected = pager.paginate_queryset(items, request)
        results = [
            {
                "id": item.pk,
                "position": item.display_order,
                "question": item.payload.get("question", ""),
                "review_count": item._reviews,
                "agreement": states[item.pk]["state"],
                "differences": states[item.pk]["differences"],
                "decision": getattr(item, "review_decision", None),
            }
            for item in selected
        ]
        body = {
            "count": pager.page.paginator.count,
            "next": pager.get_next_link(),
            "previous": pager.get_previous_link(),
            "results": results,
            "summary": {
                "total": total,
                "pending": total - ready - approved - rejected,
                "ready_for_adjudication": ready,
                "agreed": open_states.count("agree"),
                "disagreed": open_states.count("disagree"),
                "approved": approved,
                "rejected": rejected,
            },
        }
        return DRFResponse(DatasetReviewStatusSerializer(body).data)

    # --- Reviews made on another laptop (review_transfer, review_workbook) ---

    @extend_schema(responses={(200, XLSX_CONTENT_TYPE): OpenApiTypes.BINARY})
    @action(detail=True, url_path="my-reviews-file")
    def my_reviews_file(self, request, pk=None):
        """Every review the current user gave in this task, as a workbook to send to the researcher."""
        task = self.get_object()
        if not task.assignments.filter(annotator=request.user).exists():
            raise PermissionDenied("Only reviewers assigned to this task can download their reviews.")
        header, rows = export_review_file(task, request.user)
        return _xlsx_response(reviewer_workbook(task, header, rows), review_file_name(task, request.user))

    @extend_schema(
        request={"multipart/form-data": ReviewImportSerializer}, responses=ReviewImportSummarySerializer
    )
    @action(detail=True, methods=["post"], url_path="import-reviews", parser_classes=[MultiPartParser])
    def import_reviews(self, request, pk=None):
        """Check (``dry_run``) or add a reviewer's workbook; all its reviews or none."""
        task = self.get_object()
        serializer = ReviewImportSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        upload, dry_run = serializer.validated_data["file"], serializer.validated_data["dry_run"]
        if upload.size > MAX_REVIEW_FILE_BYTES:
            raise serializers.ValidationError({"file": ["The file is larger than any review export."]})
        content = upload.read()
        try:
            header, rows = read_reviewer_workbook(io.BytesIO(content))
            summary = import_review_file(task, header, rows, dry_run=dry_run)
        except DjangoValidationError as exc:
            raise serializers.ValidationError({"file": exc.messages}) from exc
        summary["file_sha256"] = None if dry_run else archive_review_file(task, upload.name, content)
        return DRFResponse(ReviewImportSummarySerializer(summary).data)

    @extend_schema(responses={(200, XLSX_CONTENT_TYPE): OpenApiTypes.BINARY})
    @action(detail=True, url_path="comparison-file")
    def comparison_file(self, request, pk=None):
        """Every question with each reviewer's labels side by side and the final decisions so far."""
        task = self.get_object()
        stamp = timezone.localtime().strftime("%Y%m%d-%H%M")
        return _xlsx_response(
            comparison_workbook(task), f"EduTriage-task{task.pk}-review-comparison-{stamp}.xlsx"
        )

    @extend_schema(request=AcceptAgreedSerializer, responses=AcceptAgreedResultSerializer)
    @action(detail=True, methods=["post"], url_path="accept-agreed")
    def accept_agreed(self, request, pk=None):
        """Record a final decision for the next batch of questions both reviewers agree on."""
        task = self.get_object()
        serializer = AcceptAgreedSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            result = accept_agreed_reviews(task, request.user, **serializer.validated_data)
        except DjangoValidationError as exc:
            raise serializers.ValidationError({"detail": exc.messages}) from exc
        return DRFResponse(AcceptAgreedResultSerializer(result).data)

    # --- Live campaign progress (researchers) ---

    @extend_schema(responses={200: OpenApiTypes.OBJECT})
    @action(detail=True, url_path="live-progress")
    def live_progress(self, request, pk=None):
        """Reviews done and needed, adjudication backlog, strata, the S1/S2 audit and reviewer activity."""
        from .progress import campaign_progress

        return DRFResponse(campaign_progress(self.get_object()))

    # --- Progress ---

    @action(detail=True)
    def progress(self, request, pk=None):
        task = self.get_object()
        total_items = task.items.count()
        assignments = Assignment.objects.filter(task=task).select_related("annotator")
        data = []
        for a in assignments:
            done = Annotation.objects.filter(item__task=task, annotator=a.annotator).count()
            target = a.target_count or total_items
            data.append(
                {
                    "annotator_id": a.annotator_id,
                    "annotator_name": a.annotator.display_name,
                    "target": target,
                    "done": done,
                    "pct": round(done / target * 100, 1) if target else 0,
                }
            )
        return DRFResponse(data)

    # --- Inter-annotator agreement ---

    @action(detail=True)
    def agreement(self, request, pk=None):
        """Cohen's κ for two annotators, Krippendorff's α for more."""
        from edutriage_core.metrics.agreement import (
            cohens_kappa,
            interpret_kappa,
            krippendorff_alpha_nominal,
            label_distribution,
        )

        task = self.get_object()
        annotations = Annotation.objects.filter(item__task=task).select_related("item")
        if not annotations.exists():
            return DRFResponse({"detail": "No annotations yet."}, status=status.HTTP_404_NOT_FOUND)

        def _label_of(annotation) -> str:
            labels = annotation.labels or {}
            if isinstance(labels, dict):
                for key in ("label", "value", "rating"):
                    if key in labels:
                        return str(labels[key])
                return "|".join(f"{k}={v}" for k, v in sorted(labels.items()))
            return str(labels)

        # One entry per item: {annotator_id: label}
        units: dict[int, dict[int, str]] = {}
        for annotation in annotations:
            units.setdefault(annotation.item_id, {})[annotation.annotator_id] = _label_of(annotation)

        overlapping = {item_id: labels for item_id, labels in units.items() if len(labels) > 1}
        annotator_ids = sorted({annotator_id for labels in units.values() for annotator_id in labels})
        all_labels = [label for labels in units.values() for label in labels.values()]

        if len(annotator_ids) >= 2 and overlapping:
            units_list = list(overlapping.values())
            if len(annotator_ids) == 2:
                first, second = annotator_ids[0], annotator_ids[1]
                pairs = [(labels.get(first), labels.get(second)) for labels in units_list]
                pairs = [pair for pair in pairs if all(pair)]
                value = cohens_kappa(pairs)
                metric = "cohen_kappa"
                overlap_items = len(pairs)
            else:
                value = krippendorff_alpha_nominal(units_list)
                metric = "krippendorff_alpha"
                overlap_items = len(units_list)
            interpretation = interpret_kappa(value)
        else:
            value = None
            metric = "cohen_kappa" if len(annotator_ids) == 2 else "krippendorff_alpha"
            overlap_items = len(overlapping)
            interpretation = (
                "Not enough overlapping annotations yet. Two annotators have to label the same items."
            )

        return DRFResponse(
            {
                "metric": metric,
                "value": value,
                "interpretation": interpretation,
                "overlap_items": overlap_items,
                "label_distribution": label_distribution([{0: label} for label in all_labels]),
            }
        )

    # --- CSV export ---

    @action(detail=True)
    def export(self, request, pk=None):
        import csv
        import io

        from django.http import HttpResponse

        task = self.get_object()
        annotations = Annotation.objects.filter(item__task=task).select_related("annotator", "item")

        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow(
            [
                "annotation_id",
                "item_id",
                "annotator_id",
                "annotator",
                "labels",
                "comment",
                "time_spent_ms",
                "created_at",
            ]
        )
        for a in annotations:
            writer.writerow(
                [
                    a.id,
                    a.item_id,
                    a.annotator_id,
                    a.annotator.display_name,
                    str(a.labels),
                    a.comment,
                    a.time_spent_ms,
                    a.created_at.isoformat(),
                ]
            )
        response = HttpResponse(output.getvalue(), content_type="text/csv")
        response["Content-Disposition"] = f'attachment; filename="task_{pk}_annotations.csv"'
        return response


# ---------------------------------------------------------------------------
# AnnotationItem – save a label
# ---------------------------------------------------------------------------


class AnnotationItemViewSet(viewsets.GenericViewSet):
    """
    POST /annotation-items/{id}/annotations/ – save a label for one item.

    Returns the next item for the annotator, so the workspace can move on
    without another request.
    """

    permission_classes = [IsAuthenticated]
    serializer_class = AnnotationWriteSerializer

    def get_permissions(self):
        if self.action in {"reviews", "review_decision"}:
            return [IsAuthenticated(), CanResearch()]
        return super().get_permissions()

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return AnnotationItem.objects.none()
        return AnnotationItem.objects.select_related("task")

    @action(detail=True, methods=["post"])
    def annotations(self, request, pk=None):
        try:
            item = AnnotationItem.objects.get(pk=pk)
        except AnnotationItem.DoesNotExist:
            return DRFResponse({"detail": "Not found."}, status=status.HTTP_404_NOT_FOUND)

        serializer = AnnotationWriteSerializer(
            data={**request.data, "item": item.id}, context={"request": request}
        )
        serializer.is_valid(raise_exception=True)
        serializer.save(annotator=request.user)

        payload = _next_item_payload(item.task, request.user)
        return DRFResponse(NextItemSerializer(payload).data, status=status.HTTP_201_CREATED)

    @extend_schema(responses=DatasetReviewHistorySerializer)
    @action(detail=True, methods=["get"])
    def reviews(self, request, pk=None):
        item = self.get_object()
        if item.task.type != AnnotationTask.TaskType.DATASET_REVIEW:
            return DRFResponse({"detail": "Not a dataset-review item."}, status=400)
        body = {
            "item": item,
            "annotations": item.annotations.select_related("annotator").order_by("pk"),
            "decision": getattr(item, "review_decision", None),
            "required_reviewers": 2,
        }
        return DRFResponse(DatasetReviewHistorySerializer(body).data)

    @extend_schema(request=DatasetReviewFinalizeSerializer, responses={201: DatasetReviewDecisionSerializer})
    @action(detail=True, methods=["post"], url_path="review-decision")
    def review_decision(self, request, pk=None):
        from .review_service import finalize_review

        item = self.get_object()
        if DatasetReviewDecision.objects.filter(item=item).exists():
            return DRFResponse({"detail": "This item already has an immutable final decision."}, status=409)
        serializer = DatasetReviewFinalizeSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            decision = finalize_review(item, request.user, **serializer.validated_data)
        except DjangoValidationError as exc:
            return DRFResponse({"detail": exc.messages}, status=400)
        except IntegrityError:
            return DRFResponse({"detail": "A final decision already exists."}, status=409)
        return DRFResponse(DatasetReviewDecisionSerializer(decision).data, status=201)
