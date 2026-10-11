import time

from django.conf import settings
from django.core.cache import cache
from django.db import DatabaseError, connection
from django.shortcuts import render
from drf_spectacular.utils import extend_schema
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.models import User
from apps.common.permissions import role_required

from .serializers import SystemHealthSerializer

DB_SIZE_CACHE_SECONDS = 60


def home(request):
    """Root page of the API server: points people to the web app, the API docs and the admin."""
    return render(
        request, "system/home.html", {"frontend_url": settings.FRONTEND_URL, "show_dev_hint": settings.DEBUG}
    )


def _database_size_mb() -> float:
    # pg_database_size scans every data file (100-700 ms on Windows), so it is not part of the
    # latency figure and is refreshed at most once a minute; the health page polls every 5 s.
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_database_size(current_database())")
        return round(cursor.fetchone()[0] / (1024 * 1024), 1)


def database_health() -> dict:
    try:
        connection.ensure_connection()  # time the query, not opening the connection
        started = time.perf_counter()
        with connection.cursor() as cursor:
            cursor.execute("SELECT current_setting('server_version')")
            version = cursor.fetchone()[0]
        latency_ms = round((time.perf_counter() - started) * 1000, 1)
        size_mb = cache.get_or_set("system:db_size_mb", _database_size_mb, DB_SIZE_CACHE_SECONDS)
    except DatabaseError:
        return {"status": "down", "engine": "PostgreSQL", "latency_ms": 0.0, "size_mb": 0.0}
    return {"status": "ok", "engine": f"PostgreSQL {version}", "latency_ms": latency_ms, "size_mb": size_mb}


class HealthView(APIView):
    """Database status. Worker, LLM server, GPU and queue checks arrive with Phases 3 and 8."""

    permission_classes = [role_required(User.Role.RESEARCHER)]

    @extend_schema(responses=SystemHealthSerializer)
    def get(self, request):
        return Response(
            {
                # "mock" tells the frontend the values are simulated (its in-browser mock API).
                # Everything here is measured, so it is always false.
                "mock": False,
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
