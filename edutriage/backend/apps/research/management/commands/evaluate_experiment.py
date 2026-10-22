"""Evaluate an experiment generated with --staged-evaluation (research-ready-runbook.md).

    python manage.py evaluate_experiment --experiment <uuid> --stage judge   # judge server running
    python manage.py evaluate_experiment --experiment <uuid> --stage score   # judge server stopped

The judge stage loads only the evaluation NLI and calls the offline judge for
each disagreement it must settle, storing the verdicts. The score stage runs
the full evaluation (evaluation NLI, AlignScore) with those stored verdicts
and computes the metrics. Running a stage again is safe: stored verdicts are
reused and only results still pending are scored.
"""

from __future__ import annotations

import json
import uuid

from django.core.management.base import BaseCommand, CommandError
from edutriage_core.artifacts import ResearchConfigurationError

from apps.research.models import Experiment
from pipeline_adapter.experiment_runner import evaluate_experiment


class Command(BaseCommand):
    help = "Run the judge or the score stage of a staged experiment evaluation."

    def add_arguments(self, parser):
        parser.add_argument("--experiment", required=True, help="The experiment's UUID.")
        parser.add_argument("--stage", required=True, choices=["judge", "score"])

    def handle(self, *args, **options):
        try:
            experiment_id = str(uuid.UUID(options["experiment"]))
        except ValueError:
            raise CommandError("--experiment must be a UUID") from None
        if not Experiment.objects.filter(pk=experiment_id).exists():
            raise CommandError(f"No experiment with id {experiment_id}")
        try:
            summary = evaluate_experiment(experiment_id, options["stage"])
        except (ValueError, ResearchConfigurationError) as exc:
            raise CommandError(str(exc)) from exc
        experiment = Experiment.objects.get(pk=experiment_id)
        self.stdout.write(json.dumps({**summary, "status": experiment.status}, indent=2))
