"""Run an experiment from the command line (plan §7.8).

Runs in the foreground, so no worker is needed:

    python manage.py run_experiment --experiment <uuid>
    python manage.py run_experiment --system mock --dataset 3 --corpus 1

With --staged-evaluation the run only generates; score it afterwards with
evaluate_experiment (judge stage, then score stage), so the generator, the
offline judge and the evaluators never need to be loaded together.

A --research run first backs up the database (plan §7.7: one dump before
every major run) and refuses to start if the backup fails; --no-backup
skips it deliberately.
"""

from __future__ import annotations

import uuid

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from apps.research.models import Dataset, Experiment, SystemConfig
from apps.system.backup import BackupError, backup_database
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
        parser.add_argument(
            "--research", action="store_true", help="Require frozen data and real research components."
        )
        parser.add_argument(
            "--purpose", choices=["train", "platt_fit", "gate_calibration", "dev", "test"], default="test"
        )
        parser.add_argument("--seed", type=int, default=42)
        parser.add_argument(
            "--staged-evaluation",
            action="store_true",
            help="Only generate now; evaluate later with evaluate_experiment (needed on a 4 GB GPU).",
        )
        parser.add_argument(
            "--parallel",
            type=int,
            default=1,
            help="Answer this many questions at once; give llama-server as many slots (LLAMA_PARALLEL).",
        )
        parser.add_argument(
            "--generator", help="Recorded generator model; defaults to configured real model."
        )
        parser.add_argument(
            "--no-backup", action="store_true", help="Skip the database backup a --research run takes first."
        )

    def handle(self, *args, **options):
        experiment_id = options.get("experiment")
        # Back up before anything is written, so a failed backup leaves no draft experiment behind.
        backup = None
        if options["research"] and not options["no_backup"]:
            subject = options.get("system") or f"experiment-{str(experiment_id or '')[:8]}"
            try:
                backup = backup_database(f"before-{subject}-{options['purpose']}")
            except BackupError as exc:
                raise CommandError(
                    f"{exc}. A research run starts only after a database backup: check PG_BIN in "
                    "backend\\.env, or pass --no-backup to run without one."
                ) from exc
            self.stdout.write(f"Backup written: {backup}")
        if experiment_id:
            try:
                experiment = Experiment.objects.get(pk=uuid.UUID(str(experiment_id)))
            except (Experiment.DoesNotExist, ValueError):
                raise CommandError(f"No experiment with id '{experiment_id}'.") from None
            if options["research"]:
                requested = {"research_strict": True, "research_purpose": options["purpose"]}
                if options["staged_evaluation"]:
                    requested["evaluation_staged"] = True
                if experiment.item_results.exists() and experiment.run_config != requested:
                    raise CommandError(
                        "Do not change the research purpose of an existing run; create a new experiment"
                    )
                experiment.run_config = requested
                experiment.save(update_fields=["run_config"])
        else:
            system_key = options.get("system")
            dataset_ids = options.get("dataset") or []
            if not system_key or not dataset_ids:
                raise CommandError("Give --experiment, or --system and --dataset.")
            system = SystemConfig.objects.filter(key=system_key).first()
            if system is None:
                raise CommandError(f"Unknown system '{system_key}'.")
            datasets = list(Dataset.objects.filter(id__in=[int(d) for d in dataset_ids]))
            if not datasets or len(datasets) != len(set(dataset_ids)):
                raise CommandError("At least one requested dataset ID does not exist.")
            experiment = Experiment.objects.create(
                name=options.get("name") or f"{system_key} run {datasets[0].name}",
                system_config=system,
                generator_model=options.get("generator")
                or (settings.LLM_MODEL if settings.PIPELINE_MODE == "real" else "mock"),
                seed=options["seed"],
                run_config={
                    **(
                        {"research_strict": True, "research_purpose": options["purpose"]}
                        if options["research"]
                        else {}
                    ),
                    **({"evaluation_staged": True} if options["staged_evaluation"] else {}),
                },
                notes="Run from the command line.",
            )
            experiment.datasets.set(datasets)
            if options.get("corpus"):
                experiment.corpus_version_id = int(options["corpus"])
            experiment.save()

        if backup is not None:
            experiment.notes = f"{experiment.notes}\nPre-run backup: {backup.name}".strip()
            experiment.save(update_fields=["notes"])

        if options.get("reset"):
            experiment.item_results.all().delete()
            experiment.items_done = 0
            experiment.save(update_fields=["items_done"])

        self.stdout.write(f"Running experiment {experiment.id} ({experiment.name})…")
        if options["parallel"] < 1:
            raise CommandError("--parallel must be at least 1")
        run_experiment(str(experiment.id), parallel=options["parallel"])
        experiment.refresh_from_db()
        if experiment.status == Experiment.Status.FAILED:
            raise CommandError(experiment.notes.rsplit("Failed:", 1)[-1].strip())
        self.stdout.write(
            self.style.SUCCESS(
                f"Done: status={experiment.status} items={experiment.items_done}/{experiment.items_total}"
            )
        )
        if experiment.status == Experiment.Status.AWAITING_EVALUATION:
            self.stdout.write(
                "Next: stop the generator, start the judge (start_llama_server.cmd judge), then\n"
                f"  manage.py evaluate_experiment --experiment {experiment.id} --stage judge\n"
                "stop the judge, then\n"
                f"  manage.py evaluate_experiment --experiment {experiment.id} --stage score"
            )
