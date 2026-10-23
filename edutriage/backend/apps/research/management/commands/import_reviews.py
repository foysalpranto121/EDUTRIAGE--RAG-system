"""Add a reviewer's review workbook to the main database (see export_reviews).

The same check as the task page's "Import reviewer file".  Every row is checked
first: same task and campaign, the same question as the main database holds,
an assigned reviewer, labels that pass the review rules, and no final decision
yet.  Nothing is added unless every row passes.  A successful import keeps a
copy of the file under data/review-imports/.
"""

import json
from pathlib import Path

from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError

from apps.annotation.models import AnnotationTask
from apps.annotation.review_transfer import archive_review_file, import_review_file
from apps.annotation.review_workbook import read_reviewer_workbook


class Command(BaseCommand):
    help = "Import a reviewer's review workbook (from export_reviews) into this database."

    def add_arguments(self, parser):
        parser.add_argument("--task", type=int, required=True)
        parser.add_argument("--file", required=True, help="The reviewer's .xlsx file.")
        parser.add_argument("--dry-run", action="store_true", help="Check the file without adding anything.")

    def handle(self, *args, **options):
        task = AnnotationTask.objects.filter(pk=options["task"]).first()
        if task is None:
            raise CommandError(f"No annotation task {options['task']}")
        source = Path(options["file"])
        if not source.is_file():
            raise CommandError(f"No file {source}")
        content = source.read_bytes()
        try:
            header, rows = read_reviewer_workbook(source)
            summary = import_review_file(task, header, rows, dry_run=options["dry_run"])
        except ValidationError as exc:
            raise CommandError("Nothing was imported:\n  " + "\n  ".join(exc.messages)) from exc
        if not options["dry_run"]:
            summary["file_sha256"] = archive_review_file(task, source.name, content)
        self.stdout.write(json.dumps(summary, indent=2))
