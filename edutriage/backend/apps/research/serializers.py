"""Research serializers – shapes match frontend types.ts (plan §7.3 research endpoints)."""

from __future__ import annotations

from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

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

DEFAULT_EST_SECONDS = 8


# ---------------------------------------------------------------------------
# SystemConfig
# ---------------------------------------------------------------------------


class SystemConfigSerializer(serializers.ModelSerializer):
    """Matches the SystemConfig type in types.ts."""

    kind = serializers.SerializerMethodField()
    est_seconds_per_question = serializers.SerializerMethodField()

    class Meta:
        model = SystemConfig
        fields = [
            "id",
            "key",
            "name",
            "description",
            "kind",
            "params",
            "is_active",
            "est_seconds_per_question",
        ]

    def get_kind(self, obj) -> str:
        """ours | baseline | ablation | mock."""
        if obj.key == "mock":
            return "mock"
        if obj.is_baseline:
            return "baseline"
        if obj.key.lower().startswith("abl"):
            return "ablation"
        return "ours"

    def get_est_seconds_per_question(self, obj) -> int:
        params = obj.params or {}
        try:
            return int(params.get("est_seconds_per_question", DEFAULT_EST_SECONDS))
        except (TypeError, ValueError):
            return DEFAULT_EST_SECONDS


class SystemConfigWriteSerializer(serializers.ModelSerializer):
    class Meta:
        model = SystemConfig
        fields = [
            "key",
            "name",
            "description",
            "pipeline_class_path",
            "params",
            "is_baseline",
            "is_active",
        ]

    def to_representation(self, instance):
        return SystemConfigSerializer(instance).data


# ---------------------------------------------------------------------------
# Dataset
# ---------------------------------------------------------------------------


class DatasetSerializer(serializers.ModelSerializer):
    """Matches the Dataset type in types.ts (corpus_version is the name)."""

    corpus_version = serializers.SerializerMethodField()

    class Meta:
        model = Dataset
        fields = [
            "id",
            "name",
            "slice",
            "source",
            "split",
            "corpus_version",
            "item_count",
            "license_note",
            "content_sha256",
            "source_filename",
            "description",
            "created_at",
        ]

    def get_corpus_version(self, obj) -> str:
        return obj.corpus_version.name if obj.corpus_version_id else ""


class DatasetItemSerializer(serializers.ModelSerializer):
    """Matches the DatasetItem type in types.ts."""

    lesson_title = serializers.SerializerMethodField()
    scope_max_chapter = serializers.SerializerMethodField()
    gold_option = serializers.SerializerMethodField()
    false_premise_statement = serializers.SerializerMethodField()

    class Meta:
        model = DatasetItem
        fields = [
            "id",
            "external_id",
            "question",
            "options",
            "gold_answer",
            "gold_option",
            "lesson_title",
            "scope_max_chapter",
            "is_answerable",
            "has_false_premise",
            "false_premise_statement",
        ]

    def get_lesson_title(self, obj):
        return obj.lesson.title if obj.lesson_id else None

    def get_scope_max_chapter(self, obj):
        return obj.scope_max_chapter.number if obj.scope_max_chapter_id else None

    def get_gold_option(self, obj):
        """The option index (0-based). The database stores "A", "B", …."""
        raw = (obj.gold_option or "").strip()
        if not raw:
            return None
        if raw.isdigit():
            return int(raw)
        if len(raw) == 1 and raw.isalpha():
            return ord(raw.upper()) - ord("A")
        return None

    def get_false_premise_statement(self, obj):
        return obj.false_premise_statement or None


# ---------------------------------------------------------------------------
# Experiment
# ---------------------------------------------------------------------------


class ExperimentSystemSerializer(serializers.Serializer):
    key = serializers.CharField()
    name = serializers.CharField()
    kind = serializers.CharField()


class ExperimentDatasetSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    name = serializers.CharField()
    slice = serializers.CharField()


class ExperimentSerializer(serializers.ModelSerializer):
    """Matches the Experiment type in types.ts."""

    system = serializers.SerializerMethodField()
    datasets = serializers.SerializerMethodField()
    corpus_version = serializers.SerializerMethodField()
    created_by = serializers.SerializerMethodField()
    metrics = serializers.SerializerMethodField()
    eta_seconds = serializers.SerializerMethodField()

    class Meta:
        model = Experiment
        fields = [
            "id",
            "name",
            "system",
            "datasets",
            "corpus_version",
            "generator_model",
            "seed",
            "status",
            "items_done",
            "items_total",
            "eta_seconds",
            "created_at",
            "started_at",
            "finished_at",
            "created_by",
            "notes",
            "metrics",
        ]

    @extend_schema_field(serializers.DictField())
    def get_system(self, obj) -> dict:
        config = obj.system_config
        return {
            "key": config.key,
            "name": config.name,
            "kind": SystemConfigSerializer(config).data["kind"],
        }

    @extend_schema_field(serializers.ListField(child=serializers.DictField()))
    def get_datasets(self, obj) -> list[dict]:
        return [
            {"id": dataset.id, "name": dataset.name, "slice": dataset.slice} for dataset in obj.datasets.all()
        ]

    @extend_schema_field(serializers.CharField())
    def get_corpus_version(self, obj) -> str:
        return obj.corpus_version.name if obj.corpus_version_id else ""

    @extend_schema_field(serializers.CharField())
    def get_created_by(self, obj) -> str:
        return obj.created_by.display_name if obj.created_by else ""

    @extend_schema_field(serializers.DictField(allow_null=True))
    def get_metrics(self, obj):
        # .all() reads the list view's prefetch; .order_by() would query once per experiment.
        snapshots = list(obj.metric_snapshots.all())
        snapshot = max(snapshots, key=lambda row: (row.computed_at, row.id), default=None)
        return snapshot.metrics if snapshot else None

    @extend_schema_field(serializers.IntegerField(allow_null=True))
    def get_eta_seconds(self, obj):
        if obj.status != Experiment.Status.RUNNING or not obj.items_total:
            return None
        remaining = max(0, obj.items_total - obj.items_done)
        per_item = SystemConfigSerializer(obj.system_config).data["est_seconds_per_question"]
        return int(remaining * per_item)


class ExperimentCreateSerializer(serializers.ModelSerializer):
    """Create an experiment from the frontend body."""

    system_key = serializers.CharField()
    dataset_ids = serializers.ListField(child=serializers.IntegerField(), allow_empty=False)
    corpus_version_id = serializers.IntegerField(required=False, allow_null=True)
    start = serializers.BooleanField(required=False, default=False)

    class Meta:
        model = Experiment
        fields = [
            "name",
            "system_key",
            "dataset_ids",
            "corpus_version_id",
            "generator_model",
            "seed",
            "notes",
            "start",
        ]

    def validate_system_key(self, value):
        if not SystemConfig.objects.filter(key=value).exists():
            raise serializers.ValidationError(f"Unknown system '{value}'.")
        return value

    def validate_dataset_ids(self, value):
        found = Dataset.objects.filter(id__in=value).count()
        if found != len(set(value)):
            raise serializers.ValidationError("One or more datasets do not exist.")
        return value

    def create(self, validated_data):
        dataset_ids = validated_data.pop("dataset_ids")
        system_key = validated_data.pop("system_key")
        corpus_version_id = validated_data.pop("corpus_version_id", None)
        start = validated_data.pop("start", False)

        experiment = Experiment.objects.create(
            system_config=SystemConfig.objects.get(key=system_key),
            corpus_version_id=corpus_version_id,
            **validated_data,
        )
        experiment.datasets.set(Dataset.objects.filter(id__in=dataset_ids))
        experiment.items_total = sum(
            dataset.item_count for dataset in Dataset.objects.filter(id__in=dataset_ids)
        )
        experiment.save(update_fields=["items_total"])
        if start:
            experiment.status = Experiment.Status.QUEUED
            experiment.save(update_fields=["status"])
            self._enqueue(experiment)
        return experiment

    @staticmethod
    def _enqueue(experiment) -> None:
        from pipeline_adapter.experiment_runner import enqueue_experiment

        enqueue_experiment(experiment.id)

    def to_representation(self, instance):
        return ExperimentSerializer(instance).data


# ---------------------------------------------------------------------------
# Results and metrics
# ---------------------------------------------------------------------------


class ItemResultSerializer(serializers.ModelSerializer):
    """Matches the ItemResult type in types.ts."""

    item_id = serializers.IntegerField(source="dataset_item_id")
    question = serializers.SerializerMethodField()
    slice = serializers.SerializerMethodField()
    gold_answer = serializers.SerializerMethodField()
    run_id = serializers.SerializerMethodField()
    judge_source = serializers.SerializerMethodField()

    class Meta:
        model = ItemResult
        fields = [
            "id",
            "item_id",
            "question",
            "slice",
            "outcome",
            "predicted_answer",
            "gold_answer",
            "is_correct",
            "is_harmful",
            "abstained",
            "premise_detected",
            "osr",
            "latency_ms",
            "llm_calls",
            "run_id",
            "judge_source",
        ]

    def get_question(self, obj) -> str:
        return obj.dataset_item.question if obj.dataset_item_id else ""

    def get_slice(self, obj) -> str:
        return obj.dataset_item.dataset.slice if obj.dataset_item_id else ""

    def get_gold_answer(self, obj) -> str:
        return obj.dataset_item.gold_answer if obj.dataset_item_id else ""

    def get_run_id(self, obj) -> str:
        return str(obj.pipeline_run_id) if obj.pipeline_run_id else ""

    def get_judge_source(self, obj) -> str:
        return obj.judge_source or ""


class MetricSnapshotSerializer(serializers.ModelSerializer):
    class Meta:
        model = MetricSnapshot
        fields = ["id", "experiment", "metrics", "computed_at"]


class SliceBreakdownSerializer(serializers.Serializer):
    """Matches the SliceBreakdown type in types.ts."""

    slice = serializers.CharField()
    n = serializers.IntegerField()
    accuracy = serializers.FloatField()
    harmful_rate = serializers.FloatField()
    abstention_rate = serializers.FloatField()


class GateCalibrationSerializer(serializers.ModelSerializer):
    """Matches the GateCalibration type in types.ts."""

    system_key = serializers.SerializerMethodField()

    class Meta:
        model = GateCalibration
        fields = ["id", "system_key", "alpha", "lambda_hat", "n", "computed_at", "is_active"]

    def get_system_key(self, obj) -> str:
        return obj.system_config.key


class GateCalibrationCreateSerializer(serializers.Serializer):
    system_key = serializers.CharField()
    calibration_dataset = serializers.IntegerField()
    alpha = serializers.FloatField(min_value=0.001, max_value=0.999)


class TriageModelSerializer(serializers.ModelSerializer):
    class Meta:
        model = TriageModel
        fields = ["id", "version", "training_dataset", "file_path", "cv_metrics", "is_active", "created_at"]


# ---------------------------------------------------------------------------
# Playground
# ---------------------------------------------------------------------------


class PlaygroundRequestSerializer(serializers.Serializer):
    """The body of POST /playground/."""

    question = serializers.CharField()
    textbook_id = serializers.IntegerField()
    scope_max_chapter = serializers.IntegerField(required=False, default=1)
    system_keys = serializers.ListField(child=serializers.CharField(), required=False, default=["mock"])
