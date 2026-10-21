"""Data release identity, group isolation and source-attribution regression tests."""

import io
import json

import pytest
from apps.research.models import Dataset, DatasetItem
from django.core.management import call_command
from django.core.management.base import CommandError

from edutriage_core.datasets.release import (
    canonical_bytes,
    freeze_release,
    parse_source,
    sha256,
    verify_release,
)


def record(index, **changes):
    return {
        "external_id": f"q-{index}",
        "question": f"What is the evidence for item {index}?",
        "gold_answer": "An explicitly supplied reference answer.",
        "slice": "S1",
        "group_id": f"lesson-{index // 2}",
        **changes,
    }


def frozen(rows, **changes):
    return freeze_release(
        rows,
        **{
            "name": "test-release-v1",
            "source": "local",
            "source_revision": "revision-1",
            "license_note": "Unit-test fixture only; not benchmark evidence.",
            "source_sha256": "a" * 64,
            **changes,
        },
    )


def test_grouped_splits_are_stable_under_input_reordering():
    rows = [record(index) for index in range(50)]
    first, second = frozen(rows), frozen(list(reversed(rows)))

    assert first.manifest == second.manifest
    assert first.records == second.records
    splits_by_group = {}
    for row in first.records:
        splits_by_group.setdefault(row["group_key"], set()).add(row["split"])
    assert all(len(splits) == 1 for splits in splits_by_group.values())
    assert first.manifest["source_revision"] == "revision-1"
    assert first.manifest["source_sha256"] == "a" * 64


def test_explicit_split_propagates_to_all_evidence_group_members():
    release = frozen([record(0, split="test"), record(1)])
    assert {row["split"] for row in release.records} == {"test"}


def test_explicit_group_leakage_is_rejected():
    with pytest.raises(ValueError, match="leaks across splits"):
        frozen([record(0, split="train"), record(1, split="test")])


def test_unicode_and_punctuation_duplicate_questions_are_rejected():
    with pytest.raises(ValueError, match="Duplicate normalised question"):
        frozen([record(0, question="What is WATER?"), record(2, question="  what  is water！")])


def test_original_identifiers_cannot_repeat_within_source():
    with pytest.raises(ValueError, match="Duplicate original"):
        frozen([record(0), record(2, external_id="q-0")])


@pytest.mark.parametrize("field,value", [("external_id", ""), ("group_id", ""), ("slice", "S9")])
def test_incomplete_source_records_are_rejected(field, value):
    with pytest.raises(ValueError):
        frozen([record(0, **{field: value})])


def test_mixed_sources_must_retain_their_own_revision_and_license():
    with pytest.raises(ValueError, match="Mixed-source"):
        frozen([record(0, source="SciQ")])
    release = frozen([record(0, source="SciQ", source_revision="pinned-sha", license_note="source license")])
    assert release.manifest["sources"] == [
        {"source": "SciQ", "revision": "pinned-sha", "license_note": "source license"}
    ]
    assert release.records[0]["group_key"] == "SciQ:lesson-0"


def test_frozen_files_and_manifest_verify_and_refuse_overwrite(tmp_path):
    release = frozen([record(index) for index in range(8)])
    output = tmp_path / "release"
    release.write(output)
    assert verify_release(output) == release.manifest
    with pytest.raises(FileExistsError):
        release.write(output)
    (output / "train.jsonl").write_bytes(b"tampered")
    with pytest.raises(ValueError, match="no longer matches"):
        verify_release(output)


def test_manifest_tampering_is_detected(tmp_path):
    release = frozen([record(0)])
    output = tmp_path / "release"
    release.write(output)
    manifest = {**release.manifest, "source_revision": "changed"}
    (output / "manifest.json").write_bytes(canonical_bytes(manifest))
    with pytest.raises(ValueError, match="manifest SHA-256"):
        verify_release(output)


def test_csv_metadata_and_json_options_survive_parsing():
    rows = parse_source(
        b'external_id,question,options,metadata\nq1,Q?,"[""yes"",""no""]","{""source_url"":""local""}"\n',
        "items.csv",
    )
    assert rows[0]["options"] == ["yes", "no"]
    assert rows[0]["metadata"] == {"source_url": "local"}


@pytest.mark.django_db
def test_import_command_freezes_metadata_and_rejects_cross_release_split_leakage(tmp_path, corpus):
    source = tmp_path / "source.jsonl"
    source.write_text(json.dumps(record(0, split="test")) + "\n", encoding="utf-8")
    options = {
        "file": str(source),
        "name": "fixture-v1",
        "source": "local",
        "revision": "fixture-1",
        "license_note": "Unit test fixture",
        "output_dir": str(tmp_path / "frozen"),
        "corpus": corpus.pk,
        "stdout": io.StringIO(),
    }
    call_command("import_edurel", **options, dry_run=True)
    assert not Dataset.objects.exists()
    assert not (tmp_path / "frozen").exists()
    call_command("import_edurel", **options)
    dataset = Dataset.objects.get()
    item = DatasetItem.objects.get()
    manifest = verify_release(tmp_path / "frozen")
    assert dataset.split == "test"
    assert dataset.content_sha256 == manifest["splits"]["test"]["sha256"]
    assert item.metadata["release_manifest_sha256"] == manifest["manifest_sha256"]
    assert item.metadata["source_sha256"] == sha256(source.read_bytes())
    assert item.metadata["group_key"] == "local:lesson-0"
    source.write_text(json.dumps(record(0, split="train")) + "\n", encoding="utf-8")
    options["output_dir"] = str(tmp_path / "second")
    with pytest.raises(CommandError, match="split leakage"):
        call_command("import_edurel", **options)
    assert Dataset.objects.count() == 1
