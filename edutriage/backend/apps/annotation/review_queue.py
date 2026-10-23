"""The order reviewers meet a dataset-review campaign in, and the slices on hold.

Both live under ``label_schema["queue"]``, outside the hashed review protocol:
they change which question a reviewer sees next, never what the campaign holds
or how the release is built.  A held slice is not offered to reviewers until it
is released, so a campaign with a hold cannot complete and no release can be
built from it.
"""

from __future__ import annotations

import re

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from .models import AnnotationItem, AnnotationTask

SLICES = ("S1", "S2", "S3", "S4", "S5")
SPLITS = ("train", "calibration", "dev", "test")
_SELECTOR = re.compile(rf"^({'|'.join(SLICES)})(?::({'|'.join(SPLITS)}))?$")


def _settings(task) -> dict:
    return dict((task.label_schema or {}).get("queue") or {})


def held_slices(task) -> list[str]:
    return list(_settings(task).get("held_slices") or [])


def parse_selector(selector: str) -> tuple[str, str | None]:
    """``"S3"`` or ``"S3:test"`` -> ``("S3", None)`` or ``("S3", "test")``."""
    match = _SELECTOR.match(selector.strip())
    if not match:
        raise ValidationError(f"Use SLICE or SLICE:SPLIT (for example S3:test), not {selector!r}")
    return match.group(1), match.group(2)


def _record(item) -> dict:
    return ((item.payload or {}).get("public_review") or {}).get("record") or {}


def _matches(selector: tuple[str, str | None], record: dict) -> bool:
    slice_, split = selector
    return record.get("slice") == slice_ and (split is None or record.get("split") == split)


def without_held(queryset, task):
    """Leave out the items of held slices (dataset-review campaigns only)."""
    held = held_slices(task)
    if task.type != AnnotationTask.TaskType.DATASET_REVIEW or not held:
        return queryset
    return queryset.exclude(payload__public_review__record__slice__in=held)


def held_item_count(task) -> int:
    return task.items.count() - without_held(task.items.all(), task).count()


def update_queue(task, *, first=None, hold=(), release=()) -> dict:
    """Hold or release slices and, when ``first`` is given, reorder the queue.

    ``first`` lists selectors in the order reviewers should meet them; the
    remaining items keep their order after them, and held slices come last.
    """
    if task.type != AnnotationTask.TaskType.DATASET_REVIEW:
        raise ValidationError("Only a dataset-review campaign has a review queue")
    for slice_ in [*hold, *release]:
        if slice_ not in SLICES:
            raise ValidationError(f"Unknown slice {slice_!r}")
    settings = _settings(task)
    held = [slice_ for slice_ in settings.get("held_slices") or [] if slice_ not in release]
    held += [slice_ for slice_ in hold if slice_ not in held]
    settings["held_slices"] = sorted(held)
    if first is not None:
        settings["first"] = list(first)
    selectors = [parse_selector(selector) for selector in settings.get("first") or []]

    with transaction.atomic():
        items = list(task.items.select_for_update().order_by("display_order", "id"))

        def rank(item) -> int:
            record = _record(item)
            if record.get("slice") in held:
                return len(selectors) + 1
            return next(
                (index for index, selector in enumerate(selectors) if _matches(selector, record)),
                len(selectors),
            )

        ordered = sorted(items, key=lambda item: (rank(item), item.display_order, item.pk))
        for position, item in enumerate(ordered):
            item.display_order = position
        AnnotationItem.objects.bulk_update(ordered, ["display_order"])
        settings["updated_at"] = timezone.now().isoformat()
        task.label_schema = {**(task.label_schema or {}), "queue": settings}
        task.save(update_fields=["label_schema"])
    return queue_summary(task)


def queue_summary(task) -> dict:
    """The queue as reviewers meet it: consecutive groups of slice and split."""
    held = held_slices(task)
    groups: list[dict] = []
    for item in task.items.order_by("display_order", "id"):
        record = _record(item)
        stratum = f"{record.get('slice', '?')}:{record.get('split', '?')}"
        if groups and groups[-1]["stratum"] == stratum:
            groups[-1]["items"] += 1
        else:
            groups.append({"stratum": stratum, "items": 1, "held": record.get("slice") in held})
    return {
        "first": _settings(task).get("first") or [],
        "held_slices": held,
        "held_items": sum(group["items"] for group in groups if group["held"]),
        "groups": groups,
    }


__all__ = [
    "held_item_count",
    "held_slices",
    "parse_selector",
    "queue_summary",
    "update_queue",
    "without_held",
]
