"""Schema-2 bundles import with a shared open book and the S4 hold-outs."""

import json

import pytest
from edutriage_core.datasets.normalize_public import normalize_public_sources
from edutriage_core.datasets.release import canonical_bytes, sha256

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


def write_screening(path, linked, outcomes, **changes):
    """A screening file for a linked bundle; ``outcomes`` maps external ids to ``keep`` or a reason."""
    questions = {row["external_id"]: row for row in read_jsonl(linked / "linked-questions.jsonl")}
    value = {
        "kind": "release_pool_screening_v1",
        "model": "fixture-model",
        "created_on": "2026-12-27",
        "linked_questions_sha256": sha256((linked / "linked-questions.jsonl").read_bytes()),
        "reasons": {"choices": "Needs the answer choices.", "many": "More than one right answer."},
        "decisions": [
            {
                "source": questions[key]["source"],
                "external_id": key,
                "question": questions[key]["question"],
                "outcome": outcome,
            }
            for key, outcome in outcomes.items()
        ],
    }
    path.write_text(json.dumps({**value, **changes}), encoding="utf-8")
    return path


@pytest.fixture
def screened_pool(tmp_path):
    """Dry-run campaigns with an S1:train pool of two, and its candidates in draw order."""
    from apps.annotation.review_preparation import prepare_dataset_review

    (bundle, _), linked = make_bundle(tmp_path), tmp_path / "linked"
    import_public_curriculum(bundle, linked, prefix="fixture-public-v2-screening")

    def prepare(**options):
        return prepare_dataset_review(
            linked,
            normalized_directory=bundle,
            dry_run=True,
            quotas={"S2:test": 1},
            pool_quotas={"S1:train": 2},
            audit={"S1": 1},
            **options,
        )

    def screen(outcomes, **changes):
        return write_screening(tmp_path / "screening.json", linked, outcomes, **changes)

    drawn = sorted(
        (
            row
            for row in read_jsonl(linked / "linked-questions.jsonl")
            if (row["slice"], row["split"]) == ("S1", "train")
        ),
        key=lambda row: sha256(canonical_bytes([42, row["source"], row["external_id"]])),
    )
    return prepare, screen, [row["external_id"] for row in drawn]


def test_a_screened_pool_passes_over_removed_candidates_before_the_audit(screened_pool):
    prepare, screen, order = screened_pool
    path = screen({order[0]: "choices", order[1]: "keep", order[2]: "many", order[3]: "keep"})
    plain, result = prepare(), prepare(screening=path)
    pool = result["review_protocol"]["release_pool"]
    kept = {order[1], order[3]}
    assert {external_id for _, external_id in pool["record_keys"]} == kept
    assert {external_id for _, external_id in pool["audit_record_keys"]} <= kept
    assert result["selected_by_stratum"] == plain["selected_by_stratum"] == {"S1:train": 1, "S2:test": 1}
    assert result["quota_shortfalls"] == {}
    # The protocol says who read what, so a release and the paper can report it.
    assert pool["screening"] == {
        "kind": "release_pool_screening_v1",
        "file_sha256": sha256(path.read_bytes()),
        "model": "fixture-model",
        "created_on": "2026-12-27",
        "reasons": {"choices": "Needs the answer choices.", "many": "More than one right answer."},
        "candidates": {"S1:train": {"read": 4, "kept": 2, "removed": {"choices": 1, "many": 1}}},
    }
    assert "with_screened_audited_release_pool" in result["review_protocol"]["selection_method"]
    unscreened = plain["review_protocol"]
    assert {external_id for _, external_id in unscreened["release_pool"]["record_keys"]} == set(order[:2])
    assert "screening" not in unscreened["release_pool"] and "screened" not in unscreened["selection_method"]


def test_a_screened_stratum_reports_what_is_left_of_its_quota(screened_pool):
    prepare, screen, order = screened_pool
    path = screen({**dict.fromkeys(order, "choices"), order[-1]: "keep"})
    result = prepare(screening=path)
    assert result["quota_shortfalls"] == {"S1:train": {"quota": 2, "available": len(order), "kept": 1}}
    assert result["release_pool_by_stratum"] == {"S1:train": 1}


def test_a_screening_must_match_the_questions_it_is_used_on(screened_pool):
    prepare, screen, order = screened_pool
    kept = dict.fromkeys(order[:2], "keep")
    with pytest.raises(ValueError, match="read more S1:train candidates"):
        prepare(screening=screen({order[0]: "keep"}))
    with pytest.raises(ValueError, match="different linked bundle"):
        prepare(screening=screen(kept, linked_questions_sha256="0" * 64))
    with pytest.raises(ValueError, match="has the kind"):
        prepare(screening=screen(kept, kind="something_else"))
    with pytest.raises(ValueError, match="names its model"):
        prepare(screening=screen(kept, model=""))
    with pytest.raises(ValueError, match="unknown screening outcome 'maybe'"):
        prepare(screening=screen({**kept, order[0]: "maybe"}))
    decisions = json.loads(screen(kept).read_text(encoding="utf-8"))["decisions"]
    with pytest.raises(ValueError, match="screened twice"):
        prepare(screening=screen(kept, decisions=decisions + decisions[:1]))
    changed = [{**decisions[0], "question": "Another question?"}, *decisions[1:]]
    with pytest.raises(ValueError, match="read a different question"):
        prepare(screening=screen(kept, decisions=changed))


def test_a_screening_needs_a_release_pool(tmp_path):
    from apps.annotation.review_preparation import prepare_dataset_review

    with pytest.raises(ValueError, match="needs a release pool"):
        prepare_dataset_review(tmp_path, dry_run=True, quotas={"S1:train": 1}, screening=tmp_path / "s.json")
