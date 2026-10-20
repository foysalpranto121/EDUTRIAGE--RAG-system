"""Annotation serializers (plan §7.3 annotation endpoints)."""

from django.contrib.auth import get_user_model
from rest_framework import serializers

from .models import Annotation, AnnotationItem, AnnotationTask, Assignment

User = get_user_model()


class AnnotationTaskSerializer(serializers.ModelSerializer):
    item_count = serializers.SerializerMethodField()
    created_by_name = serializers.SerializerMethodField()

    class Meta:
        model = AnnotationTask
        fields = [
            "id",
            "type",
            "title",
            "guidelines",
            "label_schema",
            "blind_mode",
            "status",
            "item_count",
            "created_at",
            "created_by_name",
        ]
        read_only_fields = ["id", "created_at"]

    def get_item_count(self, obj):
        return obj.items.count()

    def get_created_by_name(self, obj):
        return obj.created_by.display_name if obj.created_by else ""


class AnnotationTaskWriteSerializer(serializers.ModelSerializer):
    class Meta:
        model = AnnotationTask
        fields = ["type", "title", "guidelines", "label_schema", "blind_mode", "status"]


class AnnotationItemSerializer(serializers.ModelSerializer):
    annotation_count = serializers.SerializerMethodField()

    class Meta:
        model = AnnotationItem
        fields = [
            "id",
            "task",
            "payload",
            "source_dataset_item",
            "source_item_result",
            "display_order",
            "annotation_count",
        ]
        read_only_fields = ["id", "annotation_count"]

    def get_annotation_count(self, obj):
        return obj.annotations.count()


class AssignmentSerializer(serializers.ModelSerializer):
    annotator_name = serializers.CharField(source="annotator.display_name", read_only=True)
    done_count = serializers.SerializerMethodField()

    class Meta:
        model = Assignment
        fields = ["id", "task", "annotator", "annotator_name", "target_count", "done_count"]
        read_only_fields = ["id"]

    def get_done_count(self, obj):
        return Annotation.objects.filter(item__task=obj.task, annotator=obj.annotator).count()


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
