"""Annotation serializers – shapes match frontend types.ts (plan §7.3 annotation endpoints)."""

from django.contrib.auth import get_user_model
from rest_framework import serializers

from .models import Annotation, AnnotationItem, AnnotationTask, Assignment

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
        return obj.items.count()

    def get_status(self, obj) -> str:
        return "completed" if obj.status == AnnotationTask.Status.CLOSED else obj.status

    def get_label_schema(self, obj) -> dict:
        schema = obj.label_schema or {}
        if not schema:
            return DEFAULT_LABEL_SCHEMA
        if "kind" not in schema:
            # The old format {labels: [...]} means a choice task.
            labels = schema.get("labels") or []
            options = [
                {"value": str(label).lower(), "label": str(label), "shortcut": str(index + 1)}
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
        total = obj.items.count()
        rows = []
        for assignment in obj.assignments.all():
            rows.append(
                {
                    "name": assignment.annotator.display_name,
                    "done": Annotation.objects.filter(
                        item__task=obj, annotator=assignment.annotator
                    ).count(),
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
            [
                Assignment(task=task, annotator=annotator, target_count=len(items))
                for annotator in annotators
            ],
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
