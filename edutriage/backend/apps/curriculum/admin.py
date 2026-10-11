from django.contrib import admin

from .models import (
    Chapter,
    Chunk,
    CorpusVersion,
    GlossaryTerm,
    IngestionJob,
    Lesson,
    Subject,
    SuggestedQuestion,
    Textbook,
)


@admin.register(Subject)
class SubjectAdmin(admin.ModelAdmin):
    list_display = ["name", "code"]
    search_fields = ["name", "code"]


class ChapterInline(admin.TabularInline):
    model = Chapter
    extra = 0
    fields = ["number", "title", "order"]


class SuggestedQuestionInline(admin.TabularInline):
    model = SuggestedQuestion
    extra = 0
    fields = ["order", "question", "tag"]


@admin.register(Textbook)
class TextbookAdmin(admin.ModelAdmin):
    list_display = ["title", "subject", "grade_level", "source", "status", "created_by", "created_at"]
    list_filter = ["status", "source", "subject"]
    search_fields = ["title"]
    raw_id_fields = ["created_by"]
    inlines = [ChapterInline, SuggestedQuestionInline]


class LessonInline(admin.TabularInline):
    model = Lesson
    extra = 0
    fields = ["order", "title"]


@admin.register(Chapter)
class ChapterAdmin(admin.ModelAdmin):
    list_display = ["title", "number", "textbook"]
    list_filter = ["textbook"]
    search_fields = ["title"]
    inlines = [LessonInline]


class ChunkInline(admin.StackedInline):
    model = Chunk
    extra = 0
    fields = ["order", "text", "page"]


@admin.register(Lesson)
class LessonAdmin(admin.ModelAdmin):
    list_display = ["title", "order", "chapter"]
    list_filter = ["chapter__textbook"]
    search_fields = ["title"]
    list_select_related = ["chapter"]
    inlines = [ChunkInline]


@admin.register(Chunk)
class ChunkAdmin(admin.ModelAdmin):
    list_display = ["id", "lesson", "order", "word_count"]
    list_filter = ["lesson__chapter__textbook"]
    search_fields = ["text"]
    raw_id_fields = ["lesson"]
    readonly_fields = ["word_count"]
    list_select_related = ["lesson"]


@admin.register(GlossaryTerm)
class GlossaryTermAdmin(admin.ModelAdmin):
    list_display = ["term", "textbook", "lesson"]
    list_filter = ["textbook"]
    search_fields = ["term", "definition"]
    raw_id_fields = ["lesson"]


@admin.register(CorpusVersion)
class CorpusVersionAdmin(admin.ModelAdmin):
    list_display = ["name", "status", "embedding_model", "built_at", "created_at"]
    list_filter = ["status"]
    filter_horizontal = ["textbooks"]
    raw_id_fields = ["held_out_lessons", "created_by"]


@admin.register(IngestionJob)
class IngestionJobAdmin(admin.ModelAdmin):
    list_display = ["textbook", "status", "progress", "started_at", "finished_at"]
    list_filter = ["status"]
