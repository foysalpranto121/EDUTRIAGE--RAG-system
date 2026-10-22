"""Tutor models (plan §7.2 – tutor section)."""

import uuid

from django.conf import settings
from django.db import models

from apps.curriculum.models import Chapter, Chunk, CorpusVersion, Lesson, Textbook


class Conversation(models.Model):
    """A series of questions from one student about one textbook up to a chapter scope."""

    student = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="conversations",
    )
    textbook = models.ForeignKey(Textbook, on_delete=models.PROTECT, related_name="conversations")
    # The last chapter the student has studied at the time of creating the conversation.
    scope_max_chapter = models.ForeignKey(
        Chapter,
        on_delete=models.PROTECT,
        related_name="+",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-updated_at", "-id"]

    def __str__(self):
        return f"Conversation #{self.pk} by {self.student}"


class Question(models.Model):
    conversation = models.ForeignKey(Conversation, on_delete=models.CASCADE, related_name="questions")
    text = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at", "id"]

    def __str__(self):
        return self.text[:80]


class PipelineRun(models.Model):
    """One execution of the pipeline for a question (or an experiment item)."""

    class Status(models.TextChoices):
        QUEUED = "queued", "Queued"
        RUNNING = "running", "Running"
        SUCCEEDED = "succeeded", "Succeeded"
        FAILED = "failed", "Failed"
        CANCELLED = "cancelled", "Cancelled"

    # UUID primary key (plan §8.1 – runs use UUID keys)
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    # question is null for experiment items (added in Phase 6)
    question = models.OneToOneField(
        Question, null=True, blank=True, on_delete=models.CASCADE, related_name="run"
    )

    system_key = models.CharField(max_length=50, default="mock")
    system_name = models.CharField(max_length=100, default="Mock pipeline")
    corpus_version = models.ForeignKey(
        CorpusVersion, null=True, blank=True, on_delete=models.SET_NULL, related_name="runs"
    )

    status = models.CharField(max_length=20, choices=Status.choices, default=Status.QUEUED, db_index=True)

    queued_at = models.DateTimeField(auto_now_add=True, db_index=True)
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    # Cost fields (plan §6.2)
    latency_ms = models.PositiveIntegerField(null=True, blank=True)
    llm_calls = models.PositiveSmallIntegerField(default=0)
    tokens_in = models.PositiveIntegerField(default=0)
    tokens_out = models.PositiveIntegerField(default=0)
    peak_vram_mb = models.PositiveSmallIntegerField(default=0)

    # Error details
    error_code = models.CharField(max_length=100, blank=True)
    error_message = models.TextField(blank=True)

    # The LLM model name in use (empty in mock mode)
    model_name = models.CharField(max_length=200, blank=True)
    runtime_provenance = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["-queued_at", "-id"]
        indexes = [
            models.Index(fields=["status", "queued_at"]),
            # The health page's 5 s poll reads the latest finished runs (plan Phase 9 hot spot).
            models.Index(fields=["status", "finished_at"]),
        ]

    def __str__(self):
        return f"Run {self.id} [{self.status}]"


class TraceStep(models.Model):
    """One pipeline stage captured during a run (plan §6.3)."""

    run = models.ForeignKey(PipelineRun, on_delete=models.CASCADE, related_name="trace_steps")
    order = models.PositiveSmallIntegerField()
    stage = models.CharField(max_length=30)
    action = models.CharField(max_length=30, blank=True)
    round = models.PositiveSmallIntegerField(default=0)
    started_at = models.DateTimeField()
    duration_ms = models.PositiveIntegerField(default=0)
    summary = models.CharField(max_length=500)
    signals = models.JSONField(default=dict, blank=True)
    decision = models.JSONField(null=True, blank=True)
    payload = models.JSONField(null=True, blank=True)

    class Meta:
        ordering = ["run_id", "order"]
        indexes = [models.Index(fields=["run", "order"])]
        constraints = [
            models.UniqueConstraint(fields=["run", "order"], name="tutor_tracestep_unique_order"),
        ]

    def __str__(self):
        return f"Step {self.order} ({self.stage}) of run {self.run_id}"


class Response(models.Model):
    """The final response stored after a successful pipeline run (plan §7.2 tutor)."""

    class Outcome(models.TextChoices):
        ANSWERED = "answered", "Answered"
        PREMISE_CORRECTED = "premise_corrected", "Premise corrected"
        DEFERRED = "deferred", "Deferred"

    class DeferralReason(models.TextChoices):
        OUT_OF_SYLLABUS = "out_of_syllabus", "Out of syllabus"
        LOW_RELIABILITY = "low_reliability", "Low reliability"
        BUDGET_EXHAUSTED = "budget_exhausted", "Budget exhausted"

    run = models.OneToOneField(PipelineRun, on_delete=models.CASCADE, related_name="response")
    outcome = models.CharField(max_length=30, choices=Outcome.choices, db_index=True)
    short_answer = models.TextField(blank=True)
    # JSON list of {text, citations:[{chunk_id, support_score, label}]}
    explanation = models.JSONField(default=list, blank=True)
    # Premise correction fields
    premise_statement = models.TextField(blank=True)
    premise_correction = models.TextField(blank=True)
    premise_citation = models.JSONField(null=True, blank=True)  # {chunk_id, support_score, label}
    # Deferral fields
    deferral_reason = models.CharField(max_length=30, choices=DeferralReason.choices, blank=True)
    deferral_message = models.TextField(blank=True)
    nearest_lesson = models.ForeignKey(
        Lesson, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    # Gate fields
    reliability_score = models.FloatField(default=1.0)
    gate_threshold = models.FloatField(default=0.5)
    released = models.BooleanField(default=True)
    failure_type = models.CharField(max_length=50, blank=True)

    class Meta:
        ordering = ["-run__queued_at"]

    def __str__(self):
        return f"Response [{self.outcome}] for run {self.run_id}"


class Citation(models.Model):
    """Links one sentence of a Response to a Chunk."""

    response = models.ForeignKey(Response, on_delete=models.CASCADE, related_name="citations")
    sentence_index = models.PositiveSmallIntegerField()
    chunk = models.ForeignKey(Chunk, on_delete=models.PROTECT, related_name="citations")
    support_score = models.FloatField()
    label = models.CharField(max_length=100, blank=True)

    class Meta:
        ordering = ["response_id", "sentence_index", "id"]

    def __str__(self):
        return f"Citation on sentence {self.sentence_index} → chunk {self.chunk_id}"


class Feedback(models.Model):
    """Thumbs-up/down and flag from the student for a response."""

    class FlagReason(models.TextChoices):
        """The reasons the flag dialog offers.  The stored reason is free text."""

        WRONG = "wrong", "Wrong answer"
        CONFUSING = "confusing", "Confusing"
        INAPPROPRIATE = "inappropriate", "Inappropriate"
        OTHER = "other", "Other"

    response = models.OneToOneField(Response, on_delete=models.CASCADE, related_name="feedback")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    helpful = models.BooleanField(null=True, blank=True)
    flagged = models.BooleanField(default=False)
    # The student writes the reason in their own words, so it is stored verbatim
    # (the frontend sends "The answer is wrong: it says the opposite").
    flag_reason = models.CharField(max_length=300, blank=True)
    comment = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"Feedback on response {self.response_id}"


class TeacherReview(models.Model):
    """A question escalated to a teacher (deferred or flagged)."""

    class Status(models.TextChoices):
        OPEN = "open", "Open"
        ANSWERED = "answered", "Answered"
        DISMISSED = "dismissed", "Dismissed"

    class Reason(models.TextChoices):
        DEFERRED = "deferred", "Deferred by pipeline"
        FLAGGED = "flagged", "Flagged by student"

    response = models.ForeignKey(Response, on_delete=models.CASCADE, related_name="teacher_reviews")
    requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="teacher_review_requests"
    )
    assigned_teacher = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="assigned_reviews",
    )
    reason = models.CharField(max_length=20, choices=Reason.choices, default=Reason.DEFERRED)
    student_note = models.TextField(blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.OPEN, db_index=True)
    teacher_answer = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    resolved_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at", "-id"]

    def __str__(self):
        return f"Review #{self.pk} [{self.status}]"
