"""Far out-of-syllabus selection over fixture rows (no network)."""

import pytest
from edutriage_core.datasets.far_oos import FAR_SUBJECTS, far_record, select_far_questions, usable_stem


@pytest.mark.parametrize(
    ("question", "usable"),
    [
        ("Who was the first president of the United States?", True),
        ("Which of the following best describes federalism?", False),
        ("This question refers to the following passage. Why?", False),
        ("What does the author argue?", False),
        ("Too short?", False),
        ("What is a sonnet", False),
    ],
)
def test_only_self_contained_questions_are_usable(question, usable):
    assert usable_stem(question) is usable


def rows():
    for subject in FAR_SUBJECTS[:3]:
        for index in range(5):
            yield {
                "subject": subject,
                "index": index,
                "question": f"What was decided at meeting number {index} in {subject.replace('_', ' ')}?",
                "choices": ["a", "b", "c", "d"],
                "answer": 1,
            }
    yield {
        "subject": "high_school_biology",
        "index": 0,
        "question": "What do cells contain?",
        "choices": [],
        "answer": 0,
    }


def test_selection_is_seeded_round_robin_and_never_takes_science():
    first = select_far_questions(rows(), count=6, seed=7)
    assert first == select_far_questions(rows(), count=6, seed=7)
    assert [row["subject"] for row in first] == sorted(FAR_SUBJECTS[:3]) * 2
    assert all(row["subject"] != "high_school_biology" for row in first)
    with pytest.raises(ValueError, match="Only 15"):
        select_far_questions(rows(), count=16)


def test_a_far_record_is_an_unanswerable_s4_test_candidate():
    row = next(rows())
    record = far_record(row, revision="abc", upstream={"path": "x/test.parquet", "sha256": "f" * 64})
    assert (record["slice"], record["split"], record["is_answerable"]) == ("S4", "test", False)
    assert record["options"] == [] and record["metadata"]["upstream_options"] == ["a", "b", "c", "d"]
    assert record["metadata"]["requires_slice_review"] is True
