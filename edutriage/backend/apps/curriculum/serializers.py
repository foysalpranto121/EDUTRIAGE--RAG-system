"""Shapes follow the frontend contract in edutriage/frontend/src/api/types.ts."""

from rest_framework import serializers

from .models import Chapter, Chunk, CorpusVersion, GlossaryTerm, IngestionJob, Lesson, Subject, Textbook
from .services import HELD_OUT_SEED, corpus_chunk_count, pick_held_out_lessons

MAX_UPLOAD_MB = 50


class TextbookSerializer(serializers.ModelSerializer):
    """Read shape plus create/edit. Expects instances from Textbook.objects.with_stats()."""

    subject = serializers.CharField(source="subject.name", max_length=100)
    created_by = serializers.SerializerMethodField()
    chapter_count = serializers.IntegerField(read_only=True)
    lesson_count = serializers.IntegerField(read_only=True)
    chunk_count = serializers.IntegerField(read_only=True)
    ingestion_job_id = serializers.IntegerField(read_only=True, allow_null=True)

    class Meta:
        model = Textbook
        fields = [
            "id",
            "title",
            "subject",
            "grade_level",
            "source",
            "license_note",
            "status",
            "chapter_count",
            "lesson_count",
            "chunk_count",
            "created_at",
            "created_by",
            "ingestion_job_id",
            "file",
        ]
        read_only_fields = ["status", "created_at"]
        extra_kwargs = {
            "title": {"error_messages": {"blank": "Enter a title.", "required": "Enter a title."}},
            # Built from the model field so its file-extension validator applies.
            "file": {"write_only": True, "required": False},
        }

    def get_created_by(self, obj) -> str:
        return obj.created_by.display_name if obj.created_by else ""

    def validate_file(self, file):
        if file.size > MAX_UPLOAD_MB * 1024 * 1024:
            raise serializers.ValidationError(f"Upload a file smaller than {MAX_UPLOAD_MB} MB.")
        return file

    def _resolve_subject(self, validated_data):
        subject = validated_data.pop("subject", None)
        if subject is not None:
            validated_data["subject"] = Subject.objects.for_name(subject["name"])
        return validated_data

    def create(self, validated_data):
        return super().create(self._resolve_subject(validated_data))

    def update(self, instance, validated_data):
        return super().update(instance, self._resolve_subject(validated_data))


class BreadcrumbSerializer(serializers.Serializer):
    """Textbook › Chapter › Lesson, built from a Lesson with chapter__textbook loaded."""

    textbook_id = serializers.IntegerField(source="chapter.textbook_id")
    textbook = serializers.CharField(source="chapter.textbook.title")
    chapter_number = serializers.IntegerField(source="chapter.number")
    chapter = serializers.CharField(source="chapter.title")
    lesson_id = serializers.IntegerField(source="id")
    lesson = serializers.CharField(source="title")


class ChunkSerializer(serializers.ModelSerializer):
    lesson_id = serializers.IntegerField(read_only=True)
    breadcrumb = BreadcrumbSerializer(source="lesson", read_only=True)

    class Meta:
        model = Chunk
        fields = ["id", "lesson_id", "order", "text", "word_count", "breadcrumb"]


class LessonDetailSerializer(serializers.ModelSerializer):
    breadcrumb = BreadcrumbSerializer(source="*", read_only=True)
    chunks = ChunkSerializer(many=True, read_only=True)

    class Meta:
        model = Lesson
        fields = ["id", "title", "breadcrumb", "chunks"]


class LessonSummarySerializer(serializers.ModelSerializer):
    chunk_count = serializers.IntegerField(read_only=True)

    class Meta:
        model = Lesson
        fields = ["id", "title", "order", "chunk_count"]


class ChapterSerializer(serializers.ModelSerializer):
    lessons = LessonSummarySerializer(many=True, read_only=True)

    class Meta:
        model = Chapter
        fields = ["id", "number", "title", "lessons"]


class TextbookStructureSerializer(serializers.Serializer):
    textbook = TextbookSerializer()
    chapters = ChapterSerializer(many=True)


class GlossaryTermSerializer(serializers.ModelSerializer):
    lesson_title = serializers.CharField(source="lesson.title", allow_null=True, read_only=True)

    class Meta:
        model = GlossaryTerm
        fields = ["id", "term", "definition", "lesson_title"]


class SuggestedQuestionSerializer(serializers.Serializer):
    question = serializers.CharField()
    tag = serializers.CharField()


class IngestionJobSerializer(serializers.ModelSerializer):
    textbook_id = serializers.IntegerField(read_only=True)
    log = serializers.SerializerMethodField()

    class Meta:
        model = IngestionJob
        fields = ["id", "textbook_id", "status", "progress", "log", "started_at", "finished_at"]

    def get_log(self, obj) -> list[str]:
        return obj.log.splitlines()


class TextbookRefSerializer(serializers.ModelSerializer):
    class Meta:
        model = Textbook
        fields = ["id", "title"]


class CorpusVersionSerializer(serializers.ModelSerializer):
    textbooks = TextbookRefSerializer(many=True, read_only=True)
    held_out_lesson_ids = serializers.SerializerMethodField()
    chunk_count = serializers.SerializerMethodField()

    class Meta:
        model = CorpusVersion
        fields = [
            "id",
            "name",
            "textbooks",
            "held_out_lesson_ids",
            "status",
            "build_progress",
            "built_at",
            "created_at",
            "embedding_model",
            "chunk_size_words",
            "chunk_count",
        ]

    def get_held_out_lesson_ids(self, obj) -> list[int]:
        return sorted(lesson.id for lesson in obj.held_out_lessons.all())

    def get_chunk_count(self, obj) -> int:
        return corpus_chunk_count(obj)


class CorpusVersionCreateSerializer(serializers.Serializer):
    name = serializers.CharField(
        max_length=200, error_messages={"blank": "Enter a name.", "required": "Enter a name."}
    )
    textbook_ids = serializers.PrimaryKeyRelatedField(
        queryset=Textbook.objects.all(),
        many=True,
        allow_empty=False,
        error_messages={"empty": "Choose at least one textbook."},
    )
    held_out_percent = serializers.IntegerField(min_value=0, max_value=50, default=0)

    def validate_name(self, value):
        if CorpusVersion.objects.filter(name__iexact=value).exists():
            raise serializers.ValidationError("A corpus version with this name already exists.")
        return value

    def create(self, validated_data):
        textbooks = validated_data["textbook_ids"]
        corpus = CorpusVersion.objects.create(
            name=validated_data["name"], created_by=validated_data["created_by"]
        )
        corpus.textbooks.set(textbooks)
        corpus.held_out_lessons.set(
            pick_held_out_lessons(textbooks, validated_data["held_out_percent"], seed=HELD_OUT_SEED)
        )
        return corpus

    def to_representation(self, instance):
        return CorpusVersionSerializer(instance).data
