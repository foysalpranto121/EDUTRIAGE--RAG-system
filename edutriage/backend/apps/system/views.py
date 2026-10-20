import subprocess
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

from .heartbeat import worker_status
from .queue import queue_status
from .serializers import SystemHealthSerializer

DB_SIZE_CACHE_SECONDS = 60
GPU_CACHE_SECONDS = 60
RECENT_RUNS = 20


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


def llm_server_health() -> dict:
    """The generator server's state.

    The reachability comes from the server itself, and the throughput comes
    from the runs the app already made, so the numbers on the health page are
    measured rather than estimated.

    While the app runs on the mock pipeline there is no generator to talk to,
    and the page says so instead of probing a server that nobody needs.
    """
    if str(getattr(settings, "PIPELINE_MODE", "mock")) != "real":
        return {
            "status": "not_started",
            "model": None,
            "base_url": settings.LLM_SERVER_URL,
            "tokens_per_second": _measured_tokens_per_second(),
        }

    from pipeline_adapter.runtime import generator_status

    status = generator_status()
    return {
        "status": status["status"],
        "model": status["model"],
        "base_url": status["base_url"],
        "tokens_per_second": _measured_tokens_per_second(),
    }


def _measured_tokens_per_second() -> float | None:
    """The mean generation speed of the most recent runs."""
    from apps.tutor.models import PipelineRun

    runs = list(
        PipelineRun.objects.filter(status=PipelineRun.Status.SUCCEEDED)
        .exclude(latency_ms=0)
        .order_by("-finished_at")[:RECENT_RUNS]
        .values("tokens_out", "latency_ms")
    )
    if not runs:
        return None
    total_tokens = sum(run["tokens_out"] or 0 for run in runs)
    total_ms = sum(run["latency_ms"] or 0 for run in runs)
    if total_ms <= 0:
        return None
    return round(total_tokens / (total_ms / 1000.0), 2)


def _read_gpu() -> dict | None:
    """The GPU's name and VRAM, read from nvidia-smi."""
    if not cache.get_or_set("system:gpu_supported", True, GPU_CACHE_SECONDS):
        return None

    def _query() -> dict | None:
        try:
            result = subprocess.run(
                [
                    "nvidia-smi",
                    "--query-gpu=name,memory.total,memory.used",
                    "--format=csv,noheader,nounits",
                ],
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            return None
        line = (result.stdout or "").strip().splitlines()
        if not line:
            return None
        parts = [part.strip() for part in line[0].split(",")]
        if len(parts) < 3:
            return None
        try:
            return {
                "name": parts[0],
                "vram_total_mb": int(parts[1]),
                "vram_used_mb": int(parts[2]),
            }
        except ValueError:
            return None

    return cache.get_or_set("system:gpu", _query, GPU_CACHE_SECONDS)


class HealthView(APIView):
    """Database, worker heartbeat, queue and LLM server status."""

    permission_classes = [role_required(User.Role.RESEARCHER)]

    @extend_schema(responses=SystemHealthSerializer)
    def get(self, request):
        return Response(
            {
                # "mock" tells the frontend the values are simulated (its in-browser mock API).
                # Everything here is measured, so it is always false.
                "mock": False,
                "database": database_health(),
                "worker": worker_status(),
                "llm_server": llm_server_health(),
                "gpu": _read_gpu(),
                "queue": queue_status(),
            }
        )
