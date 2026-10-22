"""Create a content-addressed corpus snapshot without pretending embeddings ran."""

from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone
from edutriage_core.retrieval.semantic import document_fingerprint

from apps.curriculum.models import CorpusVersion
from apps.curriculum.retrieval import documents_for_corpus, read_index_artifact, save_index_artifact


class Command(BaseCommand):
    help = "Freeze corpus text/hold-outs; refuses overwriting changed text under an existing version."

    def add_arguments(self, parser):
        parser.add_argument("--corpus", required=True, type=int)
        parser.add_argument(
            "--public-corpus-policy",
            choices=["reviewed-chunks", "verified-upstream"],
            default="reviewed-chunks",
            help=(
                "reviewed-chunks: every public chunk needs a human approval. verified-upstream: every "
                "public chunk must be hash-bound upstream curriculum (the complete-syllabus corpus)."
            ),
        )

    def handle(self, *args, **options):
        corpus = CorpusVersion.objects.filter(pk=options["corpus"]).first()
        if corpus is None:
            raise CommandError("Unknown corpus version")
        from apps.annotation.review_service import (
            assert_public_curriculum_provenance,
            assert_public_curriculum_reviewed,
        )

        try:
            if options["public_corpus_policy"] == "verified-upstream":
                assert_public_curriculum_provenance(corpus)
            else:
                assert_public_curriculum_reviewed(corpus)
        except ValidationError as exc:
            raise CommandError("; ".join(exc.messages)) from exc
        documents = documents_for_corpus(corpus)
        if not documents:
            raise CommandError("The corpus has no in-scope chunks")
        digest = document_fingerprint(documents)
        previous = read_index_artifact(corpus.pk)
        if previous and previous.get("content_sha256") != digest:
            raise CommandError(
                "Corpus text changed: create a new CorpusVersion instead of overwriting this snapshot"
            )
        path = save_index_artifact(corpus, documents)
        corpus.index_path, corpus.status, corpus.build_progress, corpus.built_at = (
            str(path),
            "ready",
            100,
            timezone.now(),
        )
        corpus.save(update_fields=["index_path", "status", "build_progress", "built_at"])
        self.stdout.write(f"Frozen {len(documents)} chunks: sha256={digest}; {path}")
