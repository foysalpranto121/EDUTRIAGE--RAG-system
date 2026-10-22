"""Prepare attributed, leakage-audited public text QA without database writes."""

import json

from django.core.management.base import BaseCommand, CommandError
from edutriage_core.datasets.normalize_public import normalize_public_sources


class Command(BaseCommand):
    help = "Normalize prepared TQA/OpenBookQA/SciQ source manifests; no downloads or DB writes."

    def add_arguments(self, parser):
        parser.add_argument("--source-root", required=True)
        parser.add_argument("--output-dir", required=True, help="New output directory; never overwritten.")
        parser.add_argument("--seed", type=int, default=42)
        parser.add_argument("--calibration-fraction", type=float, default=0.2)
        parser.add_argument(
            "--held-out-fraction",
            type=float,
            default=0.10,
            help="Share of TQA lessons held out of the corpus for the S4 slice (proposal: 10%%).",
        )

    def handle(self, *args, **options):
        try:
            result = normalize_public_sources(
                options["source_root"],
                options["output_dir"],
                seed=options["seed"],
                calibration_fraction=options["calibration_fraction"],
                held_out_fraction=options["held_out_fraction"],
            )
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise CommandError(str(exc)) from exc
        summary = {
            key: value for key, value in result.items() if key not in {"sources", "s4_held_out_groups"}
        }
        summary["s4_held_out_group_count"] = len(result["s4_held_out_groups"])
        self.stdout.write(json.dumps(summary, indent=2))
