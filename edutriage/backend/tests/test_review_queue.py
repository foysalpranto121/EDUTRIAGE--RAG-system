"""Review queue order and slice holds.  Synthetic reviews, not research data."""

import io
import json

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from rest_framework.test import APIClient

from apps.annotation.models import Annotation
from apps.annotation.progress import campaign_progress
from apps.annotation.review_queue import update_queue
from apps.annotation.review_service import public_review_snapshot
from tests.test_release_assembly import campaign, honest_labels  # noqa: F401 - the campaign fixture

pytestmark = pytest.mark.django_db


def stratum(item) -> str:
    record = public_review_snapshot(item)["record"]
    return f"{record['slice']}:{record['split']}"


def next_item(client, task) -> dict:
    response = client.get(f"/api/v1/annotation-tasks/{task.pk}/next-item/")
    assert response.status_code == 200
    return response.json()


def test_the_queue_follows_the_given_order_and_holds_last(campaign):  # noqa: F811
    task = campaign["task"]
    protocol_before = json.dumps(task.label_schema["review_protocol"], sort_keys=True)
    summary = update_queue(task, first=["S2", "S1:train"], hold=["S4"])
    assert [group["stratum"] for group in summary["groups"]] == ["S2:test", "S1:train", "S4:train"]
    assert summary["held_slices"] == ["S4"] and summary["held_items"] == 2
    task.refresh_from_db()
    ordered = [stratum(item) for item in task.items.order_by("display_order", "id")]
    assert ordered == ["S2:test", "S1:train", "S1:train", "S4:train", "S4:train"]
    # The hashed campaign protocol is untouched.
    assert json.dumps(task.label_schema["review_protocol"], sort_keys=True) == protocol_before


def test_held_slices_are_never_offered_until_released(campaign):  # noqa: F811
    task = campaign["task"]
    update_queue(task, hold=["S4"])
    reviewer = task.assignments.order_by("annotator_id").first().annotator
    client = APIClient()
    client.force_authenticate(reviewer)
    seen = []
    while (body := next_item(client, task))["item"] is not None:
        item = task.items.get(pk=body["item"]["id"])
        seen.append(stratum(item))
        Annotation.objects.create(item=item, annotator=reviewer, labels=honest_labels(item))
    assert seen and not any(name.startswith("S4") for name in seen)
    assert body["held_slices"] == ["S4"] and body["held"] == 2
    progress = campaign_progress(task)
    assert progress["export_ready"] is False
    assert any("S4 on hold (2 questions)" in blocker for blocker in progress["blockers"])

    update_queue(task, release=["S4"])
    body = next_item(client, task)
    assert stratum(task.items.get(pk=body["item"]["id"])) == "S4:train"
    assert body["held"] == 0 and campaign_progress(task)["queue"]["held_items"] == 0


def test_the_command_prints_and_rejects_bad_selectors(campaign):  # noqa: F811
    task = campaign["task"]
    output = io.StringIO()
    call_command("review_queue", "--task", str(task.pk), "--first", "S2", "--hold", "S4", stdout=output)
    assert json.loads(output.getvalue())["held_items"] == 2
    with pytest.raises(CommandError, match="SLICE:SPLIT"):
        call_command("review_queue", "--task", str(task.pk), "--first", "S9:test")
    with pytest.raises(CommandError, match="Unknown slice"):
        call_command("review_queue", "--task", str(task.pk), "--hold", "S7")
    task.refresh_from_db()
    assert task.label_schema["queue"]["held_slices"] == ["S4"]
