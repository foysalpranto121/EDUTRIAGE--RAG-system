"""The online review site's files: questions out, reviews back in.  Synthetic reviews, not research data."""

import json

import pytest
from django.contrib.auth import get_user_model
from django.core.management import CommandError, call_command

from apps.annotation.models import Annotation, AnnotationTask, Assignment
from apps.annotation.review_compare import item_states
from tests.test_release_assembly import campaign, honest_labels  # noqa: F401 - the campaign fixture

pytestmark = pytest.mark.django_db


def _export(task, output):
    call_command("export_review_site", task=[f"{task.pk}=Main questions"], output_dir=str(output))
    return {path.stem: json.loads(path.read_text(encoding="utf-8")) for path in output.glob("*.json")}


def _site_file(path, task, files, *, email, name="Online Reviewer", rows=None, **changes):
    """What "Download reviews" on the site's admin page writes."""
    items = files[f"items-{task.pk}"]
    if rows is None:
        rows = [
            {
                "item_id": item.pk,
                "item_fingerprint": items[str(item.pk)]["fingerprint"],
                "labels": honest_labels(item),
                "comment": "",
                "time_spent_ms": 4000,
                "created_at": "2026-01-01T10:00:00.000Z",
                "updated_at": "2026-01-01T10:00:00.000Z",
            }
            for item in task.items.order_by("pk")
        ]
    data = {
        "kind": "edutriage_online_reviews_v1",
        "task_id": task.pk,
        "campaign_sha256": files["tasks"]["tasks"][0]["campaign_sha256"],
        "reviewer": {"name": name, "email": email},
        "total": len(rows),
        "rows": rows,
        "exported_at": "2026-01-02T10:00:00.000Z",
        **changes,
    }
    path.write_text(json.dumps(data), encoding="utf-8")
    return str(path)


def test_the_export_holds_every_question_and_no_held_out_passage(campaign, tmp_path):  # noqa: F811
    task = campaign["task"]
    files = _export(task, tmp_path / "site")
    listed = files["tasks"]["tasks"][0]
    assert listed["items"] == list(task.items.order_by("display_order", "id").values_list("pk", flat=True))
    assert listed["kind"] == "review" and listed["campaign_sha256"]
    items = files[f"items-{task.pk}"]
    outside = [item for item in items.values() if item["slice"] == "S4"]
    assert outside and all(item["evidence"] for item in items.values())
    passages = {row["text"] for row in files["corpus"]}
    assert passages and not passages & {text for item in outside for text in item["evidence"]}
    with pytest.raises(CommandError, match="never overwritten"):
        _export(task, tmp_path / "site")


def test_online_reviews_reach_the_main_database_once(campaign, tmp_path, settings):  # noqa: F811
    settings.DATA_DIR = tmp_path / "data"
    task = campaign["task"]
    Assignment.objects.filter(task=task).delete()
    files = _export(task, tmp_path / "site")
    first = _site_file(tmp_path / "a.json", task, files, email="A@example.com")
    second = _site_file(tmp_path / "b.json", task, files, email="b@example.com")

    with pytest.raises(CommandError, match="No active account"):
        call_command("import_online_reviews", file=first)
    call_command("import_online_reviews", file=first, assign=True, dry_run=True)
    assert not get_user_model().objects.filter(email="a@example.com").exists()
    assert Annotation.objects.count() == 0

    for name in (first, second, first):  # the last import repeats the first and adds nothing
        call_command("import_online_reviews", file=name, assign=True)
    assert Annotation.objects.count() == 2 * task.items.count()
    reviewer = get_user_model().objects.get(email="a@example.com")
    assert reviewer.role == "annotator" and not reviewer.has_usable_password()
    assert Annotation.objects.filter(annotator=reviewer).first().created_at.year == 2026
    assert {state["state"] for state in item_states(task).values()} == {"agree"}


def test_damaged_or_foreign_files_add_nothing(campaign, tmp_path, settings):  # noqa: F811
    settings.DATA_DIR = tmp_path / "data"
    task = campaign["task"]
    files = _export(task, tmp_path / "site")
    email = "a@example.com"
    _site_file(tmp_path / "good.json", task, files, email=email)
    good = json.loads((tmp_path / "good.json").read_text(encoding="utf-8"))["rows"]
    wrong_question = [{**good[0], "item_fingerprint": "0" * 64}, *good[1:]]
    cases = {
        "download it again": {"total": 99},
        "different review campaign": {"campaign_sha256": "0" * 64},
        "not a file from the online review site": {"kind": "other"},
        "differs from the main database": {"rows": wrong_question},
    }
    for message, changes in cases.items():
        name = _site_file(tmp_path / "bad.json", task, files, email=email, **changes)
        with pytest.raises(CommandError, match=message):
            call_command("import_online_reviews", file=name, assign=True)
    AnnotationTask.objects.filter(pk=task.pk).update(status=AnnotationTask.Status.DRAFT)
    with pytest.raises(CommandError, match="Activate the review campaign"):
        call_command("import_online_reviews", file=str(tmp_path / "good.json"), assign=True)
    assert Annotation.objects.count() == 0
    assert not get_user_model().objects.filter(email=email).exists()
