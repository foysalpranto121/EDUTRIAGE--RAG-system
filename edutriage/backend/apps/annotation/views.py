"""Annotation API views (plan §7.3 annotation endpoints)."""

from __future__ import annotations

import random

from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response as DRFResponse

from apps.accounts.models import User
from apps.common.permissions import role_required

from .models import Annotation, AnnotationItem, AnnotationTask, Assignment
from .serializers import (
    AnnotationItemSerializer,
    AnnotationSerializer,
    AnnotationTaskSerializer,
    AnnotationTaskWriteSerializer,
    AnnotationWriteSerializer,
    AssignmentSerializer,
)

CanResearch = role_required(User.Role.RESEARCHER)


class AnnotationTaskViewSet(
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    mixins.CreateModelMixin,
    mixins.UpdateModelMixin,
    viewsets.GenericViewSet,
):
    """
    GET    /annotation-tasks/            – list tasks (annotators see own; researchers see all)
    GET    /annotation-tasks/{id}/       – task detail
    POST   /annotation-tasks/            – create a task (researcher)
    PATCH  /annotation-tasks/{id}/       – update task status, guidelines etc.
    POST   /annotation-tasks/{id}/items/import/ – fill task from dataset items or experiment results
    GET    /annotation-tasks/{id}/next-item/    – next unlabelled item for the current annotator
    GET    /annotation-tasks/{id}/progress/     – progress per annotator
    GET    /annotation-tasks/{id}/agreement/    – Cohen's κ or Krippendorff's α
    GET    /annotation-tasks/{id}/export/       – CSV export
    """

    permission_classes = [IsAuthenticated]
    http_method_names = ["get", "post", "patch", "head", "options"]

    def get_queryset(self):
        user = self.request.user
        qs = AnnotationTask.objects.prefetch_related("items", "assignments")
        if user.has_role(User.Role.RESEARCHER) or user.has_role(User.Role.ADMIN):
            return qs
        # Annotators and teachers only see tasks they are assigned to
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
        if not request.user.has_role(User.Role.RESEARCHER):
            return DRFResponse({"detail": "Only researchers can import items."}, status=status.HTTP_403_FORBIDDEN)

        source = request.data.get("source")  # "dataset_items" or "item_results"
        ids = request.data.get("ids", [])

        if source == "dataset_items":
            from apps.research.models import DatasetItem

            items_to_create = []
            for item in DatasetItem.objects.filter(id__in=ids):
                items_to_create.append(
                    AnnotationItem(
                        task=task,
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
            for result in ItemResult.objects.filter(id__in=ids).select_related("dataset_item", "pipeline_run__response"):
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

    # --- Next unlabelled item for the current annotator ---

    @action(detail=True, url_path="next-item")
    def next_item(self, request, pk=None):
        task = self.get_object()
        annotator = request.user

        labelled_ids = Annotation.objects.filter(
            item__task=task, annotator=annotator
        ).values_list("item_id", flat=True)

        remaining = AnnotationItem.objects.filter(task=task).exclude(id__in=labelled_ids)

        # In blind mode shuffle per annotator deterministically
        if task.blind_mode:
            ids = list(remaining.values_list("id", flat=True))
            rng = random.Random(annotator.id)
            rng.shuffle(ids)
            item = AnnotationItem.objects.filter(id=ids[0]).first() if ids else None
        else:
            item = remaining.order_by("display_order", "id").first()

        if item is None:
            return DRFResponse({"detail": "No more items to label."}, status=status.HTTP_404_NOT_FOUND)

        # Optionally hide system_key in blind mode
        data = AnnotationItemSerializer(item).data
        if task.blind_mode and "system_key" in data.get("payload", {}):
            data["payload"].pop("system_key", None)

        return DRFResponse(data)

    # --- Progress ---

    @action(detail=True)
    def progress(self, request, pk=None):
        task = self.get_object()
        total_items = task.items.count()
        assignments = Assignment.objects.filter(task=task).select_related("annotator")
        data = []
        for a in assignments:
            done = Annotation.objects.filter(item__task=task, annotator=a.annotator).count()
            data.append(
                {
                    "annotator_id": a.annotator_id,
                    "annotator_name": a.annotator.display_name,
                    "target": a.target_count or total_items,
                    "done": done,
                    "pct": round(done / (a.target_count or total_items) * 100, 1) if (a.target_count or total_items) else 0,
                }
            )
        return DRFResponse(data)

    # --- Inter-annotator agreement ---

    @action(detail=True)
    def agreement(self, request, pk=None):
        task = self.get_object()
        # Simple Cohen's κ for two annotators; Krippendorff's α for more
        # For now return a placeholder structure
        annotations = Annotation.objects.filter(item__task=task)
        if annotations.count() == 0:
            return DRFResponse({"detail": "No annotations yet."}, status=status.HTTP_404_NOT_FOUND)

        # Placeholder: compute basic agreement
        annotator_ids = list(
            annotations.values_list("annotator_id", flat=True).distinct()
        )
        return DRFResponse(
            {
                "annotator_count": len(annotator_ids),
                "annotation_count": annotations.count(),
                "kappa": None,  # computed in Phase 7 when krippendorff is installed
                "alpha": None,
                "note": "Full inter-annotator agreement computation will be implemented in Phase 7.",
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
        writer.writerow(["annotation_id", "item_id", "annotator_id", "annotator", "labels", "comment", "time_spent_ms", "created_at"])
        for a in annotations:
            writer.writerow([
                a.id,
                a.item_id,
                a.annotator_id,
                a.annotator.display_name,
                str(a.labels),
                a.comment,
                a.time_spent_ms,
                a.created_at.isoformat(),
            ])
        response = HttpResponse(output.getvalue(), content_type="text/csv")
        response["Content-Disposition"] = f'attachment; filename="task_{pk}_annotations.csv"'
        return response


# ---------------------------------------------------------------------------
# AnnotationItem – save a label
# ---------------------------------------------------------------------------


class AnnotationItemViewSet(viewsets.GenericViewSet):
    """
    POST /annotation-items/{id}/annotations/ – save a label for one item
    """

    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        return AnnotationItem.objects.select_related("task")

    @action(detail=True, methods=["post"])
    def annotations(self, request, pk=None):
        try:
            item = AnnotationItem.objects.get(pk=pk)
        except AnnotationItem.DoesNotExist:
            return DRFResponse({"detail": "Not found."}, status=status.HTTP_404_NOT_FOUND)

        serializer = AnnotationWriteSerializer(data={**request.data, "item": item.id}, context={"request": request})
        serializer.is_valid(raise_exception=True)
        annotation = serializer.save(annotator=request.user)
        return DRFResponse(AnnotationSerializer(annotation).data, status=status.HTTP_201_CREATED)
