"""Annotation models (plan §7.2 – annotation section).

AnnotationTask   – a labelling campaign with a type and a label schema
AnnotationItem   – one item to be labelled (question + response + evidence)
Assignment       – which annotators are assigned to a task and how many items
Annotation       – one annotator's labels for one item
"""

from django.conf import settings
from django.db import models


class AnnotationTask(models.Model):
    """A labelling campaign (plan §7.2 annotation)."""

    class TaskType(models.TextChoices):
        PREMISE_VALIDATION = "premise_validation", "Premise validation"
        OOS_VERIFICATION = "oos_verification", "Out-of-syllabus verification"
        CLAIM_SUPPORT = "claim_support", "Claim support"
        RESPONSE_RATING = "response_rating", "Response rating"
        JUDGE_VALIDATION = "judge_validation", "Judge validation"
        DATASET_REVIEW = "dataset_review", "Dataset review"

    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        ACTIVE = "active", "Active"
        CLOSED = "closed", "Closed"

    type = models.CharField(max_length=30, choices=TaskType.choices)
    title = models.CharField(max_length=200)
    description = models.TextField(blank=True, help_text="One line shown in the task list.")
    guidelines = models.TextField(blank=True, help_text="Markdown text shown in the annotation workspace.")
    # JSON: {labels: ["Yes","No"]} or {min:1,max:5,labels:["Poor","Fair","Good","Very good","Excellent"]}
    label_schema = models.JSONField(default=dict)
    blind = models.BooleanField(
        default=False,
        help_text="Hide system names and shuffle item order per annotator.",
    )
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.DRAFT, db_index=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return self.title


class AnnotationItem(models.Model):
    """One item to be labelled in an annotation task (plan §7.2)."""

    task = models.ForeignKey(AnnotationTask, on_delete=models.CASCADE, related_name="items")
    # JSON: {question, response, evidence:[{text, support_score}], system_key (hidden in blind mode)}
    payload = models.JSONField(default=dict)
    # Optional back-references to the source data for traceability
    source_dataset_item = models.ForeignKey(
        "research.DatasetItem",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="annotation_items",
    )
    source_item_result = models.ForeignKey(
        "research.ItemResult",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="annotation_items",
    )
    display_order = models.PositiveIntegerField(
        default=0,
        help_text="Global display order; shuffled per annotator in blind mode.",
    )

    class Meta:
        ordering = ["task_id", "display_order", "id"]

    def __str__(self):
        return f"Item {self.id} of task '{self.task}'"


class Assignment(models.Model):
    """Which annotators are assigned to a task and how many items they should complete (plan §7.2)."""

    task = models.ForeignKey(AnnotationTask, on_delete=models.CASCADE, related_name="assignments")
    annotator = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="assignments"
    )
    target_count = models.PositiveIntegerField(
        default=0, help_text="How many items this annotator should complete."
    )

    class Meta:
        ordering = ["task_id", "annotator_id"]
        constraints = [
            models.UniqueConstraint(fields=["task", "annotator"], name="annotation_assignment_unique")
        ]

    def __str__(self):
        return f"{self.annotator} → task '{self.task}'"


class Annotation(models.Model):
    """One annotator's labels for one item (plan §7.2).  One per annotator per item."""

    item = models.ForeignKey(AnnotationItem, on_delete=models.CASCADE, related_name="annotations")
    annotator = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="annotations"
    )
    # JSON matching the task's label_schema: e.g. {"label": "Yes"} or {"rating": 4}
    labels = models.JSONField(default=dict)
    comment = models.TextField(blank=True)
    time_spent_ms = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["item_id", "annotator_id"]
        constraints = [
            models.UniqueConstraint(fields=["item", "annotator"], name="annotation_annotation_unique")
        ]

    def __str__(self):
        return f"Annotation by {self.annotator} on item {self.item_id}"


class DatasetReviewDecision(models.Model):
    """Append-only researcher adjudication; source rows and reviewer labels stay intact."""

    item = models.OneToOneField(AnnotationItem, on_delete=models.PROTECT, related_name="review_decision")
    labels = models.JSONField()
    source_sha256 = models.CharField(max_length=64)
    review_sha256 = models.CharField(max_length=64)
    supporting_annotations = models.JSONField(default=list)
    adjudicated_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    rationale = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["item_id"]

    def __str__(self):
        return f"Review decision on item {self.item_id}"

    def save(self, *args, **kwargs):
        if self.pk:
            from django.core.exceptions import ValidationError

            raise ValidationError(
                "Final review decisions are immutable; create a new review campaign to revise."
            )
        return super().save(*args, **kwargs)
