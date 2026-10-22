"""Research models (plan §7.2 – research section).

SystemConfig   – a named pipeline variant (mock, edutriage, B1-B9, ablations)
Dataset        – a set of Q&A items from one slice (S1-S5)
DatasetItem    – one row in a dataset
Experiment     – a batch run of one system over one or more datasets
ItemResult     – per-item output for an experiment run
MetricSnapshot – aggregated metrics for one experiment
GateCalibration – conformal threshold λ̂ for a system on a calibration split
TriageModel    – a registered triage policy file
"""

import uuid

from django.conf import settings
from django.db import models

from apps.curriculum.models import Chapter, CorpusVersion, Lesson


class SystemConfig(models.Model):
    """A named, versioned pipeline configuration (plan §7.2)."""

    key = models.SlugField(max_length=60, unique=True)  # e.g. "mock", "B3", "edutriage"
    name = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    pipeline_class_path = models.CharField(
        max_length=300,
        blank=True,
        help_text="Python import path, e.g. edutriage_core.mock.pipeline.run_mock_pipeline",
    )
    params = models.JSONField(
        default=dict,
        blank=True,
        help_text="Parameters: budget B, alpha, verifier, top_k, generator model, etc.",
    )
    is_baseline = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["key"]

    def __str__(self):
        return f"{self.key} – {self.name}"


class Dataset(models.Model):
    """A set of Q&A items from one slice of the EduRel benchmark (plan §7.2)."""

    class Slice(models.TextChoices):
        S1 = "S1", "S1 – Answerable (direct)"
        S2 = "S2", "S2 – Answerable (multi-hop)"
        S3 = "S3", "S3 – False premise"
        S4 = "S4", "S4 – Out of syllabus"
        S5 = "S5", "S5 – Mixed"

    class Split(models.TextChoices):
        TRAIN = "train", "Train"
        CALIBRATION = "calibration", "Calibration"
        DEV = "dev", "Dev"
        TEST = "test", "Test"

    class Source(models.TextChoices):
        TQA = "TQA", "TQA"
        OPENBOOKQA = "OpenBookQA", "OpenBookQA"
        SCIQ = "SciQ", "SciQ"
        EDUREL = "EduRel", "EduRel"
        LOCAL = "local", "Local"

    name = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    slice = models.CharField(max_length=10, choices=Slice.choices, blank=True)
    source = models.CharField(max_length=20, choices=Source.choices, default=Source.LOCAL)
    split = models.CharField(max_length=20, choices=Split.choices, default=Split.TEST)
    corpus_version = models.ForeignKey(
        CorpusVersion, null=True, blank=True, on_delete=models.SET_NULL, related_name="datasets"
    )
    item_count = models.PositiveIntegerField(default=0)
    license_note = models.CharField(max_length=300, blank=True)
    # The byte-level identity of an imported release.  This lets a paper,
    # notebook or exported result identify the exact input even when a source
    # dataset is later revised upstream.
    content_sha256 = models.CharField(max_length=64, blank=True, db_index=True)
    source_filename = models.CharField(max_length=255, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]

    def __str__(self):
        return self.name


class DatasetItem(models.Model):
    """One question-answer item in a dataset (plan §7.2)."""

    dataset = models.ForeignKey(Dataset, on_delete=models.CASCADE, related_name="items")
    external_id = models.CharField(max_length=200, blank=True)
    question = models.TextField()
    options = models.JSONField(default=list, blank=True)  # list of str for MCQ
    gold_answer = models.TextField(blank=True)
    gold_option = models.CharField(max_length=10, blank=True)  # e.g. "A", "B"
    lesson = models.ForeignKey(Lesson, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    scope_max_chapter = models.ForeignKey(
        Chapter, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    is_answerable = models.BooleanField(default=True)
    has_false_premise = models.BooleanField(default=False)
    false_premise_statement = models.TextField(blank=True)
    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["dataset_id", "id"]
        indexes = [models.Index(fields=["dataset", "is_answerable", "has_false_premise"])]

    def __str__(self):
        return f"Item {self.id} of {self.dataset}"


class Experiment(models.Model):
    """A batch run of one system configuration over one or more datasets (plan §7.2)."""

    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        QUEUED = "queued", "Queued"
        RUNNING = "running", "Running"
        # Generated with staged evaluation; evaluate_experiment scores it.
        AWAITING_EVALUATION = "awaiting_evaluation", "Awaiting evaluation"
        SUCCEEDED = "succeeded", "Succeeded"
        FAILED = "failed", "Failed"
        CANCELLED = "cancelled", "Cancelled"

    # UUID primary key so it can appear in URLs without leaking row count
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=200)
    system_config = models.ForeignKey(SystemConfig, on_delete=models.PROTECT, related_name="experiments")
    datasets = models.ManyToManyField(Dataset, related_name="experiments")
    corpus_version = models.ForeignKey(
        CorpusVersion, null=True, blank=True, on_delete=models.SET_NULL, related_name="experiments"
    )
    generator_model = models.CharField(max_length=200, blank=True)
    seed = models.IntegerField(default=42)
    run_config = models.JSONField(default=dict, blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.DRAFT, db_index=True)
    items_done = models.PositiveIntegerField(default=0)
    items_total = models.PositiveIntegerField(default=0)
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.name} [{self.status}]"

    @property
    def progress_pct(self):
        if self.items_total == 0:
            return 0
        return round(self.items_done / self.items_total * 100, 1)


class ItemResult(models.Model):
    """Per-item output record for one experiment run (plan §7.2)."""

    class JudgeSource(models.TextChoices):
        RULE = "rule", "Rule-based"
        NLI = "nli", "NLI model"
        LLM = "llm", "LLM judge"

    experiment = models.ForeignKey(Experiment, on_delete=models.CASCADE, related_name="item_results")
    dataset_item = models.ForeignKey(DatasetItem, on_delete=models.CASCADE, related_name="results")
    pipeline_run = models.OneToOneField(
        "tutor.PipelineRun", null=True, blank=True, on_delete=models.SET_NULL, related_name="item_result"
    )
    predicted_answer = models.TextField(blank=True)
    outcome = models.CharField(max_length=30, blank=True)  # answered / premise_corrected / deferred
    is_correct = models.BooleanField(null=True, blank=True)
    is_harmful = models.BooleanField(default=False)
    abstained = models.BooleanField(default=False)
    premise_detected = models.BooleanField(null=True, blank=True)
    osr = models.FloatField(null=True, blank=True)  # out-of-scope term ratio
    reliability = models.FloatField(null=True, blank=True)  # r, the pipeline's own confidence
    failure_type = models.CharField(max_length=50, blank=True)
    latency_ms = models.PositiveIntegerField(null=True, blank=True)
    llm_calls = models.PositiveSmallIntegerField(default=0)
    judge_label = models.CharField(max_length=50, blank=True)
    judge_source = models.CharField(max_length=10, choices=JudgeSource.choices, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["experiment_id", "dataset_item_id"]
        indexes = [
            models.Index(fields=["experiment", "outcome", "is_correct", "is_harmful"]),
        ]
        constraints = [
            models.UniqueConstraint(fields=["experiment", "dataset_item"], name="research_itemresult_unique")
        ]

    def __str__(self):
        return f"Result for item {self.dataset_item_id} in experiment {self.experiment_id}"


class JudgeVerdict(models.Model):
    """One offline-judge adjudication, stored so evaluation can run in stages.

    The 7B judge and the generator cannot share the 4 GB GPU, so the judge
    stage settles every disagreement first and the scoring stage reads the
    stored verdict. A verdict is keyed by the judge's GGUF digest, the judging
    protocol and the exact (reference, answer) pair.
    """

    judge_sha256 = models.CharField(max_length=64)
    protocol = models.CharField(max_length=60)
    input_sha256 = models.CharField(max_length=64)
    reference = models.TextField()
    predicted = models.TextField()
    correct = models.BooleanField()
    evidence = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["judge_sha256", "protocol", "input_sha256"], name="research_judgeverdict_unique"
            )
        ]

    def __str__(self):
        return f"Judge verdict {self.input_sha256[:12]}: {self.correct}"


class MetricSnapshot(models.Model):
    """Aggregated metrics for one completed experiment (plan §7.2)."""

    experiment = models.ForeignKey(Experiment, on_delete=models.CASCADE, related_name="metric_snapshots")
    # metrics JSON: accuracy, harmful_rate, coverage, aurc, premise_detection, abstention_recall,
    #               mean_latency_ms, mean_llm_calls, bootstrap CIs, per-slice breakdown
    metrics = models.JSONField(default=dict)
    computed_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-computed_at"]

    def __str__(self):
        return f"Metrics for {self.experiment_id} at {self.computed_at}"


class GateCalibration(models.Model):
    """Conformal release threshold λ̂ computed from a calibration split (plan §7.2)."""

    system_config = models.ForeignKey(SystemConfig, on_delete=models.CASCADE, related_name="calibrations")
    calibration_dataset = models.ForeignKey(Dataset, on_delete=models.CASCADE, related_name="calibrations")
    alpha = models.FloatField(help_text="Target risk level (e.g. 0.1)")
    lambda_hat = models.FloatField(help_text="Calibrated release threshold")
    n = models.PositiveIntegerField(help_text="Number of calibration samples")
    computed_at = models.DateTimeField(auto_now_add=True)
    is_active = models.BooleanField(default=True)
    provenance = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["-computed_at"]

    def __str__(self):
        return f"Calibration for {self.system_config} (λ̂={self.lambda_hat:.3f})"


class TriageModel(models.Model):
    """A trained triage policy file registered in the system (plan §7.2)."""

    version = models.CharField(max_length=50, unique=True)
    training_dataset = models.ForeignKey(
        Dataset, null=True, blank=True, on_delete=models.SET_NULL, related_name="triage_models"
    )
    file_path = models.CharField(max_length=500)
    cv_metrics = models.JSONField(default=dict, blank=True)  # cross-validation results
    is_active = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"TriageModel v{self.version}"
