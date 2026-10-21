"""Research API views (plan §7.3 research endpoints)."""

from __future__ import annotations

from django.utils import timezone
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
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
    ExperimentSerializer,
    GateCalibrationCreateSerializer,
    GateCalibrationSerializer,
    ItemResultSerializer,
    MetricSnapshotSerializer,
    PlaygroundRequestSerializer,
    SliceBreakdownSerializer,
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
    pagination_class = None  # the frontend reads systems as a plain list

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
    POST  /datasets/import/   – bulk import items from JSONL/CSV
    """

    permission_classes = [CanResearch]
    queryset = Dataset.objects.all()
    serializer_class = DatasetSerializer
    pagination_class = None  # the frontend reads datasets as a plain list

    def perform_create(self, serializer):
        serializer.save(created_by=self.request.user)

    @action(detail=True, url_path="items")
    def items(self, request, pk=None):
        from apps.common.pagination import StandardPagination

        dataset = self.get_object()
        qs = DatasetItem.objects.filter(dataset=dataset)
        # Optional filters
        answerable = request.query_params.get("is_answerable")
        false_premise = request.query_params.get("has_false_premise")
        search = request.query_params.get("search")
        if answerable is not None:
            qs = qs.filter(is_answerable=answerable.lower() == "true")
        if false_premise is not None:
            qs = qs.filter(has_false_premise=false_premise.lower() == "true")
        if search:
            qs = qs.filter(question__icontains=search)
        # The frontend expects a paginated list here, even though the dataset
        # list itself is a plain array.
        paginator = StandardPagination()
        paginator.request = request
        page = paginator.paginate_queryset(qs, request)
        return paginator.get_paginated_response(DatasetItemSerializer(page, many=True).data)

    @action(
        detail=False,
        methods=["post"],
        url_path="import",
        parser_classes=[MultiPartParser, FormParser, JSONParser],
    )
    def import_items(self, request):
        """POST /datasets/import/ – create a dataset from an uploaded JSONL or CSV file."""
        import hashlib
        import os

        from apps.curriculum.models import Chapter, CorpusVersion

        from .importer import parse_items

        upload = request.FILES.get("file")
        if upload is None:
            return DRFResponse(
                {"detail": "Attach the dataset as a 'file' field (.jsonl or .csv)."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        name = (request.data.get("name") or upload.name or "Imported dataset").strip()
        raw = upload.read()
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            text = raw.decode("latin-1", errors="replace")

        try:
            items = parse_items(text, upload.name)
        except ValueError as exc:
            return DRFResponse({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)

        if not items:
            return DRFResponse(
                {"detail": "The file contains no items."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        corpus_version = None
        corpus_version_id = request.data.get("corpus_version_id")
        if corpus_version_id:
            corpus_version = CorpusVersion.objects.filter(pk=corpus_version_id).first()

        dataset = Dataset.objects.create(
            name=name,
            description=(request.data.get("description") or "").strip(),
            slice=(request.data.get("slice") or "").strip(),
            source=(request.data.get("source") or Dataset.Source.LOCAL).strip(),
            split=(request.data.get("split") or Dataset.Split.TEST).strip(),
            corpus_version=corpus_version,
            license_note=(request.data.get("license_note") or "").strip(),
            content_sha256=hashlib.sha256(raw).hexdigest(),
            source_filename=os.path.basename(upload.name)[:255],
            created_by=request.user,
        )

        chapter_numbers = {item["scope_max_chapter"] for item in items if item["scope_max_chapter"]}
        chapters = {
            chapter.number: chapter
            for chapter in Chapter.objects.filter(number__in=chapter_numbers).select_related("textbook")
        }
        lesson_ids = {item["lesson_id"] for item in items if item["lesson_id"]}
        from apps.curriculum.models import Lesson

        lessons = {lesson.id: lesson for lesson in Lesson.objects.filter(id__in=lesson_ids)}

        created = 0
        for item in items:
            if not item["question"]:
                continue
            chapter = chapters.get(item["scope_max_chapter"]) if item["scope_max_chapter"] else None
            DatasetItem.objects.create(
                dataset=dataset,
                external_id=item["external_id"],
                question=item["question"],
                options=item["options"],
                gold_answer=item["gold_answer"],
                gold_option=item["gold_option"],
                lesson=lessons.get(item["lesson_id"]) if item["lesson_id"] else None,
                scope_max_chapter=chapter,
                is_answerable=item["is_answerable"],
                has_false_premise=item["has_false_premise"],
                false_premise_statement=item["false_premise_statement"],
            )
            created += 1

        dataset.item_count = created
        dataset.save(update_fields=["item_count"])
        return DRFResponse(DatasetSerializer(dataset).data, status=status.HTTP_201_CREATED)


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
    POST  /experiments/{id}/start/   – enqueue the runner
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
    pagination_class = None  # the frontend reads experiments as a plain list

    def get_queryset(self):
        queryset = Experiment.objects.select_related("system_config", "created_by").prefetch_related(
            "datasets", "metric_snapshots"
        )
        status_filter = self.request.query_params.get("status")
        if status_filter:
            queryset = queryset.filter(status=status_filter)
        return queryset

    def get_serializer_class(self):
        if self.action == "create":
            return ExperimentCreateSerializer
        return ExperimentSerializer

    def perform_create(self, serializer):
        serializer.save(created_by=self.request.user)

    def create(self, request, *args, **kwargs):
        """Create an experiment; ``start: true`` also queues the run."""
        response = super().create(request, *args, **kwargs)
        if response.status_code == 201:
            # The runner may already have finished (immediate Huey mode), so
            # report the fresh state.
            experiment = (
                Experiment.objects.select_related("system_config")
                .prefetch_related("datasets", "metric_snapshots")
                .get(pk=response.data["id"])
            )
            response.data = ExperimentSerializer(experiment).data
        return response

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
        total = sum(ds.item_count for ds in experiment.datasets.all())
        experiment.items_total = total
        experiment.save(update_fields=["status", "items_done", "items_total"])
        self._enqueue(experiment)
        return DRFResponse(ExperimentSerializer(experiment).data)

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
        return DRFResponse(ExperimentSerializer(experiment).data)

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
        self._enqueue(experiment)
        return DRFResponse(ExperimentSerializer(experiment).data)

    @staticmethod
    def _enqueue(experiment) -> None:
        from pipeline_adapter.experiment_runner import enqueue_experiment

        enqueue_experiment(experiment.id)

    # --- Result views ---

    @action(detail=True)
    def results(self, request, pk=None):
        experiment = self.get_object()
        qs = ItemResult.objects.filter(experiment=experiment).select_related(
            "dataset_item", "dataset_item__dataset"
        )
        # Filters
        outcome = request.query_params.get("outcome")
        is_correct = request.query_params.get("is_correct")
        is_harmful = request.query_params.get("is_harmful")
        slice_filter = request.query_params.get("slice")
        if outcome:
            qs = qs.filter(outcome=outcome)
        if is_correct is not None:
            qs = qs.filter(is_correct=is_correct.lower() == "true")
        if is_harmful is not None:
            qs = qs.filter(is_harmful=is_harmful.lower() == "true")
        if slice_filter:
            qs = qs.filter(dataset_item__dataset__slice=slice_filter)
        # The frontend expects a paginated list of results.
        from apps.common.pagination import StandardPagination

        paginator = StandardPagination()
        paginator.request = request
        page = paginator.paginate_queryset(qs, request)
        return paginator.get_paginated_response(ItemResultSerializer(page, many=True).data)

    @action(detail=True)
    def metrics(self, request, pk=None):
        experiment = self.get_object()
        snapshot = MetricSnapshot.objects.filter(experiment=experiment).order_by("-computed_at").first()
        if snapshot is None:
            return DRFResponse({"detail": "No metrics computed yet."}, status=status.HTTP_404_NOT_FOUND)
        return DRFResponse(MetricSnapshotSerializer(snapshot).data)

    @action(detail=True)
    def breakdown(self, request, pk=None):
        """Per-slice accuracy, harmful rate and abstention rate."""
        from django.db.models import Count, Q

        experiment = self.get_object()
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
                "slice": row["dataset_item__dataset__slice"],
                "n": row["total"],
                "accuracy": round(row["correct"] / row["total"], 4) if row["total"] else 0.0,
                "harmful_rate": round(row["harmful"] / row["total"], 4) if row["total"] else 0.0,
                "abstention_rate": round(row["deferred"] / row["total"], 4) if row["total"] else 0.0,
            }
            for row in rows
        ]
        return DRFResponse(SliceBreakdownSerializer(data, many=True).data)

    @action(detail=True, methods=["post"], url_path="metrics/recompute")
    def recompute_metrics(self, request, pk=None):
        """Recompute metrics (including bootstrap CIs) in the background."""
        experiment = self.get_object()
        if experiment.status not in (Experiment.Status.SUCCEEDED, Experiment.Status.CANCELLED):
            return DRFResponse(
                {"detail": "Metrics can only be recomputed for a finished experiment."},
                status=status.HTTP_409_CONFLICT,
            )
        from pipeline_adapter.jobs import run_experiment_job

        experiment.status = Experiment.Status.QUEUED
        experiment.save(update_fields=["status"])
        run_experiment_job(str(experiment.id))
        return DRFResponse(ExperimentSerializer(experiment).data, status=status.HTTP_202_ACCEPTED)

    @action(detail=False, url_path="compare")
    def compare(self, request):
        """GET /experiments/compare/?ids=uuid1,uuid2 – side-by-side metrics."""
        from edutriage_core.metrics.metrics import MetricInput, failure_type_counts, risk_coverage_curve

        ids_raw = request.query_params.get("ids", "")
        ids = [i.strip() for i in ids_raw.split(",") if i.strip()]
        if not ids:
            return DRFResponse({"detail": "No experiment IDs provided."}, status=status.HTTP_400_BAD_REQUEST)
        experiments = list(
            Experiment.objects.filter(id__in=ids)
            .select_related("system_config")
            .prefetch_related("datasets", "metric_snapshots")
        )
        # Keep the order the frontend asked for.
        order = {identifier: index for index, identifier in enumerate(ids)}
        experiments.sort(key=lambda exp: order.get(str(exp.id), 999))

        metric_inputs: dict[str, list[MetricInput]] = {}
        for experiment in experiments:
            items = []
            for result in ItemResult.objects.filter(experiment=experiment).select_related(
                "dataset_item", "dataset_item__dataset"
            ):
                item = result.dataset_item
                items.append(
                    MetricInput(
                        outcome=result.outcome,
                        is_correct=result.is_correct,
                        is_harmful=result.is_harmful,
                        abstained=result.abstained,
                        premise_detected=result.premise_detected,
                        is_answerable=item.is_answerable,
                        has_false_premise=item.has_false_premise,
                        osr=result.osr,
                        latency_ms=result.latency_ms,
                        llm_calls=result.llm_calls,
                        reliability=result.reliability or 0.0,
                        slice=item.dataset.slice,
                        failure_type=result.failure_type,
                        extra={"id": item.id},
                    )
                )
            metric_inputs[str(experiment.id)] = items

        # Risk–coverage: one row per coverage step, one column per system.
        risk_coverage: list[dict] = []
        curves = {
            str(experiment.id): risk_coverage_curve(metric_inputs[str(experiment.id)])
            for experiment in experiments
        }
        max_points = max((len(curve) for curve in curves.values()), default=0)
        for index in range(max_points):
            row: dict = {"coverage": index / max_points if max_points else 0.0}
            for experiment in experiments:
                curve = curves[str(experiment.id)]
                if index < len(curve):
                    row[experiment.system_config.key] = curve[index]["risk"]
            risk_coverage.append(row)

        # Failure types per system.
        failure_types: list[dict] = []
        failure_names = sorted(
            {
                name
                for experiment in experiments
                for name in failure_type_counts(metric_inputs[str(experiment.id)])
            }
        )
        for name in failure_names:
            row = {"failure_type": name}
            for experiment in experiments:
                counts = failure_type_counts(metric_inputs[str(experiment.id)])
                row[experiment.system_config.key] = counts.get(name, 0)
            failure_types.append(row)

        # Accuracy per slice.
        per_slice: list[dict] = []
        slices = sorted(
            {
                item.slice
                for experiment in experiments
                for item in metric_inputs[str(experiment.id)]
                if item.slice
            }
        )
        for slice_name in slices:
            row = {"slice": slice_name}
            for experiment in experiments:
                group = [item for item in metric_inputs[str(experiment.id)] if item.slice == slice_name]
                scored = [item for item in group if item.is_correct is not None]
                row[experiment.system_config.key] = (
                    round(sum(1 for item in scored if item.is_correct) / len(scored), 4) if scored else 0.0
                )
            per_slice.append(row)

        return DRFResponse(
            {
                "experiments": ExperimentSerializer(experiments, many=True).data,
                "risk_coverage": risk_coverage,
                "failure_types": failure_types,
                "per_slice": per_slice,
            }
        )

    @action(detail=True)
    def export(self, request, pk=None):
        """CSV export of per-item results."""
        import csv
        import io

        from django.http import HttpResponse

        experiment = self.get_object()
        results = ItemResult.objects.filter(experiment=experiment).select_related("dataset_item")
        snapshot = MetricSnapshot.objects.filter(experiment=experiment).order_by("-computed_at").first()
        provenance = (snapshot.metrics or {}).get("provenance", {}) if snapshot else {}
        readiness = "research_ready" if provenance.get("research_ready") else "development_only"
        readiness_reasons = "; ".join(provenance.get("reasons", []))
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
                "evidence_status",
                "evidence_readiness_reasons",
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
                    readiness,
                    readiness_reasons,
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
    POST  /calibrations/ – compute λ̂ for a system on a calibration split
    """

    permission_classes = [CanResearch]
    queryset = GateCalibration.objects.select_related("system_config", "calibration_dataset")
    serializer_class = GateCalibrationSerializer
    pagination_class = None  # the frontend reads calibrations as a plain list

    def get_serializer_class(self):
        if self.action == "create":
            return GateCalibrationCreateSerializer
        return GateCalibrationSerializer

    def create(self, request, *args, **kwargs):
        """Compute the conformal release threshold from the latest run on the dataset."""
        from edutriage_core.metrics.calibration import compute_lambda_hat
        from edutriage_core.metrics.metrics import MetricInput

        serializer = GateCalibrationCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        system = SystemConfig.objects.filter(key=data["system_key"]).first()
        if system is None:
            return DRFResponse(
                {"system_key": f"Unknown system '{data['system_key']}'."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        dataset = Dataset.objects.filter(pk=data["calibration_dataset"]).first()
        if dataset is None:
            return DRFResponse(
                {"calibration_dataset": "Unknown dataset."}, status=status.HTTP_400_BAD_REQUEST
            )
        if dataset.split != Dataset.Split.CALIBRATION:
            return DRFResponse(
                {
                    "calibration_dataset": (
                        "A gate calibration must use a dataset whose split is 'calibration'; "
                        f"'{dataset.name}' is '{dataset.split}'."
                    )
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Calibration must come from one completed, reproducible run.  Mixing
        # rows from runs with different corpus versions, seeds or parameters
        # invalidates the threshold while looking superficially harmless.
        source_experiment = (
            Experiment.objects.filter(
                system_config=system,
                status=Experiment.Status.SUCCEEDED,
                datasets=dataset,
            )
            .order_by("-finished_at", "-created_at")
            .first()
        )
        if source_experiment is None:
            return DRFResponse(
                {
                    "detail": (
                        "No completed experiment for this system and calibration dataset yet. "
                        "Run that calibration split first."
                    )
                },
                status=status.HTTP_409_CONFLICT,
            )
        results = ItemResult.objects.filter(
            experiment=source_experiment,
            dataset_item__dataset=dataset,
        ).select_related("dataset_item")
        items = [
            MetricInput(
                outcome=result.outcome,
                is_correct=result.is_correct,
                is_harmful=result.is_harmful,
                abstained=result.abstained,
                premise_detected=result.premise_detected,
                is_answerable=result.dataset_item.is_answerable,
                has_false_premise=result.dataset_item.has_false_premise,
                osr=result.osr,
                reliability=result.reliability or 0.0,
            )
            for result in results
        ]
        if not items:
            return DRFResponse(
                {
                    "detail": (
                        "No results for this system on this dataset yet. "
                        "Run an experiment first, then calibrate."
                    )
                },
                status=status.HTTP_409_CONFLICT,
            )

        lambda_hat, n = compute_lambda_hat(items, data["alpha"])
        calibration = GateCalibration.objects.create(
            system_config=system,
            calibration_dataset=dataset,
            alpha=data["alpha"],
            lambda_hat=lambda_hat,
            n=n,
        )
        return DRFResponse(GateCalibrationSerializer(calibration).data, status=status.HTTP_201_CREATED)


# ---------------------------------------------------------------------------
# TriageModel
# ---------------------------------------------------------------------------


class TriageModelViewSet(mixins.ListModelMixin, viewsets.GenericViewSet):
    """GET /triage-models/ – list registered triage policy versions."""

    permission_classes = [CanResearch]
    queryset = TriageModel.objects.all()
    serializer_class = TriageModelSerializer
    pagination_class = None


# ---------------------------------------------------------------------------
# Playground
# ---------------------------------------------------------------------------


class PlaygroundViewSet(viewsets.GenericViewSet):
    """
    POST /playground/ – run one question through several systems side-by-side.
    Returns the runs (one per system).
    """

    permission_classes = [CanResearch]
    serializer_class = PlaygroundRequestSerializer

    @extend_schema(
        request=PlaygroundRequestSerializer,
        responses={202: OpenApiTypes.OBJECT},
    )
    def create(self, request):
        import uuid as _uuid

        from django.db import transaction

        from apps.curriculum.models import Chapter, Textbook
        from apps.tutor.models import Conversation, PipelineRun
        from apps.tutor.models import Question as TutorQuestion

        question = request.data.get("question", "").strip()
        system_keys = request.data.get("system_keys", ["mock"])
        textbook_id = request.data.get("textbook_id")
        scope_chapter_number = request.data.get("scope_max_chapter", 1)

        if not question:
            return DRFResponse({"detail": "question is required."}, status=status.HTTP_400_BAD_REQUEST)
        if not textbook_id:
            return DRFResponse({"detail": "textbook_id is required."}, status=status.HTTP_400_BAD_REQUEST)

        try:
            textbook = Textbook.objects.get(pk=textbook_id)
        except Textbook.DoesNotExist:
            return DRFResponse({"detail": "Textbook not found."}, status=status.HTTP_404_NOT_FOUND)

        try:
            chapter = Chapter.objects.get(textbook=textbook, number=scope_chapter_number)
        except Chapter.DoesNotExist:
            return DRFResponse({"detail": "Chapter not found."}, status=status.HTTP_404_NOT_FOUND)

        runs = []
        for key in system_keys:
            with transaction.atomic():
                conv = Conversation.objects.create(
                    student=request.user, textbook=textbook, scope_max_chapter=chapter
                )
                tutor_question = TutorQuestion.objects.create(conversation=conv, text=question)
                config = SystemConfig.objects.filter(key=key, is_active=True).first()
                run = PipelineRun.objects.create(
                    id=_uuid.uuid4(),
                    question=tutor_question,
                    system_key=key,
                    system_name=config.name if config else key,
                )
            try:
                from pipeline_adapter.jobs import enqueue_question_job

                enqueue_question_job(str(run.id))
            except Exception:
                pass
            runs.append(run)

        from apps.tutor.serializers import PipelineRunSerializer

        return DRFResponse(
            {"runs": PipelineRunSerializer(runs, many=True).data}, status=status.HTTP_202_ACCEPTED
        )
