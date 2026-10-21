"""Evidence-only curriculum imports preserve source/review boundaries."""

import io
import json

import pytest
from django.core.management import call_command
from edutriage_core.datasets.normalize_public import normalize_public_sources
from edutriage_core.datasets.release import canonical_bytes, sha256

from apps.curriculum.models import Chapter, Chunk, CorpusVersion, Lesson, Subject, Textbook
from apps.curriculum.public_import import import_public_curriculum
from apps.research.models import Dataset
from tests.test_public_normalization import create_sources, read_jsonl

pytestmark = pytest.mark.django_db


def make_bundle(tmp_path):
    source, bundle = tmp_path / "sources", tmp_path / "normalized"
    create_sources(source)
    normalize_public_sources(source, bundle, calibration_fraction=0)
    return bundle


def replace_file_with_valid_hash(bundle, filename, rows):
    raw = b"".join(canonical_bytes(row) for row in rows)
    (bundle / filename).write_bytes(raw)
    manifest_path = bundle / "normalization-manifest.json"
    manifest = json.loads(manifest_path.read_text())
    manifest["files"][filename] = {"count": len(rows), "sha256": sha256(raw)}
    manifest["manifest_sha256"] = sha256(
        canonical_bytes({key: value for key, value in manifest.items() if key != "manifest_sha256"})
    )
    manifest_path.write_bytes(canonical_bytes(manifest))


def test_new_curriculum_contains_only_evidence_and_links_explicit_scope(tmp_path):
    bundle, output = make_bundle(tmp_path), tmp_path / "linked"
    result = import_public_curriculum(bundle, output, prefix="fixture-public-v1")
    assert result["research_ready"] is False
    assert Subject.objects.count() == 1
    assert Textbook.objects.count() == 3
    assert Chapter.objects.count() == Lesson.objects.count() == Chunk.objects.count() == 9
    assert not Dataset.objects.exists()
    corpus = CorpusVersion.objects.get(pk=result["corpus_version_id"])
    assert corpus.status == "draft" and corpus.textbooks.count() == 3
    assert all(book.grade_level is None for book in corpus.textbooks.all())
    for chunk in Chunk.objects.all():
        assert not any(marker in chunk.text for marker in ("GOLD_", "WRONG_", "question?"))
        assert chunk.word_count == len(chunk.text.split())
        assert chunk.metadata["qa_fields_excluded"] is True
        assert chunk.metadata["upstream_member_sha256"]
        assert chunk.metadata["review_status"] == "unreviewed_public_curriculum"
    rows = read_jsonl(output / "linked-questions.jsonl")
    for row in rows:
        lesson = Lesson.objects.select_related("chapter").get(pk=row["lesson_id"])
        assert lesson.chapter.textbook_id == row["textbook_id"]
        assert lesson.chapter.number == row["scope_max_chapter"]
        assert lesson.chapter.pk == row["metadata"]["scope_max_chapter_id"]
        assert row["metadata"]["requires_slice_review"] is True
        assert row["metadata"]["scope_not_validated"] is True
        assert row["metadata"]["normalization_manifest_sha256"] == result["normalization_manifest_sha256"]
    mapping = read_jsonl(output / "evidence-db-map.jsonl")
    assert len(mapping) == 9
    assert all(
        Chunk.objects.filter(pk__in=row["chunk_ids"]).count() == len(row["chunk_ids"]) for row in mapping
    )
    for filename, info in result["files"].items():
        assert sha256((output / filename).read_bytes()) == info["sha256"]


def test_dry_run_has_no_file_or_database_writes(tmp_path):
    bundle, output = make_bundle(tmp_path), tmp_path / "not-written"
    rendered = io.StringIO()
    call_command(
        "import_public_curriculum",
        bundle=str(bundle),
        output_dir=str(output),
        prefix="dry-public",
        dry_run=True,
        stdout=rendered,
    )
    result = json.loads(rendered.getvalue())
    assert result["writes_performed"] is False
    assert result["counts"]["questions"] == 9
    assert not Subject.objects.exists() and not CorpusVersion.objects.exists()
    assert not output.exists()


def test_existing_prefix_and_output_are_never_overwritten(tmp_path):
    bundle, output = make_bundle(tmp_path), tmp_path / "first-linked"
    import_public_curriculum(bundle, output, prefix="unique-public")
    count = Chunk.objects.count()
    marker = (output / "curriculum-import-manifest.json").read_bytes()
    with pytest.raises(ValueError, match="prefix already exists"):
        import_public_curriculum(bundle, tmp_path / "second-linked", prefix="unique-public")
    with pytest.raises(ValueError, match="cannot be overwritten"):
        import_public_curriculum(bundle, output, prefix="another-public")
    assert Chunk.objects.count() == count
    assert (output / "curriculum-import-manifest.json").read_bytes() == marker
    assert not (tmp_path / "second-linked").exists()


def test_tampered_normalized_bytes_fail_before_database_writes(tmp_path):
    bundle = make_bundle(tmp_path)
    with (bundle / "curriculum-evidence.jsonl").open("ab") as stream:
        stream.write(b"\n")
    with pytest.raises(ValueError, match="checksum mismatch"):
        import_public_curriculum(bundle, tmp_path / "linked", prefix="tampered-public")
    assert not Subject.objects.exists()


def test_gold_fields_are_rejected_even_if_file_checksums_are_recomputed(tmp_path):
    bundle = make_bundle(tmp_path)
    rows = read_jsonl(bundle / "curriculum-evidence.jsonl")
    rows[0]["gold_answer"] = "DO_NOT_INGEST"
    replace_file_with_valid_hash(bundle, "curriculum-evidence.jsonl", rows)
    with pytest.raises(ValueError, match="gold are forbidden"):
        import_public_curriculum(bundle, tmp_path / "linked", prefix="invalid-public")
    assert not Subject.objects.exists()


def test_unknown_question_evidence_is_rejected_before_writes(tmp_path):
    bundle = make_bundle(tmp_path)
    rows = read_jsonl(bundle / "questions.jsonl")
    rows[0]["metadata"]["evidence_ids"] = ["missing"]
    replace_file_with_valid_hash(bundle, "questions.jsonl", rows)
    with pytest.raises(ValueError, match="missing evidence"):
        import_public_curriculum(bundle, tmp_path / "linked", prefix="missing-public")
    assert not Subject.objects.exists()
