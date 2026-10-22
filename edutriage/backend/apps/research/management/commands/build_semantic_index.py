"""Precompute one embedding per chunk text of a corpus (required by strict semantic runs)."""

import json
import sys
import time

from django.core.management.base import BaseCommand, CommandError

from apps.curriculum.models import CorpusVersion
from apps.curriculum.retrieval import build_semantic_index


class Command(BaseCommand):
    help = (
        "Embed every distinct chunk text of a corpus once with the configured embedding model and save "
        "the vectors next to the corpus artifact. Learner scopes are filtered at query time."
    )

    def add_arguments(self, parser):
        parser.add_argument("--corpus", type=int, required=True)

    def handle(self, *args, **options):
        if not CorpusVersion.objects.filter(pk=options["corpus"]).exists():
            raise CommandError("Unknown corpus version")
        started = time.perf_counter()

        def progress(done, total):
            elapsed = time.perf_counter() - started
            sys.stderr.write(f"\r{done}/{total} chunk texts, {done / max(elapsed, 1e-9):.1f}/s")
            sys.stderr.flush()

        try:
            result = build_semantic_index(options["corpus"], progress=progress)
        except (OSError, ValueError, RuntimeError) as exc:
            raise CommandError(str(exc)) from exc
        sys.stderr.write("\n")
        result["seconds"] = round(time.perf_counter() - started, 1)
        self.stdout.write(json.dumps(result, indent=2))
