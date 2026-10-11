"""Response schema of system/health/ (frontend type SystemHealth). Used for the OpenAPI schema only."""

from rest_framework import serializers


class DatabaseHealthSerializer(serializers.Serializer):
    status = serializers.ChoiceField(["ok", "down"])
    engine = serializers.CharField()
    latency_ms = serializers.FloatField()
    size_mb = serializers.FloatField()


class WorkerHealthSerializer(serializers.Serializer):
    status = serializers.ChoiceField(["online", "offline"])
    last_heartbeat = serializers.DateTimeField(allow_null=True)
    concurrency = serializers.IntegerField()


class LlmServerHealthSerializer(serializers.Serializer):
    status = serializers.ChoiceField(["online", "offline", "not_started"])
    model = serializers.CharField(allow_null=True)
    base_url = serializers.CharField()
    tokens_per_second = serializers.FloatField(allow_null=True)


class GpuHealthSerializer(serializers.Serializer):
    name = serializers.CharField()
    vram_total_mb = serializers.IntegerField()
    vram_used_mb = serializers.IntegerField()


class QueueJobSerializer(serializers.Serializer):
    id = serializers.CharField()
    kind = serializers.ChoiceField(["question", "experiment_batch", "index_build", "ingestion", "metrics"])
    label = serializers.CharField()
    enqueued_at = serializers.DateTimeField()
    priority = serializers.ChoiceField(["high", "normal"])


class QueueHealthSerializer(serializers.Serializer):
    running = QueueJobSerializer(allow_null=True)
    waiting = QueueJobSerializer(many=True)


class SystemHealthSerializer(serializers.Serializer):
    mock = serializers.BooleanField()
    database = DatabaseHealthSerializer()
    worker = WorkerHealthSerializer()
    llm_server = LlmServerHealthSerializer()
    gpu = GpuHealthSerializer(allow_null=True)
    queue = QueueHealthSerializer()
