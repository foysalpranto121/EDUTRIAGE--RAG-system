"""Create a new evidence-only curriculum from a verified public bundle."""

import json

from django.core.management.base import BaseCommand, CommandError
from django.db import IntegrityError

from apps.curriculum.public_import import import_public_curriculum


class Command(BaseCommand):
    help = (
        "Import new public evidence books/chapters/chunks and link questions; "
        "never overwrite or auto-approve research."
    )

    def add_arguments(self, parser):
        parser.add_argument("--bundle", required=True, help="Normalized source bundle directory.")
        parser.add_argument("--output-dir", required=True, help="New directory for linked QA and DB mapping.")
        parser.add_argument("--prefix", required=True, help="Unique new curriculum prefix.")
        parser.add_argument("--chunk-words", type=int, default=150)
        parser.add_argument("--dry-run", action="store_true", help="Validate/count only; write nothing.")

    def handle(self, *args, **options):
        try:
            result = import_public_curriculum(
                options["bundle"],
                options["output_dir"],
                prefix=options["prefix"],
                chunk_words=options["chunk_words"],
                dry_run=options["dry_run"],
            )
        except (ValueError, OSError, KeyError, TypeError, IntegrityError) as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write(json.dumps(result, indent=2))
