"""Measured generation costs and an explicitly device-wide VRAM sampler."""

from __future__ import annotations

import subprocess
import threading
import time
from typing import Any


class MeasuredClient:
    """Count every call, including presuppositions and repair/decomposition calls."""

    def __init__(self, client: Any, seed: int = 42):
        self.client = client
        self.seed = seed
        self.calls = self.tokens_in = self.tokens_out = 0
        self.generation_ms = 0
        self.models: set[str] = set()
        self.logprobs_observed = False

    def chat(self, *args, **kwargs):
        kwargs.setdefault("seed", self.seed)
        started = time.perf_counter()
        self.calls += 1
        try:
            response = self.client.chat(*args, **kwargs)
        finally:
            self.generation_ms += int((time.perf_counter() - started) * 1000)
        self.tokens_in += int(response.tokens_in)
        self.tokens_out += int(response.tokens_out)
        self.models.add(response.model)
        self.logprobs_observed |= response.mean_logprob is not None
        return response

    def __getattr__(self, name):
        return getattr(self.client, name)

    def provenance(self) -> dict:
        return {
            "models_reported_by_server": sorted(self.models),
            "seed": self.seed,
            "temperature": 0.0,
            "llm_calls": self.calls,
            "tokens_in": self.tokens_in,
            "tokens_out": self.tokens_out,
            "generation_ms": self.generation_ms,
            "tokens_per_second": self.tokens_out * 1000 / self.generation_ms if self.generation_ms else None,
            "logprobs_observed": self.logprobs_observed,
        }


class DeviceMemorySampler:
    """Sample GPU 0 total used MiB, including the display and other processes.

    This is a device budget measurement, never claimed to be process allocation.
    Polling errors leave missing data rather than inventing zero usage.
    """

    def __init__(self, enabled: bool = False, interval: float = 1.0):
        self.enabled = enabled
        self.interval = interval
        self.values: list[int] = []
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def _sample(self):
        try:
            result = subprocess.run(
                ["nvidia-smi", "--id=0", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
                capture_output=True,
                text=True,
                timeout=3,
                check=True,
            )
            self.values.append(int(result.stdout.strip()))
        except (OSError, ValueError, subprocess.SubprocessError):
            pass

    def _poll(self):
        while not self._stop.wait(self.interval):
            self._sample()

    def start(self):
        if self.enabled:
            self._sample()
            self._thread = threading.Thread(target=self._poll, name="research-vram", daemon=True)
            self._thread.start()
        return self

    def finish(self) -> dict:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=4)
            self._sample()
        return {
            "available": bool(self.values),
            "scope": "gpu_0_device_total",
            "method": "nvidia-smi polling",
            "sample_interval_seconds": self.interval,
            "samples": len(self.values),
            "baseline_vram_mb": self.values[0] if self.values else None,
            "peak_vram_mb": max(self.values) if self.values else None,
        }
