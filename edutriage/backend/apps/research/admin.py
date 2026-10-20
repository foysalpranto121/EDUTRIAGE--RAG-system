"""Admin registrations for the research app."""

from django.contrib import admin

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


@admin.register(SystemConfig)
class SystemConfigAdmin(admin.ModelAdmin):
    list_display = ["key", "name", "is_baseline", "is_active", "created_at"]
    list_filter = ["is_baseline", "is_active"]
    search_fields = ["key", "name"]


@admin.register(Dataset)
class DatasetAdmin(admin.ModelAdmin):
    list_display = ["name", "slice", "source", "split", "item_count", "created_at"]
    list_filter = ["slice", "source", "split"]
    search_fields = ["name"]


@admin.register(DatasetItem)
class DatasetItemAdmin(admin.ModelAdmin):
    list_display = ["id", "dataset", "external_id", "is_answerable", "has_false_premise"]
    list_filter = ["is_answerable", "has_false_premise"]
    search_fields = ["question", "external_id"]


@admin.register(Experiment)
class ExperimentAdmin(admin.ModelAdmin):
    list_display = ["name", "system_config", "status", "items_done", "items_total", "created_at"]
    list_filter = ["status"]
    search_fields = ["name"]


@admin.register(ItemResult)
class ItemResultAdmin(admin.ModelAdmin):
    list_display = ["id", "experiment", "outcome", "is_correct", "is_harmful", "created_at"]
    list_filter = ["outcome", "is_correct", "is_harmful"]


@admin.register(MetricSnapshot)
class MetricSnapshotAdmin(admin.ModelAdmin):
    list_display = ["experiment", "computed_at"]
    readonly_fields = ["computed_at"]


@admin.register(GateCalibration)
class GateCalibrationAdmin(admin.ModelAdmin):
    list_display = ["system_config", "alpha", "lambda_hat", "n", "is_active", "computed_at"]


@admin.register(TriageModel)
class TriageModelAdmin(admin.ModelAdmin):
    list_display = ["version", "is_active", "created_at"]
