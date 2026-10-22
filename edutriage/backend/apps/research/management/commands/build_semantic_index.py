"""Precompute a corpus's retrieval embeddings and scope index (both required by strict runs)."""

import json
import sys
import time

from django.core.management.base import BaseCommand, CommandError

from apps.curriculum.models import CorpusVersion
from apps.curriculum.retrieval import build_scope_index, build_semantic_index


class Command(BaseCommand):
    help = (
        "Embed every distinct chunk text of a corpus once with the configured embedding model, and "
        "parse, lemmatise and embed the scope check's reference phrases once, saving both next to the "
        "corpus artifact. Learner scopes are filtered at query time."
    )

    def add_arguments(self, parser):
        parser.add_argument("--corpus", type=int, required=True)
        parser.add_argument(
            "--only",
            choices=["retrieval", "scope"],
            help="Build just the retrieval embeddings or just the scope index (default: both).",
        )

    def handle(self, *args, **options):
        if not CorpusVersion.objects.filter(pk=options["corpus"]).exists():
            raise CommandError("Unknown corpus version")
        results = {}
        try:
            if options["only"] in (None, "retrieval"):
                results["retrieval"] = self._timed(
                    lambda progress: build_semantic_index(
                        options["corpus"], progress=lambda done, total: progress("embed", done, total)
                    )
                )
            if options["only"] in (None, "scope"):
                results["scope"] = self._timed(
                    lambda progress: build_scope_index(options["corpus"], progress=progress)
                )
        except (OSError, ValueError, RuntimeError) as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write(json.dumps(results, indent=2))

    @staticmethod
    def _timed(build) -> dict:
        started = time.perf_counter()

        def progress(stage, done, total):
            elapsed = time.perf_counter() - started
            sys.stderr.write(f"\r{stage}: {done}/{total} ({elapsed:.0f}s)    ")
            sys.stderr.flush()

        result = build(progress)
        sys.stderr.write("\n")
        result["seconds"] = round(time.perf_counter() - started, 1)
        return result
