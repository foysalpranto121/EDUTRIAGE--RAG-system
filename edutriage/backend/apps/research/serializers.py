"""Research serializers (plan §7.3 research endpoints)."""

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


# ---------------------------------------------------------------------------
# SystemConfig
# ---------------------------------------------------------------------------


class SystemConfigSerializer(serializers.ModelSerializer):
    class Meta:
        model = SystemConfig
        fields = [
            "id",
            "key",
            "name",
            "description",
            "pipeline_class_path",
            "params",
            "is_baseline",
            "is_active",
            "created_at",
        ]
        read_only_fields = ["id", "created_at"]


class SystemConfigWriteSerializer(serializers.ModelSerializer):
    class Meta:
        model = SystemConfig
        fields = ["key", "name", "description", "pipeline_class_path", "params", "is_baseline", "is_active"]


# ---------------------------------------------------------------------------
# Dataset & DatasetItem
# ---------------------------------------------------------------------------


class DatasetSerializer(serializers.ModelSerializer):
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
            "created_at",
        ]
        read_only_fields = ["id", "item_count", "created_at"]


class DatasetItemSerializer(serializers.ModelSerializer):
    class Meta:
        model = DatasetItem
        fields = [
            "id",
            "external_id",
            "question",
            "options",
            "gold_answer",
            "gold_option",
            "lesson",
            "scope_max_chapter",
            "is_answerable",
            "has_false_premise",
            "false_premise_statement",
            "metadata",
        ]


# ---------------------------------------------------------------------------
# Experiment
# ---------------------------------------------------------------------------


class ExperimentListSerializer(serializers.ModelSerializer):
    system_key = serializers.CharField(source="system_config.key", read_only=True)
    system_name = serializers.CharField(source="system_config.name", read_only=True)
    progress_pct = serializers.FloatField(read_only=True)
    created_by_name = serializers.SerializerMethodField()

    class Meta:
        model = Experiment
        fields = [
            "id",
            "name",
            "system_key",
            "system_name",
            "status",
            "items_done",
            "items_total",
            "progress_pct",
            "started_at",
            "finished_at",
            "created_at",
            "created_by_name",
        ]

    def get_created_by_name(self, obj):
        return obj.created_by.display_name if obj.created_by else ""


class ExperimentCreateSerializer(serializers.ModelSerializer):
    dataset_ids = serializers.ListField(child=serializers.IntegerField(), write_only=True)

    class Meta:
        model = Experiment
        fields = [
            "name",
            "system_config",
            "dataset_ids",
            "corpus_version",
            "generator_model",
            "seed",
            "notes",
        ]

    def create(self, validated_data):
        dataset_ids = validated_data.pop("dataset_ids", [])
        experiment = super().create(validated_data)
        experiment.datasets.set(dataset_ids)
        return experiment


# ---------------------------------------------------------------------------
# ItemResult
# ---------------------------------------------------------------------------


class ItemResultSerializer(serializers.ModelSerializer):
    question = serializers.CharField(source="dataset_item.question", read_only=True)
    gold_answer = serializers.CharField(source="dataset_item.gold_answer", read_only=True)
    run_id = serializers.UUIDField(source="pipeline_run_id", read_only=True)

    class Meta:
        model = ItemResult
        fields = [
            "id",
            "dataset_item",
            "question",
            "gold_answer",
            "run_id",
            "predicted_answer",
            "outcome",
            "is_correct",
            "is_harmful",
            "abstained",
            "premise_detected",
            "osr",
            "latency_ms",
            "llm_calls",
            "judge_label",
            "judge_source",
            "created_at",
        ]


# ---------------------------------------------------------------------------
# MetricSnapshot
# ---------------------------------------------------------------------------


class MetricSnapshotSerializer(serializers.ModelSerializer):
    class Meta:
        model = MetricSnapshot
        fields = ["id", "experiment", "metrics", "computed_at"]
        read_only_fields = ["id", "computed_at"]


# ---------------------------------------------------------------------------
# GateCalibration
# ---------------------------------------------------------------------------


class GateCalibrationSerializer(serializers.ModelSerializer):
    system_key = serializers.CharField(source="system_config.key", read_only=True)

    class Meta:
        model = GateCalibration
        fields = [
            "id",
            "system_config",
            "system_key",
            "calibration_dataset",
            "alpha",
            "lambda_hat",
            "n",
            "computed_at",
            "is_active",
        ]
        read_only_fields = ["id", "computed_at"]


# ---------------------------------------------------------------------------
# TriageModel
# ---------------------------------------------------------------------------


class TriageModelSerializer(serializers.ModelSerializer):
    class Meta:
        model = TriageModel
        fields = ["id", "version", "training_dataset", "file_path", "cv_metrics", "is_active", "created_at"]
        read_only_fields = ["id", "created_at"]
