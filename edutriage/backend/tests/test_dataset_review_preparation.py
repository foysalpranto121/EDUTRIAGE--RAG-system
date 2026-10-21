"""Public review preparation creates work, never fabricated human decisions."""

import io
import json

import pytest
from django.core.management import call_command
from edutriage_core.datasets.release import canonical_bytes, sha256

from apps.annotation.models import Annotation, AnnotationItem, AnnotationTask, Assignment
from apps.annotation.review_preparation import prepare_dataset_review
from apps.curriculum.models import Chunk
from apps.curriculum.public_import import import_public_curriculum
from apps.research.models import Dataset
from tests.factories import UserFactory
from tests.test_public_curriculum_import import make_bundle

pytestmark = pytest.mark.django_db


def fixture_bundle(tmp_path):
    normalized = make_bundle(tmp_path)
    linked = tmp_path / "linked"
    import_public_curriculum(normalized, linked, prefix="review-fixture")
    return normalized, linked


def test_draft_contains_complete_hashed_originals_and_no_annotations(tmp_path):
    normalized, linked = fixture_bundle(tmp_path)
    result = prepare_dataset_review(linked, normalized_directory=normalized)
    task = AnnotationTask.objects.get(pk=result["task_id"])
    assert task.type == "dataset_review" and task.status == "draft"
    assert task.items.count() == 9
    assert result["annotations_created"] == result["approvals_created"] == 0
    assert (
        not Annotation.objects.exists() and not Assignment.objects.exists() and not Dataset.objects.exists()
    )
    for item in task.items.all():
        snapshot = item.payload["public_review"]
        assert snapshot["record"]["metadata"]["requires_slice_review"] is True
        assert snapshot["record_sha256"] == sha256(canonical_bytes(snapshot["record"]))
        assert snapshot["snapshot_sha256"] == sha256(
            canonical_bytes({key: value for key, value in snapshot.items() if key != "snapshot_sha256"})
        )
        for evidence in snapshot["evidence"]:
            assert evidence["text_sha256"] == sha256(evidence["text"].encode())
            assert evidence["metadata_sha256"] == sha256(canonical_bytes(evidence["metadata"]))


def test_dry_run_is_repeatable_and_does_not_write(tmp_path):
    normalized, linked = fixture_bundle(tmp_path)
    first = prepare_dataset_review(linked, normalized_directory=normalized, limit=4, seed=9, dry_run=True)
    second = prepare_dataset_review(linked, normalized_directory=normalized, limit=4, seed=9, dry_run=True)
    assert first == second and first["selected_count"] == 4 and not first["writes_performed"]
    assert not AnnotationTask.objects.exists()


def test_active_requires_two_distinct_existing_reviewers(tmp_path):
    normalized, linked = fixture_bundle(tmp_path)
    users = [UserFactory(role="annotator") for _ in range(2)]
    with pytest.raises(ValueError, match="at least two"):
        prepare_dataset_review(linked, normalized_directory=normalized, activate=True)
    with pytest.raises(ValueError, match="distinct"):
        prepare_dataset_review(
            linked,
            normalized_directory=normalized,
            annotator_emails=[users[0].email, users[0].email.upper()],
            activate=True,
        )
    student = UserFactory(role="student")
    with pytest.raises(ValueError, match="active annotator"):
        prepare_dataset_review(linked, normalized_directory=normalized, annotator_emails=[student.email])
    result = prepare_dataset_review(
        linked,
        normalized_directory=normalized,
        annotator_emails=[user.email for user in users],
        activate=True,
    )
    assert AnnotationTask.objects.get(pk=result["task_id"]).status == "active"
    assert set(Assignment.objects.values_list("annotator_id", "target_count")) == {
        (user.pk, 9) for user in users
    }
    assert not Annotation.objects.exists()


def test_campaign_reuse_cannot_overwrite_existing_work(tmp_path):
    normalized, linked = fixture_bundle(tmp_path)
    prepare_dataset_review(linked, normalized_directory=normalized)
    with pytest.raises(ValueError, match="already exists"):
        prepare_dataset_review(linked, normalized_directory=normalized, title="Another title")
    assert AnnotationTask.objects.count() == 1 and AnnotationItem.objects.count() == 9


def test_changed_db_evidence_is_refused_before_task_creation(tmp_path):
    normalized, linked = fixture_bundle(tmp_path)
    chunk = Chunk.objects.first()
    chunk.text += " tampered"
    chunk.save(update_fields=["text"])
    with pytest.raises(ValueError, match="text, order or mapping changed"):
        prepare_dataset_review(linked, normalized_directory=normalized)
    assert not AnnotationTask.objects.exists()


def test_changed_import_files_are_refused(tmp_path):
    normalized, linked = fixture_bundle(tmp_path)
    with (linked / "linked-questions.jsonl").open("ab") as handle:
        handle.write(b"\n")
    with pytest.raises(ValueError, match="file checksum"):
        prepare_dataset_review(linked, normalized_directory=normalized)
    assert not AnnotationTask.objects.exists()


def test_wrong_original_normalization_is_refused(tmp_path):
    normalized, linked = fixture_bundle(tmp_path)
    manifest_path = linked / "curriculum-import-manifest.json"
    manifest = json.loads(manifest_path.read_text())
    manifest["normalization_manifest_sha256"] = "f" * 64
    manifest["manifest_sha256"] = sha256(
        canonical_bytes({key: value for key, value in manifest.items() if key != "manifest_sha256"})
    )
    manifest_path.write_bytes(canonical_bytes(manifest))
    with pytest.raises(ValueError, match="different public curriculum"):
        prepare_dataset_review(linked, normalized_directory=normalized)


def test_cli_discovery_and_dry_run(tmp_path):
    _, linked = fixture_bundle(tmp_path)
    output = io.StringIO()
    call_command("prepare_dataset_review", bundle=str(linked), dry_run=True, limit=3, stdout=output)
    result = json.loads(output.getvalue())
    assert result["selected_count"] == 3 and result["research_ready"] is False
    assert not AnnotationTask.objects.exists()
