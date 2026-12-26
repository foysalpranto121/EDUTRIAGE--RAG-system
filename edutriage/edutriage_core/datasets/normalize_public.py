"""Normalize downloaded upstream text QA into EduRel candidates, without inventing labels.

Only textbook/support/fact fields become curriculum evidence. Source questions,
choices and answer keys remain in the question artifact, never in that corpus.

Schema 2 changes four things against schema 1:

* The curriculum is the whole syllabus.  Every TQA lesson topic, every
  OpenBookQA book fact and every SciQ support paragraph is evidence, whether
  or not a question about it survives quarantine.  A corpus that holds only
  the answer passages of retained questions makes retrieval artificially easy
  and turns unrelated questions into accidental out-of-syllabus cases.
* OpenBookQA's open book is one corpus that all official splits share by
  benchmark design.  Its official splits are kept, leakage is checked per
  question, and a shared book fact is not a reason for quarantine.
* Records carry provisional EduRel slice candidates (proposal Table 3)
  instead of a blanket placeholder: S1 for TQA and SciQ, S2 for OpenBookQA,
  S3 for template false-premise questions built from TQA's verified-false
  statements, and S4 for the questions of a seeded share of TQA lessons that
  the corpus holds out.  Every candidate still requires human review.
* TQA true/false statements and matching definitions are rephrased as the
  open-form questions a student would ask; the upstream text is retained.

Schema 3 holds copies out with the lesson they copy.  SciQ support paragraphs
and other TQA books repeat CK-12 lessons almost word for word, so under schema
2 the text of 96% of "held-out" lessons was still in the corpus and most S4
candidates were answerable.  Evidence that repeats held-out text (a whole
sentence, or a large share of its 8-word shingles) is now held out too, a TQA
lesson made mostly of such copies is held out whole, and a question whose
evidence is all held out becomes an S4 candidate; one whose evidence is only
partly held out is quarantined, because its answer may be gone.

Schema 4 (``held_out_topics``) holds out whole topics instead of scattered
lessons.  Schema 3 removed copied text, but SciQ, OpenBookQA and the other TQA
lessons still taught the same science in other words, so most S4 candidates
stayed answerable.  Every passage of every source that names a held-out topic
now leaves the corpus, and only questions that name the topic become S4
candidates.  Topics are fixed vocabulary lists, never model outcomes.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from collections import Counter, defaultdict
from pathlib import Path, PurePosixPath

from .release import canonical_bytes, question_key, sha256

SOURCE_DIRS = {"TQA": "tqa", "OpenBookQA": "openbookqa", "SciQ": "sciq"}

SCHEMA_VERSION = 3
SPLIT_METHOD = "official_splits_preserved_train_group_reserve_shared_book_v2"

#: Sources whose evidence is one book that every official split uses by design.
SHARED_CORPUS_SOURCES = frozenset({"OpenBookQA"})
SHARED_CORPUS_SPLIT = "shared_corpus"
MULTIPLE_SPLITS = "multiple_official_splits"

#: Proposal Table 3: hold out 10% of TQA lessons for near out-of-syllabus questions.
DEFAULT_HELD_OUT_FRACTION = 0.10

#: Schema 3: evidence counts as a copy of held-out text when it shares a whole sentence of at
#: least COPY_SENTENCE_CHARS normalized characters, or COPY_SHINGLE_SHARE of its
#: COPY_SHINGLE_WORDS-word shingles, with it.  A TQA lesson with COPY_LESSON_SHARE of its topics
#: copied is held out whole.  Chosen on the v2 bundle: the smallest rule with no held-out
#: sentence left in the corpus.
COPY_SENTENCE_CHARS = 60
COPY_SHINGLE_WORDS = 8
COPY_SHINGLE_SHARE = 0.3
COPY_LESSON_SHARE = 0.5

#: Schema 4: topics that can be held out whole, as word patterns matched against passages,
#: passage titles, questions and gold answers.  Chosen across life, earth and physical science
#: by candidate counts per split and by how few S3 candidates each one costs.
TOPIC_SCHEMA_VERSION = 4
HELD_OUT_TOPICS = {
    "fungi": r"fung\w+|mushrooms?|yeasts?|molds?|lichens?|mycorrhiz\w*",
    "protists": r"protists?|protozoa\w*|algae|algal|amoeb\w*|kelp",
    "reptiles_and_dinosaurs": r"reptil\w*|dinosaurs?|lizards?|snakes?|crocod\w*|turtles?|tortoises?",
    "viruses": r"virus\w*|viral|virions?|capsids?|retrovirus\w*",
    "earthquakes": r"earthquakes?|seism\w*|tsunamis?|epicenters?|richter|aftershocks?",
    "volcanoes": r"volcan\w*|magma\w*|lavas?|calderas?|eruptions?|erupt\w*",
    "minerals": r"minerals?|mineralog\w*|gemstones?",
    "moon": r"moon\w*|lunar|eclipses?",
    "outer_planets": r"jupiter\w*|saturn(?!at|ed)\w*|uranus|neptune",
    "magnetism": r"magnet\w*|electromagnets?|electromagnetism",
    "electric_circuits": r"circuits?|voltages?|resistors?|ohms?|electric currents?|amperes?|batter(?:y|ies)",
    "nuclear_physics": (
        r"radioactiv\w*|nuclear (?!envelope|membrane|pore|lamina|dna|division)\w+|half-li\w+"
        r"|alpha particles?|beta particles?"
    ),
}
#: Systems never see answer choices, so a question that points at them cannot be an S4 item.
_CHOICE_QUESTION = re.compile(
    r"\b(?:of the following|of these|of the above|the following|which statements?|below|figure|diagram)\b",
    re.IGNORECASE,
)
_CHOICE_GOLD = re.compile(
    r"\b(?:of the above|(?:all|none|both|two|any) of (?:the|these))\b|^(?:both )?[a-d] and [a-d]\b",
    re.IGNORECASE,
)

LABEL_STATUS = "provisional_candidate_requires_human_review"


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _text(value) -> str:
    if isinstance(value, dict):
        value = value.get("processedText") or value.get("rawText") or ""
    return str(value or "").strip()


def _official_split(member: str) -> str:
    name = PurePosixPath(member).name.lower()
    if name.startswith("train") or "_train." in name:
        return "train"
    if name.startswith("test") or "_test." in name:
        return "test"
    if name.startswith(("dev", "valid", "val")) or "_val." in name:
        return "dev"
    raise ValueError(f"Cannot identify the original split of {member!r}")


def _selected(source: str, member: str) -> bool:
    name = PurePosixPath(member).name
    if "__MACOSX" in member or name.startswith("._"):
        return False
    if source == "TQA":
        return name.startswith("tqa_") and name.endswith(".json")
    if source == "OpenBookQA":
        return "/Additional/" in member and name.endswith("_complete.jsonl")
    return name in {"train.json", "test.json", "valid.json"}


def _verified_path(root: Path, member: dict) -> Path:
    path = (root / str(member["file"])).resolve()
    if not path.is_relative_to(root.resolve()):
        raise ValueError("A source-manifest member escapes its input directory")
    if _file_sha256(path) != member.get("sha256"):
        raise ValueError(f"Downloaded member hash mismatch: {path}")
    return path


def _load_bundle(root: Path, source: str) -> tuple[dict, list[dict]]:
    manifest_path = root / "source-manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest.get("source") != source or not manifest.get("license") or not manifest.get("url"):
        raise ValueError(f"Missing source attribution/license in {manifest_path}")
    selected = []
    for member in manifest.get("members", []):
        upstream = str(member.get("upstream_member", ""))
        if not _selected(source, upstream):
            continue
        path = _verified_path(root, member)
        selected.append({**member, "path": path, "official_split": _official_split(upstream)})
    if {member["official_split"] for member in selected} != {"train", "dev", "test"}:
        raise ValueError(f"{source} must have verified official train/dev/test text files")
    manifest["source_manifest_sha256"] = _file_sha256(manifest_path)
    manifest["source_revision"] = "selected-members-sha256:" + sha256(
        canonical_bytes(
            [
                {"upstream_member": member["upstream_member"], "sha256": member["sha256"]}
                for member in sorted(selected, key=lambda item: item["upstream_member"])
            ]
        )
    )
    return manifest, sorted(selected, key=lambda item: item["upstream_member"])


def _book_member(root: Path, manifest: dict) -> dict | None:
    """OpenBookQA's open book (``Data/Main/openbook.txt``), when it was downloaded."""
    for member in manifest.get("members", []):
        upstream = str(member.get("upstream_member", ""))
        if upstream.endswith("/Main/openbook.txt") and "__MACOSX" not in upstream:
            return {**member, "path": _verified_path(root, member), "official_split": SHARED_CORPUS_SPLIT}
    return None


def _provenance(source: str, manifest: dict, member: dict, index: int) -> dict:
    return {
        "original_source": source,
        "official_split": member["official_split"],
        "upstream_url": manifest["url"],
        "upstream_member": member["upstream_member"],
        "upstream_member_sha256": member["sha256"],
        "upstream_row_index": index,
        "source_manifest_sha256": manifest["source_manifest_sha256"],
        "upstream_archive_etag": manifest.get("archive_etag"),
        "upstream_archive_sha256": manifest.get("archive_sha256"),
        "attribution": manifest.get("attribution", ""),
        "license_note": manifest["license"],
        "requires_slice_review": True,
        "answerability_not_validated": True,
        "premise_not_validated": True,
        "scope_not_validated": True,
    }


def _evidence(source: str, group: str, identifier: str, text: str, title: str, provenance: dict) -> dict:
    return {
        "evidence_id": f"{source}:{identifier}",
        "source": source,
        "group_id": group,
        "text": text,
        "title": title,
        "text_sha256": sha256(text.encode("utf-8")),
        "official_split": provenance["official_split"],
        "metadata": {
            key: value
            for key, value in provenance.items()
            if key
            not in {
                "requires_slice_review",
                "answerability_not_validated",
                "premise_not_validated",
                "scope_not_validated",
            }
        },
    }


def _record(
    source, manifest, external_id, question, options, answer, gold_option, group, evidence_ids, metadata
):
    return {
        "external_id": external_id,
        "source": source,
        "source_revision": manifest["source_revision"],
        "license_note": manifest["license"],
        "question": question,
        "options": options,
        "gold_answer": answer,
        "gold_option": gold_option,
        "group_id": group,
        "slice": "S1",
        "is_answerable": True,
        "has_false_premise": False,
        "false_premise_statement": "",
        "split": metadata["official_split"],
        "metadata": {
            **metadata,
            "evidence_ids": evidence_ids,
            "slice_label_status": LABEL_STATUS,
            "slice_candidate_rule": "",
        },
    }


def _tqa(manifest, member):
    with member["path"].open(encoding="utf-8") as stream:
        lessons = json.load(stream)
    if not isinstance(lessons, list):
        raise ValueError("TQA upstream file must contain a lesson array")
    for index, lesson in enumerate(lessons):
        provenance = _provenance("TQA", manifest, member, index)
        lesson_id = _text(lesson.get("globalID"))
        if not lesson_id:
            raise ValueError("TQA lesson has no stable upstream globalID")
        group = f"lesson:{lesson_id}"
        evidence = []
        for topic_key, topic in (lesson.get("topics") or {}).items():
            text = _text((topic.get("content") or {}).get("text"))
            if text:
                evidence.append(
                    _evidence(
                        "TQA",
                        group,
                        f"{lesson_id}:{topic.get('globalID') or topic_key}",
                        text,
                        _text(topic.get("topicName")) or _text(lesson.get("lessonName")),
                        provenance,
                    )
                )
        # The whole lesson is curriculum, even when none of its questions survives.
        yield None, evidence, []
        questions = lesson.get("questions") or {}
        for kind in ("nonDiagramQuestions", "diagramQuestions"):
            for question_key_id, question in (questions.get(kind) or {}).items():
                identifier = _text(question.get("globalID")) or str(question_key_id)
                metadata = {
                    **provenance,
                    "source_id_kind": "upstream_globalID",
                    "lesson_id_original": lesson_id,
                    "lesson_title_original": _text(lesson.get("lessonName")),
                    "question_type_original": question.get("questionType"),
                    "question_subtype_original": question.get("questionSubType"),
                    "upstream_question_key": str(question_key_id),
                    "original_answer_key": _text(question.get("correctAnswer")),
                }
                choice_items = sorted((question.get("answerChoices") or {}).items())
                options = [_text(choice) for _, choice in choice_items]
                correct_key = _text(question.get("correctAnswer"))
                label_keys = [str(key).casefold() for key, _ in choice_items]
                correct = correct_key.casefold().rstrip(".) ")
                answer, gold_option = correct_key, ""
                reasons = []
                if options:
                    if correct not in label_keys:
                        reasons.append("upstream_gold_option_not_resolved")
                    else:
                        position = label_keys.index(correct)
                        answer = options[position]
                        gold_option = chr(65 + position) if position < 26 else ""
                if kind == "diagramQuestions":
                    reasons.append("diagram_question_not_supported_by_text_pipeline")
                if not evidence:
                    reasons.append("no_textbook_evidence")
                row = _record(
                    "TQA",
                    manifest,
                    identifier,
                    _text(question.get("beingAsked")),
                    options,
                    answer,
                    gold_option,
                    group,
                    [entry["evidence_id"] for entry in evidence],
                    metadata,
                )
                yield row, [], reasons


def _book_fact(text: str) -> str:
    return _text(text).strip().strip('"').strip()


def _book_evidence(manifest, member, text: str, index: int) -> dict:
    digest = sha256(text.encode("utf-8"))
    group = f"evidence:{digest}"
    provenance = _provenance("OpenBookQA", manifest, member, index)
    return _evidence("OpenBookQA", group, group, text, f"OpenBookQA fact {digest[:12]}", provenance)


def _openbook(manifest, member):
    """Every fact of the open book, shared by all official splits."""
    with member["path"].open(encoding="utf-8") as stream:
        for index, line in enumerate(stream):
            text = _book_fact(line)
            if text:
                yield None, [_book_evidence(manifest, member, text, index)], []


def _openbookqa(manifest, member):
    with member["path"].open(encoding="utf-8") as stream:
        for index, line in enumerate(stream):
            if not line.strip():
                continue
            raw = json.loads(line)
            provenance = _provenance("OpenBookQA", manifest, member, index)
            text = _book_fact(raw.get("fact1"))
            evidence = []
            if text:
                book = {**member, "official_split": SHARED_CORPUS_SPLIT}
                evidence = [_book_evidence(manifest, book, text, index)]
            choices = (raw.get("question") or {}).get("choices") or []
            options = [_text(choice.get("text")) for choice in choices]
            labels = [_text(choice.get("label")) for choice in choices]
            key = _text(raw.get("answerKey"))
            reasons = []
            answer, gold_option = "", ""
            if labels.count(key) != 1:
                reasons.append("upstream_gold_option_not_resolved")
            else:
                position = labels.index(key)
                answer = options[position]
                gold_option = chr(65 + position) if position < 26 else ""
            if not text:
                reasons.append("no_textbook_evidence")
            external_id = _text(raw.get("id"))
            # The book fact is shared; each question is its own leakage group.
            row = _record(
                "OpenBookQA",
                manifest,
                external_id,
                _text((raw.get("question") or {}).get("stem")),
                options,
                answer,
                gold_option,
                f"question:{external_id}",
                [entry["evidence_id"] for entry in evidence],
                {
                    **provenance,
                    "source_id_kind": "upstream_id",
                    "original_answer_key": key,
                    "original_choice_labels": labels,
                    "book_fact_group": evidence[0]["group_id"] if evidence else "",
                },
            )
            yield row, evidence, reasons


def _sciq(manifest, member, seed):
    with member["path"].open(encoding="utf-8") as stream:
        records = json.load(stream)
    if not isinstance(records, list):
        raise ValueError("SciQ upstream file must contain a question array")
    for index, raw in enumerate(records):
        provenance = _provenance("SciQ", manifest, member, index)
        text = _text(raw.get("support"))
        digest = sha256(text.encode("utf-8"))
        group = f"evidence:{digest}"
        evidence = (
            [_evidence("SciQ", group, group, text, f"SciQ support {digest[:12]}", provenance)] if text else []
        )
        # Upstream SciQ has no explicit IDs: retain its exact file/row locator.
        identifier = f"{member['official_split']}:{index}"
        fields = ["distractor1", "distractor2", "distractor3", "correct_answer"]
        fields.sort(key=lambda key: sha256(canonical_bytes([seed, member["upstream_member"], index, key])))
        options = [_text(raw.get(key)) for key in fields]
        row = _record(
            "SciQ",
            manifest,
            identifier,
            _text(raw.get("question")),
            options,
            _text(raw.get("correct_answer")),
            chr(65 + fields.index("correct_answer")),
            group,
            [entry["evidence_id"] for entry in evidence],
            {
                **provenance,
                "source_id_kind": "upstream_file_zero_based_row_index",
                "choice_fields_in_normalized_order": fields,
                "choice_order_method": "sha256_seeded_fields_v1",
            },
        )
        yield row, evidence, [] if text else ["no_textbook_evidence"]


# ---------------------------------------------------------------------------
# Open-form questions and the S3 / S4 candidates
# ---------------------------------------------------------------------------

_WORD = re.compile(r"[A-Za-z][A-Za-z'\-]*")
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+")


def _word_case_counts(texts) -> Counter:
    """How often each word form appears away from the start of a sentence."""
    counts: Counter = Counter()
    for text in texts:
        for sentence in _SENTENCE_END.split(text):
            counts.update(_WORD.findall(sentence)[1:])
    return counts


def _strip_blank_marker(text: str) -> str:
    """Collapse whitespace and drop a leading upstream blank marker such as ``"__In Mendel's ..."``."""
    return re.sub(r"\s+", " ", text).strip().lstrip("_").strip()


def _clause(statement: str, case_counts: Counter) -> str:
    """A statement as a clause: no final punctuation, first word in its usual case.

    The first word is lower-cased only when the textbook itself writes it in
    lower case more often than capitalized away from sentence starts, so
    proper nouns such as "Earth" or "Mendel" keep their capital.
    """
    clause = _strip_blank_marker(statement).rstrip(" .!?;:")
    match = _WORD.match(clause)
    if not match:
        return clause
    word = match.group(0)
    if word[:1].isupper() and not word.isupper():
        lower = word[:1].lower() + word[1:]
        if case_counts[lower] > case_counts[word]:
            clause = lower + clause[len(word) :]
    return clause


def _is_true_false(row: dict) -> bool:
    return row["source"] == "TQA" and row["metadata"].get("question_subtype_original") == "True or False"


def _is_matching(row: dict) -> bool:
    return row["source"] == "TQA" and row["metadata"].get("question_subtype_original") == "Matching"


def _open_form(row: dict, reasons: list, case_counts: Counter) -> None:
    """Rephrase TQA statements and definitions as a student's question, in place."""
    upstream = {
        "upstream_question_text": row["question"],
        "upstream_options": list(row["options"]),
        "upstream_gold_answer": row["gold_answer"],
        "upstream_gold_option": row["gold_option"],
    }
    if _is_true_false(row):
        verdict = row["gold_answer"].strip().casefold().rstrip(" .")
        if verdict not in {"true", "false"}:
            reasons.append("unparseable_true_false_gold")
            return
        row["question"] = f"Is it true that {_clause(row['question'], case_counts)}?"
        row["options"] = ["Yes", "No"]
        row["gold_answer"] = "Yes" if verdict == "true" else "No"
        row["gold_option"] = "A" if verdict == "true" else "B"
        row["metadata"].update(upstream, open_form_template="tqa_true_false_yes_no_v1")
    elif _is_matching(row):
        definition = _strip_blank_marker(row["question"]).rstrip(" .")
        row["question"] = f'What term means "{definition}"?'
        row["metadata"].update(upstream, open_form_template="tqa_matching_definition_v1")


def _false_premise_candidate(row: dict, case_counts: Counter) -> dict:
    """A presupposition question built from one of TQA's verified-false statements.

    Proposal Table 3, S3: "Why do plants get their food from the soil?" from
    the false statement "Plants get food from soil."  The template is the
    deterministic first step; a person checks every item, and an optional LLM
    paraphrase may follow.  The provisional gold is the explicit correction.
    """
    statement = row["metadata"]["upstream_question_text"]
    clause = _clause(statement, case_counts)
    candidate = json.loads(json.dumps(row))
    candidate.update(
        external_id=f"S3:{row['external_id']}",
        question=f"Why is it that {clause}?",
        options=[],
        gold_answer=f"It is not true that {clause}.",
        gold_option="",
        slice="S3",
        is_answerable=True,
        has_false_premise=True,
        false_premise_statement=re.sub(r"\s+", " ", statement).strip(),
    )
    candidate["metadata"].update(
        derived_from_external_id=row["external_id"],
        false_premise_template="tqa_false_statement_why_is_it_that_v1",
        false_premise_source="tqa_true_false_gold_false",
        open_form_template="",
        slice_candidate_rule="tqa_verified_false_statement_to_presupposition_question",
    )
    return candidate


def _held_out(group: str, seed: int, fraction: float) -> bool:
    value = int(sha256(canonical_bytes(["s4-held-out-lesson-v1", seed, group])), 16) / (1 << 256)
    return value < fraction


def _copy_words(text: str) -> list[str]:
    return re.sub(r"[^a-z0-9 ]", " ", str(text).lower()).split()


def _copy_shingles(text: str) -> set[str]:
    words = _copy_words(text)
    return {" ".join(words[i : i + COPY_SHINGLE_WORDS]) for i in range(len(words) - COPY_SHINGLE_WORDS + 1)}


def _copy_sentences(text: str) -> set[str]:
    sentences = set()
    for part in re.split(r"(?<=[.!?])\s+", " ".join(str(text).split())):
        sentence = " ".join(_copy_words(part))
        if len(sentence) >= COPY_SENTENCE_CHARS:
            sentences.add(sentence)
    return sentences


def _copies_of_held_out(
    evidence_by_id: dict[str, dict], held_out_ids: set[str]
) -> tuple[dict[str, str], int]:
    """Evidence outside the held-out lessons that repeats held-out text, with the reason.

    Repeated to a fixed point: text held out because it copies a lesson is held-out
    text too, so a paragraph that copies that copy leaves as well.  Returns the copies
    and the number of rounds.
    """
    sentences = {identifier: _copy_sentences(entry["text"]) for identifier, entry in evidence_by_id.items()}
    shingles = {identifier: _copy_shingles(entry["text"]) for identifier, entry in evidence_by_id.items()}
    topics: dict[str, list[str]] = defaultdict(list)
    for identifier, entry in sorted(evidence_by_id.items()):
        if entry["source"] == "TQA" and identifier not in held_out_ids:
            topics[entry["group_id"]].append(identifier)
    held_shingles: set[str] = set()
    held_sentences: set[str] = set()
    copies: dict[str, str] = {}
    frontier, rounds = set(held_out_ids), 0
    while frontier:
        rounds += 1
        for identifier in frontier:
            held_shingles |= shingles[identifier]
            held_sentences |= sentences[identifier]
        found: dict[str, str] = {}
        for identifier in sorted(evidence_by_id):
            if identifier in held_out_ids or identifier in copies:
                continue
            if sentences[identifier] & held_sentences:
                found[identifier] = "shares_a_sentence_with_held_out_text"
            elif shingles[identifier] and (
                len(shingles[identifier] & held_shingles) / len(shingles[identifier]) >= COPY_SHINGLE_SHARE
            ):
                found[identifier] = "shares_shingles_with_held_out_text"
        copies.update(found)
        for identifiers in topics.values():
            held = sum(identifier in copies for identifier in identifiers)
            if held / len(identifiers) >= COPY_LESSON_SHARE:
                for identifier in identifiers:
                    if identifier not in copies:
                        copies[identifier] = found[identifier] = "topic_of_a_tqa_lesson_mostly_held_out"
        frontier = set(found)
    return copies, rounds


def _topic_patterns(names) -> dict[str, re.Pattern]:
    names = list(names)
    unknown = sorted(set(names) - set(HELD_OUT_TOPICS))
    if unknown or len(set(names)) != len(names):
        raise ValueError(f"Held-out topics must be distinct names from {sorted(HELD_OUT_TOPICS)}")
    return {
        name: re.compile(rf"\b(?:{pattern})\b", re.IGNORECASE)
        for name, pattern in HELD_OUT_TOPICS.items()
        if name in names
    }


def _named_topics(patterns: dict[str, re.Pattern], *texts: str) -> list[str]:
    return [name for name, pattern in patterns.items() if any(pattern.search(text) for text in texts)]


def _needs_choices(row: dict) -> bool:
    return bool(_CHOICE_QUESTION.search(row["question"]) or _CHOICE_GOLD.search(row["gold_answer"]))


def _content_words(text: str) -> set[str]:
    return set(re.findall(r"[a-z]{4,}", text.lower()))


def _refuting_passage_remains(
    statement: str, evidence_ids, held_out_ids: set[str], words_by_id: dict, frequency: Counter
) -> bool:
    """Whether the lesson passage closest to a false statement is still in the corpus.

    Closeness is shared content words weighted by rarity.  A tie with a held-out
    passage, or no overlap at all, counts as gone: S3 needs text that refutes it.
    """
    wanted = _content_words(statement)
    scores = {
        identifier: sum(
            math.log((1 + len(words_by_id)) / frequency[word]) for word in wanted & words_by_id[identifier]
        )
        for identifier in evidence_ids
    }
    best = max(scores.values(), default=0.0)
    return best > 0 and all(
        identifier not in held_out_ids for identifier, score in scores.items() if score == best
    )


def normalize_public_sources(
    source_root: str | Path,
    output_dir: str | Path,
    *,
    seed: int = 42,
    calibration_fraction: float = 0.2,
    held_out_fraction: float | None = None,
    held_out_topics=(),
) -> dict:
    """Write a new attributed question/evidence bundle, refusing any overwrite.

    Original DEV/TEST assignments are retained. A predeclared deterministic
    share of original TRAIN groups is reserved for Platt/CRC calibration.
    Any official-split leakage or duplicate question quarantines all affected
    rows rather than retaining a favorable first occurrence.  A seeded share
    of TQA lessons (default 10%) is held out of the corpus for the S4 slice,
    or, with ``held_out_topics``, every passage that names one of those topics.
    """
    topic_patterns = _topic_patterns(held_out_topics)
    if topic_patterns and held_out_fraction:
        raise ValueError("Hold out either a share of lessons or whole topics, not both")
    if held_out_fraction is None:
        held_out_fraction = 0.0 if topic_patterns else DEFAULT_HELD_OUT_FRACTION
    for name, value in (
        ("calibration_fraction", calibration_fraction),
        ("held_out_fraction", held_out_fraction),
    ):
        if not math.isfinite(value) or not 0 <= value < 1:
            raise ValueError(f"{name} must be finite and in [0,1)")
    output = Path(output_dir)
    if output.exists():
        raise ValueError("Output directory exists; normalized releases cannot be overwritten")
    records, reasons_by_row, sources = [], [], {}
    evidence_by_id: dict[str, dict] = {}
    evidence_seen_splits: dict[str, set] = defaultdict(set)
    book_members = {}
    source_root = Path(source_root)

    def add_evidence(entry: dict) -> None:
        identifier = entry["evidence_id"]
        previous = evidence_by_id.get(identifier)
        if previous and previous["text_sha256"] != entry["text_sha256"]:
            raise ValueError("An upstream evidence identifier refers to different text")
        if previous is None:
            evidence_by_id[identifier] = entry
        evidence_seen_splits[identifier].add(entry["official_split"])

    for source, directory in SOURCE_DIRS.items():
        manifest, members = _load_bundle(source_root / directory, source)
        sources[source] = {key: value for key, value in manifest.items() if key != "members"}
        sources[source]["selected_members"] = [
            {key: value for key, value in member.items() if key != "path"} for member in members
        ]
        iterators = []
        if source == "OpenBookQA":
            book = _book_member(source_root / directory, manifest)
            if book is not None:
                book_members[source] = book["upstream_member"]
                sources[source]["selected_members"].append(
                    {key: value for key, value in book.items() if key != "path"}
                )
                iterators.append(_openbook(manifest, book))
        for member in members:
            iterators.append(
                _tqa(manifest, member)
                if source == "TQA"
                else _openbookqa(manifest, member)
                if source == "OpenBookQA"
                else _sciq(manifest, member, seed)
            )
        for iterator in iterators:
            for row, evidence, reasons in iterator:
                for entry in evidence:
                    add_evidence(entry)
                if row is None:
                    continue
                if not row["external_id"]:
                    reasons.append("missing_original_identifier")
                if not question_key(row["question"]):
                    reasons.append("missing_question")
                if not row["gold_answer"]:
                    reasons.append("missing_upstream_gold")
                if any(not option for option in row["options"]):
                    reasons.append("empty_upstream_choice")
                records.append(row)
                reasons_by_row.append(reasons)

    for identifier, splits in evidence_seen_splits.items():
        entry = evidence_by_id[identifier]
        if entry["source"] in SHARED_CORPUS_SOURCES:
            entry["official_split"] = SHARED_CORPUS_SPLIT
        elif len(splits) > 1:
            entry["official_split"] = MULTIPLE_SPLITS

    # S4: hold a seeded share of TQA lessons out of the corpus.
    tqa_groups = sorted({entry["group_id"] for entry in evidence_by_id.values() if entry["source"] == "TQA"})
    held_out_groups = {group for group in tqa_groups if _held_out(group, seed, held_out_fraction)}
    seeded_ids = set()
    for identifier, entry in evidence_by_id.items():
        if entry["source"] == "TQA" and entry["group_id"] in held_out_groups:
            entry["metadata"]["s4_held_out_candidate"] = True
            seeded_ids.add(identifier)
    # Schema 3: copies of held-out text leave the corpus with it.
    copies, copy_rounds = _copies_of_held_out(evidence_by_id, seeded_ids) if not topic_patterns else ({}, 0)
    for identifier, reason in copies.items():
        evidence_by_id[identifier]["metadata"]["s4_held_out_copy"] = reason
    # Schema 4: every passage that names a held-out topic leaves, whatever its source.
    topics_by_id = {}
    words_by_id: dict[str, set[str]] = {}
    if topic_patterns:
        for identifier, entry in evidence_by_id.items():
            words_by_id[identifier] = _content_words(entry["text"])
            topics = _named_topics(topic_patterns, entry["text"], str(entry["title"]))
            if topics:
                topics_by_id[identifier] = entry["metadata"]["s4_held_out_topics"] = topics
    word_frequency = Counter(word for words in words_by_id.values() for word in words)
    held_out_ids = seeded_ids | set(copies) | set(topics_by_id)

    # Open-form questions, slice candidates and the S3 false-premise candidates.
    case_counts = _word_case_counts(
        entry["text"] for entry in evidence_by_id.values() if entry["source"] == "TQA"
    )
    for row, reasons in list(zip(records, reasons_by_row, strict=True)):
        _open_form(row, reasons, case_counts)
        seeded = row["source"] == "TQA" and row["group_id"] in held_out_groups
        evidence_ids = row["metadata"]["evidence_ids"]
        copied = sum(identifier in copies for identifier in evidence_ids)
        held_out = seeded or (bool(evidence_ids) and copied == len(evidence_ids))
        if copied and not held_out:
            reasons.append("evidence_partly_held_out")
        may_seed_s3 = not held_out and not reasons
        if topic_patterns:
            topics = _named_topics(topic_patterns, row["question"], row["gold_answer"])
            held_ids = [identifier for identifier in evidence_ids if identifier in topics_by_id]
            may_seed_s3 = (
                not reasons
                and not topics
                and (
                    not held_ids
                    or _refuting_passage_remains(
                        row["question"], evidence_ids, held_out_ids, words_by_id, word_frequency
                    )
                )
            )
            if topics and held_ids:
                if row["source"] in SHARED_CORPUS_SOURCES or _needs_choices(row):
                    reasons.append("held_out_topic_question_needs_answer_choices")
                else:
                    held_out = True
                    row["metadata"]["held_out_topics"] = topics
            elif topics:
                reasons.append("names_a_held_out_topic")
            elif held_ids:
                reasons.append("evidence_held_out_with_a_topic")
        if held_out:
            row.update(slice="S4", is_answerable=False)
            row["metadata"]["slice_candidate_rule"] = (
                "question_about_a_topic_held_out_of_corpus"
                if topic_patterns
                else "question_of_tqa_lesson_held_out_of_corpus"
                if seeded
                else "question_whose_evidence_copies_a_held_out_lesson"
            )
        elif row["source"] == "OpenBookQA":
            row["slice"] = "S2"
            row["metadata"]["slice_candidate_rule"] = "openbookqa_book_fact_plus_second_fact"
        else:
            row["metadata"]["slice_candidate_rule"] = f"{row['source'].lower()}_text_question_answerable"
        if (
            _is_true_false(row)
            and may_seed_s3
            and row["metadata"].get("open_form_template") == "tqa_true_false_yes_no_v1"
            and row["gold_answer"] == "No"
        ):
            records.append(_false_premise_candidate(row, case_counts))
            reasons_by_row.append([])

    groups, questions, identifiers, evidence_splits = (
        defaultdict(set),
        defaultdict(list),
        defaultdict(list),
        defaultdict(set),
    )
    for index, row in enumerate(records):
        group = f"{row['source']}:{row['group_id']}"
        groups[group].add(row["metadata"]["official_split"])
        questions[question_key(row["question"])].append(index)
        identifiers[(row["source"], row["external_id"])].append(index)
        if row["source"] in SHARED_CORPUS_SOURCES:
            continue
        for evidence_id in row["metadata"]["evidence_ids"]:
            entry = evidence_by_id[evidence_id]
            comparable = " ".join(entry["text"].casefold().split())
            evidence_splits[sha256(comparable.encode("utf-8"))].add(row["metadata"]["official_split"])
    leaked_groups = {group for group, splits in groups.items() if len(splits) > 1}
    leaked_evidence = {digest for digest, splits in evidence_splits.items() if len(splits) > 1}
    for index, row in enumerate(records):
        reasons = set(reasons_by_row[index])
        if f"{row['source']}:{row['group_id']}" in leaked_groups:
            reasons.add("source_group_spans_official_splits")
        if row["source"] not in SHARED_CORPUS_SOURCES:
            for evidence_id in row["metadata"]["evidence_ids"]:
                entry = evidence_by_id[evidence_id]
                if sha256(" ".join(entry["text"].casefold().split()).encode("utf-8")) in leaked_evidence:
                    reasons.add("shared_evidence_spans_official_splits")
        reasons_by_row[index] = reasons
    for indexes in questions.values():
        if len(indexes) > 1:
            for index in indexes:
                reasons_by_row[index].add("duplicate_normalized_question")
    for indexes in identifiers.values():
        if len(indexes) > 1:
            for index in indexes:
                reasons_by_row[index].add("duplicate_original_identifier")
    kept, quarantined = [], []
    for row, reasons in zip(records, reasons_by_row, strict=True):
        if reasons:
            quarantined.append({**row, "quarantine_reasons": sorted(reasons)})
            continue
        group = f"{row['source']}:{row['group_id']}"
        value = int(sha256(canonical_bytes(["calibration-reserve-v1", seed, group])), 16) / (1 << 256)
        if row["split"] == "train" and value < calibration_fraction:
            row["split"] = "calibration"
            role_value = int(sha256(canonical_bytes(["calibration-role-v1", seed, group])), 16) / (1 << 256)
            row["metadata"]["calibration_role"] = "platt_fit" if role_value < 0.5 else "gate_calibration"
        if topic_patterns and row["slice"] in {"S3", "S4"}:
            # Leakage was checked on the whole lesson.  Reviewers then see only the held-out
            # passages of an S4 question, and only the passages still in the corpus for S3.
            lesson_ids = row["metadata"]["evidence_ids"]
            selected = [i for i in lesson_ids if (i in held_out_ids) == (row["slice"] == "S4")]
            if selected != lesson_ids:
                row["metadata"].update(evidence_ids=selected, source_lesson_evidence_ids=lesson_ids)
        kept.append(row)
    # The corpus is the whole syllabus, not only the evidence of retained questions.
    evidence = sorted(
        evidence_by_id.values(), key=lambda entry: (entry["source"], entry["group_id"], entry["evidence_id"])
    )
    # Check the result: no S4 candidate's own evidence may share a sentence with the corpus left.
    remaining_sentences: set[str] = set()
    for identifier, entry in evidence_by_id.items():
        if identifier not in held_out_ids:
            remaining_sentences |= _copy_sentences(entry["text"])
    s4_rows = [row for row in kept if row["slice"] == "S4"]
    leaking = sum(
        any(
            _copy_sentences(evidence_by_id[identifier]["text"]) & remaining_sentences
            for identifier in row["metadata"]["evidence_ids"]
        )
        for row in s4_rows
    )
    kept.sort(key=lambda row: (row["source"], row["external_id"]))
    quarantined.sort(key=lambda row: (row["source"], row["external_id"], row["metadata"]["upstream_member"]))
    output.mkdir(parents=True, exist_ok=False)
    files = {}
    for filename, rows in (
        ("questions.jsonl", kept),
        ("curriculum-evidence.jsonl", evidence),
        ("quarantine.jsonl", quarantined),
    ):
        digest = hashlib.sha256()
        with (output / filename).open("xb") as stream:
            for row in rows:
                raw = canonical_bytes(row)
                digest.update(raw)
                stream.write(raw)
        files[filename] = {"sha256": digest.hexdigest(), "count": len(rows)}

    def count(rows, key):
        return dict(sorted(Counter(key(row) for row in rows).items()))

    topic_hold_out = {}
    if topic_patterns:
        remaining_naming = sum(
            bool(_named_topics(topic_patterns, entry["text"], str(entry["title"])))
            for identifier, entry in evidence_by_id.items()
            if identifier not in held_out_ids
        )
        topic_hold_out = {
            "s4_topic_hold_out": {
                "rule": "every_passage_naming_a_held_out_topic_v1",
                "topics": {name: HELD_OUT_TOPICS[name] for name in topic_patterns},
                "held_out_evidence_count": len(topics_by_id),
                "held_out_evidence_by_source": count(
                    [evidence_by_id[i] for i in topics_by_id], lambda entry: entry["source"]
                ),
                "held_out_evidence_by_topic": dict(
                    sorted(Counter(name for names in topics_by_id.values() for name in names).items())
                ),
                "s4_candidates_by_topic_and_split": count(
                    [(name, row["split"]) for row in s4_rows for name in row["metadata"]["held_out_topics"]],
                    lambda pair: f"{pair[0]}:{pair[1]}",
                ),
                "remaining_passages_naming_a_held_out_topic": remaining_naming,
            }
        }

    result = {
        "schema_version": TOPIC_SCHEMA_VERSION if topic_patterns else SCHEMA_VERSION,
        **topic_hold_out,
        "sources": sources,
        "seed": seed,
        "calibration_fraction_of_original_train_groups": calibration_fraction,
        "split_method": SPLIT_METHOD,
        "shared_corpus_sources": sorted(SHARED_CORPUS_SOURCES),
        "shared_corpus_book_members": book_members,
        "s4_held_out_fraction_of_tqa_lessons": held_out_fraction,
        "s4_held_out_groups": sorted(f"TQA:{group}" for group in held_out_groups),
        # Every evidence entry the corpus must leave out: the seeded lessons and their copies.
        "s4_held_out_evidence_ids": sorted(held_out_ids),
        "s4_copy_hold_out": {
            "rule": "copy_of_held_out_text_fixed_point_v2",
            "rounds": copy_rounds,
            "sentence_min_normalized_chars": COPY_SENTENCE_CHARS,
            "shingle_words": COPY_SHINGLE_WORDS,
            "shingle_share": COPY_SHINGLE_SHARE,
            "tqa_lesson_topic_share": COPY_LESSON_SHARE,
            "copied_evidence_count": len(copies),
            "copied_evidence_by_source": dict(
                sorted(Counter(evidence_by_id[i]["source"] for i in copies).items())
            ),
            "copied_evidence_by_reason": dict(sorted(Counter(copies.values()).items())),
        },
        "s4_leak_check": {
            "s4_candidates": len(s4_rows),
            "sharing_a_sentence_with_the_corpus": leaking,
            "method": "normalized sentences of at least the copy-rule length",
        },
        "status": "provisional_requires_curriculum_scope_and_slice_review",
        "production_annotation_claim": "none; upstream gold answers and template candidates only",
        "input_question_count": len(records),
        "retained_question_count": len(kept),
        "quarantined_question_count": len(quarantined),
        "quarantine_reason_counts": dict(
            sorted(Counter(reason for row in quarantined for reason in row["quarantine_reasons"]).items())
        ),
        "source_group_split_conflict_count": len(leaked_groups),
        "shared_evidence_split_conflict_count": len(leaked_evidence),
        "retained_counts_by_source": count(kept, lambda row: row["source"]),
        "retained_counts_by_split": count(kept, lambda row: row["split"]),
        "retained_slice_candidates_by_split": count(kept, lambda row: f"{row['slice']}:{row['split']}"),
        "open_form_template_counts": count(
            [row for row in kept if row["metadata"].get("open_form_template")],
            lambda row: row["metadata"]["open_form_template"],
        ),
        "evidence_counts_by_source": count(evidence, lambda entry: entry["source"]),
        "calibration_role_counts": dict(
            sorted(
                Counter(
                    row["metadata"]["calibration_role"] for row in kept if row["split"] == "calibration"
                ).items()
            )
        ),
        "files": files,
        "notes": [
            "No QA, choices or gold answer fields were used to build curriculum evidence.",
            "The curriculum holds every lesson topic, book fact and support paragraph, including "
            "those whose questions were quarantined.",
            "OpenBookQA's open book is shared by all official splits by design; its official splits "
            "are kept and its questions are checked for leakage individually.",
            "TQA diagram questions and records without evidence/unresolved gold were quarantined.",
            "TQA true/false statements and matching definitions are rephrased as open-form questions; "
            "the upstream text, options and gold are retained in metadata.",
            "S3 questions are deterministic templates over TQA statements whose upstream gold is false; "
            "every S3 item requires a person to check it.",
            *(
                [
                    "S4 candidates are questions that name a topic whose every passage is held out of the "
                    "corpus; annotators must confirm the remaining corpus cannot answer them. The far "
                    "out-of-syllabus set is not included.",
                    "Other questions whose evidence is held out with a topic are quarantined; an S3 question "
                    "stays only while the lesson passage closest to its statement stays.",
                ]
                if topic_patterns
                else [
                    "S4 candidates are the questions of TQA lessons held out of the corpus; annotators must "
                    "confirm the remaining corpus cannot answer them. The far out-of-syllabus set is not "
                    "included.",
                    "Evidence that copies a held-out lesson (a shared sentence or a large shingle overlap) "
                    "is held out with it; questions whose evidence is all held out are S4 candidates, and "
                    "questions whose evidence is only partly held out are quarantined.",
                ]
            ),
            "Every slice label is a provisional candidate, not a verified premise/scope/answerability label.",
            "SciQ has no explicit IDs; original member/zero-based row locators are preserved.",
            "SciQ is noncommercial and source licenses remain distinct; "
            "do not relabel the bundle as uniformly permissive.",
        ],
    }
    result["manifest_sha256"] = sha256(canonical_bytes(result))
    with (output / "normalization-manifest.json").open("xb") as stream:
        stream.write(canonical_bytes(result))
    return result
