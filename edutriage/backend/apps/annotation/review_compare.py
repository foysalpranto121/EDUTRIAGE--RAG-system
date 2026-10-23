"""Compare the independent reviews of each question, for the researcher's final decision.

Two dataset reviews agree when they give the same decision and, for an
approval, the same labels; each reviewer's own rationale text is never
compared, and gold answers are compared the way the S1/S2 audit compares them
(``release_assembly._same``).  For a choice task (the far out-of-syllabus
check) they agree when they chose the same label.  ``accept_agreed_reviews``
records a final decision for agreed questions in bulk: each one still goes
through ``finalize_review`` with the researcher's own rationale, so the same
independence and integrity checks apply as for a decision made one at a time.
"""

from __future__ import annotations

from collections import defaultdict

from django.core.exceptions import ValidationError

from .models import Annotation, AnnotationItem, AnnotationTask, DatasetReviewDecision
from .release_assembly import _same

REQUIRED_REVIEWERS = 2

#: Dataset-review labels that two reviewers must share to agree, in display order.
DATASET_REVIEW_FIELDS = (
    "decision",
    "slice",
    "is_answerable",
    "has_false_premise",
    "false_premise_statement",
    "gold_answer",
    "gold_option",
    "scope_max_chapter_id",
)


def compared_fields(task) -> tuple[str, ...]:
    if task.type == AnnotationTask.TaskType.DATASET_REVIEW:
        return DATASET_REVIEW_FIELDS
    return ("label",)


def field_matches(field: str, first, other) -> bool:
    if field == "label":
        return str(first or "").casefold() == str(other or "").casefold()
    return _same(field, first, other)


def compare_labels(task, reviews: list[dict]) -> tuple[str, list[str]]:
    """``(state, differing fields)``; state is ``agree``, ``disagree`` or ``waiting``."""
    if len(reviews) < REQUIRED_REVIEWERS:
        return "waiting", []
    reviews = [labels or {} for labels in reviews]
    if task.type == AnnotationTask.TaskType.DATASET_REVIEW:
        decisions = {labels.get("decision") for labels in reviews}
        if len(decisions) > 1:
            return "disagree", ["decision"]
        if decisions == {"reject"}:
            return "agree", []
    first, others = reviews[0], reviews[1:]
    differences = [
        field
        for field in compared_fields(task)
        if not all(field_matches(field, first.get(field), other.get(field)) for other in others)
    ]
    return ("disagree" if differences else "agree"), differences


def item_states(task) -> dict[int, dict]:
    """``{item_id: {state, differences, reviews}}`` for every question of the task."""
    reviews: dict[int, list[dict]] = defaultdict(list)
    for row in (
        Annotation.objects.filter(item__task=task).order_by("item_id", "pk").values("item_id", "labels")
    ):
        reviews[row["item_id"]].append(row["labels"])
    states = {}
    for item_id in task.items.values_list("pk", flat=True):
        found = reviews.get(item_id, [])
        state, differences = compare_labels(task, found)
        states[item_id] = {"state": state, "differences": differences, "reviews": len(found)}
    return states


def accept_agreed_reviews(task, actor, rationale: str, *, limit: int = 50) -> dict:
    """Record a final decision for up to ``limit`` agreed, undecided questions."""
    from .review_service import finalize_review

    if task.type != AnnotationTask.TaskType.DATASET_REVIEW:
        raise ValidationError("Only dataset-review campaigns take final decisions.")
    if task.status != AnnotationTask.Status.ACTIVE:
        raise ValidationError("Activate the review campaign before adjudication.")
    if not isinstance(rationale, str) or not rationale.strip():
        raise ValidationError("Give the rationale recorded with every accepted decision.")
    decided = set(DatasetReviewDecision.objects.filter(item__task=task).values_list("item_id", flat=True))
    agreed = [
        item_id
        for item_id, state in item_states(task).items()
        if state["state"] == "agree" and item_id not in decided
    ]
    accepted, failed = 0, []
    for item in AnnotationItem.objects.filter(pk__in=agreed).order_by("display_order", "pk")[:limit]:
        # The reviews agree on every compared label; the first review's labels become the decision.
        first = Annotation.objects.filter(item=item).order_by("pk").first()
        try:
            finalize_review(item, actor, first.labels, rationale)
        except ValidationError as exc:
            failed.append({"item_id": item.pk, "error": "; ".join(exc.messages)})
            continue
        accepted += 1
    return {"accepted": accepted, "failed": failed, "remaining": len(agreed) - accepted}


__all__ = [
    "DATASET_REVIEW_FIELDS",
    "REQUIRED_REVIEWERS",
    "accept_agreed_reviews",
    "compare_labels",
    "compared_fields",
    "field_matches",
    "item_states",
]
