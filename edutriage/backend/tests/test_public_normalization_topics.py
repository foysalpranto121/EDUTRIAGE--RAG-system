"""Schema 4 of the public normalization: whole topics held out for S4.  Fixtures, not research data."""

import pytest
from edutriage_core.datasets.normalize_public import (
    HELD_OUT_TOPICS,
    _topic_patterns,
    normalize_public_sources,
)

from apps.annotation.review_preparation import prepare_dataset_review
from apps.curriculum.models import CorpusVersion
from apps.curriculum.public_import import import_public_curriculum
from apps.curriculum.retrieval import documents_for_corpus
from tests.test_public_normalization import (
    create_sources,
    obqa_question,
    read_jsonl,
    sciq_question,
    tqa_lesson,
)
from tests.test_public_normalization_v2 import multi_topic_lesson, tqa_question, true_false

RIVERS = "Rivers carry sediment downstream to the sea and build deltas."
FUNGI = "Mushrooms are fungi that break down dead wood in a forest."


def multiple_choice(identifier, text, answer="wood"):
    return tqa_question(identifier, text, "Multiple Choice", {"a": "metal", "b": answer}, "b")


def topic_sources(source):
    lesson = multi_topic_lesson("train", "L-mixed", [RIVERS, FUNGI])
    questions = [
        multiple_choice("FUNGI-MC", "What do mushrooms break down?"),
        multiple_choice("FUNGI-CHOICES", "Which of the following do mushrooms break down?"),
        true_false("FUNGI-TF", "Mushrooms make their own food.", "b"),
        true_false("RIVER-TF", "Rivers carry sediment uphill from the sea.", "b"),
        true_false("WOOD-TF", "Dead wood in a forest never breaks down.", "b"),
        multiple_choice("RIVER-MC", "What do rivers build at the sea?", "deltas"),
    ]
    lesson["questions"]["nonDiagramQuestions"] = {question["globalID"]: question for question in questions}
    about = {
        **sciq_question("train", support="Yeast is a fungus used to bake bread."),
        "correct_answer": "yeast",
    }
    about["question"] = "Which organism makes bread rise?"
    aside = sciq_question("train", support="Bread is baked in an oven. Some bread is made with yeast.")
    aside["question"] = "Where is bread baked?"
    create_sources(
        source,
        tqa={"train": [lesson], "dev": [tqa_lesson("dev")], "test": [tqa_lesson("test")]},
        obqa={
            "train": [obqa_question("train", text="A mushroom is a decomposer", question="A mushroom can")],
            "dev": [obqa_question("dev")],
            "test": [obqa_question("test")],
        },
        sciq={"train": [about, aside], "dev": [sciq_question("dev")], "test": [sciq_question("test")]},
    )


def normalized(tmp_path):
    source, bundle = tmp_path / "source", tmp_path / "bundle"
    topic_sources(source)
    result = normalize_public_sources(source, bundle, calibration_fraction=0, held_out_topics=["fungi"])
    return result, bundle


def test_every_passage_naming_a_topic_leaves_and_its_questions_become_s4(tmp_path):
    result, bundle = normalized(tmp_path)
    evidence = {row["evidence_id"]: row for row in read_jsonl(bundle / "curriculum-evidence.jsonl")}
    held = set(result["s4_held_out_evidence_ids"])

    assert result["schema_version"] == 4 and result["s4_held_out_groups"] == []
    assert held == {
        i for i, row in evidence.items() if row["metadata"].get("s4_held_out_topics") == ["fungi"]
    }
    assert result["s4_topic_hold_out"]["held_out_evidence_by_source"] == {
        "OpenBookQA": 1,
        "SciQ": 2,
        "TQA": 1,
    }
    assert result["s4_topic_hold_out"]["remaining_passages_naming_a_held_out_topic"] == 0
    assert RIVERS in {row["text"] for i, row in evidence.items() if i not in held}

    rows = {row["external_id"]: row for row in read_jsonl(bundle / "questions.jsonl")}
    s4 = {identifier for identifier, row in rows.items() if row["slice"] == "S4"}
    assert s4 == {"FUNGI-MC", "FUNGI-TF", "train:0"}
    mc = rows["FUNGI-MC"]
    assert mc["is_answerable"] is False and mc["metadata"]["held_out_topics"] == ["fungi"]
    # The reviewer sees the held-out passage only; the whole lesson stays on record.
    assert [evidence[i]["text"] for i in mc["metadata"]["evidence_ids"]] == [FUNGI]
    assert len(mc["metadata"]["source_lesson_evidence_ids"]) == 2


def test_other_questions_that_touch_a_held_out_topic_are_quarantined(tmp_path):
    _, bundle = normalized(tmp_path)
    reasons = {
        row["external_id"]: row["quarantine_reasons"] for row in read_jsonl(bundle / "quarantine.jsonl")
    }
    assert reasons["FUNGI-CHOICES"] == ["held_out_topic_question_needs_answer_choices"]
    assert reasons["OBQA-train"] == ["held_out_topic_question_needs_answer_choices"]
    assert reasons["RIVER-MC"] == reasons["train:1"] == ["evidence_held_out_with_a_topic"]


def test_s3_keeps_only_statements_the_remaining_corpus_can_refute(tmp_path):
    _, bundle = normalized(tmp_path)
    evidence = {row["evidence_id"]: row["text"] for row in read_jsonl(bundle / "curriculum-evidence.jsonl")}
    s3 = [row for row in read_jsonl(bundle / "questions.jsonl") if row["slice"] == "S3"]
    # Not S3:FUNGI-TF (names the topic) nor S3:WOOD-TF (only the held-out passage refutes it).
    assert [row["external_id"] for row in s3] == ["S3:RIVER-TF"]
    assert [evidence[i] for i in s3[0]["metadata"]["evidence_ids"]] == [RIVERS]


@pytest.mark.django_db
def test_a_topic_bundle_imports_and_can_be_reviewed(tmp_path):
    result, bundle = normalized(tmp_path)
    output = tmp_path / "linked"
    imported = import_public_curriculum(bundle, output, prefix="fixture-public-v4")
    corpus = CorpusVersion.objects.get(pk=imported["corpus_version_id"])
    assert corpus.held_out_lessons.count() == len(result["s4_held_out_evidence_ids"]) == 4
    text = " ".join(document.text for document in documents_for_corpus(corpus))
    assert "Rivers carry sediment" in text
    assert not _topic_patterns(["fungi"])["fungi"].search(text)
    review = prepare_dataset_review(
        output, normalized_directory=bundle, dry_run=True, quotas={"S4:train": 9, "S3:train": 9}
    )
    assert review["selected_by_stratum"] == {"S3:train": 1, "S4:train": 3}


def test_topics_are_validated_and_exclude_the_lesson_share(tmp_path):
    source = tmp_path / "source"
    topic_sources(source)
    with pytest.raises(ValueError, match="distinct names"):
        normalize_public_sources(source, tmp_path / "a", held_out_topics=["fungi", "astrology"])
    with pytest.raises(ValueError, match="not both"):
        normalize_public_sources(source, tmp_path / "b", held_out_topics=["fungi"], held_out_fraction=0.1)


@pytest.mark.parametrize(
    ("topic", "matches", "ignores"),
    [
        ("nuclear_physics", "nuclear fusion powers the Sun", "the nuclear membrane surrounds the DNA"),
        ("outer_planets", "Saturn has rings", "a saturated solution holds no more salt"),
        ("magnetism", "a magnetic field", "electromagnetic waves travel through space"),
    ],
)
def test_topic_patterns_avoid_lookalike_terms(topic, matches, ignores):
    pattern = _topic_patterns(HELD_OUT_TOPICS)[topic]
    assert pattern.search(matches) and not pattern.search(ignores)
