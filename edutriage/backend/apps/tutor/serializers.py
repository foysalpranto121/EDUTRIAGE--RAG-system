"""Tutor serializers – shapes match frontend types.ts (plan §6 pipeline contract)."""

from django.utils import timezone as dj_timezone
from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from apps.curriculum.models import Chapter, Lesson

from .models import Conversation, Feedback, PipelineRun, Question, Response, TeacherReview, TraceStep

# ---------------------------------------------------------------------------
# Nested helpers
# ---------------------------------------------------------------------------


class CitationSerializer(serializers.Serializer):
    chunk_id = serializers.IntegerField()
    support_score = serializers.FloatField()
    label = serializers.CharField()


class ExplanationSentenceSerializer(serializers.Serializer):
    text = serializers.CharField()
    citations = CitationSerializer(many=True)


class NearestLessonSerializer(serializers.ModelSerializer):
    chapter_number = serializers.IntegerField(source="chapter.number")
    chapter_title = serializers.CharField(source="chapter.title")

    class Meta:
        model = Lesson
        fields = ["id", "title", "chapter_number", "chapter_title"]


# ---------------------------------------------------------------------------
# TraceStep
# ---------------------------------------------------------------------------


class TraceStepSerializer(serializers.ModelSerializer):
    class Meta:
        model = TraceStep
        fields = [
            "order",
            "stage",
            "action",
            "round",
            "started_at",
            "duration_ms",
            "summary",
            "signals",
            "decision",
            "payload",
        ]


class TraceSerializer(serializers.Serializer):
    run_id = serializers.UUIDField()
    steps = TraceStepSerializer(many=True)


# ---------------------------------------------------------------------------
# Response
# ---------------------------------------------------------------------------


class PipelineResponseSerializer(serializers.ModelSerializer):
    """Matches the PipelineResponse type in types.ts."""

    run_id = serializers.UUIDField()
    explanation = ExplanationSentenceSerializer(many=True)
    premise = serializers.SerializerMethodField()
    deferral = serializers.SerializerMethodField()
    feedback = serializers.SerializerMethodField()
    review = serializers.SerializerMethodField()

    class Meta:
        model = Response
        fields = [
            "id",
            "run_id",
            "outcome",
            "short_answer",
            "explanation",
            "premise",
            "deferral",
            "reliability_score",
            "gate_threshold",
            "released",
            "failure_type",
            "feedback",
            "review",
        ]

    @extend_schema_field(serializers.DictField(allow_null=True))
    def get_premise(self, obj):
        if obj.outcome != Response.Outcome.PREMISE_CORRECTED:
            return None
        return {
            "statement": obj.premise_statement,
            "correction": obj.premise_correction,
            "citation": obj.premise_citation,
        }

    @extend_schema_field(serializers.DictField(allow_null=True))
    def get_deferral(self, obj):
        if obj.outcome != Response.Outcome.DEFERRED:
            return None
        nearest = None
        if obj.nearest_lesson_id:
            nearest = NearestLessonSerializer(obj.nearest_lesson).data
        return {
            "reason": obj.deferral_reason,
            "message": obj.deferral_message,
            "nearest_lesson": nearest,
        }

    @extend_schema_field(serializers.DictField())
    def get_feedback(self, obj):
        try:
            fb = obj.feedback
            return {"helpful": fb.helpful, "flagged": fb.flagged}
        except Feedback.DoesNotExist:
            return {"helpful": None, "flagged": False}

    @extend_schema_field(serializers.DictField(allow_null=True))
    def get_review(self, obj):
        review = obj.teacher_reviews.order_by("-created_at").first()
        if review is None:
            return None
        return {
            "id": review.id,
            "status": review.status,
            "teacher_answer": review.teacher_answer or None,
        }


# ---------------------------------------------------------------------------
# PipelineRun
# ---------------------------------------------------------------------------


class RunCostSerializer(serializers.Serializer):
    llm_calls = serializers.IntegerField()
    tokens_in = serializers.IntegerField()
    tokens_out = serializers.IntegerField()
    latency_ms = serializers.IntegerField()
    peak_vram_mb = serializers.IntegerField()
    stage_latency_ms = serializers.DictField(child=serializers.IntegerField())


class PipelineRunSerializer(serializers.ModelSerializer):
    """Matches the PipelineRun type in types.ts."""

    id = serializers.UUIDField()
    question_text = serializers.SerializerMethodField()
    queue_position = serializers.SerializerMethodField()
    current_stage = serializers.SerializerMethodField()
    current_action = serializers.SerializerMethodField()
    round = serializers.SerializerMethodField()
    elapsed_ms = serializers.SerializerMethodField()
    corpus_version = serializers.SerializerMethodField()
    cost = serializers.SerializerMethodField()
    response = serializers.SerializerMethodField()
    error = serializers.SerializerMethodField()

    class Meta:
        model = PipelineRun
        fields = [
            "id",
            "status",
            "system_key",
            "system_name",
            "question_text",
            "queue_position",
            "current_stage",
            "current_action",
            "round",
            "queued_at",
            "started_at",
            "finished_at",
            "elapsed_ms",
            "model_name",
            "corpus_version",
            "cost",
            "response",
            "error",
        ]

    @extend_schema_field(serializers.CharField())
    def get_question_text(self, obj):
        return obj.question.text if obj.question_id else ""

    @extend_schema_field(serializers.IntegerField(allow_null=True))
    def get_queue_position(self, obj):
        if obj.status != PipelineRun.Status.QUEUED:
            return None
        return (
            PipelineRun.objects.filter(status=PipelineRun.Status.QUEUED, queued_at__lt=obj.queued_at).count()
            + 1
        )

    def _latest_step(self, obj):
        # Use prefetched data if available, else query
        if hasattr(obj, "_prefetched_objects_cache") and "trace_steps" in obj._prefetched_objects_cache:
            steps = obj._prefetched_objects_cache["trace_steps"]
            return max(steps, key=lambda s: s.order) if steps else None
        return obj.trace_steps.order_by("-order").first()

    @extend_schema_field(serializers.CharField(allow_null=True))
    def get_current_stage(self, obj):
        if obj.status not in (PipelineRun.Status.QUEUED, PipelineRun.Status.RUNNING):
            return None
        step = self._latest_step(obj)
        return step.stage if step else None

    @extend_schema_field(serializers.CharField(allow_null=True))
    def get_current_action(self, obj):
        if obj.status != PipelineRun.Status.RUNNING:
            return None
        step = self._latest_step(obj)
        return (step.action or None) if step else None

    @extend_schema_field(serializers.IntegerField())
    def get_round(self, obj):
        step = self._latest_step(obj)
        return step.round if step else 0

    @extend_schema_field(serializers.IntegerField())
    def get_elapsed_ms(self, obj):
        if obj.finished_at and obj.started_at:
            return int((obj.finished_at - obj.started_at).total_seconds() * 1000)
        if obj.started_at:
            return int((dj_timezone.now() - obj.started_at).total_seconds() * 1000)
        return 0

    @extend_schema_field(serializers.CharField())
    def get_corpus_version(self, obj):
        return obj.corpus_version.name if obj.corpus_version_id else "default"

    @extend_schema_field(RunCostSerializer(allow_null=True))
    def get_cost(self, obj):
        if obj.status != PipelineRun.Status.SUCCEEDED:
            return None
        return {
            "llm_calls": obj.llm_calls,
            "tokens_in": obj.tokens_in,
            "tokens_out": obj.tokens_out,
            "latency_ms": obj.latency_ms or 0,
            "peak_vram_mb": obj.peak_vram_mb,
            "stage_latency_ms": {},
        }

    @extend_schema_field(PipelineResponseSerializer(allow_null=True))
    def get_response(self, obj):
        if obj.status != PipelineRun.Status.SUCCEEDED:
            return None
        try:
            return PipelineResponseSerializer(obj.response).data
        except Response.DoesNotExist:
            return None

    @extend_schema_field(serializers.DictField(allow_null=True))
    def get_error(self, obj):
        if obj.status == PipelineRun.Status.FAILED and obj.error_code:
            return {"code": obj.error_code, "message": obj.error_message}
        return None


# ---------------------------------------------------------------------------
# Question
# ---------------------------------------------------------------------------


class QuestionSerializer(serializers.ModelSerializer):
    run = PipelineRunSerializer(read_only=True)

    class Meta:
        model = Question
        fields = ["id", "text", "created_at", "run"]


# ---------------------------------------------------------------------------
# Conversation
# ---------------------------------------------------------------------------


class ScopeSummarySerializer(serializers.ModelSerializer):
    class Meta:
        model = Chapter
        fields = ["number", "title"]


class ConversationSerializer(serializers.ModelSerializer):
    textbook = serializers.SerializerMethodField()
    scope_max_chapter = ScopeSummarySerializer(read_only=True)
    question_count = serializers.SerializerMethodField()
    last_question = serializers.SerializerMethodField()
    last_outcome = serializers.SerializerMethodField()

    class Meta:
        model = Conversation
        fields = [
            "id",
            "textbook",
            "scope_max_chapter",
            "created_at",
            "updated_at",
            "question_count",
            "last_question",
            "last_outcome",
        ]

    @extend_schema_field(serializers.DictField())
    def get_textbook(self, obj):
        return {"id": obj.textbook_id, "title": obj.textbook.title}

    @extend_schema_field(serializers.IntegerField())
    def get_question_count(self, obj):
        return obj.questions.count()

    @extend_schema_field(serializers.CharField(allow_null=True))
    def get_last_question(self, obj):
        q = obj.questions.order_by("-created_at").first()
        return q.text if q else None

    @extend_schema_field(serializers.CharField(allow_null=True))
    def get_last_outcome(self, obj):
        q = obj.questions.order_by("-created_at").first()
        if q is None:
            return None
        try:
            return q.run.response.outcome
        except Exception:
            return None


class ConversationDetailSerializer(ConversationSerializer):
    questions = QuestionSerializer(many=True, read_only=True)

    class Meta(ConversationSerializer.Meta):
        fields = ConversationSerializer.Meta.fields + ["questions"]


class ConversationCreateSerializer(serializers.Serializer):
    """Create a conversation.

    ``scope_max_chapter`` is the chapter number the student has studied up to,
    ``question`` is optional: when it is present the first question and its
    pipeline run are created together (frontend contract, types.ts).
    """

    textbook_id = serializers.IntegerField()
    scope_max_chapter = serializers.IntegerField(min_value=1)
    question = serializers.CharField(required=False, allow_blank=True, max_length=2000)

    def validate(self, data):
        from apps.curriculum.models import Textbook

        chapter_number = data.pop("scope_max_chapter")
        try:
            textbook = Textbook.objects.get(pk=data["textbook_id"])
        except Textbook.DoesNotExist:
            raise serializers.ValidationError({"textbook_id": "Textbook not found."}) from None
        try:
            chapter = Chapter.objects.get(textbook=textbook, number=chapter_number)
        except Chapter.DoesNotExist:
            raise serializers.ValidationError(
                {"scope_max_chapter": "No chapter with this number in the selected textbook."}
            ) from None
        data["textbook"] = textbook
        data["scope_chapter"] = chapter
        return data


class QuestionCreateSerializer(serializers.Serializer):
    text = serializers.CharField(max_length=2000)


# ---------------------------------------------------------------------------
# Feedback
# ---------------------------------------------------------------------------


class FeedbackCreateSerializer(serializers.Serializer):
    helpful = serializers.BooleanField(required=False, allow_null=True)
    flagged = serializers.BooleanField(required=False, default=False)
    # Free text: the student writes the reason in their own words.
    flag_reason = serializers.CharField(required=False, allow_blank=True, max_length=300)
    comment = serializers.CharField(required=False, allow_blank=True, max_length=2000)

    def validate(self, data):
        # A reason without the flag would be lost, so a reason implies a flag.
        if data.get("flag_reason") and not data.get("flagged"):
            data["flagged"] = True
        return data


# ---------------------------------------------------------------------------
# Teacher review
# ---------------------------------------------------------------------------


class SendToTeacherSerializer(serializers.Serializer):
    """``student_note`` is canonical; ``note`` is accepted as an alias."""

    student_note = serializers.CharField(required=False, allow_blank=True, max_length=2000)
    note = serializers.CharField(required=False, allow_blank=True, max_length=2000, write_only=True)

    def validate(self, data):
        if not data.get("student_note") and data.get("note"):
            data["student_note"] = data["note"]
        data.pop("note", None)
        return data


class TeacherReviewSerializer(serializers.ModelSerializer):
    question_text = serializers.SerializerMethodField()
    student_name = serializers.SerializerMethodField()
    student_grade = serializers.SerializerMethodField()
    textbook_title = serializers.SerializerMethodField()
    response = serializers.SerializerMethodField()

    class Meta:
        model = TeacherReview
        fields = [
            "id",
            "status",
            "reason",
            "question_text",
            "student_name",
            "student_grade",
            "textbook_title",
            "student_note",
            "created_at",
            "resolved_at",
            "response",
            "teacher_answer",
        ]

    @extend_schema_field(serializers.CharField())
    def get_question_text(self, obj):
        try:
            return obj.response.run.question.text
        except Exception:
            return ""

    @extend_schema_field(serializers.CharField())
    def get_student_name(self, obj):
        return obj.requested_by.display_name

    @extend_schema_field(serializers.IntegerField(allow_null=True))
    def get_student_grade(self, obj):
        return obj.requested_by.grade_level

    @extend_schema_field(serializers.CharField())
    def get_textbook_title(self, obj):
        try:
            return obj.response.run.question.conversation.textbook.title
        except Exception:
            return ""

    @extend_schema_field(PipelineResponseSerializer())
    def get_response(self, obj):
        return PipelineResponseSerializer(obj.response).data


class TeacherReviewUpdateSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=["answered", "dismissed"])
    teacher_answer = serializers.CharField(required=False, allow_blank=True, max_length=5000)


# ---------------------------------------------------------------------------
# History
# ---------------------------------------------------------------------------


class HistoryItemSerializer(serializers.Serializer):
    question_id = serializers.IntegerField()
    conversation_id = serializers.IntegerField()
    text = serializers.CharField()
    textbook_title = serializers.CharField()
    status = serializers.CharField()
    outcome = serializers.CharField(allow_null=True)
    latency_ms = serializers.IntegerField(allow_null=True)
    created_at = serializers.DateTimeField()
