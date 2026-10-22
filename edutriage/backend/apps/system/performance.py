"""Measured generator performance for the health page (plan Phase 8: tokens/s, VRAM, latency).

Two sources, both measurements rather than estimates:

* the newest week-1 pilot (``manage.py pilot_generator``), read from
  ``DATA_DIR/evaluation/pilot-generator-YYYYMMDD.json``. Only default-named
  files count, so a diagnostic copy such as ``…-localhost-ipv6-fallback.json``
  never stands in for the real measurement;
* the most recent successful runs of the real pipeline. Mock runs report a
  scripted token count and are left out.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
from pathlib import Path

from django.conf import settings
from django.core.cache import cache

from apps.tutor.models import PipelineRun

logger = logging.getLogger(__name__)

PILOT_FILE = re.compile(r"^pilot-generator-(\d{8})\.json$")
PILOT_CACHE_SECONDS = 300
RECENT_RUNS = 20


def latest_pilot() -> dict | None:
    """The newest pilot measurement, summarised; None when there is none."""
    folder = Path(settings.DATA_DIR) / "evaluation"
    try:
        candidates = sorted(
            (match.group(1), path) for path in folder.iterdir() if (match := PILOT_FILE.match(path.name))
        )
    except OSError:
        return None
    if not candidates:
        return None
    path = candidates[-1][1]
    try:
        stamp = f"{path.resolve()}:{path.stat().st_mtime_ns}"
    except OSError:
        return None
    # The health page polls every 5 s; parse each version of the file once.
    key = "system:pilot:" + hashlib.sha256(stamp.encode()).hexdigest()
    return cache.get_or_set(key, lambda: _summarise_pilot(path), PILOT_CACHE_SECONDS)


def _summarise_pilot(path: Path) -> dict | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        logger.warning("Unreadable generator pilot file %s", path)
        return None
    if not isinstance(data, dict) or data.get("kind") != "generator_pilot_measurement":
        return None

    def summary(name: str, statistic: str):
        return (data.get(name) or {}).get(statistic)

    server = data.get("server") or {}
    memory = data.get("gpu_memory") or {}
    estimates = data.get("proposal_estimates") or {}
    return {
        "file": path.name,
        "date": data.get("date"),
        "model": (server.get("reported_model") or {}).get("name") or server.get("configured_alias"),
        "build": server.get("build_info"),
        "attested": bool((server.get("artifact_attestation") or {}).get("bound_to_artifact")),
        "calls": data.get("calls"),
        "errors": data.get("errors"),
        "json_valid_rate": data.get("json_valid_rate"),
        "generated_tokens_per_second": summary("generated_tokens_per_second", "mean"),
        "draft_latency_p50_ms": summary("draft_latency_ms", "p50"),
        "draft_latency_p95_ms": summary("draft_latency_ms", "p95"),
        "peak_vram_mb": memory.get("peak_vram_mb") if memory.get("available") else None,
        "estimate_tokens_per_second": estimates.get("generated_tokens_per_second"),
        "estimate_vram_gb": estimates.get("gpu_subtotal_gb"),
    }


def _percentile(ordered: list[int], quantile: float) -> float:
    # Linear interpolation, the same rule as the pilot command.
    position = quantile * (len(ordered) - 1)
    low = int(position)
    high = min(low + 1, len(ordered) - 1)
    return round(ordered[low] + (ordered[high] - ordered[low]) * (position - low), 1)


def recent_real_runs() -> dict | None:
    """End-to-end latency, throughput and peak VRAM of the latest real pipeline runs.

    Latency covers the whole question (retrieval, verifiers, repairs), so the
    throughput here is lower than the generator's own speed in the pilot.
    VRAM is the device-wide peak recorded by the run, 0 when not measured.
    """
    runs = list(
        PipelineRun.objects.filter(
            status=PipelineRun.Status.SUCCEEDED, latency_ms__gt=0, finished_at__isnull=False
        )
        .exclude(model_name="")
        .order_by("-finished_at")
        .values("latency_ms", "tokens_out", "peak_vram_mb")[:RECENT_RUNS]
    )
    if not runs:
        return None
    latencies = sorted(run["latency_ms"] for run in runs)
    vram = [run["peak_vram_mb"] for run in runs if run["peak_vram_mb"]]
    tokens = sum(run["tokens_out"] or 0 for run in runs)
    return {
        "n": len(runs),
        "latency_p50_ms": _percentile(latencies, 0.5),
        "latency_p95_ms": _percentile(latencies, 0.95),
        "tokens_per_second": round(tokens / (sum(latencies) / 1000.0), 2) if tokens else None,
        "peak_vram_mb": max(vram) if vram else None,
    }
