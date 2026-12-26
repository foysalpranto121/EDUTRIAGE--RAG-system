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
        parser.add_argument(
            "--pool-quota",
            action="append",
            default=[],
            metavar="SLICE:SPLIT=N",
            help="Release N candidates with their upstream gold, checked by an audit, e.g. S1:test=1000.",
        )
        parser.add_argument(
            "--audit",
            action="append",
            default=[],
            metavar="SLICE=N",
            help="Put a seeded random N questions of each pool slice into the campaign, e.g. S1=100.",
        )
        parser.add_argument(
            "--screening",
            type=Path,
            help="Pass over the pool candidates this keep/remove file removes, before the audit is drawn.",
        )

    def handle(self, *args, **options):
        creator = None
        if options["created_by"]:
            creator = get_user_model().objects.filter(email__iexact=options["created_by"]).first()
            if creator is None:
                raise CommandError("The campaign creator account does not exist")
        quotas, pool_quotas, audit = (
            self._counts(options["quota"]),
            self._counts(options["pool_quota"]),
            self._counts(options["audit"]),
        )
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
                pool_quotas=pool_quotas,
                audit=audit,
                screening=options["screening"],
            )
        except (OSError, ValueError, TypeError, KeyError) as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write(json.dumps(result, indent=2, allow_nan=False))

    @staticmethod
    def _counts(values) -> dict[str, int]:
        counts = {}
        for value in values:
            key, _, count = value.partition("=")
            if not count.isdigit() or key in counts:
                raise CommandError(f"Use distinct KEY=N values like S1:test=1300 or S1=100, not {value!r}")
            counts[key] = int(count)
        return counts
