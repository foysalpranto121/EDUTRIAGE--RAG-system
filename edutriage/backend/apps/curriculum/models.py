"""Textbooks and their structure, text chunks, glossary, corpus versions and ingestion jobs (plan §7.2)."""

from django.conf import settings
from django.core.validators import FileExtensionValidator, MaxValueValidator
from django.db import models
from django.db.models import Count, OuterRef, Subquery
from django.utils.text import slugify


class SubjectManager(models.Manager):
    def for_name(self, name: str) -> "Subject":
        """Find a subject by name (case-insensitive), creating it with a unique code if needed."""
        name = name.strip()
        subject = self.filter(name__iexact=name).first()
        if subject:
            return subject
        base = slugify(name)[:40] or "subject"
        code, n = base, 2
        while self.filter(code=code).exists():
            code, n = f"{base}-{n}", n + 1
        return self.create(name=name, code=code)


class Subject(models.Model):
    name = models.CharField(max_length=100, unique=True)
    code = models.SlugField(max_length=50, unique=True)

    objects = SubjectManager()

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class TextbookQuerySet(models.QuerySet):
    def with_stats(self):
        """Add the counts and latest ingestion job that the textbook API returns."""
        latest_job = IngestionJob.objects.filter(textbook=OuterRef("pk")).order_by("-created_at", "-id")
        return self.select_related("subject", "created_by").annotate(
            chapter_count=Count("chapters", distinct=True),
            lesson_count=Count("chapters__lessons", distinct=True),
            chunk_count=Count("chapters__lessons__chunks", distinct=True),
            ingestion_job_id=Subquery(latest_job.values("id")[:1]),
        )


class Textbook(models.Model):
    class Source(models.TextChoices):
        TQA = "TQA", "TQA"
        OPENBOOKQA = "OpenBookQA", "OpenBookQA"
        SCIQ = "SciQ", "SciQ"
        LOCAL = "local", "Local"

    class Status(models.TextChoices):
        UPLOADED = "uploaded", "Uploaded"
        PROCESSING = "processing", "Processing"
        READY = "ready", "Ready"
        FAILED = "failed", "Failed"

    subject = models.ForeignKey(Subject, on_delete=models.PROTECT, related_name="textbooks")
    title = models.CharField(max_length=200)
    grade_level = models.PositiveSmallIntegerField(null=True, blank=True, validators=[MaxValueValidator(12)])
    source = models.CharField(max_length=20, choices=Source.choices, default=Source.LOCAL)
    license_note = models.CharField(max_length=300, blank=True)
    file = models.FileField(
        upload_to="textbooks/%Y/%m/",
        blank=True,
        # Plain text and Markdown only for now; PDF and DOCX need extra parsers (Phase 4).
        validators=[FileExtensionValidator(["txt", "md"])],
        help_text="Upload a .txt or .md file.",
    )
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.UPLOADED, db_index=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = TextbookQuerySet.as_manager()

    class Meta:
        ordering = ["id"]

    def __str__(self):
        return self.title


class Chapter(models.Model):
    textbook = models.ForeignKey(Textbook, on_delete=models.CASCADE, related_name="chapters")
    number = models.PositiveSmallIntegerField()
    title = models.CharField(max_length=300)
    order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["textbook_id", "order", "number"]
        constraints = [
            models.UniqueConstraint(fields=["textbook", "number"], name="curriculum_chapter_unique_number"),
        ]

    def __str__(self):
        return f"{self.number}. {self.title}"


class Lesson(models.Model):
    chapter = models.ForeignKey(Chapter, on_delete=models.CASCADE, related_name="lessons")
    title = models.CharField(max_length=300)
    order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["chapter_id", "order", "id"]
        indexes = [models.Index(fields=["chapter", "order"])]

    def __str__(self):
        return self.title


class Chunk(models.Model):
    """About 150 words of lesson text: the unit that retrieval returns and citations point to."""

    lesson = models.ForeignKey(Lesson, on_delete=models.CASCADE, related_name="chunks")
    order = models.PositiveIntegerField(default=0)
    text = models.TextField()
    word_count = models.PositiveIntegerField(default=0)
    page = models.PositiveIntegerField(null=True, blank=True)
    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["lesson_id", "order", "id"]
        indexes = [models.Index(fields=["lesson", "order"])]

    def __str__(self):
        return f"{self.lesson} #{self.order}"

    def save(self, *args, **kwargs):
        self.word_count = len(self.text.split())
        super().save(*args, **kwargs)


class GlossaryTerm(models.Model):
    textbook = models.ForeignKey(Textbook, on_delete=models.CASCADE, related_name="glossary_terms")
    term = models.CharField(max_length=200)
    definition = models.TextField()
    lesson = models.ForeignKey(Lesson, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        ordering = ["textbook_id", "term"]

    def __str__(self):
        return self.term


class SuggestedQuestion(models.Model):
    """Example questions shown on the Ask page, tagged by the outcome they demonstrate."""

    class Tag(models.TextChoices):
        ANSWERED = "answered", "Direct answer"
        REPAIR = "repair", "Repaired answer"
        MISCONCEPTION = "misconception", "Misconception"
        SCOPE = "scope", "Beyond the student's level"
        OUT_OF_SYLLABUS = "out_of_syllabus", "Out of syllabus"

    textbook = models.ForeignKey(Textbook, on_delete=models.CASCADE, related_name="suggested_questions")
    question = models.CharField(max_length=500)
    tag = models.CharField(max_length=20, choices=Tag.choices)
    order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["textbook_id", "order", "id"]

    def __str__(self):
        return self.question


class CorpusVersion(models.Model):
    """A snapshot of indexed textbooks, optionally with held-out lessons (needed for slice S4)."""

    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        BUILDING = "building", "Building"
        READY = "ready", "Ready"
        FAILED = "failed", "Failed"

    name = models.CharField(max_length=200, unique=True)
    textbooks = models.ManyToManyField(Textbook, related_name="corpus_versions")
    held_out_lessons = models.ManyToManyField(Lesson, blank=True, related_name="held_out_in")
    index_path = models.CharField(max_length=500, blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.DRAFT)
    build_progress = models.PositiveSmallIntegerField(default=0)
    built_at = models.DateTimeField(null=True, blank=True)
    embedding_model = models.CharField(max_length=200, default="bge-small-en-v1.5")
    chunk_size_words = models.PositiveSmallIntegerField(default=150)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]

    def __str__(self):
        return self.name


class IngestionJob(models.Model):
    class Status(models.TextChoices):
        QUEUED = "queued", "Queued"
        RUNNING = "running", "Running"
        SUCCEEDED = "succeeded", "Succeeded"
        FAILED = "failed", "Failed"

    textbook = models.ForeignKey(Textbook, on_delete=models.CASCADE, related_name="ingestion_jobs")
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.QUEUED)
    progress = models.PositiveSmallIntegerField(default=0)
    log = models.TextField(blank=True)
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]

    def __str__(self):
        return f"Ingestion of {self.textbook} ({self.status})"
