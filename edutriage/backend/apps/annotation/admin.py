"""Admin registrations for the annotation app."""

from django.contrib import admin

from .models import Annotation, AnnotationItem, AnnotationTask, Assignment


@admin.register(AnnotationTask)
class AnnotationTaskAdmin(admin.ModelAdmin):
    list_display = ["title", "type", "status", "blind_mode", "created_at"]
    list_filter = ["type", "status", "blind_mode"]
    search_fields = ["title"]


@admin.register(AnnotationItem)
class AnnotationItemAdmin(admin.ModelAdmin):
    list_display = ["id", "task", "display_order"]
    list_filter = ["task"]


@admin.register(Assignment)
class AssignmentAdmin(admin.ModelAdmin):
    list_display = ["task", "annotator", "target_count"]


@admin.register(Annotation)
class AnnotationAdmin(admin.ModelAdmin):
    list_display = ["id", "item", "annotator", "time_spent_ms", "created_at"]
    list_filter = ["annotator"]
    readonly_fields = ["created_at"]
