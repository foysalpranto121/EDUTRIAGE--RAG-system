"""Freeze and import a local, attributed EduRel release without split leakage."""

from __future__ import annotations

import json
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from edutriage_core.datasets.release import SPLITS, freeze_release, parse_source, question_key, sha256

from apps.curriculum.models import Chapter, CorpusVersion, Lesson
from apps.research.importer import parse_items
from apps.research.models import Dataset, DatasetItem


class Command(BaseCommand):
    help = "Freeze a grouped local JSONL/CSV EduRel release and import each nonempty split/slice."

    def add_arguments(self, parser):
        parser.add_argument(
            "--file", required=True, help="Local UTF-8 JSONL or CSV with original IDs/groups."
        )
        parser.add_argument("--name", required=True, help="Immutable release name/version.")
        parser.add_argument("--source", required=True, choices=Dataset.Source.values)
        parser.add_argument(
            "--revision", required=True, help="Upstream revision, release or commit identifier."
        )
        parser.add_argument("--license-note", required=True, help="Actual source license and attribution.")
        parser.add_argument(
            "--output-dir", required=True, help="New directory for the frozen split files/manifest."
        )
        parser.add_argument(
            "--corpus", type=int, required=True, help="CorpusVersion to link for experiments."
        )
        parser.add_argument("--seed", type=int, default=42)
        parser.add_argument(
            "--ratios", default="0.6,0.1,0.15,0.15", help="train,dev,calibration,test ratios."
        )
        parser.add_argument(
            "--dry-run", action="store_true", help="Validate and print manifest; write nothing."
        )

    def handle(self, *args, **options):
        source_path, output_path = Path(options["file"]), Path(options["output_dir"])
        try:
            raw = source_path.read_bytes()
            ratios = [float(value.strip()) for value in options["ratios"].split(",")]
            if len(ratios) != len(SPLITS):
                raise ValueError("Give exactly four split ratios: train,dev,calibration,test.")
            release = freeze_release(
                parse_source(raw, source_path.name),
                name=options["name"],
                source=options["source"],
                source_revision=options["revision"],
                license_note=options["license_note"],
                source_sha256=sha256(raw),
                seed=options["seed"],
                ratios=dict(zip(SPLITS, ratios, strict=True)),
            )
        except (OSError, ValueError, TypeError) as exc:
            raise CommandError(str(exc)) from exc
        if len(options["license_note"]) > 300:
            raise CommandError("The license note must fit the Dataset field (at most 300 characters).")
        if output_path.exists():
            raise CommandError("The output directory exists. Frozen releases cannot be overwritten.")
        corpus = CorpusVersion.objects.filter(pk=options["corpus"]).first()
        if corpus is None:
            raise CommandError(f"Unknown corpus version {options['corpus']}.")
        if DatasetItem.objects.filter(
            metadata__release_manifest_sha256=release.manifest["manifest_sha256"]
        ).exists():
            raise CommandError("This immutable release manifest is already imported.")

        incoming_questions = {question_key(row["question"]): row["split"] for row in release.records}
        incoming_groups = {row["group_key"]: row["split"] for row in release.records}
        for existing in DatasetItem.objects.select_related("dataset").iterator():
            question_split = incoming_questions.get(question_key(existing.question))
            group_split = incoming_groups.get((existing.metadata or {}).get("group_key"))
            if any(
                split is not None and split != existing.dataset.split
                for split in (question_split, group_split)
            ):
                raise CommandError(
                    f"Cross-release split leakage with dataset {existing.dataset_id}, item {existing.pk}. "
                    "Retain its original split or choose a disjoint release."
                )

        # Map chapters within a known textbook, never by an ambiguous global
        # chapter number. This avoids silently attaching a row to another book.
        lessons = {lesson.pk: lesson for lesson in Lesson.objects.select_related("chapter").all()}
        chapters = {(chapter.textbook_id, chapter.number): chapter for chapter in Chapter.objects.all()}
        corpus_textbook_ids = set(corpus.textbooks.values_list("pk", flat=True))
        prepared = []
        for row in release.records:
            normalised = parse_items(json.dumps(row), "item.jsonl")[0]
            for field in ("lesson_id", "scope_max_chapter"):
                if row.get(field) not in (None, "") and normalised[field] is None:
                    raise CommandError(f"Record {row['external_id']}: {field} must be an integer.")
            lesson = lessons.get(normalised["lesson_id"]) if normalised["lesson_id"] else None
            if normalised["lesson_id"] and lesson is None:
                raise CommandError(f"Record {row['external_id']}: unknown lesson_id.")
            textbook_id = row.get("textbook_id") or (lesson.chapter.textbook_id if lesson else None)
            if textbook_id is not None:
                try:
                    textbook_id = int(textbook_id)
                except (TypeError, ValueError) as exc:
                    raise CommandError(
                        f"Record {row['external_id']}: textbook_id must be an integer."
                    ) from exc
                if textbook_id not in corpus_textbook_ids:
                    raise CommandError(
                        f"Record {row['external_id']}: textbook is not in the supplied corpus."
                    )
            chapter = None
            if normalised["scope_max_chapter"]:
                try:
                    chapter = chapters.get((int(textbook_id), normalised["scope_max_chapter"]))
                except (ValueError, TypeError):
                    chapter = None
                if chapter is None:
                    raise CommandError(
                        f"Record {row['external_id']}: scope_max_chapter requires "
                        "a valid textbook_id/chapter."
                    )
            if lesson is not None and textbook_id and lesson.chapter.textbook_id != int(textbook_id):
                raise CommandError(f"Record {row['external_id']}: lesson and textbook disagree.")
            normalised["lesson"] = lesson
            normalised["scope_max_chapter"] = chapter
            normalised.pop("lesson_id")
            prepared.append((row, normalised))

        self.stdout.write(json.dumps(release.manifest, indent=2, ensure_ascii=False))
        if options["dry_run"]:
            self.stdout.write("Dry run complete. No files or database rows were written.")
            return
        dataset_ids = []
        try:
            with transaction.atomic():
                for split in SPLITS:
                    roles = {
                        (row["slice"], (row.get("metadata") or {}).get("calibration_role", ""))
                        for row in release.records
                        if row["split"] == split
                    }
                    for slice_name, role in sorted(roles):
                        selected = [
                            (row, item)
                            for row, item in prepared
                            if row["split"] == split
                            and row["slice"] == slice_name
                            and (row.get("metadata") or {}).get("calibration_role", "") == role
                        ]
                        if not selected:
                            continue
                        dataset = Dataset.objects.create(
                            name=f"{options['name']} {split} {slice_name} {role}".strip()[:200],
                            description=(
                                f"Frozen release {release.manifest['manifest_sha256']}; "
                                f"source revision {options['revision']}."
                            ),
                            source=options["source"],
                            split=split,
                            slice=slice_name,
                            corpus_version=corpus,
                            item_count=len(selected),
                            license_note=options["license_note"],
                            content_sha256=release.manifest["splits"][split]["sha256"],
                            source_filename=f"{split}.jsonl",
                        )
                        DatasetItem.objects.bulk_create(
                            [
                                DatasetItem(
                                    dataset=dataset,
                                    **item,
                                    metadata={
                                        **(row.get("metadata") or {}),
                                        "release_manifest_sha256": release.manifest["manifest_sha256"],
                                        "release_name": options["name"],
                                        "release_directory": str(output_path.resolve()),
                                        "source_revision": options["revision"],
                                        "original_source": row["source"],
                                        "original_source_revision": row["source_revision"],
                                        "original_license_note": row["license_note"],
                                        "source_sha256": release.manifest["source_sha256"],
                                        "group_id": row["group_id"],
                                        "group_key": row["group_key"],
                                        "source_record_id": row["external_id"],
                                    },
                                )
                                for row, item in selected
                            ]
                        )
                        dataset_ids.append(dataset.pk)
                manifest_path = release.write(output_path)
        except (OSError, ValueError) as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write(
            self.style.SUCCESS(f"Imported datasets {dataset_ids}. Frozen manifest: {manifest_path}")
        )
