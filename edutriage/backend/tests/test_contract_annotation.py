"""The annotation endpoints must return exactly the shapes in frontend/src/api/types.ts."""

import pytest

from apps.annotation.models import Annotation, AnnotationItem, Assignment
from tests.factories import (
    AnnotationItemFactory,
    AnnotationTaskFactory,
    AssignmentFactory,
    DatasetFactory,
    DatasetItemFactory,
    UserFactory,
)

pytestmark = pytest.mark.django_db

TASK_KEYS = {
    "id",
    "type",
    "title",
    "description",
    "guidelines",
    "label_schema",
    "blind",
    "status",
    "item_count",
    "my_done",
    "my_target",
    "created_at",
    "created_by",
    "annotators",
}

ITEM_KEYS = {"id", "task_id", "position", "payload"}

NEXT_ITEM_KEYS = {"item", "done", "total"}

AGREEMENT_KEYS = {"metric", "value", "interpretation", "overlap_items", "label_distribution"}


@pytest.fixture
def annotator():
    return UserFactory(role="annotator", display_name="Annotator One")


@pytest.fixture
def task(annotator):
    task = AnnotationTaskFactory(
        title="Premise check",
        description="Decide whether the premise holds.",
        guidelines="Read the passage first.",
        blind=True,
    )
    AssignmentFactory(task=task, annotator=annotator, target_count=4)
    return task


def test_task_shape(client_for, client_as, task, annotator):
    client = client_as(annotator)

    res = client.get(f"/api/v1/annotation-tasks/{task.id}/")

    assert res.status_code == 200
    body = res.json()
    assert set(body) == TASK_KEYS
    assert body["blind"] is True
    assert body["status"] == "active"
    assert body["item_count"] == 0
    assert body["my_done"] == 0
    assert body["my_target"] == 4
    assert body["annotators"] == [
        {"name": "Annotator One", "done": 0, "target": 4}
    ]


def test_tasks_are_a_plain_array(client_for, client_as, task, annotator):
    client = client_as(annotator)

    res = client.get("/api/v1/annotation-tasks/")

    assert res.status_code == 200
    assert isinstance(res.json(), list)
    assert set(res.json()[0]) == TASK_KEYS


def test_scope_mine_only_shows_assigned_tasks(client_for, client_as, task):
    other = UserFactory(role="annotator")

    client = client_as(other)
    assert client.get("/api/v1/annotation-tasks/?scope=mine").json() == []

    client = client_as(task.assignments.first().annotator)
    mine = client.get("/api/v1/annotation-tasks/?scope=mine").json()
    assert [row["id"] for row in mine] == [task.id]
    assert mine[0]["my_target"] == 4


def test_scope_all_is_reserved_for_researchers(client_for, client_as, task):
    annotator = UserFactory(role="annotator")
    assert client_as(annotator).get("/api/v1/annotation-tasks/?scope=all").json() == []

    researcher = client_for("researcher")
    assert len(researcher.get("/api/v1/annotation-tasks/?scope=all").json()) == 1


def test_create_task_imports_items_and_assigns_annotators(client_for):
    researcher = client_for("researcher")
    dataset = DatasetFactory()
    for index in range(4):
        DatasetItemFactory(dataset=dataset, question=f"Question {index}")
    annotator = UserFactory(role="annotator", display_name="Annotator One")
    UserFactory(role="annotator", display_name="Annotator Two")

    res = researcher.post(
        "/api/v1/annotation-tasks/",
        {
            "title": "New task",
            "type": "premise_validation",
            "description": "Check the premises.",
            "guidelines": "Read carefully.",
            "blind": True,
            "status": "active",
            "source_dataset_id": dataset.id,
            "per_annotator": 3,
        },
    )

    assert res.status_code == 201, res.json()
    body = res.json()
    assert set(body) == TASK_KEYS
    assert body["item_count"] == 3
    assert body["blind"] is True
    assert {row["name"] for row in body["annotators"]} == {"Annotator One", "Annotator Two"}
    assert all(row["target"] == 3 for row in body["annotators"])


def test_next_item_shape(client_for, client_as, task, annotator):
    item = AnnotationItemFactory(task=task, payload={"question": "Is the Moon lit?"})

    client = client_as(annotator)
    res = client.get(f"/api/v1/annotation-tasks/{task.id}/next-item/")

    assert res.status_code == 200
    body = res.json()
    assert set(body) == NEXT_ITEM_KEYS
    assert set(body["item"]) == ITEM_KEYS
    assert body["item"]["id"] == item.id
    assert body["item"]["task_id"] == task.id
    assert body["done"] == 0
    assert body["total"] == 1


def test_saving_an_annotation_returns_the_next_item(client_for, client_as, task, annotator):
    first = AnnotationItemFactory(task=task, payload={"question": "First"})
    second = AnnotationItemFactory(task=task, payload={"question": "Second"})

    client = client_as(annotator)
    res = client.post(
        f"/api/v1/annotation-items/{first.id}/annotations/",
        {"labels": {"label": "yes"}, "comment": "It holds.", "time_spent_ms": 1200},
    )

    assert res.status_code == 201
    body = res.json()
    assert set(body) == NEXT_ITEM_KEYS
    assert body["done"] == 1
    assert body["total"] == 2
    assert body["item"]["id"] == second.id
    assert Annotation.objects.filter(item=first, annotator=annotator).count() == 1


def test_an_item_cannot_be_labelled_twice(client_for, client_as, task, annotator):
    item = AnnotationItemFactory(task=task)

    client = client_as(annotator)
    body = {"labels": {"label": "yes"}, "time_spent_ms": 100}
    assert client.post(f"/api/v1/annotation-items/{item.id}/annotations/", body).status_code == 201
    assert client.post(f"/api/v1/annotation-items/{item.id}/annotations/", body).status_code == 400


def test_agreement_shape_and_value(client_for, task):
    first = UserFactory(role="annotator", display_name="Annotator One")
    second = UserFactory(role="annotator", display_name="Annotator Two")
    AssignmentFactory(task=task, annotator=first, target_count=4)
    AssignmentFactory(task=task, annotator=second, target_count=4)

    pairs = [("yes", "yes"), ("yes", "yes"), ("no", "no"), ("no", "yes")]
    for index, (label_a, label_b) in enumerate(pairs):
        item = AnnotationItemFactory(task=task)
        Annotation.objects.create(item=item, annotator=first, labels={"label": label_a})
        Annotation.objects.create(item=item, annotator=second, labels={"label": label_b})

    client = client_for("researcher")
    res = client.get(f"/api/v1/annotation-tasks/{task.id}/agreement/")

    assert res.status_code == 200
    body = res.json()
    assert set(body) == AGREEMENT_KEYS
    assert body["metric"] == "cohen_kappa"
    assert body["overlap_items"] == 4
    assert body["value"] is not None
    assert isinstance(body["interpretation"], str)
    distribution = {row["label"]: row["count"] for row in body["label_distribution"]}
    assert distribution == {"no": 3, "yes": 5}


def test_agreement_needs_two_annotators(client_for, task, annotator):
    item = AnnotationItemFactory(task=task)
    Annotation.objects.create(item=item, annotator=annotator, labels={"label": "yes"})

    client = client_for("researcher")
    res = client.get(f"/api/v1/annotation-tasks/{task.id}/agreement/")

    assert res.status_code == 200
    body = res.json()
    assert set(body) == AGREEMENT_KEYS
    assert body["value"] is None
    assert body["overlap_items"] == 0


def test_assignments_action(client_for, task):
    annotator = UserFactory(role="annotator")
    client = client_for("researcher")

    res = client.post(
        f"/api/v1/annotation-tasks/{task.id}/assignments/",
        {"annotator": annotator.id, "target_count": 7},
    )

    assert res.status_code == 201
    body = res.json()
    assert body["target_count"] == 7
    assert body["annotator"] == annotator.id
    assert Assignment.objects.filter(task=task, annotator=annotator).count() == 1


def test_blind_mode_hides_the_system_name(client_for, client_as, task, annotator):
    item = AnnotationItemFactory(task=task, payload={"question": "Q", "system_key": "mock"})

    client = client_as(annotator)
    body = client.get(f"/api/v1/annotation-tasks/{task.id}/next-item/").json()

    assert "system_key" not in body["item"]["payload"]


def test_progress_shape(client_for, task, annotator):
    item = AnnotationItemFactory(task=task)
    Annotation.objects.create(item=item, annotator=annotator, labels={"label": "yes"})

    client = client_for("researcher")
    res = client.get(f"/api/v1/annotation-tasks/{task.id}/progress/")

    assert res.status_code == 200
    row = res.json()[0]
    assert set(row) == {"annotator_id", "annotator_name", "target", "done", "pct"}
    assert row["done"] == 1
    assert row["target"] == 4
