"""Synthetic human-review fixtures exercise freeze guards, not research evidence."""

import io
import json
from copy import deepcopy

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from edutriage_core.datasets.release import canonical_bytes, sha256

from apps.curriculum.models import CorpusVersion
from apps.curriculum.retrieval import documents_for_corpus
from apps.research.models import Dataset
from tests.factories import AnnotationItemFactory, ChunkFactory, LessonFactory
from tests.test_reviewed_dataset_export import review_campaign  # noqa: F401

pytestmark = pytest.mark.django_db


@pytest.fixture
def campaign(review_campaign, settings, tmp_path):  # noqa: F811 - the imported pytest fixture
    settings.DATA_DIR = tmp_path
    chunk = review_campaign["chunk"]
    chunk.metadata = {
        "review_status": "unreviewed_public_curriculum",
        "qa_fields_excluded": True,
        "content_source": "upstream_textbook_support_or_fact_only",
        "evidence_text_sha256": sha256(chunk.text.encode("utf-8")),
        "normalization_manifest_sha256": "n" * 64,
    }
    chunk.save(update_fields=["metadata"])
    item = review_campaign["item"]
    snapshot = item.payload["public_review"]
    snapshot["evidence"][0]["metadata"] = deepcopy(chunk.metadata)
    snapshot["evidence"][0]["metadata_sha256"] = sha256(canonical_bytes(chunk.metadata))
    snapshot["snapshot_sha256"] = sha256(
        canonical_bytes({key: value for key, value in snapshot.items() if key != "snapshot_sha256"})
    )
    item.save(update_fields=["payload"])
    return review_campaign


def invoke(campaign, **options):
    stream = io.StringIO()
    call_command(
        "freeze_reviewed_corpus",
        task=campaign["task"].pk,
        name=options.pop("name", "New reviewed corpus"),
        stdout=stream,
        **options,
    )
    return json.loads(stream.getvalue())


def test_unreviewed_campaign_cannot_freeze(campaign, tmp_path):
    before = CorpusVersion.objects.count()
    with pytest.raises(CommandError, match="not independently adjudicated"):
        invoke(campaign)
    assert CorpusVersion.objects.count() == before
    assert not (tmp_path / "index").exists()


def test_dry_run_uses_reviews_but_never_writes(campaign, tmp_path):
    campaign["decide"]()
    before = CorpusVersion.objects.count()
    result = invoke(campaign, dry_run=True)
    assert result["dry_run"] and not result["writes_performed"]
    assert result["approved_question_count"] == result["chunk_count"] == 1
    assert CorpusVersion.objects.count() == before
    assert not (tmp_path / "index").exists()


def test_complete_corpus_keeps_every_lesson_except_the_held_out_ones(campaign):
    chunk = campaign["chunk"]
    other = ChunkFactory(lesson=LessonFactory(chapter=chunk.lesson.chapter), text="Unreviewed lesson.")
    held = ChunkFactory(lesson=LessonFactory(chapter=chunk.lesson.chapter), text="Held-out lesson.")
    source = CorpusVersion.objects.get(
        pk=campaign["task"].label_schema["review_protocol"]["corpus_version_id"]
    )
    source.held_out_lessons.add(held.lesson_id)
    campaign["decide"]()
    result = invoke(campaign)
    assert result["corpus_scope"] == "complete"
    assert result["public_corpus_policy"] == "verified-upstream"
    frozen = CorpusVersion.objects.get(pk=result["corpus_version_id"])
    assert {doc.chunk_id for doc in documents_for_corpus(frozen)} == {chunk.pk, other.pk}
    assert set(frozen.held_out_lessons.values_list("pk", flat=True)) == {held.lesson_id}


def test_complete_corpus_refuses_public_chunks_without_upstream_provenance(campaign):
    chunk = campaign["chunk"]
    ChunkFactory(
        lesson=LessonFactory(chapter=chunk.lesson.chapter),
        text="Edited public text.",
        metadata={"review_status": "unreviewed_public_curriculum", "qa_fields_excluded": True},
    )
    campaign["decide"]()
    before = CorpusVersion.objects.count()
    with pytest.raises(CommandError, match="upstream curriculum provenance"):
        invoke(campaign)
    assert CorpusVersion.objects.count() == before


def test_approved_evidence_corpus_excludes_unreviewed_lessons_and_preserves_original(campaign):
    chunk = campaign["chunk"]
    other = ChunkFactory(lesson=LessonFactory(chapter=chunk.lesson.chapter), text="Unreviewed lesson.")
    source = campaign["task"].label_schema["review_protocol"]["corpus_version_id"]
    campaign["decide"]()
    metadata_before = deepcopy(chunk.metadata)
    result = invoke(campaign, corpus_scope="approved-evidence")
    frozen = CorpusVersion.objects.get(pk=result["corpus_version_id"])
    assert frozen.pk != source and frozen.status == "ready"
    assert [doc.chunk_id for doc in documents_for_corpus(frozen)] == [chunk.pk]
    assert set(frozen.held_out_lessons.values_list("pk", flat=True)) == {other.lesson_id}
    assert CorpusVersion.objects.get(pk=source).status == "draft"
    chunk.refresh_from_db()
    assert chunk.metadata == metadata_before
    assert not Dataset.objects.exists()
    sidecar = json.loads(
        (frozen.index_path.removesuffix(".json") + ".review.json")
        and __import__("pathlib").Path(result["review_manifest_path"]).read_text()
    )
    assert sidecar["manifest_sha256"] == sha256(
        canonical_bytes({key: value for key, value in sidecar.items() if key != "manifest_sha256"})
    )


def test_empty_after_original_holdouts_is_refused(campaign):
    campaign["decide"]()
    source = CorpusVersion.objects.get(
        pk=campaign["task"].label_schema["review_protocol"]["corpus_version_id"]
    )
    source.held_out_lessons.add(campaign["chunk"].lesson_id)
    with pytest.raises(CommandError, match="preserving source hold-outs"):
        invoke(campaign)


def test_reusing_name_never_overwrites_an_existing_corpus(campaign):
    campaign["decide"]()
    CorpusVersion.objects.create(name="Name already used")
    with pytest.raises(CommandError, match="already exists"):
        invoke(campaign, name="Name already used")


def test_pending_review_needs_explicit_subset_flag(campaign):
    campaign["decide"]()
    AnnotationItemFactory(task=campaign["task"], payload=deepcopy(campaign["item"].payload))
    with pytest.raises(CommandError, match="not independently adjudicated"):
        invoke(campaign)
    result = invoke(campaign, allow_partial=True)
    assert result["source_review_manifest"]["counts"]["pending"] == 1
    assert result["source_review_manifest"]["campaign_complete"] is False


def test_failure_rolls_back_new_corpus_and_retains_diagnostic_artifact(campaign, monkeypatch, tmp_path):
    from apps.research.management.commands import freeze_reviewed_corpus

    campaign["decide"]()
    before = CorpusVersion.objects.count()

    def fail_after_write(*args, **kwargs):
        corpus_id = kwargs["corpus"]
        path = tmp_path / "index" / f"corpus_{corpus_id}.json"
        path.parent.mkdir(parents=True)
        path.write_text("retained diagnostic")
        raise CommandError("Synthetic freeze failure")

    monkeypatch.setattr(freeze_reviewed_corpus, "call_command", fail_after_write)
    with pytest.raises(CommandError, match="artifact retained"):
        invoke(campaign)
    assert CorpusVersion.objects.count() == before
    assert list((tmp_path / "index").glob("corpus_*.json"))[0].read_text() == "retained diagnostic"


def test_existing_index_for_new_id_is_preserved(campaign, monkeypatch, tmp_path):
    from apps.research.management.commands import freeze_reviewed_corpus

    campaign["decide"]()
    preserved = tmp_path / "already-exists.json"
    preserved.write_text("existing user artifact")
    monkeypatch.setattr(freeze_reviewed_corpus, "index_path_for", lambda pk: preserved)
    with pytest.raises(CommandError, match="already exists"):
        invoke(campaign)
    assert preserved.read_text() == "existing user artifact"
