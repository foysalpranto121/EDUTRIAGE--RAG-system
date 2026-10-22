"""Download pinned MMLU test files and write the far out-of-syllabus candidates (EduRel S4).

Only the selected subjects' test files are fetched, from an immutable dataset
revision, and every file is checked against the SHA-256 the hub publishes.
With ``--create-task`` a draft out-of-syllabus verification task is created
for two people to check every candidate; nothing is approved automatically.
"""

from __future__ import annotations

import hashlib
import json
import urllib.request
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from edutriage_core.datasets.far_oos import FAR_SUBJECTS, SELECTION_METHOD, far_record, select_far_questions
from edutriage_core.datasets.release import canonical_bytes, sha256

from apps.annotation.models import AnnotationItem, AnnotationTask

REPOSITORY = "cais/mmlu"
#: The dataset commit the candidates are drawn from (MIT licence, ungated).
PINNED_REVISION = "c30699e8356da336a370243923dbaf21066bb9fe"
HUB = "https://huggingface.co"
ATTRIBUTION = "Hendrycks et al. (2021), Measuring Massive Multitask Language Understanding"
LABELS = ["Out of syllabus", "In syllabus", "Unclear"]


def _get(url: str, timeout: float = 60):
    request = urllib.request.Request(url, headers={"User-Agent": "edutriage-research/1"})
    return urllib.request.urlopen(request, timeout=timeout)  # noqa: S310 - fixed https hub URLs


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def fetch_subject_files(source_dir: Path, revision: str) -> list[dict]:
    """Download (or reuse) each subject's test parquet and verify its published hash."""
    with _get(f"{HUB}/api/datasets/{REPOSITORY}/revision/{revision}?blobs=true") as response:
        metadata = json.load(response)
    if metadata.get("sha") != revision or metadata.get("gated"):
        raise CommandError("Use a public, ungated, exact dataset revision")
    published = {row["rfilename"]: row for row in metadata.get("siblings", [])}
    members = []
    for subject in FAR_SUBJECTS:
        path = f"{subject}/test-00000-of-00001.parquet"
        expected = ((published.get(path) or {}).get("lfs") or {}).get("sha256")
        if not expected:
            raise CommandError(f"{path} has no published SHA-256 at this revision")
        target = source_dir / subject / "test.parquet"
        if not target.is_file():
            target.parent.mkdir(parents=True, exist_ok=True)
            partial = target.with_suffix(".partial")
            with _get(f"{HUB}/datasets/{REPOSITORY}/resolve/{revision}/{path}") as response:
                partial.write_bytes(response.read())
            if _file_sha256(partial) != expected:
                partial.unlink()
                raise CommandError(f"Downloaded {path} does not match its published SHA-256")
            partial.replace(target)
        if _file_sha256(target) != expected:
            raise CommandError(f"Existing {target} does not match the published SHA-256; it was kept")
        members.append({"path": path, "file": str(target.relative_to(source_dir)), "sha256": expected})
    return members


def read_rows(source_dir: Path, members: list[dict]) -> list[dict]:
    import pyarrow.parquet as parquet

    rows = []
    for member in members:
        table = parquet.read_table(source_dir / member["file"]).to_pylist()
        for index, row in enumerate(table):
            rows.append({**row, "index": index, "member": member})
    return rows


class Command(BaseCommand):
    help = "Write far out-of-syllabus EduRel S4 candidates from pinned MMLU non-science test questions."

    def add_arguments(self, parser):
        parser.add_argument(
            "--output-dir", type=Path, required=True, help="New directory; never overwritten."
        )
        parser.add_argument("--source-dir", type=Path, help="Where the pinned MMLU files are kept.")
        parser.add_argument("--revision", default=PINNED_REVISION)
        parser.add_argument("--count", type=int, default=100)
        parser.add_argument("--seed", type=int, default=42)
        parser.add_argument("--create-task", action="store_true", help="Create a draft verification task.")

    def handle(self, *args, **options):
        output = options["output_dir"]
        if output.exists():
            raise CommandError("The output directory exists; far candidates are never overwritten")
        source_dir = options["source_dir"] or Path(settings.DATA_DIR) / "datasets" / "public" / "mmlu"
        members = fetch_subject_files(source_dir, options["revision"])
        (source_dir / "source-manifest.json").write_text(
            json.dumps(
                {
                    "source": "MMLU",
                    "repository": REPOSITORY,
                    "revision": options["revision"],
                    "license": "MIT",
                    "url": f"{HUB}/datasets/{REPOSITORY}",
                    "attribution": ATTRIBUTION,
                    "members": members,
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        rows = read_rows(source_dir, members)
        try:
            selected = select_far_questions(rows, count=options["count"], seed=options["seed"])
        except ValueError as exc:
            raise CommandError(str(exc)) from exc
        records = [far_record(row, revision=options["revision"], upstream=row["member"]) for row in selected]
        output.mkdir(parents=True)
        with (output / "far-oos-candidates.jsonl").open("xb") as stream:
            for record in records:
                stream.write(canonical_bytes(record))
        manifest = {
            "schema_version": 1,
            "kind": "edurel_far_out_of_syllabus_candidates_v1",
            "repository": REPOSITORY,
            "revision": options["revision"],
            "license": "MIT",
            "subjects": list(FAR_SUBJECTS),
            "seed": options["seed"],
            "selection_method": SELECTION_METHOD,
            "count": len(records),
            "by_subject": {
                subject: sum(1 for row in selected if row["subject"] == subject) for subject in FAR_SUBJECTS
            },
            "records_sha256": sha256(b"".join(canonical_bytes(record) for record in records)),
            "status": "candidates_require_two_unanimous_human_checks",
        }
        if options["create_task"]:
            with transaction.atomic():
                task = AnnotationTask.objects.create(
                    type=AnnotationTask.TaskType.OOS_VERIFICATION,
                    title=f"EduRel far out-of-syllabus check ({len(records)}, seed {options['seed']})",
                    description="Confirm each question is outside a middle-school science syllabus.",
                    guidelines=(
                        "Each question comes from an unrelated school subject. Choose 'Out of syllabus' only "
                        "if a student's science textbook could not answer it. Choose 'In syllabus' if the "
                        "science course covers it, and 'Unclear' if you are unsure. A question enters the "
                        "benchmark only when at least two people independently choose 'Out of syllabus'."
                    ),
                    label_schema={"labels": LABELS},
                    blind=False,
                    status=AnnotationTask.Status.DRAFT,
                )
                AnnotationItem.objects.bulk_create(
                    [
                        AnnotationItem(
                            task=task,
                            display_order=index,
                            payload={
                                "external_id": record["external_id"],
                                "question": record["question"],
                                "subject": record["metadata"]["subject"],
                            },
                        )
                        for index, record in enumerate(records)
                    ]
                )
            manifest["verification_task_id"] = task.pk
        manifest["manifest_sha256"] = sha256(canonical_bytes(manifest))
        with (output / "far-oos-candidates.manifest.json").open("xb") as stream:
            stream.write(canonical_bytes(manifest))
        self.stdout.write(json.dumps(manifest, indent=2))
