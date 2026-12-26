"""Add the reviews a person made on the online review site to the main database.

The file is the one from "Download reviews" on the site's admin page.  Every
row goes through the same checks as a reviewer's Excel file (``import_reviews``):
same task and campaign, the same question, an assigned reviewer, labels that
pass the review rules, no final decision yet.  All rows are added, or none.
"""

import json
from pathlib import Path

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.annotation.models import AnnotationTask, Assignment
from apps.annotation.review_transfer import archive_review_file, import_review_file

KIND = "edutriage_online_reviews_v1"


class Command(BaseCommand):
    help = "Import a reviewer's file from the online review site into this database."

    def add_arguments(self, parser):
        parser.add_argument("--file", required=True, help='The .json file from "Download reviews".')
        parser.add_argument(
            "--assign",
            action="store_true",
            help="Create the reviewer's account if it is missing and assign it to the task.",
        )
        parser.add_argument("--dry-run", action="store_true", help="Check the file without adding anything.")

    def handle(self, *args, **options):
        source = Path(options["file"])
        if not source.is_file():
            raise CommandError(f"No file {source}")
        content = source.read_bytes()
        try:
            data = json.loads(content)
            rows, reviewer, total = data["rows"], data["reviewer"], data["total"]
            email, name = reviewer["email"].strip().lower(), reviewer["name"].strip()
        except (ValueError, KeyError, TypeError, AttributeError) as exc:
            raise CommandError("This is not a file from the online review site") from exc
        if data.get("kind") != KIND or not isinstance(rows, list):
            raise CommandError("This is not a file from the online review site")
        if len(rows) != total:
            raise CommandError(f"The file holds {len(rows)} of {total} reviews; download it again")
        task = AnnotationTask.objects.filter(pk=data.get("task_id")).first()
        if task is None:
            raise CommandError(f"No annotation task {data.get('task_id')}")
        header = {
            "task_id": task.pk,
            "task_type": task.type,
            "campaign_sha256": data.get("campaign_sha256"),
            "annotator_email": email,
            "exported_at": data.get("exported_at"),
        }
        try:
            with transaction.atomic():
                if options["assign"]:
                    self._assign(task, email, name)
                summary = import_review_file(task, header, rows, dry_run=options["dry_run"])
                if options["dry_run"]:
                    transaction.set_rollback(True)
        except ValidationError as exc:
            raise CommandError("Nothing was imported:\n  " + "\n  ".join(exc.messages)) from exc
        if not options["dry_run"]:
            summary["file_sha256"] = archive_review_file(task, source.name, content)
        self.stdout.write(json.dumps(summary, indent=2))

    @staticmethod
    def _assign(task, email, name):
        users = get_user_model()
        user = users.objects.filter(email__iexact=email).first()
        if user is None:
            # No password: this account exists to own the reviews, not to sign in.
            user = users.objects.create_user(
                email=email, password=None, display_name=name, role=users.Role.ANNOTATOR
            )
        Assignment.objects.get_or_create(task=task, annotator=user)
