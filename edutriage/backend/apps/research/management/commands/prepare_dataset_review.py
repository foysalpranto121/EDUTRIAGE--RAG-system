"""Prepare a real, auditable human-review queue from verified public artifacts."""

import json
from pathlib import Path

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError

from apps.annotation.review_preparation import prepare_dataset_review


class Command(BaseCommand):
    help = "Create an unreviewed public dataset-review queue; no answers or approvals are fabricated."

    def add_arguments(self, parser):
        parser.add_argument("--bundle", type=Path, required=True)
        parser.add_argument("--normalized-bundle", type=Path)
        parser.add_argument("--title")
        parser.add_argument("--seed", type=int, default=42)
        parser.add_argument("--limit", type=int)
        parser.add_argument("--annotator", action="append", default=[])
        parser.add_argument("--created-by", help="Existing active researcher/admin email; optional.")
        parser.add_argument("--activate", action="store_true")
        parser.add_argument("--dry-run", action="store_true")
        parser.add_argument(
            "--quota",
            action="append",
            default=[],
            metavar="SLICE:SPLIT=N",
            help="Review N candidates of one slice and split, e.g. --quota S3:test=300. Repeatable.",
        )

    def handle(self, *args, **options):
        creator = None
        if options["created_by"]:
            creator = get_user_model().objects.filter(email__iexact=options["created_by"]).first()
            if creator is None:
                raise CommandError("The campaign creator account does not exist")
        quotas = {}
        for value in options["quota"]:
            key, _, count = value.partition("=")
            if not count.isdigit() or key in quotas:
                raise CommandError(f"Use distinct quotas like S1:test=1300, not {value!r}")
            quotas[key] = int(count)
        try:
            result = prepare_dataset_review(
                options["bundle"],
                normalized_directory=options["normalized_bundle"],
                title=options["title"],
                seed=options["seed"],
                limit=options["limit"],
                annotator_emails=options["annotator"],
                activate=options["activate"],
                dry_run=options["dry_run"],
                created_by=creator,
                quotas=quotas,
            )
        except (OSError, ValueError, TypeError, KeyError) as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write(json.dumps(result, indent=2, allow_nan=False))
