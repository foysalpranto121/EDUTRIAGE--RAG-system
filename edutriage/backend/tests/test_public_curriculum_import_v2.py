"""Schema-2 bundles import with a shared open book and the S4 hold-outs."""

import pytest
from edutriage_core.datasets.normalize_public import normalize_public_sources

from apps.annotation.review_preparation import verify_imported_public_bundle
from apps.curriculum.models import CorpusVersion, Lesson
from apps.curriculum.public_import import import_public_curriculum
from apps.curriculum.retrieval import documents_for_corpus
from tests.test_public_normalization import create_sources, obqa_question, read_jsonl, tqa_lesson

pytestmark = pytest.mark.django_db

FACT = "A bee is a pollinating animal."


def make_bundle(tmp_path):
    source, bundle = tmp_path / "sources", tmp_path / "normalized"
    create_sources(
        source,
        tqa={
            "train": [tqa_lesson(f"train-{i}") for i in range(12)],
            "dev": [tqa_lesson("dev")],
            "test": [tqa_lesson("test")],
        },
        obqa={
            split: [obqa_question(split, text=FACT, question=f"Which animal pollinates ({split})?")]
            for split in ("train", "dev", "test")
        },
    )
    manifest = normalize_public_sources(source, bundle, seed=3, calibration_fraction=0, held_out_fraction=0.4)
    return bundle, manifest


def test_the_shared_open_book_links_questions_from_every_split(tmp_path):
    (bundle, _), output = make_bundle(tmp_path), tmp_path / "linked"
    import_public_curriculum(bundle, output, prefix="fixture-public-v2")
    obqa = [row for row in read_jsonl(output / "linked-questions.jsonl") if row["source"] == "OpenBookQA"]
    assert sorted(row["split"] for row in obqa) == ["dev", "test", "train"]
    assert len({row["lesson_id"] for row in obqa}) == 1


def test_held_out_lessons_are_excluded_from_retrieval(tmp_path):
    (bundle, manifest), output = make_bundle(tmp_path), tmp_path / "linked"
    assert manifest["s4_held_out_groups"]
    result = import_public_curriculum(bundle, output, prefix="fixture-public-v2-held")
    corpus = CorpusVersion.objects.get(pk=result["corpus_version_id"])
    held = set(corpus.held_out_lessons.values_list("pk", flat=True))
    assert held == set(result["held_out_lesson_ids"]) and len(held) == result["counts"]["held_out_lessons"]
    assert {doc.lesson_id for doc in documents_for_corpus(corpus)}.isdisjoint(held)
    groups = {
        lesson.chapter.title.removeprefix("TQA source group ")
        for lesson in Lesson.objects.filter(pk__in=held)
    }
    assert {f"TQA:{group}" for group in groups} == set(manifest["s4_held_out_groups"])
    s4 = [row for row in read_jsonl(output / "linked-questions.jsonl") if row["slice"] == "S4"]
    assert s4 and all(row["lesson_id"] in held for row in s4)


def test_copies_of_held_out_text_are_excluded_from_retrieval(tmp_path, monkeypatch):
    from edutriage_core.datasets import normalize_public

    from tests.test_public_normalization_v2 import copy_sources

    monkeypatch.setattr(normalize_public, "_held_out", lambda group, seed, fraction: group == "lesson:L-held")
    source, bundle, output = tmp_path / "sources", tmp_path / "normalized", tmp_path / "linked"
    copy_sources(source)
    manifest = normalize_public_sources(source, bundle, calibration_fraction=0)

    result = import_public_curriculum(bundle, output, prefix="fixture-public-v3-copies")

    corpus = CorpusVersion.objects.get(pk=result["corpus_version_id"])
    assert corpus.held_out_lessons.count() == len(manifest["s4_held_out_evidence_ids"]) == 3
    corpus_text = " ".join(doc.text for doc in documents_for_corpus(corpus))
    assert "chloroplasts" not in corpus_text  # the lesson and both of its copies are gone
    assert "Magnets attract iron" in corpus_text
    # Only the copied topic of a partly copied lesson leaves; its other topics stay.
    assert "Rivers carry sediment" in corpus_text


def test_review_preparation_accepts_the_schema_2_import(tmp_path):
    (bundle, _), output = make_bundle(tmp_path), tmp_path / "linked"
    import_public_curriculum(bundle, output, prefix="fixture-public-v2-review")
    verified = verify_imported_public_bundle(output, bundle)
    assert len(verified["records"]) == len(read_jsonl(output / "linked-questions.jsonl"))


def test_review_quotas_select_each_slice_and_split(tmp_path):
    from apps.annotation.review_preparation import prepare_dataset_review

    (bundle, _), output = make_bundle(tmp_path), tmp_path / "linked"
    import_public_curriculum(bundle, output, prefix="fixture-public-v2-quota")
    result = prepare_dataset_review(
        output, normalized_directory=bundle, dry_run=True, quotas={"S2:test": 1, "S1:train": 2, "S3:test": 5}
    )
    assert result["selected_by_stratum"] == {"S1:train": 2, "S2:test": 1}
    assert result["quota_shortfalls"] == {"S3:test": {"quota": 5, "available": 0}}
    assert result["review_protocol"]["selection_method"] == "sha256_seed_stratified_slice_split_quota_v1"


def test_an_audited_release_pool_is_fixed_and_sampled_into_the_campaign(tmp_path):
    from apps.annotation.review_preparation import prepare_dataset_review

    (bundle, _), output = make_bundle(tmp_path), tmp_path / "linked"
    import_public_curriculum(bundle, output, prefix="fixture-public-v2-pool")
    result = prepare_dataset_review(
        output,
        normalized_directory=bundle,
        dry_run=True,
        quotas={"S2:test": 1},
        pool_quotas={"S1:train": 3},
        audit={"S1": 2},
    )
    pool = result["review_protocol"]["release_pool"]
    assert result["release_pool_count"] == 3 and len(pool["record_keys"]) == 3
    assert result["audit_by_slice"] == {"S1": 2}
    assert {tuple(key) for key in pool["audit_record_keys"]} <= {tuple(key) for key in pool["record_keys"]}
    # The campaign reviews the full stratum plus the audit sample, never the rest of the pool.
    assert result["selected_count"] == 3
    assert result["selected_by_stratum"] == {"S1:train": 2, "S2:test": 1}


def test_a_pool_needs_an_audit_and_disjoint_strata(tmp_path):
    from apps.annotation.review_preparation import prepare_dataset_review

    (bundle, _), output = make_bundle(tmp_path), tmp_path / "linked"
    import_public_curriculum(bundle, output, prefix="fixture-public-v2-pool-guard")
    with pytest.raises(ValueError, match="audit size"):
        prepare_dataset_review(output, normalized_directory=bundle, dry_run=True, pool_quotas={"S1:train": 3})
    with pytest.raises(ValueError, match="not both"):
        prepare_dataset_review(
            output,
            normalized_directory=bundle,
            dry_run=True,
            quotas={"S1:train": 1},
            pool_quotas={"S1:train": 3},
            audit={"S1": 1},
        )
