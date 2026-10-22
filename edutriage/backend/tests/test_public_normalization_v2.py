"""Schema 2 of the public normalization: complete syllabus, shared open book,
open-form questions, and the S3/S4 candidates.  Fixtures, not research data."""

import json

from edutriage_core.datasets.normalize_public import normalize_public_sources
from edutriage_core.datasets.release import sha256

from tests.test_public_normalization import create_sources, obqa_question, read_jsonl, tqa_lesson


def tqa_question(identifier, text, subtype, choices, correct):
    return {
        "globalID": identifier,
        "questionType": subtype,
        "questionSubType": subtype,
        "beingAsked": {"processedText": text},
        "answerChoices": {key: {"processedText": value} for key, value in choices.items()},
        "correctAnswer": {"processedText": correct},
    }


def true_false(identifier, text, correct):
    return tqa_question(identifier, text, "True or False", {"a": "true", "b": "false"}, correct)


def lesson_with(split, questions, *, lesson_id=None, text=None):
    lesson = tqa_lesson(split, lesson_id=lesson_id, text=text)
    lesson["questions"]["nonDiagramQuestions"] = {question["globalID"]: question for question in questions}
    return lesson


def three_splits(test_lesson):
    return {"train": [tqa_lesson("train")], "dev": [tqa_lesson("dev")], "test": [test_lesson]}


def test_true_false_statements_become_questions_and_false_ones_seed_s3(tmp_path):
    source, output = tmp_path / "source", tmp_path / "output"
    statements = [
        true_false("TF-true", "The Moon reflects light from the Sun.", "a"),
        true_false("TF-false", "The Moon makes its own light.", "b"),
    ]
    lesson = lesson_with("test", statements, text="The moon reflects sunlight. At night the moon is bright.")
    create_sources(source, tqa=three_splits(lesson))
    result = normalize_public_sources(source, output, calibration_fraction=0, held_out_fraction=0)
    rows = {row["external_id"]: row for row in read_jsonl(output / "questions.jsonl")}
    true_row, false_row = rows["TF-true"], rows["TF-false"]
    # Textbook usage decides the case of the first word: "the" is lower case mid-sentence.
    assert true_row["question"] == "Is it true that the Moon reflects light from the Sun?"
    assert (true_row["options"], true_row["gold_answer"], true_row["gold_option"]) == (
        ["Yes", "No"],
        "Yes",
        "A",
    )
    assert (false_row["gold_answer"], false_row["gold_option"]) == ("No", "B")
    assert false_row["metadata"]["upstream_question_text"] == "The Moon makes its own light."
    s3 = rows["S3:TF-false"]
    assert s3["question"] == "Why is it that the Moon makes its own light?"
    assert s3["slice"] == "S3" and s3["has_false_premise"] is True
    assert s3["false_premise_statement"] == "The Moon makes its own light."
    assert s3["gold_answer"] == "It is not true that the Moon makes its own light."
    assert s3["split"] == "test" and s3["group_id"] == false_row["group_id"]
    assert s3["metadata"]["derived_from_external_id"] == "TF-false"
    assert s3["metadata"]["requires_slice_review"] is True
    assert "S3:TF-true" not in rows
    assert result["open_form_template_counts"] == {"tqa_true_false_yes_no_v1": 2}


def test_proper_nouns_keep_their_capital_in_templates(tmp_path):
    source, output = tmp_path / "source", tmp_path / "output"
    lesson = lesson_with(
        "test", [true_false("TF", "Earth is flat.", "b")], text="Life exists on Earth. Earth orbits the Sun."
    )
    create_sources(source, tqa=three_splits(lesson))
    normalize_public_sources(source, output, held_out_fraction=0)
    rows = {row["external_id"]: row for row in read_jsonl(output / "questions.jsonl")}
    assert rows["S3:TF"]["question"] == "Why is it that Earth is flat?"


def test_upstream_blank_markers_are_dropped_from_templates(tmp_path):
    source, output = tmp_path / "source", tmp_path / "output"
    questions = [
        true_false("TF", "__In some lessons, rocks float.", "b"),
        tqa_question(
            "M", "__enzyme that breaks down bacteria", "Matching", {"a": "lysozyme", "b": "amylase"}, "a"
        ),
    ]
    create_sources(
        source, tqa=three_splits(lesson_with("test", questions, text="Read in class. Rocks sink."))
    )
    normalize_public_sources(source, output, held_out_fraction=0)
    rows = {row["external_id"]: row for row in read_jsonl(output / "questions.jsonl")}
    assert rows["TF"]["question"] == "Is it true that in some lessons, rocks float?"
    assert rows["M"]["question"] == 'What term means "enzyme that breaks down bacteria"?'


def test_an_unparseable_true_false_gold_is_quarantined(tmp_path):
    source, output = tmp_path / "source", tmp_path / "output"
    broken = tqa_question("TF-odd", "Rocks melt.", "True or False", {"a": "true", "b": "maybe"}, "b")
    create_sources(source, tqa=three_splits(lesson_with("test", [broken])))
    result = normalize_public_sources(source, output, held_out_fraction=0)
    assert result["quarantine_reason_counts"]["unparseable_true_false_gold"] == 1


def test_matching_definitions_become_term_questions(tmp_path):
    source, output = tmp_path / "source", tmp_path / "output"
    matching = tqa_question(
        "M-1",
        "factor that is held constant in an experiment",
        "Matching",
        {"a": "control", "b": "theory"},
        "a",
    )
    create_sources(source, tqa=three_splits(lesson_with("test", [matching])))
    normalize_public_sources(source, output, held_out_fraction=0)
    row = next(row for row in read_jsonl(output / "questions.jsonl") if row["external_id"] == "M-1")
    assert row["question"] == 'What term means "factor that is held constant in an experiment"?'
    assert row["gold_answer"] == "control"
    assert row["metadata"]["open_form_template"] == "tqa_matching_definition_v1"


def test_the_open_book_is_shared_by_all_official_splits(tmp_path):
    source, output = tmp_path / "source", tmp_path / "output"
    fact = "A bee is a pollinating animal."
    create_sources(
        source,
        obqa={
            split: [obqa_question(split, text=fact, question=f"Which animal pollinates ({split})?")]
            for split in ("train", "dev", "test")
        },
    )
    result = normalize_public_sources(source, output, calibration_fraction=0, held_out_fraction=0)
    obqa = [row for row in read_jsonl(output / "questions.jsonl") if row["source"] == "OpenBookQA"]
    assert sorted(row["split"] for row in obqa) == ["dev", "test", "train"]
    assert len({row["group_id"] for row in obqa}) == 3
    assert {row["metadata"]["book_fact_group"] for row in obqa} == {f"evidence:{sha256(fact.encode())}"}
    book = [row for row in read_jsonl(output / "curriculum-evidence.jsonl") if row["source"] == "OpenBookQA"]
    assert len(book) == 1 and book[0]["official_split"] == "shared_corpus"
    assert result["shared_corpus_sources"] == ["OpenBookQA"]
    assert result["quarantined_question_count"] == 0


def test_the_whole_open_book_is_curriculum(tmp_path):
    source, output = tmp_path / "source", tmp_path / "output"
    create_sources(source)
    folder = source / "openbookqa"
    raw = b'"A bee is a pollinating animal"\n"Fact-only evidence from OpenBookQA train."\n'
    (folder / "openbook.txt").write_bytes(raw)
    manifest = json.loads((folder / "source-manifest.json").read_text())
    manifest["members"].append(
        {
            "file": "openbook.txt",
            "upstream_member": "OpenBookQA/Data/Main/openbook.txt",
            "sha256": sha256(raw),
        }
    )
    (folder / "source-manifest.json").write_text(json.dumps(manifest))
    result = normalize_public_sources(source, output, held_out_fraction=0)
    texts = [
        row["text"]
        for row in read_jsonl(output / "curriculum-evidence.jsonl")
        if row["source"] == "OpenBookQA"
    ]
    # The unused book fact is there, and a question's own fact is not duplicated.
    assert "A bee is a pollinating animal" in texts
    assert texts.count("Fact-only evidence from OpenBookQA train.") == 1
    assert result["shared_corpus_book_members"] == {"OpenBookQA": "OpenBookQA/Data/Main/openbook.txt"}


def test_a_lesson_without_usable_questions_stays_in_the_syllabus(tmp_path):
    source, output = tmp_path / "source", tmp_path / "output"
    diagram_only = tqa_lesson("extra", lesson_id="L-diagram", text="Only diagram questions here.")
    diagram_only["questions"] = {"diagramQuestions": {"D": {"globalID": "DQ", "beingAsked": "Look?"}}}
    create_sources(
        source,
        tqa={
            "train": [tqa_lesson("train"), diagram_only],
            "dev": [tqa_lesson("dev")],
            "test": [tqa_lesson("test")],
        },
    )
    normalize_public_sources(source, output, held_out_fraction=0)
    texts = [row["text"] for row in read_jsonl(output / "curriculum-evidence.jsonl")]
    assert "Only diagram questions here." in texts


HELD_TEXT = (
    "Chlorophyll in the chloroplasts of a leaf absorbs light energy that the plant uses for photosynthesis. "
    "The plant turns carbon dioxide and water into glucose and releases oxygen as a waste product."
)


def own_question(lesson, identifier):
    """Give a fixture lesson a question of its own, so it is not quarantined as a duplicate."""
    question = next(iter(lesson["questions"]["nonDiagramQuestions"].values()))
    question["globalID"] = identifier
    question["beingAsked"] = {"processedText": f"What does lesson {identifier} teach?"}
    lesson["questions"]["nonDiagramQuestions"] = {identifier: question}
    return lesson


def multi_topic_lesson(split, lesson_id, texts):
    lesson = own_question(tqa_lesson(split, lesson_id=lesson_id), f"NDQ-{lesson_id}")
    lesson["topics"] = {
        f"topic-{index}": {
            "globalID": f"T-{lesson_id}-{index}",
            "topicName": f"Topic {index}",
            "content": {"text": text},
        }
        for index, text in enumerate(texts)
    }
    return lesson


def copy_sources(source):
    from tests.test_public_normalization import sciq_question

    copied_sentence = HELD_TEXT.split(". ")[0] + "."
    lessons = [
        own_question(tqa_lesson("train", lesson_id="L-held", text=HELD_TEXT), "NDQ-L-held"),
        multi_topic_lesson(
            "train",
            "L-partly",
            [copied_sentence, "Rivers carry sediment downstream to the sea.", "Wind erodes dry, loose soil."],
        ),
        own_question(
            tqa_lesson("train", lesson_id="L-free", text="Magnets attract iron but not copper or aluminium."),
            "NDQ-L-free",
        ),
    ]
    sciq = {
        "train": [
            sciq_question("train", support=f"In short: {copied_sentence} That is why leaves are green.")
        ],
        "dev": [sciq_question("dev")],
        "test": [sciq_question("test")],
    }
    create_sources(
        source, tqa={"train": lessons, "dev": [tqa_lesson("dev")], "test": [tqa_lesson("test")]}, sciq=sciq
    )


def test_copies_of_a_held_out_lesson_are_held_out_with_it(tmp_path, monkeypatch):
    from edutriage_core.datasets import normalize_public

    monkeypatch.setattr(normalize_public, "_held_out", lambda group, seed, fraction: group == "lesson:L-held")
    source, output = tmp_path / "source", tmp_path / "output"
    copy_sources(source)

    result = normalize_public_sources(source, output, calibration_fraction=0)

    assert result["schema_version"] == 3
    assert result["s4_held_out_groups"] == ["TQA:lesson:L-held"]
    evidence = {row["evidence_id"]: row for row in read_jsonl(output / "curriculum-evidence.jsonl")}
    copies = {
        (row["source"], row["group_id"]): row["metadata"]["s4_held_out_copy"]
        for row in evidence.values()
        if "s4_held_out_copy" in row["metadata"]
    }
    sciq_group = next(group for source_, group in copies if source_ == "SciQ")
    assert copies == {
        ("TQA", "lesson:L-partly"): "shares_a_sentence_with_held_out_text",
        # "In short: ..." changes the sentence, but its shingles still give the copy away.
        ("SciQ", sciq_group): "shares_shingles_with_held_out_text",
    }
    copied_ids = {key for key, row in evidence.items() if "s4_held_out_copy" in row["metadata"]}
    assert copied_ids <= set(result["s4_held_out_evidence_ids"])
    assert result["s4_copy_hold_out"]["copied_evidence_count"] == len(copies)
    rows = read_jsonl(output / "questions.jsonl")
    sciq_copy = next(row for row in rows if row["source"] == "SciQ" and row["split"] == "train")
    assert sciq_copy["slice"] == "S4" and sciq_copy["is_answerable"] is False
    assert sciq_copy["metadata"]["slice_candidate_rule"] == "question_whose_evidence_copies_a_held_out_lesson"
    # One topic in three copied: the answer may be gone, so the lesson's question is quarantined.
    partly = [row for row in read_jsonl(output / "quarantine.jsonl") if row["group_id"] == "lesson:L-partly"]
    assert partly and all("evidence_partly_held_out" in row["quarantine_reasons"] for row in partly)
    free = next(row for row in rows if row["external_id"] == "NDQ-L-free")
    assert free["slice"] == "S1"
    assert next(row for row in rows if row["external_id"] == "NDQ-L-held")["slice"] == "S4"
    assert result["s4_leak_check"]["sharing_a_sentence_with_the_corpus"] == 0
    assert result["s4_leak_check"]["s4_candidates"] >= 2


def test_a_lesson_mostly_copied_is_held_out_whole(tmp_path, monkeypatch):
    from edutriage_core.datasets import normalize_public

    monkeypatch.setattr(normalize_public, "_held_out", lambda group, seed, fraction: group == "lesson:L-held")
    copied_sentence = HELD_TEXT.split(". ")[0] + "."
    source, output = tmp_path / "source", tmp_path / "output"
    lessons = [
        own_question(tqa_lesson("train", lesson_id="L-held", text=HELD_TEXT), "NDQ-L-held"),
        multi_topic_lesson("train", "L-twin", [copied_sentence, "Leaves are green because of chlorophyll."]),
    ]
    create_sources(source, tqa={"train": lessons, "dev": [tqa_lesson("dev")], "test": [tqa_lesson("test")]})

    result = normalize_public_sources(source, output, calibration_fraction=0)

    twin = [row for row in read_jsonl(output / "questions.jsonl") if row["group_id"] == "lesson:L-twin"]
    assert twin and all(row["slice"] == "S4" for row in twin)
    reasons = result["s4_copy_hold_out"]["copied_evidence_by_reason"]
    assert reasons == {
        "shares_a_sentence_with_held_out_text": 1,
        "topic_of_a_tqa_lesson_mostly_held_out": 1,
    }


def test_held_out_lessons_become_s4_candidates(tmp_path):
    source, output = tmp_path / "source", tmp_path / "output"
    lessons = [lesson_with("train", [true_false("TF-held", "Fish breathe air.", "b")], lesson_id="L-tf")]
    lessons += [tqa_lesson(f"train-{i}") for i in range(40)]
    create_sources(source, tqa={"train": lessons, "dev": [tqa_lesson("dev")], "test": [tqa_lesson("test")]})
    result = normalize_public_sources(source, output, seed=7, calibration_fraction=0, held_out_fraction=0.5)
    held = set(result["s4_held_out_groups"])
    assert held and all(group.startswith("TQA:lesson:") for group in held)
    rows = read_jsonl(output / "questions.jsonl")
    for row in rows:
        if row["source"] != "TQA":
            continue
        if f"TQA:{row['group_id']}" in held:
            assert row["slice"] == "S4" and row["is_answerable"] is False
        else:
            assert row["slice"] in {"S1", "S3"}
    evidence = read_jsonl(output / "curriculum-evidence.jsonl")
    flagged = {f"TQA:{row['group_id']}" for row in evidence if row["metadata"].get("s4_held_out_candidate")}
    assert flagged == held
    # A held-out lesson is out of syllabus, so it seeds no false-premise question.
    has_s3 = any(row["external_id"] == "S3:TF-held" for row in rows)
    assert has_s3 == ("TQA:lesson:L-tf" not in held)
