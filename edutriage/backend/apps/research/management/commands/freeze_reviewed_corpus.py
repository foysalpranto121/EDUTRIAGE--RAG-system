"""Freeze a new corpus for the reviewed questions of a dataset-review campaign.

``--corpus-scope complete`` (the default) freezes the whole source syllabus
minus the deliberate S4 hold-outs: retrieval then faces every lesson a learner
could have studied, and out-of-syllabus means held out, not unreviewed.
``--corpus-scope approved-evidence`` freezes only the lessons that back an
approved question, the stricter earlier policy; it makes retrieval easier
than the proposal's setting and should be reported as such if used.
"""

import io
import json

from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.db import IntegrityError, transaction
from edutriage_core.artifacts import artifact_identity
from edutriage_core.datasets.release import canonical_bytes, sha256
from edutriage_core.retrieval.documents import Document
from edutriage_core.retrieval.semantic import document_fingerprint

from apps.annotation.models import AnnotationTask
from apps.annotation.review_release import build_reviewed_records
from apps.curriculum.models import Chunk, CorpusVersion, Lesson
from apps.curriculum.retrieval import index_path_for, read_index_artifact


class Command(BaseCommand):
    help = "Freeze a NEW corpus of independently reviewed evidence; never approve or train automatically."

    def add_arguments(self, parser):
        parser.add_argument("--task", type=int, required=True)
        parser.add_argument("--name", required=True)
        parser.add_argument("--allow-partial", action="store_true")
        parser.add_argument("--dry-run", action="store_true")
        parser.add_argument(
            "--corpus-scope",
            choices=["complete", "approved-evidence"],
            default="complete",
            help="complete: the whole source syllabus minus held-out lessons (default); "
            "approved-evidence: only lessons that back an approved question.",
        )

    def handle(self, *args, **options):
        name = options["name"].strip()
        if not name or len(name) > 200:
            raise CommandError("Use a nonempty new corpus name of at most 200 characters")
        if CorpusVersion.objects.filter(name=name).exists():
            raise CommandError("Corpus name already exists; create a new version without overwriting it")
        task = AnnotationTask.objects.filter(pk=options["task"]).first()
        if task is None:
            raise CommandError("Unknown dataset-review task")
        artifact_path = None
        try:
            records, review_manifest = build_reviewed_records(task, allow_partial=options["allow_partial"])
            protocol = (task.label_schema or {}).get("review_protocol", {})
            source = CorpusVersion.objects.filter(pk=protocol.get("corpus_version_id")).first()
            if source is None:
                raise ValidationError("The source review corpus no longer exists")
            complete = options["corpus_scope"] == "complete"
            source_books = set(source.textbooks.values_list("pk", flat=True))
            reviewed_books = {row["textbook_id"] for row in records}
            if not reviewed_books or not reviewed_books <= source_books:
                raise ValidationError("Reviewed questions refer to books outside their original corpus")
            books = source_books if complete else reviewed_books
            approved_lessons = set()
            for row in records:
                metadata = row.get("metadata", {})
                lessons = metadata.get("linked_evidence_lesson_ids")
                if (
                    metadata.get("requires_slice_review") is not False
                    or metadata.get("corpus_version_id") != source.pk
                    or not isinstance(lessons, list)
                    or not lessons
                    or any(type(identifier) is not int for identifier in lessons)
                ):
                    raise ValidationError(
                        "Every approved question needs reviewed source-corpus evidence links"
                    )
                approved_lessons.update(lessons)
            all_lessons = set(
                Lesson.objects.filter(chapter__textbook_id__in=books).values_list("pk", flat=True)
            )
            if not approved_lessons <= all_lessons:
                raise ValidationError("Approved evidence lessons are missing or outside the selected books")
            source_held_out = set(source.held_out_lessons.values_list("pk", flat=True))
            if complete:
                included_lessons = all_lessons - source_held_out
                held_out = source_held_out & all_lessons
            else:
                included_lessons = approved_lessons - source_held_out
                held_out = (all_lessons - approved_lessons) | (source_held_out & all_lessons)
            chunks = list(
                Chunk.objects.filter(lesson_id__in=included_lessons)
                .select_related("lesson__chapter")
                .order_by("lesson__chapter__number", "lesson__order", "order", "id")
            )
            if not included_lessons or not chunks:
                raise ValidationError(
                    "No reviewed in-scope evidence remains after preserving source hold-outs"
                )
            documents = [
                Document(
                    chunk.pk,
                    chunk.text,
                    chunk.lesson_id,
                    chunk.lesson.chapter.number,
                    chunk.lesson.chapter.textbook_id,
                )
                for chunk in chunks
            ]
            expected_hash = document_fingerprint(documents)
            result = {
                "schema_version": 1,
                "kind": "human_reviewed_corpus_freeze_v1",
                "task_id": task.pk,
                "source_corpus_version_id": source.pk,
                "name": name,
                "corpus_scope": options["corpus_scope"],
                "public_corpus_policy": "verified-upstream" if complete else "reviewed-chunks",
                "textbook_ids": sorted(books),
                "approved_question_count": len(records),
                "approved_evidence_lesson_count": len(approved_lessons),
                "included_lesson_ids": sorted(included_lessons),
                "held_out_lesson_ids": sorted(held_out),
                "preserved_source_held_out_lesson_ids": sorted(source_held_out & all_lessons),
                "chunk_count": len(chunks),
                "content_sha256": expected_hash,
                "source_review_manifest": review_manifest,
                "research_ready": False,
                "status": "reviewed_text_snapshot_only_not_training_or_benchmark_evidence",
                "dry_run": options["dry_run"],
                "writes_performed": not options["dry_run"],
                "notes": [
                    (
                        "Every lesson of the source syllabus is included except the held-out lessons."
                        if complete
                        else "Only lessons backed by independently approved records are included."
                    ),
                    "Every original held-out lesson remains held out.",
                    "The provisional corpus and chunk review metadata were not changed.",
                    "No Dataset, model, calibration or human rating was created.",
                    "Separately export the reviewed questions and import_edurel against this NEW corpus ID.",
                ],
            }
            if not options["dry_run"]:
                from apps.annotation.review_service import (
                    assert_public_curriculum_provenance,
                    assert_public_curriculum_reviewed,
                )

                with transaction.atomic():
                    # Serializes repeat preparations against this source corpus.
                    CorpusVersion.objects.select_for_update().get(pk=source.pk)
                    if CorpusVersion.objects.filter(name=name).exists():
                        raise CommandError(
                            "Corpus name already exists; existing versions are never overwritten"
                        )
                    corpus = CorpusVersion.objects.create(
                        name=name,
                        chunk_size_words=source.chunk_size_words,
                        embedding_model=source.embedding_model,
                        created_by=source.created_by,
                    )
                    artifact_path = index_path_for(corpus.pk)
                    review_path = artifact_path.with_suffix(".review.json")
                    if artifact_path.exists() or review_path.exists():
                        raise CommandError(
                            "A target corpus artifact already exists; it will not be overwritten"
                        )
                    corpus.textbooks.set(books)
                    corpus.held_out_lessons.set(held_out)
                    if complete:
                        assert_public_curriculum_provenance(corpus)
                    else:
                        assert_public_curriculum_reviewed(corpus)
                    call_command(
                        "freeze_corpus",
                        corpus=corpus.pk,
                        public_corpus_policy=result["public_corpus_policy"],
                        stdout=io.StringIO(),
                    )
                    corpus.refresh_from_db()
                    frozen = read_index_artifact(corpus.pk)
                    if (
                        corpus.status != "ready"
                        or not frozen
                        or frozen.get("content_sha256") != expected_hash
                    ):
                        raise CommandError(
                            "Frozen evidence changed during preparation; inspect the retained artifact"
                        )
                    result.update(
                        {
                            "corpus_version_id": corpus.pk,
                            "index_path": str(artifact_path),
                            "index_sha256": artifact_identity(artifact_path)["sha256"],
                            "review_manifest_path": str(review_path),
                        }
                    )
                    result["manifest_sha256"] = sha256(canonical_bytes(result))
                    with review_path.open("xb") as handle:
                        handle.write(canonical_bytes(result))
        except (
            ValidationError,
            ValueError,
            TypeError,
            KeyError,
            OSError,
            IntegrityError,
            CommandError,
        ) as exc:
            diagnostic = (
                f" Database changes rolled back; artifact retained for inspection: {artifact_path}"
                if artifact_path is not None and artifact_path.exists()
                else ""
            )
            raise CommandError(str(exc) + diagnostic) from exc
        self.stdout.write(json.dumps(result, indent=2, allow_nan=False))
