"""Archive finished experiments as CSV and JSON next to the backups (plan Phase 9).

    python manage.py archive_experiments
    python manage.py archive_experiments --experiment <uuid> --output-dir D:\\paper-archive

Writes ``<output-dir>/<experiment uuid>/snapshot-<id>/`` with results.csv,
metrics.json and experiment.json for every succeeded experiment. Existing
archives are never rewritten; re-scoring an experiment adds a new snapshot
folder. scripts\\nightly_archive.cmd runs it after the nightly backup.
"""

from __future__ import annotations

import uuid
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from apps.research.exports import archive_experiment
from apps.research.models import Experiment


class Command(BaseCommand):
    help = "Archive every succeeded experiment's results, metrics and identity (never overwrites)."

    def add_arguments(self, parser):
        parser.add_argument("--experiment", action="append", help="Experiment UUID; repeat. Default: all.")
        parser.add_argument("--output-dir", type=Path, help="Default: DATA_DIR/exports/experiments.")

    def handle(self, *args, **options):
        root = options["output_dir"] or Path(settings.DATA_DIR) / "exports" / "experiments"
        experiments = Experiment.objects.filter(status=Experiment.Status.SUCCEEDED).select_related(
            "system_config", "corpus_version"
        )
        requested = options.get("experiment") or []
        if requested:
            try:
                ids = {uuid.UUID(value) for value in requested}
            except ValueError as exc:
                raise CommandError(f"Not an experiment UUID: {exc}") from exc
            known = set(Experiment.objects.filter(pk__in=ids).values_list("pk", flat=True))
            if known != ids:
                missing = ", ".join(sorted(str(pk) for pk in ids - known))
                raise CommandError(f"Experiment {missing} does not exist.")
            experiments = experiments.filter(pk__in=ids)
        archived = skipped = 0
        for experiment in experiments.order_by("created_at"):
            folder = archive_experiment(experiment, root)
            if folder is None:
                skipped += 1
                continue
            archived += 1
            self.stdout.write(f"  {experiment.system_config.key:<16} {experiment.name} -> {folder}")
        self.stdout.write(
            self.style.SUCCESS(
                f"Archived {archived}; {skipped} already archived or without metrics. ({root})"
            )
        )
