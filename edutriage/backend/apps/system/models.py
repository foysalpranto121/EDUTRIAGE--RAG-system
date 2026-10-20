"""System-level state shared between the API server and the background worker."""

from django.db import models


class WorkerState(models.Model):
    """One row per worker process.

    The worker refreshes ``heartbeat_at`` every few seconds; the health
    endpoint reads it to tell "worker online" from "worker offline"
    (plan §7.4 – worker health).
    """

    name = models.CharField(max_length=50, unique=True, default="worker")
    heartbeat_at = models.DateTimeField(null=True, blank=True)
    current_job_kind = models.CharField(max_length=30, blank=True)
    current_job_label = models.CharField(max_length=200, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return f"{self.name} @ {self.heartbeat_at}"
