"""Move one reviewer's reviews from their own copy of the database into the main one.

A reviewer who runs the app on their own laptop, from a restored copy of the
main database, labels questions there.  ``export_review_file`` collects those
labels with a fingerprint of every question (``review_workbook`` stores them in
the Excel file the reviewer sends); ``import_review_file`` checks each row
against the main database (same campaign, same question snapshot, an assigned
reviewer, labels that pass the review rules, no final decision yet) and adds
them all or nothing.  Re-importing the same reviews is a no-op; a different
label for a question already reviewed is refused, never overwritten.  The row
hash catches a damaged or hand-edited file; it is not a signature.
"""

from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone
from edutriage_core.datasets.release import canonical_bytes, sha256

from .models import Annotation, AnnotationTask, Assignment, DatasetReviewDecision

KIND = "edutriage_review_transfer_v1"
MAX_ERRORS_SHOWN = 20


def _campaign_sha256(task) -> str | None:
    return ((task.label_schema or {}).get("review_protocol") or {}).get("campaign_sha256")


def item_fingerprint(item) -> str:
    """What the reviewer saw: the hashed review snapshot, or the question itself."""
    payload = item.payload or {}
    snapshot = (payload.get("public_review") or {}).get("snapshot_sha256")
    if snapshot:
        return snapshot
    return sha256(
        canonical_bytes({"question": payload.get("question"), "external_id": payload.get("external_id")})
    )


def _rows_sha256(rows: list[dict]) -> str:
    return sha256(b"".join(canonical_bytes(row) for row in rows))


def export_review_file(task, annotator) -> tuple[dict, list[dict]]:
    """``(header, rows)`` for every review ``annotator`` gave in ``task``."""
    rows = [
        {
            "item_id": annotation.item_id,
            "item_fingerprint": item_fingerprint(annotation.item),
            "labels": annotation.labels,
            "comment": annotation.comment,
            "time_spent_ms": annotation.time_spent_ms,
            "created_at": annotation.created_at.isoformat(),
        }
        for annotation in Annotation.objects.filter(item__task=task, annotator=annotator)
        .select_related("item")
        .order_by("item_id")
    ]
    header = {
        "kind": KIND,
        "task_id": task.pk,
        "task_title": task.title,
        "task_type": task.type,
        "campaign_sha256": _campaign_sha256(task),
        "annotator_email": annotator.email,
        "annotator_name": annotator.display_name,
        "exported_at": timezone.now().isoformat(),
        "count": len(rows),
        "rows_sha256": _rows_sha256(rows),
    }
    return header, rows


def check_review_file(header, rows) -> None:
    """Refuse anything but a complete, unchanged export."""
    if not isinstance(header, dict) or header.get("kind") != KIND:
        raise ValidationError("This is not an EduTriage review export")
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        raise ValidationError("The review file's rows are damaged")
    if header.get("count") != len(rows) or header.get("rows_sha256") != _rows_sha256(rows):
        raise ValidationError("The review file was changed or cut short after export")


def review_file_name(task, annotator, extension: str = "xlsx") -> str:
    name = re.sub(r"[^a-z0-9]+", "-", annotator.email.split("@")[0].lower()).strip("-")
    stamp = timezone.localtime().strftime("%Y%m%d-%H%M")
    return f"EduTriage-task{task.pk}-reviews-{name}-{stamp}.{extension}"


def archive_review_file(task, name: str, content: bytes) -> str:
    """Keep an imported file under data/review-imports/task<N>/; returns its SHA-256."""
    digest = sha256(content)
    safe = re.sub(r"[^A-Za-z0-9._-]+", "-", Path(name or "reviews.xlsx").name).strip("-.") or "reviews.xlsx"
    archive = Path(settings.DATA_DIR) / "review-imports" / f"task{task.pk}"
    archive.mkdir(parents=True, exist_ok=True)
    (archive / f"{digest[:12]}-{safe}").write_bytes(content)
    return digest


def _choice_label(task, label) -> str | None:
    """The task's own spelling of a choice label (older exports stored it lowercased)."""
    allowed = [str(choice) for choice in (task.label_schema or {}).get("labels") or []]
    return next((choice for choice in allowed if choice.casefold() == str(label or "").casefold()), None)


def _checked_labels(task, item, labels):
    if task.type == AnnotationTask.TaskType.DATASET_REVIEW:
        from .review_service import validate_review_labels

        if DatasetReviewDecision.objects.filter(item=item).exists():
            raise ValidationError("the question already has a final decision")
        return validate_review_labels(item, labels)
    if "labels" in (task.label_schema or {}):
        label = _choice_label(task, (labels or {}).get("label"))
        if label is None:
            raise ValidationError(f"unknown label {(labels or {}).get('label')!r}")
        return {**labels, "label": label}
    return labels


def _same_labels(task, stored: dict, incoming: dict) -> bool:
    if "labels" in (task.label_schema or {}):
        return _choice_label(task, (stored or {}).get("label")) == _choice_label(
            task, (incoming or {}).get("label")
        )
    return stored == incoming


def import_review_file(task, header: dict, rows: list[dict], *, dry_run: bool = False) -> dict:
    """Check every row, then add them all in one transaction (or none)."""
    if header.get("task_id") != task.pk or header.get("task_type") != task.type:
        raise ValidationError(f"The file is for task {header.get('task_id')}, not task {task.pk}")
    if header.get("campaign_sha256") != _campaign_sha256(task):
        raise ValidationError("The file comes from a different review campaign than this task")
    if task.type == AnnotationTask.TaskType.DATASET_REVIEW and task.status != AnnotationTask.Status.ACTIVE:
        raise ValidationError("Activate the review campaign before importing reviews")
    annotator = get_user_model().objects.filter(email__iexact=header.get("annotator_email") or "").first()
    if annotator is None or not annotator.is_active:
        raise ValidationError(f"No active account for {header.get('annotator_email')!r}")
    if not Assignment.objects.filter(task=task, annotator=annotator).exists():
        raise ValidationError(f"{annotator.email} is not assigned to task {task.pk}")

    items = {item.pk: item for item in task.items.select_related("task")}
    existing = {row.item_id: row for row in Annotation.objects.filter(item__task=task, annotator=annotator)}
    errors, new, unchanged, seen = [], [], 0, set()
    for number, row in enumerate(rows, start=2):
        where = f"line {number} (item {row.get('item_id')})"
        item = items.get(row.get("item_id"))
        if item is None:
            errors.append(f"{where}: not a question of task {task.pk}")
            continue
        if item.pk in seen:
            errors.append(f"{where}: the question appears twice")
            continue
        seen.add(item.pk)
        if row.get("item_fingerprint") != item_fingerprint(item):
            errors.append(f"{where}: the question differs from the main database's copy")
            continue
        if item.pk in existing:
            if _same_labels(task, existing[item.pk].labels, row.get("labels")):
                unchanged += 1
            else:
                errors.append(f"{where}: already reviewed by {annotator.email} with different labels")
            continue
        try:
            labels = _checked_labels(task, item, row.get("labels"))
            created_at = datetime.fromisoformat(row["created_at"])
        except (ValidationError, KeyError, TypeError, ValueError) as exc:
            messages = exc.messages if isinstance(exc, ValidationError) else [str(exc)]
            errors.append(f"{where}: {'; '.join(messages)}")
            continue
        new.append((item, labels, row, created_at))
    if errors:
        shown = errors[:MAX_ERRORS_SHOWN]
        more = len(errors) - len(shown)
        raise ValidationError(shown + ([f"... and {more} more"] if more else []))

    summary = {
        "task_id": task.pk,
        "annotator": annotator.email,
        "annotator_name": annotator.display_name,
        "exported_at": header.get("exported_at"),
        "in_file": len(rows),
        "added": len(new),
        "already_present": unchanged,
        "dry_run": dry_run,
    }
    if dry_run:
        return summary
    with transaction.atomic():
        for item, labels, row, created_at in new:
            annotation = Annotation.objects.create(
                item=item,
                annotator=annotator,
                labels=labels,
                comment=row.get("comment") or "",
                time_spent_ms=int(row.get("time_spent_ms") or 0),
            )
            # Keep when the reviewer actually worked, not when the file was imported.
            Annotation.objects.filter(pk=annotation.pk).update(created_at=created_at)
    return summary


__all__ = [
    "archive_review_file",
    "check_review_file",
    "export_review_file",
    "import_review_file",
    "item_fingerprint",
    "review_file_name",
]
