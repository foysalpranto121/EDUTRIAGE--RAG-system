"""Reviews made on a reviewer's own laptop, carried to the main database in a workbook.

Synthetic reviews, not research data.  One database plays both laptops: a
reviewer's reviews are exported, deleted, then imported the way the main
database receives them.
"""

import io
import json

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from openpyxl import load_workbook

from apps.annotation.models import (
    Annotation,
    AnnotationItem,
    AnnotationTask,
    Assignment,
    DatasetReviewDecision,
)
from apps.annotation.review_compare import item_states
from apps.annotation.review_workbook import DATA_SHEET, XLSX_CONTENT_TYPE, comparison_workbook
from tests.factories import UserFactory
from tests.test_release_assembly import campaign, honest_labels  # noqa: F401 - the campaign fixture

pytestmark = pytest.mark.django_db


def _reviewers(task):
    return [row.annotator for row in task.assignments.select_related("annotator").order_by("annotator_id")]


def _download(client_as, task, reviewer) -> bytes:
    response = client_as(reviewer).get(f"/api/v1/annotation-tasks/{task.pk}/my-reviews-file/")
    assert response.status_code == 200
    assert response["Content-Type"] == XLSX_CONTENT_TYPE
    assert response["Content-Disposition"].endswith('.xlsx"')
    return response.content


def _upload(client, task, content, *, dry_run=False, name="reviews.xlsx"):
    return client.post(
        f"/api/v1/annotation-tasks/{task.pk}/import-reviews/",
        {"file": SimpleUploadedFile(name, content), "dry_run": "true" if dry_run else "false"},
        format="multipart",
    )


def _file_errors(response) -> str:
    assert response.status_code == 400
    return " ".join(response.json()["field_errors"]["file"])


def test_a_reviewers_workbook_moves_their_reviews_to_the_main_database(
    campaign,  # noqa: F811
    client_as,
    client_for,
    settings,
):
    task = campaign["task"]
    reviewer = _reviewers(task)[0]
    for item in task.items.order_by("pk")[:3]:
        Annotation.objects.create(
            item=item, annotator=reviewer, labels=honest_labels(item), time_spent_ms=42000
        )
    worked_at = dict(Annotation.objects.filter(annotator=reviewer).values_list("item_id", "created_at"))
    content = _download(client_as, task, reviewer)
    Annotation.objects.filter(annotator=reviewer).delete()  # the main laptop has not seen them

    researcher = client_for("researcher")
    checked = _upload(researcher, task, content, dry_run=True)
    assert checked.status_code == 200, checked.json()
    assert checked.json()["added"] == 3 and checked.json()["dry_run"] is True
    assert checked.json()["file_sha256"] is None
    assert not Annotation.objects.filter(annotator=reviewer).exists()

    imported = _upload(researcher, task, content)
    assert imported.json()["added"] == 3 and imported.json()["annotator"] == reviewer.email
    rows = Annotation.objects.filter(annotator=reviewer)
    assert dict(rows.values_list("item_id", "created_at")) == worked_at
    assert set(rows.values_list("time_spent_ms", flat=True)) == {42000}
    archived = list((settings.DATA_DIR / "review-imports" / f"task{task.pk}").iterdir())
    assert [path.read_bytes() for path in archived] == [content]

    again = _upload(researcher, task, content)
    assert (again.json()["added"], again.json()["already_present"]) == (0, 3)


def test_the_readable_sheet_is_colour_coded_and_read_only(campaign, client_as):  # noqa: F811
    task = campaign["task"]
    reviewer = _reviewers(task)[0]
    first, second = task.items.order_by("pk")[:2]
    formula = '=HYPERLINK("http://example.org")'
    Annotation.objects.create(item=first, annotator=reviewer, labels=honest_labels(first, rationale=formula))
    Annotation.objects.create(
        item=second, annotator=reviewer, labels={"decision": "reject", "rationale": "Vague."}
    )
    workbook = load_workbook(io.BytesIO(_download(client_as, task, reviewer)))
    assert workbook[DATA_SHEET].sheet_state == "veryHidden"
    sheet = workbook["My reviews"]
    assert sheet.protection.sheet is True
    cells = {cell.value: cell for row in sheet.iter_rows() for cell in row if cell.value is not None}
    assert cells["Approve"].fill.start_color.rgb.endswith("C6EFCE")
    assert cells["Reject"].fill.start_color.rgb.endswith("FFC7CE")
    assert cells[formula].data_type == "s"  # shown as text, never run as a formula
    assert any("2 reviews" in str(value) and "1 approved" in str(value) for value in cells)


def test_a_changed_or_foreign_file_is_refused(campaign, client_as, client_for):  # noqa: F811
    task = campaign["task"]
    reviewer = _reviewers(task)[0]
    item = task.items.order_by("pk").first()
    Annotation.objects.create(item=item, annotator=reviewer, labels=honest_labels(item))
    content = _download(client_as, task, reviewer)
    Annotation.objects.filter(annotator=reviewer).delete()

    workbook = load_workbook(io.BytesIO(content))
    data = workbook[DATA_SHEET]
    data["A2"].value = data["A2"].value.replace('"approve"', '"reject"')
    tampered = io.BytesIO()
    workbook.save(tampered)
    researcher = client_for("researcher")
    assert "changed or cut short" in _file_errors(_upload(researcher, task, tampered.getvalue()))
    plain_csv = _upload(researcher, task, b"item_id,decision\n1,approve\n", name="reviews.csv")
    assert "not an Excel workbook" in _file_errors(plain_csv)

    other = AnnotationTask.objects.create(type="dataset_review", title="Another campaign", status="active")
    assert "not task" in _file_errors(_upload(researcher, other, content))
    assert not Annotation.objects.filter(annotator=reviewer).exists()


def test_a_different_review_already_in_the_main_database_is_never_overwritten(
    campaign,  # noqa: F811
    client_as,
    client_for,
):
    task = campaign["task"]
    reviewer = _reviewers(task)[0]
    item = task.items.order_by("pk").first()
    Annotation.objects.create(item=item, annotator=reviewer, labels=honest_labels(item))
    content = _download(client_as, task, reviewer)
    Annotation.objects.filter(annotator=reviewer).update(
        labels={"decision": "reject", "rationale": "Changed."}
    )
    response = _upload(client_for("researcher"), task, content)
    assert "different labels" in _file_errors(response)
    assert Annotation.objects.get(annotator=reviewer).labels["decision"] == "reject"


def test_only_assigned_reviewers_download_and_only_researchers_import(campaign, client_for):  # noqa: F811
    task = campaign["task"]
    stranger = client_for("annotator")
    base = f"/api/v1/annotation-tasks/{task.pk}"
    assert stranger.get(f"{base}/my-reviews-file/").status_code == 404
    assert _upload(stranger, task, b"x").status_code == 403
    assert stranger.get(f"{base}/comparison-file/").status_code == 403
    assert stranger.post(f"{base}/accept-agreed/", {"rationale": "x"}, format="json").status_code == 403
    # A researcher who is not one of the task's reviewers has no reviews to download.
    assert client_for("researcher").get(f"{base}/my-reviews-file/").status_code == 403


def _review_pair(task):
    """Item a: both approve (own rationale each); b: approve vs reject; c: one review; d: gold differs."""
    first, second = _reviewers(task)
    a, b, c, d = task.items.order_by("pk")[:4]
    for reviewer in (first, second):
        Annotation.objects.create(
            item=a, annotator=reviewer, labels=honest_labels(a, rationale=f"By {reviewer.pk}.")
        )
    Annotation.objects.create(item=b, annotator=first, labels=honest_labels(b))
    Annotation.objects.create(item=b, annotator=second, labels={"decision": "reject", "rationale": "Vague."})
    Annotation.objects.create(item=c, annotator=first, labels=honest_labels(c))
    Annotation.objects.create(item=d, annotator=first, labels=honest_labels(d))
    Annotation.objects.create(item=d, annotator=second, labels=honest_labels(d, gold_answer="Something else"))
    return a, b, c, d


def test_the_researcher_sees_where_the_reviewers_agree_and_differ(campaign, client_for):  # noqa: F811
    task = campaign["task"]
    a, b, c, d = _review_pair(task)
    states = item_states(task)
    assert states[a.pk] == {"state": "agree", "differences": [], "reviews": 2}
    assert (states[b.pk]["state"], states[b.pk]["differences"]) == ("disagree", ["decision"])
    assert (states[c.pk]["state"], states[d.pk]["differences"]) == ("waiting", ["gold_answer"])

    researcher = client_for("researcher")
    url = f"/api/v1/annotation-tasks/{task.pk}/review-status/"
    body = researcher.get(url, {"filter": "disagree"}).json()
    assert [row["id"] for row in body["results"]] == [b.pk, d.pk] and body["count"] == 2
    assert body["summary"]["agreed"] == 1 and body["summary"]["disagreed"] == 2
    agreed = researcher.get(url, {"filter": "agree"}).json()["results"]
    assert [(row["id"], row["agreement"]) for row in agreed] == [(a.pk, "agree")]
    assert researcher.get(url).json()["count"] == task.items.count()


def test_agreed_questions_are_accepted_in_bulk_and_disagreements_are_left(campaign, client_for):  # noqa: F811
    task = campaign["task"]
    a, b, _, d = _review_pair(task)
    researcher = client_for("researcher")
    url = f"/api/v1/annotation-tasks/{task.pk}/accept-agreed/"
    rationale = "Both independent reviewers gave identical labels."
    response = researcher.post(url, {"rationale": rationale}, format="json")
    assert response.status_code == 200, response.json()
    assert response.json() == {"accepted": 1, "failed": [], "remaining": 0}
    decision = DatasetReviewDecision.objects.get(item=a)
    assert decision.rationale == rationale and decision.adjudicated_by == researcher.user
    assert decision.labels["decision"] == "approve" and len(decision.supporting_annotations) == 2
    assert not DatasetReviewDecision.objects.filter(item__in=[b, d]).exists()
    assert researcher.post(url, {"rationale": rationale}, format="json").json()["accepted"] == 0
    assert researcher.post(url, {"rationale": " "}, format="json").status_code == 400


def test_the_comparison_workbook_puts_the_reviews_side_by_side(campaign, client_for):  # noqa: F811
    task = campaign["task"]
    a, b, _, d = _review_pair(task)
    first, second = _reviewers(task)
    response = client_for("researcher").get(f"/api/v1/annotation-tasks/{task.pk}/comparison-file/")
    assert response.status_code == 200 and response["Content-Type"] == XLSX_CONTENT_TYPE
    workbook = load_workbook(io.BytesIO(response.content))
    assert workbook.sheetnames == ["Summary", "Comparison"]
    sheet = workbook["Comparison"]
    values = [[cell.value for cell in row] for row in sheet.iter_rows()]
    header = next(row for row in values if row[0] == "#")
    rows = {row[1]: number for number, row in enumerate(values, start=1) if isinstance(row[1], int)}

    def cell(item, title):
        return sheet.cell(row=rows[item.pk], column=header.index(title) + 1)

    assert cell(a, "Agreement").value == "Agree"
    assert cell(b, "Labels that differ").value == "Decision"
    assert cell(b, f"{first.display_name}: Decision").value == "Approve"
    assert cell(b, f"{second.display_name}: Decision").value == "Reject"
    gold = cell(d, f"{second.display_name}: Gold answer")
    assert gold.value == "Something else" and gold.fill.start_color.rgb.endswith("FCE4D6")
    summary = {row[0]: row[1] for row in workbook["Summary"].iter_rows(values_only=True) if row[0]}
    assert summary["Both reviews in, reviewers disagree: waiting for your decision"] == 2


def test_a_far_check_workbook_round_trips(client_as, client_for):
    task = AnnotationTask.objects.create(
        type="oos_verification",
        title="Far check",
        status="active",
        label_schema={"labels": ["Out of syllabus", "In syllabus", "Unclear"]},
    )
    reviewer = UserFactory(role="annotator")
    Assignment.objects.create(task=task, annotator=reviewer)
    for order, question in enumerate(["Who wrote Hamlet?", "What is a sonnet?"]):
        item = AnnotationItem.objects.create(
            task=task, display_order=order, payload={"question": question, "external_id": f"far:{order}"}
        )
        Annotation.objects.create(item=item, annotator=reviewer, labels={"label": "Out of syllabus"})
    content = _download(client_as, task, reviewer)
    Annotation.objects.filter(annotator=reviewer).delete()
    assert _upload(client_for("researcher"), task, content).json()["added"] == 2
    assert set(Annotation.objects.values_list("labels__label", flat=True)) == {"Out of syllabus"}
    assert "Comparison" in load_workbook(io.BytesIO(comparison_workbook(task))).sheetnames


def test_the_commands_write_and_read_the_same_workbook(campaign, tmp_path):  # noqa: F811
    task = campaign["task"]
    reviewer = _reviewers(task)[0]
    item = task.items.order_by("pk").first()
    Annotation.objects.create(item=item, annotator=reviewer, labels=honest_labels(item))
    path = tmp_path / "reviews.xlsx"
    call_command(
        "export_reviews", task=task.pk, annotator=reviewer.email, output=str(path), stdout=io.StringIO()
    )
    Annotation.objects.filter(annotator=reviewer).delete()
    out = io.StringIO()
    call_command("import_reviews", task=task.pk, file=str(path), stdout=out)
    assert json.loads(out.getvalue())["added"] == 1
    assert Annotation.objects.filter(annotator=reviewer, item=item).exists()
