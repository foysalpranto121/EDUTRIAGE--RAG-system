"""Assembling a release from an audited review campaign.  Synthetic reviews, not research data."""

import json
from copy import deepcopy

import pytest
from django.core.exceptions import ValidationError
from edutriage_core.datasets.release import canonical_bytes, freeze_release, sha256

from apps.annotation.models import Annotation, AnnotationItem, AnnotationTask, Assignment
from apps.annotation.release_assembly import assemble_release, wilson_upper
from apps.annotation.review_preparation import prepare_dataset_review
from apps.annotation.review_service import finalize_review, public_review_snapshot
from apps.curriculum.public_import import import_public_curriculum
from tests.factories import UserFactory
from tests.test_public_curriculum_import_v2 import make_bundle, read_jsonl, write_screening

pytestmark = pytest.mark.django_db


def honest_labels(item, **changes):
    """The labels a careful reviewer gives when the candidate is right."""
    snapshot = public_review_snapshot(item)
    record = snapshot["record"]
    labels = {
        "decision": "approve",
        "slice": record["slice"],
        "is_answerable": record["is_answerable"],
        "has_false_premise": record["has_false_premise"],
        "false_premise_statement": record["false_premise_statement"],
        "gold_answer": record["gold_answer"],
        "gold_option": record["gold_option"],
        "scope_max_chapter_id": snapshot["original_scope"]["id"],
        "evidence_verified": True,
        "scope_verified": True,
        "rationale": "Synthetic fixture review.",
    }
    labels.update(changes)
    return labels


@pytest.fixture
def campaign(tmp_path):
    (bundle, _), linked = make_bundle(tmp_path), tmp_path / "linked"
    import_public_curriculum(bundle, linked, prefix="fixture-release-assembly")
    reviewers = [UserFactory(role="annotator") for _ in range(2)]
    result = prepare_dataset_review(
        linked,
        normalized_directory=bundle,
        quotas={"S4:train": 2},
        pool_quotas={"S1:train": 3, "S2:test": 1},
        audit={"S1": 2, "S2": 1},
        annotator_emails=[reviewer.email for reviewer in reviewers],
        activate=True,
    )
    task = AnnotationTask.objects.get(pk=result["task_id"])
    actor = UserFactory(role="researcher")

    def review_all(corrections=None):
        corrections = corrections or {}
        for item in task.items.order_by("pk"):
            key = public_review_snapshot(item)["record"]["external_id"]
            labels = honest_labels(item, **corrections.get(key, {}))
            for reviewer in reviewers:
                Annotation.objects.create(item=item, annotator=reviewer, labels=deepcopy(labels))
            finalize_review(item, actor, deepcopy(labels), "Synthetic adjudication.")

    return {"task": task, "bundle": bundle, "linked": linked, "review_all": review_all, "result": result}


def test_a_clean_audit_releases_the_whole_pool(campaign):
    campaign["review_all"]()
    records, manifest = assemble_release(campaign["task"], campaign["linked"], campaign["bundle"])
    pool = campaign["result"]["review_protocol"]["release_pool"]
    released = {(row["source"], row["external_id"]) for row in records}
    assert {tuple(key) for key in pool["record_keys"]} <= released
    assert manifest["pool_screening"] is None
    assert manifest["by_basis"] == {
        "human_reviewed_and_adjudicated_v1": 5,
        "upstream_gold_with_human_audit_v1": 1,
    }
    assert manifest["audit"]["outcomes"]["S1"] == {
        "n": 2,
        "rejected": 0,
        "corrected": 0,
        "error_rate": 0.0,
        "error_rate_upper_95_wilson": pytest.approx(wilson_upper(0, 2)),
    }
    assert all(row["metadata"]["requires_slice_review"] is False for row in records)
    # The output is a valid import_edurel input.
    raw = b"".join(canonical_bytes(row) for row in records)
    release = freeze_release(
        records,
        name="fixture",
        source="EduRel",
        source_revision="r",
        license_note="l",
        source_sha256=sha256(raw),
    )
    assert release.manifest["record_count"] == 6


def test_the_release_says_that_a_model_screened_the_pool(campaign, tmp_path):
    linked, bundle = campaign["linked"], campaign["bundle"]
    pool = campaign["result"]["review_protocol"]["release_pool"]["record_keys"]
    removed = next(external_id for source, external_id in pool if source != "OpenBookQA")
    outcomes = {
        row["external_id"]: "choices" if row["external_id"] == removed else "keep"
        for row in read_jsonl(linked / "linked-questions.jsonl")
    }
    reviewers = [UserFactory(role="annotator") for _ in range(2)]
    result = prepare_dataset_review(
        linked,
        normalized_directory=bundle,
        title="Screened",
        quotas={"S4:train": 1},
        pool_quotas={"S1:train": 3, "S2:test": 1},
        audit={"S1": 1, "S2": 1},
        annotator_emails=[reviewer.email for reviewer in reviewers],
        activate=True,
        screening=write_screening(tmp_path / "screening.json", linked, outcomes),
    )
    task, actor = AnnotationTask.objects.get(pk=result["task_id"]), UserFactory(role="researcher")
    for item in task.items.order_by("pk"):
        for reviewer in reviewers:
            Annotation.objects.create(item=item, annotator=reviewer, labels=honest_labels(item))
        finalize_review(item, actor, honest_labels(item), "Synthetic adjudication.")
    records, manifest = assemble_release(task, linked, bundle)
    assert manifest["pool_screening"] == result["review_protocol"]["release_pool"]["screening"]
    assert all(row["external_id"] != removed for row in records)
    kept = result["release_pool_count"]
    assert (
        f"a model (fixture-model) read {kept + 1} S1/S2 candidates in seeded order and removed 1;"
        in manifest["notes"][1]
    )


def test_a_failed_audit_refuses_the_pool(campaign):
    audited = campaign["result"]["review_protocol"]["release_pool"]["audit_record_keys"]
    s1 = next(external_id for source, external_id in audited if source in {"TQA", "SciQ"})
    campaign["review_all"]({s1: {"decision": "reject"}})
    with pytest.raises(ValidationError, match="Audit error rate above 10%"):
        assemble_release(campaign["task"], campaign["linked"], campaign["bundle"])
    records, manifest = assemble_release(
        campaign["task"], campaign["linked"], campaign["bundle"], max_audit_error=0.6
    )
    assert manifest["audit"]["outcomes"]["S1"]["rejected"] == 1
    assert all(row["external_id"] != s1 for row in records)


def test_only_unanimously_confirmed_far_questions_enter(campaign, tmp_path):
    campaign["review_all"]()
    far_file = tmp_path / "far.jsonl"
    candidates = [
        {
            "external_id": f"mmlu:test:{index}",
            "source": "MMLU",
            "source_revision": "fixture",
            "license_note": "MIT",
            "question": question,
            "options": [],
            "gold_answer": "",
            "gold_option": "",
            "group_id": f"far:{index}",
            "slice": "S4",
            "split": "test",
            "is_answerable": False,
            "has_false_premise": False,
            "false_premise_statement": "",
            "metadata": {"far_out_of_syllabus": True},
        }
        for index, question in enumerate(["Who wrote the Federalist Papers?", "What is a sonnet?"])
    ]
    far_file.write_text("".join(json.dumps(row) + "\n" for row in candidates), encoding="utf-8")
    far_task = AnnotationTask.objects.create(
        type="oos_verification",
        title="Far check",
        label_schema={"labels": ["Out of syllabus", "In syllabus"]},
    )
    checkers = [UserFactory(role="annotator") for _ in range(2)]
    for checker in checkers:
        Assignment.objects.create(task=far_task, annotator=checker)
    for row, verdicts in zip(
        candidates, [("Out of syllabus",) * 2, ("Out of syllabus", "In syllabus")], strict=True
    ):
        item = AnnotationItem.objects.create(
            task=far_task, payload={"external_id": row["external_id"], "question": row["question"]}
        )
        for checker, verdict in zip(checkers, verdicts, strict=True):
            Annotation.objects.create(item=item, annotator=checker, labels={"label": verdict})
    records, manifest = assemble_release(
        campaign["task"], campaign["linked"], campaign["bundle"], far_file=far_file, far_task=far_task
    )
    far = [row for row in records if row["source"] == "MMLU"]
    assert [row["external_id"] for row in far] == ["mmlu:test:0"]
    assert far[0]["textbook_id"] and far[0]["scope_max_chapter"]
    assert manifest["far_out_of_syllabus"] == {
        "checked": 2,
        "confirmed": 1,
        "not_unanimous": 1,
        "candidates_without_task_item": 0,
    }


def test_wilson_upper_bound_is_conservative():
    assert wilson_upper(0, 100) == pytest.approx(0.037, abs=0.001)
    assert wilson_upper(5, 100) > 0.05
