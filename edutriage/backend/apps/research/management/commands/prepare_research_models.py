"""Inspect/download pinned public checkpoints without enabling an unready app."""

import json
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from edutriage_core.research.assets import CATALOG, acquire_asset, plan_asset


class Command(BaseCommand):
    help = "Pin exact public model commits, verify downloads, and preserve upstream license metadata."

    def add_arguments(self, parser):
        parser.add_argument("--role", action="append", choices=CATALOG)
        parser.add_argument(
            "--download", action="store_true", help="Download files; default only writes pinned plans."
        )
        parser.add_argument("--data-dir", type=Path, default=Path(settings.DATA_DIR))

    def handle(self, *args, **options):
        try:
            for role in options["role"] or list(CATALOG):
                plan = plan_asset(role, options["data_dir"])
                self.stdout.write(
                    json.dumps(
                        {
                            "role": role,
                            "repository": plan["repository"],
                            "revision": plan["revision"],
                            "bytes": plan["bytes"],
                            "license": plan["license"],
                        }
                    )
                )
                if options["download"]:
                    acquire_asset(plan, progress=lambda message: self.stdout.write(message))
                    self.stdout.write(self.style.SUCCESS(f"Verified {role}"))
        except (OSError, ValueError) as exc:
            raise CommandError(str(exc)) from exc
