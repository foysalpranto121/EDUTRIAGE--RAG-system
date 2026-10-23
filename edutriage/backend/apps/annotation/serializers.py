"""Annotation serializers – shapes match frontend types.ts (plan §7.3 annotation endpoints)."""

from django.contrib.auth import get_user_model
from rest_framework import serializers

from .models import Annotation, AnnotationItem, AnnotationTask, Assignment, DatasetReviewDecision

User = get_user_model()

DEFAULT_LABEL_SCHEMA = {
    "kind": "choice",
    "options": [
        {"value": "yes", "label": "Yes", "shortcut": "1", "tone": "green"},
        {"value": "no", "label": "No", "shortcut": "2", "tone": "red"},
    ],
    "allow_comment": True,
}


class AnnotationTaskSerializer(serializers.ModelSerializer):
    """Matches the AnnotationTask type in types.ts."""

    item_count = serializers.SerializerMethodField()
    my_done = serializers.SerializerMethodField()
    my_target = serializers.SerializerMethodField()
    created_by = serializers.SerializerMethodField()
    annotators = serializers.SerializerMethodField()
    status = serializers.SerializerMethodField()
    label_schema = serializers.SerializerMethodField()

    class Meta:
        model = AnnotationTask
        fields = [
            "id",
            "type",
            "title",
            "description",
            "guidelines",
            "label_schema",
            "blind",
            "status",
            "item_count",
            "my_done",
            "my_target",
            "created_at",
            "created_by",
            "annotators",
        ]
        read_only_fields = ["id", "created_at"]

    def _user(self):
        request = self.context.get("request")
        return request.user if request else None

    def get_item_count(self, obj) -> int:
        if hasattr(obj, "_item_count"):
            return obj._item_count
        return obj.items.count()

    def get_status(self, obj) -> str:
        return "completed" if obj.status == AnnotationTask.Status.CLOSED else obj.status

    def get_label_schema(self, obj) -> dict:
        schema = obj.label_schema or {}
        if not schema:
            return DEFAULT_LABEL_SCHEMA
        if "kind" not in schema:
            # The old format {labels: [...]} means a choice task.  The stored value is the
            # label itself: the far check compares it with "Out of syllabus" exactly.
            labels = schema.get("labels") or []
            options = [
                {"value": str(label), "label": str(label), "shortcut": str(index + 1)}
                for index, label in enumerate(labels)
            ]
            return {
                "kind": "choice",
                "options": options or DEFAULT_LABEL_SCHEMA["options"],
                "allow_comment": True,
            }
        return schema

    def get_my_done(self, obj) -> int:
        user = self._user()
        if user is None or not user.is_authenticated:
            return 0
        return Annotation.objects.filter(item__task=obj, annotator=user).count()

    def get_my_target(self, obj) -> int:
        user = self._user()
        if user is None or not user.is_authenticated:
            return 0
        assignment = Assignment.objects.filter(task=obj, annotator=user).first()
        return assignment.target_count if assignment else 0

    def get_created_by(self, obj) -> str:
        return obj.created_by.display_name if obj.created_by else ""

    def get_annotators(self, obj) -> list[dict]:
        total = self.get_item_count(obj)
        rows = []
        for assignment in obj.assignments.all():
            rows.append(
                {
                    "name": assignment.annotator.display_name,
                    "done": Annotation.objects.filter(item__task=obj, annotator=assignment.annotator).count(),
                    "target": assignment.target_count or total,
                }
            )
        return rows


class AnnotationTaskWriteSerializer(serializers.ModelSerializer):
    """Create a task from the frontend body (source dataset + per-annotator count)."""

    source_dataset_id = serializers.IntegerField(required=False, allow_null=True)
    per_annotator = serializers.IntegerField(required=False, allow_null=True, min_value=0)

    class Meta:
        model = AnnotationTask
        fields = [
            "type",
            "title",
            "description",
            "guidelines",
            "label_schema",
            "blind",
            "status",
            "source_dataset_id",
            "per_annotator",
        ]

    def create(self, validated_data):
        source_dataset_id = validated_data.pop("source_dataset_id", None)
        per_annotator = validated_data.pop("per_annotator", None)
        task = AnnotationTask.objects.create(**validated_data)

        if source_dataset_id and per_annotator:
            self._fill_from_dataset(task, source_dataset_id, per_annotator)
        return task

    def validate(self, attrs):
        existing_review = self.instance and self.instance.type == AnnotationTask.TaskType.DATASET_REVIEW
        if attrs.get("type") == AnnotationTask.TaskType.DATASET_REVIEW and not existing_review:
            raise serializers.ValidationError("Create dataset-review queues using prepare_dataset_review.")
        if existing_review:
            if set(attrs) - {"title", "description", "guidelines", "status"}:
                raise serializers.ValidationError("Dataset-review sources and schema cannot be edited.")
            if attrs.get("status") == AnnotationTask.Status.ACTIVE:
                assigned = (
                    self.instance.assignments.filter(
                        annotator__is_active=True, annotator__role__in=["annotator", "researcher", "admin"]
                    )
                    .values("annotator_id")
                    .distinct()
                    .count()
                )
                if assigned < 2:
                    raise serializers.ValidationError(
                        "Assign at least two active reviewers before activation."
                    )
        return attrs

    @staticmethod
    def _fill_from_dataset(task, dataset_id: int, per_annotator: int) -> None:
        """Import the first items of a dataset and assign every annotator."""
        from apps.accounts.models import User as AccountUser
        from apps.research.models import DatasetItem

        items = list(DatasetItem.objects.filter(dataset=dataset_id).order_by("id")[:per_annotator])
        AnnotationItem.objects.bulk_create(
            [
                AnnotationItem(
                    task=task,
                    display_order=order,
                    payload={
                        "question": item.question,
                        "options": item.options,
                        "gold_answer": item.gold_answer,
                    },
                    source_dataset_item=item,
                )
                for order, item in enumerate(items)
            ]
        )
        annotators = AccountUser.objects.filter(role=AccountUser.Role.ANNOTATOR, is_active=True)
        Assignment.objects.bulk_create(
            [Assignment(task=task, annotator=annotator, target_count=len(items)) for annotator in annotators],
            ignore_conflicts=True,
        )

    def to_representation(self, instance):
        return AnnotationTaskSerializer(instance, context=self.context).data


class AnnotationItemSerializer(serializers.ModelSerializer):
    """Matches the AnnotationItem type in types.ts."""

    task_id = serializers.IntegerField()
    position = serializers.IntegerField(source="display_order")

    class Meta:
        model = AnnotationItem
        fields = ["id", "task_id", "position", "payload"]
        read_only_fields = ["id"]


class AssignmentSerializer(serializers.ModelSerializer):
    annotator_name = serializers.CharField(source="annotator.display_name", read_only=True)
    done_count = serializers.SerializerMethodField()

    class Meta:
        model = Assignment
        fields = ["id", "task", "annotator", "annotator_name", "target_count", "done_count"]
        read_only_fields = ["id"]

    def get_done_count(self, obj):
        return Annotation.objects.filter(item__task=obj.task, annotator=obj.annotator).count()


class AssignmentCreateSerializer(serializers.Serializer):
    annotator = serializers.IntegerField()
    target_count = serializers.IntegerField(min_value=0)


class AnnotationWriteSerializer(serializers.ModelSerializer):
    class Meta:
        model = Annotation
        fields = ["item", "labels", "comment", "time_spent_ms"]

    def validate(self, data):
        # Ensure one annotation per annotator per item
        annotator = self.context["request"].user
        item = data["item"]
        if item.task.type == AnnotationTask.TaskType.DATASET_REVIEW:
            from django.core.exceptions import ValidationError as DjangoValidationError

            from .review_service import validate_review_labels

            if (
                not annotator.is_active
                or not annotator.has_role("annotator", "researcher")
                or item.task.status != AnnotationTask.Status.ACTIVE
                or not Assignment.objects.filter(task=item.task, annotator=annotator).exists()
            ):
                raise serializers.ValidationError(
                    "Only assigned reviewers can label an active review campaign."
                )
            if DatasetReviewDecision.objects.filter(item=item).exists():
                raise serializers.ValidationError("This item already has a final review decision.")
            try:
                data["labels"] = validate_review_labels(item, data.get("labels"))
            except DjangoValidationError as exc:
                raise serializers.ValidationError({"labels": exc.messages}) from exc
        if Annotation.objects.filter(item=item, annotator=annotator).exists():
            raise serializers.ValidationError("You have already labelled this item.")
        return data


class AnnotationSerializer(serializers.ModelSerializer):
    annotator_name = serializers.CharField(source="annotator.display_name", read_only=True)

    class Meta:
        model = Annotation
        fields = [
            "id",
            "item",
            "annotator",
            "annotator_name",
            "labels",
            "comment",
            "time_spent_ms",
            "created_at",
        ]
        read_only_fields = ["id", "annotator", "created_at"]


class NextItemSerializer(serializers.Serializer):
    """Matches the NextItem type in types.ts."""

    item = AnnotationItemSerializer(allow_null=True)
    done = serializers.IntegerField()
    total = serializers.IntegerField()
    held_slices = serializers.ListField(child=serializers.CharField())
    held = serializers.IntegerField(help_text="Questions in held slices, not offered until released.")


class DatasetReviewDecisionSerializer(serializers.ModelSerializer):
    adjudicated_by_name = serializers.CharField(source="adjudicated_by.display_name", read_only=True)

    class Meta:
        model = DatasetReviewDecision
        fields = ["id", "labels", "adjudicated_by", "adjudicated_by_name", "created_at", "rationale"]
        read_only_fields = fields


class DatasetReviewFinalizeSerializer(serializers.Serializer):
    labels = serializers.JSONField()
    rationale = serializers.CharField(max_length=10000)


class DatasetReviewHistorySerializer(serializers.Serializer):
    item = AnnotationItemSerializer()
    annotations = AnnotationSerializer(many=True)
    decision = DatasetReviewDecisionSerializer(allow_null=True)
    required_reviewers = serializers.IntegerField()


class DatasetReviewStatusItemSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    position = serializers.IntegerField()
    question = serializers.CharField()
    review_count = serializers.IntegerField()
    agreement = serializers.ChoiceField(choices=["agree", "disagree", "waiting"])
    differences = serializers.ListField(
        child=serializers.CharField(), help_text="Labels the reviewers differ on."
    )
    decision = DatasetReviewDecisionSerializer(allow_null=True)


class DatasetReviewStatusSerializer(serializers.Serializer):
    count = serializers.IntegerField()
    next = serializers.URLField(allow_null=True)
    previous = serializers.URLField(allow_null=True)
    results = DatasetReviewStatusItemSerializer(many=True)
    summary = serializers.DictField(child=serializers.IntegerField())


class ReviewImportSerializer(serializers.Serializer):
    file = serializers.FileField(help_text="The workbook from the reviewer's “Download my reviews”.")
    dry_run = serializers.BooleanField(default=False, help_text="Check the file without adding anything.")


class ReviewImportSummarySerializer(serializers.Serializer):
    task_id = serializers.IntegerField()
    annotator = serializers.EmailField()
    annotator_name = serializers.CharField()
    exported_at = serializers.CharField(allow_null=True)
    in_file = serializers.IntegerField()
    added = serializers.IntegerField(help_text="Reviews added (or, in a dry run, that would be added).")
    already_present = serializers.IntegerField()
    dry_run = serializers.BooleanField()
    file_sha256 = serializers.CharField(allow_null=True, help_text="Of the archived copy; null in a dry run.")


class AcceptAgreedSerializer(serializers.Serializer):
    rationale = serializers.CharField(max_length=10000, help_text="Recorded with every accepted decision.")
    limit = serializers.IntegerField(min_value=1, max_value=200, default=50)


class AcceptAgreedFailureSerializer(serializers.Serializer):
    item_id = serializers.IntegerField()
    error = serializers.CharField()


class AcceptAgreedResultSerializer(serializers.Serializer):
    accepted = serializers.IntegerField()
    failed = AcceptAgreedFailureSerializer(many=True)
    remaining = serializers.IntegerField(help_text="Agreed questions still without a final decision.")
