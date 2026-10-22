"""Small upstream-shaped fixtures test conversion; they are not research data."""

import io
import json
from pathlib import Path

import pytest
from django.core.management import call_command
from edutriage_core.datasets.normalize_public import normalize_public_sources
from edutriage_core.datasets.release import canonical_bytes, sha256


def tqa_lesson(split, *, lesson_id=None, text=None, question=None):
    return {
        "globalID": lesson_id or f"L-{split}",
        "lessonName": f"Lesson {split}",
        "topics": {
            f"topic-{split}": {
                "globalID": f"T-{split}",
                "topicName": f"Topic {split}",
                "content": {"text": text or f"Textbook-only fact for TQA {split}."},
            }
        },
        "questions": {
            "diagramQuestions": {},
            "nonDiagramQuestions": {
                f"Q-{split}": {
                    "globalID": f"NDQ-{split}",
                    "questionType": "Multiple Choice",
                    "beingAsked": {"processedText": question or f"TQA {split} question?"},
                    "answerChoices": {
                        "a": {"processedText": "WRONG_TQA_SENTINEL"},
                        "b": {"processedText": "GOLD_TQA_SENTINEL"},
                    },
                    "correctAnswer": {"processedText": "b"},
                }
            },
        },
    }


def obqa_question(split, *, text=None, question=None):
    return {
        "id": f"OBQA-{split}",
        "question": {
            "stem": question or f"OpenBookQA {split} question?",
            "choices": [
                {"text": "WRONG_OBQA_SENTINEL", "label": "A"},
                {"text": "GOLD_OBQA_SENTINEL", "label": "B"},
            ],
        },
        "answerKey": "B",
        "fact1": text or f"Fact-only evidence from OpenBookQA {split}.",
    }


def sciq_question(split, *, support=None):
    return {
        "question": f"SciQ {split} question?",
        "distractor1": "WRONG_SCIQ_ONE",
        "distractor2": "WRONG_SCIQ_TWO",
        "distractor3": "WRONG_SCIQ_THREE",
        "correct_answer": "GOLD_SCIQ_SENTINEL",
        "support": support or f"Support-only evidence for SciQ {split}.",
    }


def create_sources(root: Path, *, tqa=None, obqa=None, sciq=None):
    fixtures = {
        "TQA": ("tqa", tqa or {split: [tqa_lesson(split)] for split in ("train", "dev", "test")}),
        "OpenBookQA": (
            "openbookqa",
            obqa or {split: [obqa_question(split)] for split in ("train", "dev", "test")},
        ),
        "SciQ": ("sciq", sciq or {split: [sciq_question(split)] for split in ("train", "dev", "test")}),
    }
    for source, (directory, records) in fixtures.items():
        folder = root / directory
        folder.mkdir(parents=True)
        members = []
        for split, rows in records.items():
            original_split = (
                "val"
                if source == "TQA" and split == "dev"
                else "valid"
                if source == "SciQ" and split == "dev"
                else split
            )
            if source == "TQA":
                original = f"tqa_train_val_test/{original_split}/tqa_v1_{original_split}.json"
                raw = json.dumps(rows).encode()
            elif source == "OpenBookQA":
                original = f"OpenBookQA/Data/Additional/{split}_complete.jsonl"
                raw = b"".join(canonical_bytes(row) for row in rows)
            else:
                original = f"SciQ/{original_split}.json"
                raw = json.dumps(rows).encode()
            filename = f"{split}.jsonl" if source == "OpenBookQA" else f"{split}.json"
            (folder / filename).write_bytes(raw)
            members.append(
                {"file": filename, "upstream_member": original, "sha256": sha256(raw), "bytes": len(raw)}
            )
        manifest = {
            "source": source,
            "license": "FIXTURE-LICENSE",
            "attribution": "Test fixture only",
            "url": f"https://example.invalid/{directory}",
            "archive_sha256": None,
            "members": members,
        }
        (folder / "source-manifest.json").write_text(json.dumps(manifest), encoding="utf-8")


def read_jsonl(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def test_normalization_preserves_gold_and_keeps_qa_out_of_curriculum(tmp_path):
    source, output = tmp_path / "source", tmp_path / "output"
    create_sources(source)
    result = normalize_public_sources(source, output, calibration_fraction=0, held_out_fraction=0)
    assert result["retained_question_count"] == 9
    assert result["quarantined_question_count"] == 0
    questions = read_jsonl(output / "questions.jsonl")
    evidence = read_jsonl(output / "curriculum-evidence.jsonl")
    assert {row["source"] for row in questions} == {"TQA", "OpenBookQA", "SciQ"}
    # Provisional slice candidates (proposal Table 3), every one still awaiting review.
    assert all(row["metadata"]["requires_slice_review"] for row in questions)
    assert {row["slice"] for row in questions if row["source"] == "OpenBookQA"} == {"S2"}
    assert {row["slice"] for row in questions if row["source"] != "OpenBookQA"} == {"S1"}
    assert all(row["is_answerable"] and not row["has_false_premise"] for row in questions)
    assert all(row["options"][ord(row["gold_option"]) - 65] == row["gold_answer"] for row in questions)
    for row in questions:
        assert row["metadata"]["official_split"] == row["split"]
        assert row["metadata"]["upstream_member_sha256"]
        assert row["license_note"] == "FIXTURE-LICENSE"
        assert row["source_revision"].startswith("selected-members-sha256:")
    serialized_evidence = (output / "curriculum-evidence.jsonl").read_text()
    for marker in ("GOLD_", "WRONG_", "question?"):
        assert marker not in serialized_evidence
    assert len(evidence) == 9
    sciq = next(row for row in questions if row["source"] == "SciQ" and row["split"] == "train")
    assert sciq["external_id"] == "train:0"
    assert sciq["metadata"]["source_id_kind"] == "upstream_file_zero_based_row_index"
    assert sciq["metadata"]["upstream_row_index"] == 0
    for filename, info in result["files"].items():
        assert sha256((output / filename).read_bytes()) == info["sha256"]


def test_deterministic_train_only_calibration_reserve(tmp_path):
    source = tmp_path / "source"
    train_lessons = [tqa_lesson(f"train-{i}") for i in range(30)]
    create_sources(
        source, tqa={"train": train_lessons, "dev": [tqa_lesson("dev")], "test": [tqa_lesson("test")]}
    )
    first, second = tmp_path / "first", tmp_path / "second"
    a = normalize_public_sources(source, first, seed=17, calibration_fraction=0.5)
    b = normalize_public_sources(source, second, seed=17, calibration_fraction=0.5)
    assert a == b
    assert (first / "questions.jsonl").read_bytes() == (second / "questions.jsonl").read_bytes()
    rows = read_jsonl(first / "questions.jsonl")
    assert any(row["split"] == "calibration" for row in rows)
    for row in rows:
        official = row["metadata"]["official_split"]
        if official in {"dev", "test"}:
            assert row["split"] == official
            assert "calibration_role" not in row["metadata"]
        if row["split"] == "calibration":
            assert official == "train"
            assert row["metadata"]["calibration_role"] in {"platt_fit", "gate_calibration"}


def test_all_duplicate_questions_are_quarantined_not_first_wins(tmp_path):
    source, output = tmp_path / "source", tmp_path / "output"
    create_sources(
        source,
        obqa={
            "train": [obqa_question("train")],
            "dev": [obqa_question("dev", question="TQA TRAIN QUESTION!")],
            "test": [obqa_question("test")],
        },
    )
    result = normalize_public_sources(source, output)
    duplicates = [
        row
        for row in read_jsonl(output / "quarantine.jsonl")
        if "duplicate_normalized_question" in row["quarantine_reasons"]
    ]
    assert len(duplicates) == 2
    assert result["quarantine_reason_counts"]["duplicate_normalized_question"] == 2


def test_official_group_conflicts_are_quarantined_without_reassignment(tmp_path):
    source, output = tmp_path / "source", tmp_path / "output"
    create_sources(
        source,
        tqa={
            "train": [tqa_lesson("train", lesson_id="same-lesson")],
            "dev": [tqa_lesson("dev")],
            "test": [tqa_lesson("test", lesson_id="same-lesson")],
        },
    )
    result = normalize_public_sources(source, output)
    conflicts = [
        row
        for row in read_jsonl(output / "quarantine.jsonl")
        if "source_group_spans_official_splits" in row["quarantine_reasons"]
    ]
    assert {row["metadata"]["official_split"] for row in conflicts} == {"train", "test"}
    assert result["source_group_split_conflict_count"] == 1


def test_shared_evidence_across_sources_and_official_splits_is_quarantined(tmp_path):
    source, output = tmp_path / "source", tmp_path / "output"
    create_sources(
        source,
        tqa={
            "train": [tqa_lesson("train", text="The shared textbook fact.")],
            "dev": [tqa_lesson("dev")],
            "test": [tqa_lesson("test")],
        },
        sciq={
            "train": [sciq_question("train")],
            "dev": [sciq_question("dev")],
            "test": [sciq_question("test", support="THE SHARED   TEXTBOOK FACT.")],
        },
    )
    result = normalize_public_sources(source, output)
    assert result["shared_evidence_split_conflict_count"] == 1
    assert result["quarantine_reason_counts"]["shared_evidence_spans_official_splits"] == 2
    # The questions leave; the textbook text stays part of the syllabus.
    texts = [row["text"] for row in read_jsonl(output / "curriculum-evidence.jsonl")]
    assert "The shared textbook fact." in texts


def test_member_hashes_and_new_output_directories_are_enforced(tmp_path):
    source, output = tmp_path / "source", tmp_path / "output"
    create_sources(source)
    normalize_public_sources(source, output)
    before = (output / "normalization-manifest.json").read_bytes()
    with pytest.raises(ValueError, match="cannot be overwritten"):
        normalize_public_sources(source, output)
    assert (output / "normalization-manifest.json").read_bytes() == before
    (source / "sciq" / "test.json").write_text("[]")
    with pytest.raises(ValueError, match="hash mismatch"):
        normalize_public_sources(source, tmp_path / "tampered")
    assert not (tmp_path / "tampered").exists()


def test_normalization_command_has_no_database_dependency(tmp_path):
    source, output = tmp_path / "source", tmp_path / "output"
    create_sources(source)
    rendered = io.StringIO()
    call_command("normalize_public_sources", source_root=str(source), output_dir=str(output), stdout=rendered)
    assert json.loads(rendered.getvalue())["retained_question_count"] == 9
