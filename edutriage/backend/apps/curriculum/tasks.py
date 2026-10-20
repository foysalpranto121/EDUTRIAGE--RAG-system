"""
Background jobs for the curriculum app.

Ingestion parses an uploaded textbook into chapters, lessons and chunks;
the index build writes the corpus version's search artifact.  Both run in the
Huey worker and report progress in the database (plan §7.4).

Usage:
    python manage.py run_huey --workers 1
"""

from __future__ import annotations

import logging

from django.db import transaction
from django.utils import timezone
from huey.contrib.djhuey import task

from .models import Chapter, Chunk, CorpusVersion, IngestionJob, Lesson, Textbook

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Ingestion task
# ---------------------------------------------------------------------------


@task(priority=5)
def ingest_textbook_task(job_id: int) -> None:
    """Parse the uploaded textbook file into chapters, lessons and chunks."""
    from .ingest import parse_textbook_text, read_textbook_file

    job = IngestionJob.objects.filter(pk=job_id).select_related("textbook").first()
    if job is None:
        logger.error("ingest_textbook_task: job %s not found", job_id)
        return

    textbook = job.textbook
    job.status = IngestionJob.Status.RUNNING
    job.started_at = timezone.now()
    job.progress = 10
    job.log = "Reading the uploaded file…"
    job.save(update_fields=["status", "started_at", "progress", "log"])

    try:
        if not textbook.file:
            raise ValueError("This textbook has no uploaded file.")

        text = read_textbook_file(textbook.file.path)
        specs = parse_textbook_text(text)
        if not specs:
            raise ValueError("The file has no readable text.")

        job.progress = 40
        job.log = f"Parsed {len(specs)} chapters. Writing lessons and chunks…"
        job.save(update_fields=["progress", "log"])

        lesson_count = 0
        chunk_count = 0
        with transaction.atomic():
            # A re-ingest replaces the old structure.
            textbook.chapters.all().delete()
            for chapter_number, spec in enumerate(specs, start=1):
                chapter = Chapter.objects.create(
                    textbook=textbook,
                    number=chapter_number,
                    order=chapter_number,
                    title=spec["title"],
                )
                for lesson_order, lesson_spec in enumerate(spec["lessons"], start=1):
                    lesson = Lesson.objects.create(
                        chapter=chapter,
                        order=lesson_order,
                        title=lesson_spec["title"],
                    )
                    lesson_count += 1
                    for chunk_order, chunk_text in enumerate(lesson_spec["chunks"], start=1):
                        Chunk.objects.create(lesson=lesson, order=chunk_order, text=chunk_text)
                        chunk_count += 1

        textbook.status = Textbook.Status.READY
        textbook.save(update_fields=["status", "updated_at"])

        job.status = IngestionJob.Status.SUCCEEDED
        job.progress = 100
        job.finished_at = timezone.now()
        job.log = (
            f"Parsed {len(specs)} chapters, {lesson_count} lessons and {chunk_count} chunks."
        )
        job.save(update_fields=["status", "progress", "finished_at", "log"])
        logger.info("ingest_textbook_task: %s -> %d chapters", textbook.title, len(specs))

    except Exception as exc:
        logger.exception("ingest_textbook_task failed for job %s", job_id)
        job.status = IngestionJob.Status.FAILED
        job.finished_at = timezone.now()
        job.log = f"Failed: {exc}"
        job.save(update_fields=["status", "finished_at", "log"])
        textbook.status = Textbook.Status.FAILED
        textbook.save(update_fields=["status", "updated_at"])


# ---------------------------------------------------------------------------
# Corpus index building task
# ---------------------------------------------------------------------------


@task(priority=5)
def build_corpus_index_task(corpus_id: int) -> None:
    """Write the search artifact of a corpus version.

    The artifact holds the documents of the corpus (held-out lessons
    excluded), so later runs and experiments search exactly the same text.
    """
    from .retrieval import documents_for_corpus, save_index_artifact

    corpus = CorpusVersion.objects.filter(pk=corpus_id).first()
    if corpus is None:
        logger.error("build_corpus_index_task: corpus %s not found", corpus_id)
        return

    corpus.status = CorpusVersion.Status.BUILDING
    corpus.build_progress = 10
    corpus.save(update_fields=["status", "build_progress"])

    try:
        documents = documents_for_corpus(corpus)
        corpus.build_progress = 70
        corpus.save(update_fields=["build_progress"])

        path = save_index_artifact(corpus, documents)

        corpus.index_path = str(path)
        corpus.status = CorpusVersion.Status.READY
        corpus.build_progress = 100
        corpus.built_at = timezone.now()
        corpus.save(update_fields=["index_path", "status", "build_progress", "built_at"])
        logger.info("build_corpus_index_task: corpus %s indexed (%d chunks)", corpus.name, len(documents))

    except Exception as exc:
        logger.exception("build_corpus_index_task failed for corpus %s", corpus_id)
        corpus.status = CorpusVersion.Status.FAILED
        corpus.save(update_fields=["status"])
