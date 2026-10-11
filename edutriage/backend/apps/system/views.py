import time

from django.conf import settings
from django.db import DatabaseError, connection
from drf_spectacular.utils import extend_schema
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.models import User
from apps.common.permissions import role_required

from .serializers import SystemHealthSerializer


def database_health() -> dict:
    try:
        connection.ensure_connection()  # time the query, not opening the connection
        started = time.perf_counter()
        with connection.cursor() as cursor:
            cursor.execute("SELECT current_setting('server_version'), pg_database_size(current_database())")
            version, size_bytes = cursor.fetchone()
    except DatabaseError:
        return {"status": "down", "engine": "PostgreSQL", "latency_ms": 0.0, "size_mb": 0.0}
    return {
        "status": "ok",
        "engine": f"PostgreSQL {version}",
        "latency_ms": round((time.perf_counter() - started) * 1000, 1),
        "size_mb": round(size_bytes / (1024 * 1024), 1),
    }


class HealthView(APIView):
    """Database status. Worker, LLM server, GPU and queue checks arrive with Phases 3 and 8."""

    permission_classes = [role_required(User.Role.RESEARCHER)]

    @extend_schema(responses=SystemHealthSerializer)
    def get(self, request):
        return Response(
            {
                "mock": settings.PIPELINE_MODE == "mock",
                "database": database_health(),
                "worker": {"status": "offline", "last_heartbeat": None, "concurrency": 1},
                "llm_server": {
                    "status": "not_started",
                    "model": None,
                    "base_url": settings.LLM_SERVER_URL,
                    "tokens_per_second": None,
                },
                "gpu": None,
                "queue": {"running": None, "waiting": []},
            }
        )
