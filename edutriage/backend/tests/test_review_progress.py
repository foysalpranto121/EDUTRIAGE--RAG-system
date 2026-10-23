"""Live campaign progress.  Synthetic reviews, not research data."""

from copy import deepcopy

import pytest

from apps.annotation.models import Annotation, AnnotationItem, AnnotationTask, Assignment
from apps.annotation.progress import campaign_progress
from apps.annotation.review_service import finalize_review, public_review_snapshot
from tests.factories import UserFactory
from tests.test_release_assembly import campaign, honest_labels  # noqa: F401 - the campaign fixture

pytestmark = pytest.mark.django_db


def test_an_untouched_campaign_has_everything_left_to_do(campaign):  # noqa: F811
    progress = campaign_progress(campaign["task"])
    total = campaign["task"].items.count()
    assert progress["totals"] == {
        "items": total,
        "reviews_done": 0,
        "reviews_needed": 2 * total,
        "items_with_reviews": 0,
    }
    assert progress["stages"] == {"not_started": total}
    assert progress["throughput"]["remaining_reviews"] == 2 * total
    assert {row["state"] for row in progress["audit"]} == {"not_started"}
    assert sum(row["items"] for row in progress["strata"]) == total
    assert progress["export_ready"] is False


def test_progress_follows_reviews_and_adjudication(campaign):  # noqa: F811
    task = campaign["task"]
    reviewers = [assignment.annotator for assignment in task.assignments.order_by("annotator_id")]
    first, second, *rest = list(task.items.order_by("pk"))
    actor = UserFactory(role="researcher")
    for reviewer in reviewers:
        Annotation.objects.create(item=first, annotator=reviewer, labels=honest_labels(first))
    Annotation.objects.create(item=second, annotator=reviewers[0], labels=honest_labels(second))
    progress = campaign_progress(task)
    assert progress["stages"]["awaiting_adjudication"] == 1
    assert progress["stages"]["partly_reviewed"] == 1
    assert progress["throughput"]["last_hour"] == 3
    assert {row["done"] for row in progress["reviewers"]} == {2, 1}
    finalize_review(first, actor, deepcopy(honest_labels(first)), "Synthetic adjudication.")
    progress = campaign_progress(task)
    assert progress["stages"]["approved"] == 1
    record = public_review_snapshot(first)["record"]
    stratum = next(
        row for row in progress["strata"] if row["stratum"] == f"{record['slice']}:{record['split']}"
    )
    assert stratum["approved"] == 1 and stratum["reviewed"] >= 1


def test_the_running_audit_is_judged_only_when_complete(campaign):  # noqa: F811
    campaign["review_all"]()
    progress = campaign_progress(campaign["task"])
    assert {row["state"] for row in progress["audit"]} == {"passed"}
    assert all(row["error_rate"] == 0 for row in progress["audit"])
    assert progress["export_ready"] is True and progress["blockers"] == []


def test_only_researchers_can_open_live_progress(campaign, client_for):  # noqa: F811
    url = f"/api/v1/annotation-tasks/{campaign['task'].pk}/live-progress/"
    assert client_for("annotator").get(url).status_code == 403
    response = client_for("researcher").get(url)
    assert response.status_code == 200
    assert response.json()["task"]["id"] == campaign["task"].pk


def test_far_check_progress_counts_unanimous_confirmations():
    task = AnnotationTask.objects.create(
        type="oos_verification",
        title="Far check",
        label_schema={"labels": ["Out of syllabus", "In syllabus"]},
    )
    checkers = [UserFactory(role="annotator") for _ in range(2)]
    for checker in checkers:
        Assignment.objects.create(task=task, annotator=checker)
    verdicts = [
        ("Out of syllabus", "Out of syllabus"),
        ("Out of syllabus", "In syllabus"),
        ("Out of syllabus",),
    ]
    for index, given in enumerate(verdicts):
        item = AnnotationItem.objects.create(task=task, payload={"external_id": str(index), "question": "Q?"})
        for checker, label in zip(checkers, given, strict=False):
            Annotation.objects.create(item=item, annotator=checker, labels={"label": label})
    progress = campaign_progress(task)
    assert progress["stages"] == {"confirmed": 1, "not_unanimous": 1, "partly_reviewed": 1}
    assert progress["labels"][0] == {"label": "Out of syllabus", "count": 4}
    assert progress["export_ready"] is False


def test_a_far_label_chosen_in_the_app_counts_as_out_of_syllabus(client_as):
    """The option the workspace submits is the label itself, so the release can match it."""
    task = AnnotationTask.objects.create(
        type="oos_verification",
        title="Far check",
        status="active",
        label_schema={"labels": ["Out of syllabus", "In syllabus", "Unclear"]},
    )
    item = AnnotationItem.objects.create(task=task, payload={"external_id": "0", "question": "Q?"})
    for _ in range(2):
        checker = UserFactory(role="annotator")
        Assignment.objects.create(task=task, annotator=checker)
        client = client_as(checker)
        options = client.get(f"/api/v1/annotation-tasks/{task.pk}/").json()["label_schema"]["options"]
        chosen = next(option for option in options if option["label"] == "Out of syllabus")
        response = client.post(
            f"/api/v1/annotation-items/{item.pk}/annotations/",
            {"labels": {"label": chosen["value"]}, "time_spent_ms": 900},
            format="json",
        )
        assert response.status_code == 201
    assert campaign_progress(task)["stages"] == {"confirmed": 1}
