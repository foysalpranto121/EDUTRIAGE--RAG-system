"""Acquire public research inputs without relabeling them as completed EduRel."""

import json
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from edutriage_core.datasets.public_sources import PUBLIC_SOURCES, prepare_public_source


class Command(BaseCommand):
    help = "Download attributed TQA text/OpenBookQA/SciQ with immutable source manifests."

    def add_arguments(self, parser):
        parser.add_argument(
            "--source", action="append", choices=PUBLIC_SOURCES, help="Repeat; default all three."
        )
        parser.add_argument(
            "--output-dir", type=Path, default=Path(settings.DATA_DIR) / "datasets" / "public"
        )

    def handle(self, *args, **options):
        for name in options["source"] or list(PUBLIC_SOURCES):
            self.stdout.write(f"Preparing {name}...", ending="\n")
            try:
                manifest = prepare_public_source(name, options["output_dir"] / name.lower())
            except (OSError, ValueError) as exc:
                raise CommandError(str(exc)) from exc
            self.stdout.write(
                json.dumps(
                    {
                        "source": name,
                        "members": len(manifest["members"]),
                        "selected_bytes": sum(row["bytes"] for row in manifest["members"]),
                        "manifest": str(options["output_dir"] / name.lower() / "source-manifest.json"),
                    }
                )
            )
