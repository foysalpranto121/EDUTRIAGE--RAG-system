"""Write new immutable reviewed input; never manufacture human approvals."""

import json
from pathlib import Path

from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from edutriage_core.datasets.release import canonical_bytes

from apps.annotation.models import AnnotationTask
from apps.annotation.review_release import build_reviewed_records


class Command(BaseCommand):
    help = "Export independently approved dataset-review records to NEW JSONL and a hashed manifest."

    def add_arguments(self, parser):
        parser.add_argument("--task", type=int, required=True)
        parser.add_argument("--output", type=Path, required=True, help="New JSONL path; never overwrites.")
        parser.add_argument(
            "--allow-partial", action="store_true", help="Explicitly export only the reviewed subset."
        )
        parser.add_argument("--dry-run", action="store_true", help="Validate and print counts without files.")

    def handle(self, *args, **options):
        output = options["output"]
        sidecar = output.with_suffix(output.suffix + ".manifest.json")
        if output.suffix.lower() not in {".jsonl", ".ndjson"}:
            raise CommandError("Use a new .jsonl or .ndjson output file.")
        if output.exists() or sidecar.exists():
            raise CommandError("Refusing to overwrite reviewed output or its manifest.")
        if not output.parent.is_dir():
            raise CommandError("The output parent directory must already exist.")
        try:
            with transaction.atomic():
                task = AnnotationTask.objects.select_for_update().get(pk=options["task"])
                records, manifest = build_reviewed_records(task, allow_partial=options["allow_partial"])
            if not options["dry_run"]:
                # Exclusive creation also protects against a concurrent export.
                with output.open("xb") as stream:
                    for record in records:
                        stream.write(canonical_bytes(record))
                with sidecar.open("xb") as stream:
                    stream.write(canonical_bytes(manifest))
        except AnnotationTask.DoesNotExist as exc:
            raise CommandError("No dataset-review task with that ID exists.") from exc
        except (ValidationError, OSError, ValueError, KeyError, TypeError) as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write(json.dumps(manifest, indent=2, ensure_ascii=False))
        if options["dry_run"]:
            self.stdout.write("Dry run complete; no files were created and no records were marked reviewed.")
        else:
            self.stdout.write(self.style.SUCCESS(f"Reviewed input: {output}; manifest: {sidecar}"))
