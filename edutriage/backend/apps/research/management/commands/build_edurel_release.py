"""Write the EduRel release input from a finished, audited review campaign."""

import json
from pathlib import Path

from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from edutriage_core.datasets.release import canonical_bytes

from apps.annotation.models import AnnotationTask
from apps.annotation.release_assembly import assemble_release


class Command(BaseCommand):
    help = (
        "Combine reviewed S3/S4 questions, the audited S1/S2 release pool and the checked far "
        "out-of-syllabus set into a NEW import_edurel input; refuses a failed audit."
    )

    def add_arguments(self, parser):
        parser.add_argument("--task", type=int, required=True, help="The dataset-review campaign.")
        parser.add_argument("--bundle", type=Path, required=True, help="The linked public curriculum import.")
        parser.add_argument("--normalized-bundle", type=Path)
        parser.add_argument("--max-audit-error", type=float, default=0.10)
        parser.add_argument("--far-file", type=Path, help="Far out-of-syllabus candidates (JSONL).")
        parser.add_argument("--far-task", type=int, help="Their out-of-syllabus verification task.")
        parser.add_argument(
            "--output-dir", type=Path, required=True, help="New directory; never overwritten."
        )
        parser.add_argument("--dry-run", action="store_true")

    def handle(self, *args, **options):
        output = options["output_dir"]
        if output.exists():
            raise CommandError("The output directory exists; release inputs are never overwritten")
        try:
            task = AnnotationTask.objects.get(pk=options["task"])
            far_task = AnnotationTask.objects.get(pk=options["far_task"]) if options["far_task"] else None
            records, manifest = assemble_release(
                task,
                options["bundle"],
                options["normalized_bundle"],
                max_audit_error=options["max_audit_error"],
                far_file=options["far_file"],
                far_task=far_task,
            )
        except AnnotationTask.DoesNotExist as exc:
            raise CommandError("Unknown annotation task") from exc
        except (ValidationError, ValueError, OSError, KeyError, TypeError) as exc:
            message = "; ".join(exc.messages) if isinstance(exc, ValidationError) else str(exc)
            raise CommandError(message) from exc
        if not options["dry_run"]:
            output.mkdir(parents=True)
            with (output / "release-input.jsonl").open("xb") as stream:
                for record in records:
                    stream.write(canonical_bytes(record))
            with (output / "release-input.manifest.json").open("xb") as stream:
                stream.write(canonical_bytes(manifest))
        self.stdout.write(json.dumps({**manifest, "dry_run": options["dry_run"]}, indent=2))
