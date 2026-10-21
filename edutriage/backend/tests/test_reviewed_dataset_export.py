"""Tiny synthetic reviews test workflow safeguards, never human-study evidence."""

import io
import json
from copy import deepcopy

import pytest
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.core.management.base import CommandError
from edutriage_core.datasets.release import canonical_bytes, freeze_release, sha256

from apps.annotation.models import Annotation, DatasetReviewDecision
from apps.annotation.review_release import build_reviewed_records
from apps.annotation.review_service import finalize_review
from apps.curriculum.models import CorpusVersion
from tests.factories import (
    AnnotationItemFactory,
    AnnotationTaskFactory,
    AssignmentFactory,
    ChunkFactory,
    UserFactory,
)

pytestmark = pytest.mark.django_db


@pytest.fixture
def review_campaign():
    chunk = ChunkFactory()
    chapter = chunk.lesson.chapter
    corpus = CorpusVersion.objects.create(name="Synthetic review corpus")
    corpus.textbooks.add(chapter.textbook)
    task = AnnotationTaskFactory(
        type="dataset_review",
        blind=False,
        label_schema={
            "kind": "dataset_review",
            "review_protocol": {
                "version": 1,
                "required_reviewers": 2,
                "source_manifest_sha256": "a" * 64,
                "corpus_version_id": corpus.pk,
            },
        },
    )
    record = {
        "external_id": "original-question-1",
        "source": "local",
        "source_revision": "fixture-v1",
        "license_note": "Synthetic local test fixture",
        "question": "Why does the Moon shine?",
        "options": ["Sunlight", "Moonlight"],
        "gold_answer": "Moonlight",
        "gold_option": "B",
        "slice": "S5",
        "split": "test",
        "group_id": "original-evidence-group",
        "textbook_id": chapter.textbook_id,
        "scope_max_chapter": chapter.number,
        "lesson_id": chunk.lesson_id,
        "metadata": {
            "requires_slice_review": True,
            "scope_not_validated": True,
            "answerability_not_validated": True,
            "premise_not_validated": True,
            "scope_max_chapter_id": chapter.pk,
            "corpus_version_id": corpus.pk,
            "linked_evidence_lesson_ids": [chunk.lesson_id],
            "official_split": "test",
        },
    }
    snapshot = {
        "schema_version": 1,
        "record": record,
        "record_sha256": sha256(canonical_bytes(record)),
        "corpus_version_id": corpus.pk,
        "source_manifest_sha256": "a" * 64,
        "textbook": {"id": chapter.textbook_id, "title": chapter.textbook.title},
        "original_scope": {"id": chapter.pk, "number": chapter.number, "title": chapter.title},
        "evidence": [
            {
                "chunk_id": chunk.pk,
                "lesson_id": chunk.lesson_id,
                "chapter_id": chapter.pk,
                "text": chunk.text,
                "text_sha256": sha256(chunk.text.encode("utf-8")),
                "source": "synthetic test fixture",
                "metadata": chunk.metadata,
                "metadata_sha256": sha256(canonical_bytes(chunk.metadata)),
            }
        ],
    }
    snapshot["snapshot_sha256"] = sha256(canonical_bytes(snapshot))
    item = AnnotationItemFactory(
        task=task, payload={"question": record["question"], "public_review": snapshot}
    )
    reviewers = [UserFactory(role="annotator") for _ in range(2)]
    for reviewer in reviewers:
        AssignmentFactory(task=task, annotator=reviewer)
    actor = UserFactory(role="researcher")
    labels = {
        "decision": "approve",
        "slice": "S1",
        "is_answerable": True,
        "has_false_premise": False,
        "false_premise_statement": "",
        "gold_answer": "Sunlight",
        "gold_option": "A",
        "scope_max_chapter_id": chapter.pk,
        "evidence_verified": True,
        "scope_verified": True,
        "rationale": "Synthetic fixture: sunlight is explicitly supported.",
    }

    def decide(target=item, selected=None):
        selected = selected or labels
        for reviewer in reviewers:
            Annotation.objects.create(item=target, annotator=reviewer, labels=deepcopy(selected))
        return finalize_review(target, actor, deepcopy(selected), "Synthetic independent adjudication.")

    return {
        "task": task,
        "item": item,
        "chunk": chunk,
        "labels": labels,
        "decide": decide,
        "reviewers": reviewers,
        "actor": actor,
        "original_record": record,
    }


def test_unadjudicated_campaign_cannot_clear_public_review_flags(review_campaign):
    with pytest.raises(ValidationError, match="not independently adjudicated"):
        build_reviewed_records(review_campaign["task"])
    assert review_campaign["item"].payload["public_review"]["record"]["metadata"]["requires_slice_review"]


def test_approved_export_retains_source_and_records_corrections(review_campaign):
    decision = review_campaign["decide"]()
    rows, manifest = build_reviewed_records(review_campaign["task"])
    assert len(rows) == 1
    row = rows[0]
    assert (row["slice"], row["gold_answer"], row["gold_option"]) == ("S1", "Sunlight", "A")
    for key in ("external_id", "source", "source_revision", "license_note", "group_id", "split", "question"):
        assert row[key] == review_campaign["original_record"][key]
    assert row["metadata"]["requires_slice_review"] is False
    assert row["metadata"]["scope_not_validated"] is False
    assert row["metadata"]["dataset_review"]["decision_id"] == decision.pk
    assert row["metadata"]["dataset_review"]["original_labels"]["gold_answer"] == "Moonlight"
    assert len(row["metadata"]["dataset_review"]["supporting_annotations"]) == 2
    assert manifest["counts"] == {"total": 1, "approved": 1, "rejected": 0, "pending": 0}
    assert manifest["research_ready"] is False
    assert manifest["records_sha256"] == sha256(canonical_bytes(row))
    review_campaign["item"].refresh_from_db()
    assert review_campaign["item"].payload["public_review"]["record"]["gold_answer"] == "Moonlight"
    assert review_campaign["chunk"].metadata == {}
    release = freeze_release(
        rows,
        name="reviewed-fixture",
        source="local",
        source_revision="fixture-v1",
        license_note="Synthetic local fixture",
        source_sha256=manifest["records_sha256"],
    )
    assert len(release.records) == 1


def test_generic_annotation_task_cannot_be_exported_as_reviewed_data(review_campaign):
    task = review_campaign["task"]
    task.type = "premise_validation"
    with pytest.raises(ValidationError, match="prepared dataset-review task"):
        build_reviewed_records(task)


def test_partial_export_cannot_invent_an_approved_record(review_campaign):
    with pytest.raises(ValidationError, match="No independently approved"):
        build_reviewed_records(review_campaign["task"], allow_partial=True)


def test_all_rejected_campaign_is_not_a_nonempty_reviewed_dataset(review_campaign):
    review_campaign["decide"](selected={"decision": "reject", "rationale": "Synthetic ambiguous source."})
    with pytest.raises(ValidationError, match="No independently approved"):
        build_reviewed_records(review_campaign["task"])


def test_two_reviews_without_researcher_decision_are_still_pending(review_campaign):
    for reviewer in review_campaign["reviewers"]:
        Annotation.objects.create(
            item=review_campaign["item"], annotator=reviewer, labels=review_campaign["labels"]
        )
    with pytest.raises(ValidationError, match="not independently adjudicated"):
        build_reviewed_records(review_campaign["task"])


def test_partial_export_is_explicit_and_never_exports_pending(review_campaign):
    review_campaign["decide"]()
    pending = AnnotationItemFactory(
        task=review_campaign["task"], payload=deepcopy(review_campaign["item"].payload)
    )
    with pytest.raises(ValidationError, match="not independently adjudicated"):
        build_reviewed_records(review_campaign["task"])
    rows, manifest = build_reviewed_records(review_campaign["task"], allow_partial=True)
    assert len(rows) == 1 and manifest["counts"]["pending"] == 1
    assert manifest["allow_partial"] is True and manifest["campaign_complete"] is False
    assert rows[0]["metadata"]["dataset_review"]["annotation_item_id"] != pending.pk


def test_rejected_records_are_resolved_but_never_exported(review_campaign):
    review_campaign["decide"]()
    rejected = AnnotationItemFactory(
        task=review_campaign["task"], payload=deepcopy(review_campaign["item"].payload)
    )
    review_campaign["decide"](rejected, {"decision": "reject", "rationale": "Ambiguous synthetic source."})
    rows, manifest = build_reviewed_records(review_campaign["task"])
    assert len(rows) == 1 and manifest["counts"]["rejected"] == 1 and manifest["campaign_complete"]


def test_changed_live_evidence_blocks_even_a_previous_approval(review_campaign):
    review_campaign["decide"]()
    chunk = review_campaign["chunk"]
    chunk.text = "Changed evidence after human review."
    chunk.save()
    with pytest.raises(ValidationError, match="evidence text"):
        build_reviewed_records(review_campaign["task"])


def test_changed_decision_hash_and_supporting_labels_are_rejected(review_campaign):
    decision = review_campaign["decide"]()
    DatasetReviewDecision.objects.filter(pk=decision.pk).update(review_sha256="b" * 64)
    with pytest.raises(ValidationError, match="checksum"):
        build_reviewed_records(review_campaign["task"])
    DatasetReviewDecision.objects.filter(pk=decision.pk).update(review_sha256=decision.review_sha256)
    annotation = Annotation.objects.filter(item=review_campaign["item"]).first()
    annotation.labels = {"decision": "reject", "rationale": "Tampered after adjudication."}
    annotation.save()
    with pytest.raises(ValidationError, match="Supporting human labels changed"):
        build_reviewed_records(review_campaign["task"])


def test_cli_dry_run_and_new_file_only(review_campaign, tmp_path):
    review_campaign["decide"]()
    output = tmp_path / "reviewed.jsonl"
    stream = io.StringIO()
    call_command(
        "export_reviewed_dataset",
        "--task",
        str(review_campaign["task"].pk),
        "--output",
        str(output),
        "--dry-run",
        stdout=stream,
    )
    assert not output.exists()
    call_command(
        "export_reviewed_dataset",
        "--task",
        str(review_campaign["task"].pk),
        "--output",
        str(output),
        stdout=io.StringIO(),
    )
    manifest = json.loads(output.with_suffix(".jsonl.manifest.json").read_text(encoding="utf-8"))
    assert manifest["records_sha256"] == sha256(output.read_bytes())
    with pytest.raises(CommandError, match="overwrite"):
        call_command(
            "export_reviewed_dataset", "--task", str(review_campaign["task"].pk), "--output", str(output)
        )


def test_calibration_role_and_official_split_are_not_reassigned(review_campaign):
    item = review_campaign["item"]
    snapshot = item.payload["public_review"]
    snapshot["record"]["split"] = "calibration"
    snapshot["record"]["metadata"]["calibration_role"] = "gate_calibration"
    snapshot["record"]["metadata"]["official_split"] = "train"
    snapshot["record_sha256"] = sha256(canonical_bytes(snapshot["record"]))
    snapshot["snapshot_sha256"] = sha256(
        canonical_bytes({k: v for k, v in snapshot.items() if k != "snapshot_sha256"})
    )
    item.save(update_fields=["payload"])
    review_campaign["decide"]()
    rows, manifest = build_reviewed_records(review_campaign["task"])
    assert rows[0]["split"] == "calibration"
    assert rows[0]["metadata"]["calibration_role"] == "gate_calibration"
    assert rows[0]["metadata"]["official_split"] == "train"
    assert manifest["calibration_roles"] == {"gate_calibration": 1}


def test_existing_sidecar_is_not_overwritten_or_partially_exported(review_campaign, tmp_path):
    review_campaign["decide"]()
    output = tmp_path / "preserved.jsonl"
    sidecar = output.with_suffix(".jsonl.manifest.json")
    sidecar.write_text("existing user artifact", encoding="utf-8")
    with pytest.raises(CommandError, match="overwrite"):
        call_command(
            "export_reviewed_dataset", "--task", str(review_campaign["task"].pk), "--output", str(output)
        )
    assert not output.exists()
    assert sidecar.read_text(encoding="utf-8") == "existing user artifact"
