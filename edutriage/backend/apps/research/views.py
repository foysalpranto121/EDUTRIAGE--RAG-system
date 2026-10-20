"""Research API views (plan §7.3 research endpoints)."""

from __future__ import annotations

from django.utils import timezone
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response as DRFResponse

from apps.accounts.models import User
from apps.common.permissions import role_required

from .models import (
    Dataset,
    DatasetItem,
    Experiment,
    GateCalibration,
    ItemResult,
    MetricSnapshot,
    SystemConfig,
    TriageModel,
)
from .serializers import (
    DatasetItemSerializer,
    DatasetSerializer,
    ExperimentCreateSerializer,
    ExperimentListSerializer,
    GateCalibrationSerializer,
    ItemResultSerializer,
    MetricSnapshotSerializer,
    SystemConfigSerializer,
    SystemConfigWriteSerializer,
    TriageModelSerializer,
)

CanResearch = role_required(User.Role.RESEARCHER)


# ---------------------------------------------------------------------------
# SystemConfig
# ---------------------------------------------------------------------------


class SystemConfigViewSet(
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    mixins.CreateModelMixin,
    mixins.UpdateModelMixin,
    viewsets.GenericViewSet,
):
    """
    GET    /systems/         – list all system configs
    GET    /systems/{id}/    – detail
    POST   /systems/         – create a new config
    PATCH  /systems/{id}/    – update a config
    """

    permission_classes = [CanResearch]
    queryset = SystemConfig.objects.all()
    http_method_names = ["get", "post", "patch", "head", "options"]

    def get_serializer_class(self):
        if self.action in ("create", "partial_update"):
            return SystemConfigWriteSerializer
        return SystemConfigSerializer


# ---------------------------------------------------------------------------
# Dataset & DatasetItem
# ---------------------------------------------------------------------------


class DatasetViewSet(
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    mixins.CreateModelMixin,
    viewsets.GenericViewSet,
):
    """
    GET   /datasets/          – list all datasets
    GET   /datasets/{id}/     – detail
    POST  /datasets/          – create a dataset record (items added via import)
    GET   /datasets/{id}/items/ – browse items (filter by is_answerable, has_false_premise)
    POST  /datasets/import/   – bulk import items from JSONL/CSV (not yet implemented)
    """

    permission_classes = [CanResearch]
    queryset = Dataset.objects.all()
    serializer_class = DatasetSerializer

    def perform_create(self, serializer):
        serializer.save(created_by=self.request.user)

    @action(detail=True, url_path="items")
    def items(self, request, pk=None):
        dataset = self.get_object()
        qs = DatasetItem.objects.filter(dataset=dataset)
        # Optional filters
        answerable = request.query_params.get("is_answerable")
        false_premise = request.query_params.get("has_false_premise")
        if answerable is not None:
            qs = qs.filter(is_answerable=answerable.lower() == "true")
        if false_premise is not None:
            qs = qs.filter(has_false_premise=false_premise.lower() == "true")
        page = self.paginate_queryset(qs)
        if page is not None:
            return self.get_paginated_response(DatasetItemSerializer(page, many=True).data)
        return DRFResponse(DatasetItemSerializer(qs, many=True).data)

    @action(detail=False, methods=["post"])
    def import_items(self, request):
        """Placeholder: JSONL/CSV import will be implemented in Phase 6."""
        return DRFResponse(
            {"detail": "Dataset import is not yet implemented."},
            status=status.HTTP_501_NOT_IMPLEMENTED,
        )


# ---------------------------------------------------------------------------
# Experiment
# ---------------------------------------------------------------------------


class ExperimentViewSet(
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    mixins.CreateModelMixin,
    viewsets.GenericViewSet,
):
    """
    GET   /experiments/              – list experiments
    GET   /experiments/{id}/         – status and progress
    POST  /experiments/              – create
    POST  /experiments/{id}/start/   – enqueue (sets status → queued)
    POST  /experiments/{id}/cancel/  – cancel
    POST  /experiments/{id}/resume/  – resume (skips already-done items)
    GET   /experiments/{id}/results/ – per-item results
    GET   /experiments/{id}/metrics/ – latest metric snapshot
    GET   /experiments/{id}/breakdown/ – per-slice metrics
    POST  /experiments/{id}/metrics/recompute/ – recompute in background
    GET   /experiments/compare/?ids=…  – side-by-side comparison
    GET   /experiments/{id}/export/  – CSV export
    """

    permission_classes = [CanResearch]

    def get_queryset(self):
        return Experiment.objects.select_related("system_config", "created_by").prefetch_related("datasets")

    def get_serializer_class(self):
        if self.action == "create":
            return ExperimentCreateSerializer
        return ExperimentListSerializer

    def perform_create(self, serializer):
        serializer.save(created_by=self.request.user)

    # --- Control actions ---

    @action(detail=True, methods=["post"])
    def start(self, request, pk=None):
        experiment = self.get_object()
        if experiment.status not in (Experiment.Status.DRAFT, Experiment.Status.FAILED):
            return DRFResponse(
                {"detail": f"Cannot start an experiment with status '{experiment.status}'."},
                status=status.HTTP_409_CONFLICT,
            )
        experiment.status = Experiment.Status.QUEUED
        experiment.items_done = 0
        # Count total items across all datasets
        total = sum(ds.item_count for ds in experiment.datasets.all())
        experiment.items_total = total
        experiment.save(update_fields=["status", "items_done", "items_total"])
        # TODO Phase 8: enqueue experiment batch jobs via Huey
        return DRFResponse(ExperimentListSerializer(experiment).data)

    @action(detail=True, methods=["post"])
    def cancel(self, request, pk=None):
        experiment = self.get_object()
        if experiment.status in (Experiment.Status.SUCCEEDED, Experiment.Status.CANCELLED):
            return DRFResponse(
                {"detail": "Experiment is already finished."},
                status=status.HTTP_409_CONFLICT,
            )
        experiment.status = Experiment.Status.CANCELLED
        experiment.finished_at = timezone.now()
        experiment.save(update_fields=["status", "finished_at"])
        return DRFResponse(ExperimentListSerializer(experiment).data)

    @action(detail=True, methods=["post"])
    def resume(self, request, pk=None):
        experiment = self.get_object()
        if experiment.status not in (Experiment.Status.CANCELLED, Experiment.Status.FAILED):
            return DRFResponse(
                {"detail": "Only cancelled or failed experiments can be resumed."},
                status=status.HTTP_409_CONFLICT,
            )
        experiment.status = Experiment.Status.QUEUED
        experiment.save(update_fields=["status"])
        # TODO Phase 8: re-enqueue batch jobs skipping finished items
        return DRFResponse(ExperimentListSerializer(experiment).data)

    # --- Result views ---

    @action(detail=True)
    def results(self, request, pk=None):
        experiment = self.get_object()
        qs = ItemResult.objects.filter(experiment=experiment).select_related("dataset_item")
        # Filters
        outcome = request.query_params.get("outcome")
        is_correct = request.query_params.get("is_correct")
        is_harmful = request.query_params.get("is_harmful")
        if outcome:
            qs = qs.filter(outcome=outcome)
        if is_correct is not None:
            qs = qs.filter(is_correct=is_correct.lower() == "true")
        if is_harmful is not None:
            qs = qs.filter(is_harmful=is_harmful.lower() == "true")
        page = self.paginate_queryset(qs)
        if page is not None:
            return self.get_paginated_response(ItemResultSerializer(page, many=True).data)
        return DRFResponse(ItemResultSerializer(qs, many=True).data)

    @action(detail=True)
    def metrics(self, request, pk=None):
        experiment = self.get_object()
        snapshot = MetricSnapshot.objects.filter(experiment=experiment).order_by("-computed_at").first()
        if snapshot is None:
            return DRFResponse({"detail": "No metrics computed yet."}, status=status.HTTP_404_NOT_FOUND)
        return DRFResponse(MetricSnapshotSerializer(snapshot).data)

    @action(detail=True)
    def breakdown(self, request, pk=None):
        """Per-slice accuracy, harmful rate and deferral rate (aggregated from ItemResult)."""
        experiment = self.get_object()
        # Group by dataset slice via the dataset_item → dataset relation
        from django.db.models import Avg, Count, Q

        rows = (
            ItemResult.objects.filter(experiment=experiment)
            .values("dataset_item__dataset__slice")
            .annotate(
                total=Count("id"),
                correct=Count("id", filter=Q(is_correct=True)),
                harmful=Count("id", filter=Q(is_harmful=True)),
                deferred=Count("id", filter=Q(outcome="deferred")),
            )
        )
        data = [
            {
                "slice": r["dataset_item__dataset__slice"],
                "total": r["total"],
                "accuracy": round(r["correct"] / r["total"], 4) if r["total"] else None,
                "harmful_rate": round(r["harmful"] / r["total"], 4) if r["total"] else None,
                "deferral_rate": round(r["deferred"] / r["total"], 4) if r["total"] else None,
            }
            for r in rows
        ]
        return DRFResponse(data)

    @action(detail=True, methods=["post"], url_path="metrics/recompute")
    def recompute_metrics(self, request, pk=None):
        """Recompute metrics (including bootstrap CIs) in the background."""
        experiment = self.get_object()
        if experiment.status != Experiment.Status.SUCCEEDED:
            return DRFResponse(
                {"detail": "Metrics can only be recomputed for succeeded experiments."},
                status=status.HTTP_409_CONFLICT,
            )
        # TODO Phase 8: enqueue metrics recompute job via Huey
        return DRFResponse({"detail": "Metric recompute job enqueued."})

    @action(detail=False, url_path="compare")
    def compare(self, request):
        """GET /experiments/compare/?ids=uuid1,uuid2 – side-by-side metrics."""
        ids_raw = request.query_params.get("ids", "")
        ids = [i.strip() for i in ids_raw.split(",") if i.strip()]
        if not ids:
            return DRFResponse({"detail": "No experiment IDs provided."}, status=status.HTTP_400_BAD_REQUEST)
        experiments = Experiment.objects.filter(id__in=ids).select_related("system_config")
        result = []
        for exp in experiments:
            snapshot = MetricSnapshot.objects.filter(experiment=exp).order_by("-computed_at").first()
            result.append(
                {
                    "id": str(exp.id),
                    "name": exp.name,
                    "system_key": exp.system_config.key,
                    "metrics": snapshot.metrics if snapshot else {},
                }
            )
        return DRFResponse(result)

    @action(detail=True)
    def export(self, request, pk=None):
        """CSV export of per-item results."""
        import csv
        import io

        from django.http import HttpResponse

        experiment = self.get_object()
        results = ItemResult.objects.filter(experiment=experiment).select_related("dataset_item")
        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow(
            [
                "item_id",
                "external_id",
                "question",
                "gold_answer",
                "predicted_answer",
                "outcome",
                "is_correct",
                "is_harmful",
                "abstained",
                "osr",
                "latency_ms",
                "llm_calls",
            ]
        )
        for r in results:
            writer.writerow(
                [
                    r.dataset_item_id,
                    r.dataset_item.external_id,
                    r.dataset_item.question,
                    r.dataset_item.gold_answer,
                    r.predicted_answer,
                    r.outcome,
                    r.is_correct,
                    r.is_harmful,
                    r.abstained,
                    r.osr,
                    r.latency_ms,
                    r.llm_calls,
                ]
            )
        response = HttpResponse(output.getvalue(), content_type="text/csv")
        response["Content-Disposition"] = f'attachment; filename="experiment_{pk}_results.csv"'
        return response


# ---------------------------------------------------------------------------
# GateCalibration
# ---------------------------------------------------------------------------


class GateCalibrationViewSet(
    mixins.ListModelMixin,
    mixins.CreateModelMixin,
    viewsets.GenericViewSet,
):
    """
    GET   /calibrations/ – list calibrations
    POST  /calibrations/ – run a calibration (placeholder)
    """

    permission_classes = [CanResearch]
    queryset = GateCalibration.objects.select_related("system_config", "calibration_dataset")
    serializer_class = GateCalibrationSerializer

    def perform_create(self, serializer):
        # TODO Phase 8: actually compute λ̂ from ItemResult data
        serializer.save(lambda_hat=0.5, n=0)


# ---------------------------------------------------------------------------
# TriageModel
# ---------------------------------------------------------------------------


class TriageModelViewSet(mixins.ListModelMixin, viewsets.GenericViewSet):
    """GET /triage-models/ – list registered triage policy versions."""

    permission_classes = [CanResearch]
    queryset = TriageModel.objects.all()
    serializer_class = TriageModelSerializer


# ---------------------------------------------------------------------------
# Playground
# ---------------------------------------------------------------------------


class PlaygroundViewSet(viewsets.GenericViewSet):
    """
    POST /playground/ – run one question through several systems side-by-side.
    Returns a list of run IDs (one per system).
    """

    permission_classes = [CanResearch]

    def create(self, request):
        question = request.data.get("question", "").strip()
        system_keys = request.data.get("system_keys", ["mock"])
        textbook_id = request.data.get("textbook_id")
        scope_chapter_number = request.data.get("scope_chapter_number", 1)

        if not question:
            return DRFResponse({"detail": "question is required."}, status=status.HTTP_400_BAD_REQUEST)
        if not textbook_id:
            return DRFResponse({"detail": "textbook_id is required."}, status=status.HTTP_400_BAD_REQUEST)

        from apps.curriculum.models import Chapter, Textbook
        from apps.tutor.models import Conversation, PipelineRun, Question as TutorQuestion

        import uuid as _uuid
        from django.db import transaction

        try:
            textbook = Textbook.objects.get(pk=textbook_id)
        except Textbook.DoesNotExist:
            return DRFResponse({"detail": "Textbook not found."}, status=status.HTTP_404_NOT_FOUND)

        try:
            chapter = Chapter.objects.get(textbook=textbook, number=scope_chapter_number)
        except Chapter.DoesNotExist:
            return DRFResponse({"detail": "Chapter not found."}, status=status.HTTP_404_NOT_FOUND)

        run_ids = []
        for key in system_keys:
            with transaction.atomic():
                conv = Conversation.objects.create(
                    student=request.user, textbook=textbook, scope_max_chapter=chapter
                )
                q = TutorQuestion.objects.create(conversation=conv, text=question)
                config = SystemConfig.objects.filter(key=key, is_active=True).first()
                run = PipelineRun.objects.create(
                    id=_uuid.uuid4(),
                    question=q,
                    system_key=key,
                    system_name=config.name if config else key,
                )
            try:
                from pipeline_adapter.jobs import enqueue_question_job
                enqueue_question_job(str(run.id))
            except Exception:
                pass
            run_ids.append(str(run.id))

        return DRFResponse({"run_ids": run_ids}, status=status.HTTP_202_ACCEPTED)
