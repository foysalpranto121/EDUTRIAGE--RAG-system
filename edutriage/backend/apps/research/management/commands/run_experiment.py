"""Run an experiment from the command line (plan §7.8).

Runs in the foreground, so no worker is needed:

    python manage.py run_experiment --experiment <uuid>
    python manage.py run_experiment --system mock --dataset 3 --corpus 1
"""

from __future__ import annotations

import uuid

from django.core.management.base import BaseCommand, CommandError

from apps.research.models import Dataset, Experiment, SystemConfig
from pipeline_adapter.experiment_runner import run_experiment


class Command(BaseCommand):
    help = "Run an experiment (one system over one or more datasets) in the foreground."

    def add_arguments(self, parser):
        parser.add_argument("--experiment", help="The UUID of an existing experiment.")
        parser.add_argument("--system", help="System key, e.g. mock. Used with --dataset.")
        parser.add_argument("--dataset", help="Dataset id. May be repeated.", action="append")
        parser.add_argument("--corpus", help="Corpus version id.")
        parser.add_argument("--name", help="Name of a new experiment.")
        parser.add_argument("--reset", action="store_true", help="Delete existing results first.")

    def handle(self, *args, **options):
        experiment_id = options.get("experiment")
        if experiment_id:
            try:
                experiment = Experiment.objects.get(pk=uuid.UUID(str(experiment_id)))
            except (Experiment.DoesNotExist, ValueError):
                raise CommandError(f"No experiment with id '{experiment_id}'.") from None
        else:
            system_key = options.get("system")
            dataset_ids = options.get("dataset") or []
            if not system_key or not dataset_ids:
                raise CommandError("Give --experiment, or --system and --dataset.")
            system = SystemConfig.objects.filter(key=system_key).first()
            if system is None:
                raise CommandError(f"Unknown system '{system_key}'.")
            datasets = list(Dataset.objects.filter(id__in=[int(d) for d in dataset_ids]))
            if not datasets:
                raise CommandError("No dataset with that id.")
            experiment = Experiment.objects.create(
                name=options.get("name") or f"{system_key} run {datasets[0].name}",
                system_config=system,
                generator_model="mock",
                notes="Run from the command line.",
            )
            experiment.datasets.set(datasets)
            if options.get("corpus"):
                experiment.corpus_version_id = int(options["corpus"])
            experiment.save()

        if options.get("reset"):
            experiment.item_results.all().delete()
            experiment.items_done = 0
            experiment.save(update_fields=["items_done"])

        self.stdout.write(f"Running experiment {experiment.id} ({experiment.name})…")
        run_experiment(str(experiment.id))
        experiment.refresh_from_db()
        self.stdout.write(
            self.style.SUCCESS(
                f"Done: status={experiment.status} items={experiment.items_done}/{experiment.items_total}"
            )
        )
