"""Normalize downloaded upstream text QA, without inventing EduRel annotations.

Only textbook/support/fact fields become curriculum evidence. Source questions,
choices and answer keys remain in the question artifact, never in that corpus.
"""

from __future__ import annotations

import hashlib
import json
import math
from collections import Counter, defaultdict
from pathlib import Path, PurePosixPath

from .release import canonical_bytes, question_key, sha256

SOURCE_DIRS = {"TQA": "tqa", "OpenBookQA": "openbookqa", "SciQ": "sciq"}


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
        path = (root / str(member["file"])).resolve()
        if not path.is_relative_to(root.resolve()):
            raise ValueError("A source-manifest member escapes its input directory")
        if _file_sha256(path) != member.get("sha256"):
            raise ValueError(f"Downloaded member hash mismatch: {path}")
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
        "slice": "S5",
        "split": metadata["official_split"],
        "metadata": {
            **metadata,
            "evidence_ids": evidence_ids,
            "slice_label_status": "provisional_unreviewed",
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
                yield row, evidence, reasons


def _openbookqa(manifest, member):
    with member["path"].open(encoding="utf-8") as stream:
        for index, line in enumerate(stream):
            if not line.strip():
                continue
            raw = json.loads(line)
            provenance = _provenance("OpenBookQA", manifest, member, index)
            text = _text(raw.get("fact1"))
            digest = sha256(text.encode("utf-8"))
            group = f"evidence:{digest}"
            evidence = (
                [_evidence("OpenBookQA", group, group, text, f"OpenBookQA fact {digest[:12]}", provenance)]
                if text
                else []
            )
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
            row = _record(
                "OpenBookQA",
                manifest,
                _text(raw.get("id")),
                _text((raw.get("question") or {}).get("stem")),
                options,
                answer,
                gold_option,
                group,
                [entry["evidence_id"] for entry in evidence],
                {
                    **provenance,
                    "source_id_kind": "upstream_id",
                    "original_answer_key": key,
                    "original_choice_labels": labels,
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


def normalize_public_sources(
    source_root: str | Path, output_dir: str | Path, *, seed: int = 42, calibration_fraction: float = 0.2
) -> dict:
    """Write a new attributed question/evidence bundle, refusing any overwrite.

    Original DEV/TEST assignments are retained. A predeclared deterministic
    share of original TRAIN groups is reserved for Platt/CRC calibration.
    Any official-split leakage or duplicate question quarantines all affected
    rows rather than retaining a favorable first occurrence.
    """
    if not math.isfinite(calibration_fraction) or not 0 <= calibration_fraction < 1:
        raise ValueError("calibration_fraction must be finite and in [0,1)")
    output = Path(output_dir)
    if output.exists():
        raise ValueError("Output directory exists; normalized releases cannot be overwritten")
    records, evidence_by_id, reasons_by_row, sources = [], {}, [], {}
    source_root = Path(source_root)
    for source, directory in SOURCE_DIRS.items():
        manifest, members = _load_bundle(source_root / directory, source)
        sources[source] = {key: value for key, value in manifest.items() if key != "members"}
        sources[source]["selected_members"] = [
            {key: value for key, value in member.items() if key != "path"} for member in members
        ]
        for member in members:
            iterator = (
                _tqa(manifest, member)
                if source == "TQA"
                else _openbookqa(manifest, member)
                if source == "OpenBookQA"
                else _sciq(manifest, member, seed)
            )
            for row, evidence, reasons in iterator:
                if not row["external_id"]:
                    reasons.append("missing_original_identifier")
                if not question_key(row["question"]):
                    reasons.append("missing_question")
                if not row["gold_answer"]:
                    reasons.append("missing_upstream_gold")
                if any(not option for option in row["options"]):
                    reasons.append("empty_upstream_choice")
                records.append(row)
                reasons_by_row.append(set(reasons))
                for entry in evidence:
                    key = (entry["evidence_id"], entry["official_split"])
                    previous = evidence_by_id.get(key)
                    if previous and previous["text_sha256"] != entry["text_sha256"]:
                        raise ValueError("An upstream evidence identifier refers to different text")
                    evidence_by_id[key] = entry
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
        for evidence_id in row["metadata"]["evidence_ids"]:
            entry = evidence_by_id[(evidence_id, row["metadata"]["official_split"])]
            comparable = " ".join(entry["text"].casefold().split())
            evidence_splits[sha256(comparable.encode("utf-8"))].add(row["metadata"]["official_split"])
    leaked_groups = {group for group, splits in groups.items() if len(splits) > 1}
    leaked_evidence = {digest for digest, splits in evidence_splits.items() if len(splits) > 1}
    for index, row in enumerate(records):
        if f"{row['source']}:{row['group_id']}" in leaked_groups:
            reasons_by_row[index].add("source_group_spans_official_splits")
        for evidence_id in row["metadata"]["evidence_ids"]:
            entry = evidence_by_id[(evidence_id, row["metadata"]["official_split"])]
            if sha256(" ".join(entry["text"].casefold().split()).encode("utf-8")) in leaked_evidence:
                reasons_by_row[index].add("shared_evidence_spans_official_splits")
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
        kept.append(row)
    retained_ids = {
        (identifier, row["metadata"]["official_split"])
        for row in kept
        for identifier in row["metadata"]["evidence_ids"]
    }
    evidence = [entry for key, entry in evidence_by_id.items() if key in retained_ids]
    kept.sort(key=lambda row: (row["source"], row["external_id"]))
    quarantined.sort(key=lambda row: (row["source"], row["external_id"], row["metadata"]["upstream_member"]))
    evidence.sort(key=lambda entry: (entry["source"], entry["group_id"], entry["evidence_id"]))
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
    result = {
        "schema_version": 1,
        "sources": sources,
        "seed": seed,
        "calibration_fraction_of_original_train_groups": calibration_fraction,
        "split_method": "official_dev_test_preserved_train_sha256_group_reserve_v1",
        "status": "provisional_requires_curriculum_scope_and_slice_review",
        "production_annotation_claim": "none; upstream gold answers only",
        "input_question_count": len(records),
        "retained_question_count": len(kept),
        "quarantined_question_count": len(quarantined),
        "quarantine_reason_counts": dict(
            sorted(Counter(reason for row in quarantined for reason in row["quarantine_reasons"]).items())
        ),
        "source_group_split_conflict_count": len(leaked_groups),
        "shared_evidence_split_conflict_count": len(leaked_evidence),
        "retained_counts_by_source": dict(sorted(Counter(row["source"] for row in kept).items())),
        "retained_counts_by_split": dict(sorted(Counter(row["split"] for row in kept).items())),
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
            "TQA diagram questions and records without evidence/unresolved gold were quarantined.",
            "SciQ has no explicit IDs; original member/zero-based row locators are preserved.",
            "All EduRel slices are provisional S5, not verified premise/scope/answerability labels.",
            "SciQ is noncommercial and source licenses remain distinct; "
            "do not relabel the bundle as uniformly permissive.",
        ],
    }
    result["manifest_sha256"] = sha256(canonical_bytes(result))
    with (output / "normalization-manifest.json").open("xb") as stream:
        stream.write(canonical_bytes(result))
    return result
