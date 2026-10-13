from django.contrib import admin

from .models import (
    Citation,
    Conversation,
    Feedback,
    PipelineRun,
    Question,
    Response,
    TeacherReview,
    TraceStep,
)


@admin.register(Conversation)
class ConversationAdmin(admin.ModelAdmin):
    list_display = ["id", "student", "textbook", "scope_max_chapter", "created_at"]
    list_select_related = ["student", "textbook", "scope_max_chapter"]
    raw_id_fields = ["student", "textbook", "scope_max_chapter"]


@admin.register(Question)
class QuestionAdmin(admin.ModelAdmin):
    list_display = ["id", "conversation", "text_short", "created_at"]
    list_select_related = ["conversation"]
    raw_id_fields = ["conversation"]

    @admin.display(description="Text")
    def text_short(self, obj):
        return obj.text[:80]


@admin.register(PipelineRun)
class PipelineRunAdmin(admin.ModelAdmin):
    list_display = ["id", "system_key", "status", "queued_at", "latency_ms"]
    list_filter = ["status", "system_key"]
    readonly_fields = ["id", "queued_at"]
    raw_id_fields = ["question", "corpus_version"]


@admin.register(TraceStep)
class TraceStepAdmin(admin.ModelAdmin):
    list_display = ["run", "order", "stage", "action", "duration_ms"]
    list_select_related = ["run"]
    raw_id_fields = ["run"]


@admin.register(Response)
class ResponseAdmin(admin.ModelAdmin):
    list_display = ["id", "run", "outcome", "reliability_score", "released"]
    list_filter = ["outcome", "released"]
    raw_id_fields = ["run", "nearest_lesson"]


@admin.register(Citation)
class CitationAdmin(admin.ModelAdmin):
    list_display = ["response", "sentence_index", "chunk", "support_score"]
    raw_id_fields = ["response", "chunk"]


@admin.register(Feedback)
class FeedbackAdmin(admin.ModelAdmin):
    list_display = ["response", "user", "helpful", "flagged", "created_at"]
    list_filter = ["helpful", "flagged"]
    raw_id_fields = ["response", "user"]


@admin.register(TeacherReview)
class TeacherReviewAdmin(admin.ModelAdmin):
    list_display = ["id", "status", "reason", "requested_by", "created_at"]
    list_filter = ["status", "reason"]
    raw_id_fields = ["response", "requested_by", "assigned_teacher"]
