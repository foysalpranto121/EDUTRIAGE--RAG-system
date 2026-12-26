"""Evidence-only import of a verified normalized public-source bundle.

This creates new provisional curriculum rows. It never edits existing books,
imports gold QA into chunks, assigns grade/slice annotations or creates a
research Dataset. Mechanical chapter ordering is explicitly not a validated
pedagogical syllabus.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections import defaultdict
from pathlib import Path

from django.db import transaction
from django.utils.text import slugify
from edutriage_core.datasets.release import canonical_bytes, sha256

from .ingest import _chunk_text
from .models import Chapter, Chunk, CorpusVersion, Lesson, Subject, Textbook

EVIDENCE_KEYS = {
    "evidence_id",
    "source",
    "group_id",
    "text",
    "title",
    "text_sha256",
    "official_split",
    "metadata",
}
INPUT_FILES = {"questions.jsonl", "curriculum-evidence.jsonl", "quarantine.jsonl"}
SOURCE_PROVENANCE_KEYS = {
    "original_source",
    "official_split",
    "upstream_url",
    "upstream_member",
    "upstream_member_sha256",
    "upstream_row_index",
    "source_manifest_sha256",
    "upstream_archive_etag",
    "upstream_archive_sha256",
    "attribution",
    "license_note",
}


def _file_hash(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _read_jsonl(path: Path) -> list[dict]:
    rows = []
    with path.open(encoding="utf-8") as stream:
        for line in stream:
            if not line.strip():
                continue
            row = json.loads(line)
            if not isinstance(row, dict):
                raise ValueError("Normalized JSONL records must be objects")
            rows.append(row)
    return rows


#: Evidence of a declared shared-corpus source (OpenBookQA's open book) belongs to no single split.
SHARED_CORPUS_SPLIT = "shared_corpus"


def shared_corpus_sources(manifest: dict) -> frozenset[str]:
    """Sources whose evidence every official split shares by benchmark design (schema 2)."""
    return frozenset(manifest.get("shared_corpus_sources") or ())


def evidence_belongs_to(row: dict, entry: dict, shared: frozenset[str]) -> bool:
    """A question cites evidence of its own source group, or anywhere in a declared shared book."""
    if entry["source"] != row.get("source"):
        return False
    return entry["group_id"] == row.get("group_id") or row.get("source") in shared


def verify_normalized_bundle(directory: str | Path) -> tuple[dict, list[dict], list[dict]]:
    root = Path(directory)
    manifest = json.loads((root / "normalization-manifest.json").read_text(encoding="utf-8"))
    body = {key: value for key, value in manifest.items() if key != "manifest_sha256"}
    if manifest.get("manifest_sha256") != sha256(canonical_bytes(body)):
        raise ValueError("Normalization manifest checksum mismatch")
    if manifest.get("schema_version", 1) not in {1, 2, 3, 4}:
        raise ValueError("Unsupported normalization schema version")
    if manifest.get("schema_version", 1) >= 3 and not isinstance(
        manifest.get("s4_held_out_evidence_ids"), list
    ):
        raise ValueError("A bundle from schema 3 on must list every held-out evidence entry")
    shared = shared_corpus_sources(manifest)
    if set(manifest.get("files", {})) != INPUT_FILES:
        raise ValueError("Normalization manifest must describe the three expected data files")
    for filename in sorted(INPUT_FILES):
        info = manifest["files"][filename]
        path = root / filename
        if _file_hash(path) != info.get("sha256"):
            raise ValueError(f"Normalized file checksum mismatch: {filename}")
        with path.open(encoding="utf-8") as stream:
            count = sum(bool(line.strip()) for line in stream)
        if count != info.get("count"):
            raise ValueError(f"Normalized record count mismatch: {filename}")
    questions = _read_jsonl(root / "questions.jsonl")
    evidence = _read_jsonl(root / "curriculum-evidence.jsonl")
    if not questions or not evidence:
        raise ValueError("A public curriculum import needs nonempty questions and evidence")
    ids = {}
    for entry in evidence:
        if set(entry) != EVIDENCE_KEYS:
            raise ValueError("Evidence contains unexpected fields; questions, options and gold are forbidden")
        identifier = entry["evidence_id"]
        if not isinstance(identifier, str) or not identifier or identifier in ids:
            raise ValueError("Evidence identifiers must be distinct nonempty strings")
        if entry["source"] not in Textbook.Source.values or entry["source"] == "local":
            raise ValueError("Unknown public evidence source")
        if not isinstance(entry["text"], str) or not entry["text"].strip():
            raise ValueError("Every evidence record requires textbook text")
        if sha256(entry["text"].encode("utf-8")) != entry["text_sha256"]:
            raise ValueError("Evidence text checksum mismatch")
        if not entry["group_id"] or not isinstance(entry["metadata"], dict):
            raise ValueError("Evidence needs a source group and provenance")
        if {key.casefold() for key in entry["metadata"]} & {
            "question",
            "options",
            "gold_answer",
            "gold_option",
            "correct_answer",
        }:
            raise ValueError("QA and gold metadata are forbidden in curriculum evidence")
        source = manifest.get("sources", {}).get(entry["source"], {})
        if not source.get("license") or len(source["license"]) > 300:
            raise ValueError("Each source needs an attributable license fitting the database field")
        if entry["metadata"].get("source_manifest_sha256") != source.get("source_manifest_sha256"):
            raise ValueError("Evidence source-manifest identity mismatch")
        selected = {member["sha256"] for member in source.get("selected_members", [])}
        if entry["metadata"].get("upstream_member_sha256") not in selected:
            raise ValueError("Evidence does not refer to a verified upstream member")
        ids[identifier] = entry
    for row in questions:
        metadata = row.get("metadata")
        if not isinstance(metadata, dict) or not metadata.get("evidence_ids"):
            raise ValueError("Every question needs explicit normalized evidence links")
        selected = [ids.get(identifier) for identifier in metadata["evidence_ids"]]
        if any(entry is None for entry in selected):
            raise ValueError("Question refers to missing evidence")
        if any(not evidence_belongs_to(row, entry, shared) for entry in selected):
            raise ValueError("Question evidence must remain within its original source group")
        if any(
            entry["official_split"] != metadata.get("official_split")
            and not (row.get("source") in shared and entry["official_split"] == SHARED_CORPUS_SPLIT)
            for entry in selected
        ):
            raise ValueError("Question and evidence disagree about the original split")
    held_out = set(manifest.get("s4_held_out_groups") or ())
    if held_out - {f"{entry['source']}:{entry['group_id']}" for entry in evidence}:
        raise ValueError("A declared held-out lesson group has no curriculum evidence")
    if set(manifest.get("s4_held_out_evidence_ids") or ()) - set(ids):
        raise ValueError("A declared held-out evidence entry is not in the curriculum")
    return manifest, questions, evidence


def held_out_evidence_ids(manifest: dict, evidence: list[dict]) -> set[str]:
    """The evidence the corpus leaves out for S4: listed by id from schema 3, by lesson group before."""
    if "s4_held_out_evidence_ids" in manifest:
        return set(manifest["s4_held_out_evidence_ids"])
    groups = set(manifest.get("s4_held_out_groups") or ())
    return {entry["evidence_id"] for entry in evidence if f"{entry['source']}:{entry['group_id']}" in groups}


def _write_rows(path: Path, rows: list[dict]) -> dict:
    digest = hashlib.sha256()
    with path.open("xb") as stream:
        for row in rows:
            raw = canonical_bytes(row)
            digest.update(raw)
            stream.write(raw)
    return {"file": path.name, "count": len(rows), "sha256": digest.hexdigest()}


def import_public_curriculum(
    directory: str | Path,
    output_dir: str | Path,
    *,
    prefix: str,
    chunk_words: int = 150,
    dry_run: bool = False,
) -> dict:
    """Create only new rows and new link artifacts under a unique prefix."""
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 _.\-]{0,59}", prefix):
        raise ValueError("Use a new 1–60-character alphanumeric curriculum prefix")
    if isinstance(chunk_words, bool) or not 25 <= chunk_words <= 500:
        raise ValueError("chunk_words must be between 25 and 500")
    output = Path(output_dir)
    if output.exists():
        raise ValueError("Output directory exists; curriculum artifacts cannot be overwritten")
    manifest, questions, evidence = verify_normalized_bundle(directory)
    subject_name = f"{prefix} public science (unreviewed)"
    subject_code = f"public-{slugify(prefix)[:34]}-{sha256(prefix.encode())[:8]}"
    corpus_name = f"{prefix} public corpus"
    if (
        Subject.objects.filter(name=subject_name).exists()
        or Subject.objects.filter(code=subject_code).exists()
        or Textbook.objects.filter(title__startswith=prefix + " ").exists()
        or CorpusVersion.objects.filter(name=corpus_name).exists()
    ):
        raise ValueError("This curriculum prefix already exists; existing rows will not be changed")
    grouped = defaultdict(list)
    for entry in evidence:
        grouped[(entry["source"], entry["group_id"])].append(entry)
    counts = {
        "questions": len(questions),
        "evidence": len(evidence),
        "groups": len(grouped),
        "textbooks": len({entry["source"] for entry in evidence}),
        "chunks": sum(len(_chunk_text(entry["text"], chunk_words)) for entry in evidence),
    }
    if dry_run:
        return {
            "dry_run": True,
            "counts": counts,
            "prefix": prefix,
            "normalization_manifest_sha256": manifest["manifest_sha256"],
            "writes_performed": False,
        }
    with transaction.atomic():
        subject = Subject.objects.create(name=subject_name, code=subject_code)
        books = {}
        for source in sorted({entry["source"] for entry in evidence}):
            books[source] = Textbook.objects.create(
                subject=subject,
                title=f"{prefix} {source} evidence excerpts",
                source=source,
                grade_level=None,
                license_note=manifest["sources"][source]["license"],
                status=Textbook.Status.READY,
            )
        chapters, group_to_chapter, next_chapter = [], {}, defaultdict(int)
        for source, group in sorted(grouped):
            next_chapter[source] += 1
            if next_chapter[source] > 32767:
                raise ValueError("Too many source groups for a single database textbook")
            chapter = Chapter(
                textbook=books[source],
                number=next_chapter[source],
                order=next_chapter[source],
                title=f"{source} source group {group}"[:300],
            )
            chapters.append(chapter)
            group_to_chapter[(source, group)] = chapter
        Chapter.objects.bulk_create(chapters, batch_size=1000)
        lessons, evidence_to_lesson = [], {}
        for group_key in sorted(grouped):
            for order, entry in enumerate(sorted(grouped[group_key], key=lambda row: row["evidence_id"]), 1):
                lesson = Lesson(
                    chapter=group_to_chapter[group_key], title=str(entry["title"])[:300], order=order
                )
                lessons.append(lesson)
                evidence_to_lesson[entry["evidence_id"]] = lesson
        Lesson.objects.bulk_create(lessons, batch_size=1000)
        chunks, chunks_by_evidence = [], defaultdict(list)
        for entry in evidence:
            for order, text in enumerate(_chunk_text(entry["text"], chunk_words), 1):
                chunk = Chunk(
                    lesson=evidence_to_lesson[entry["evidence_id"]],
                    order=order,
                    text=text,
                    word_count=len(text.split()),
                    metadata={
                        **{
                            key: value
                            for key, value in entry["metadata"].items()
                            if key in SOURCE_PROVENANCE_KEYS
                        },
                        "evidence_id": entry["evidence_id"],
                        "group_id": entry["group_id"],
                        "source": entry["source"],
                        "evidence_text_sha256": entry["text_sha256"],
                        "normalization_manifest_sha256": manifest["manifest_sha256"],
                        "content_source": "upstream_textbook_support_or_fact_only",
                        "qa_fields_excluded": True,
                        "review_status": "unreviewed_public_curriculum",
                    },
                )
                chunks.append(chunk)
                chunks_by_evidence[entry["evidence_id"]].append(chunk)
        Chunk.objects.bulk_create(chunks, batch_size=1000)
        corpus = CorpusVersion.objects.create(
            name=corpus_name, chunk_size_words=chunk_words, status=CorpusVersion.Status.DRAFT
        )
        corpus.textbooks.set(books.values())
        # S4: the lessons the normalization held out of the syllabus (and, from schema 3, every
        # copy of their text) stay out of retrieval.
        held_out_ids = held_out_evidence_ids(manifest, evidence)
        held_out_lessons = [
            evidence_to_lesson[entry["evidence_id"]]
            for entry in evidence
            if entry["evidence_id"] in held_out_ids
        ]
        corpus.held_out_lessons.set(held_out_lessons)
        mapping = []
        for entry in evidence:
            lesson = evidence_to_lesson[entry["evidence_id"]]
            mapping.append(
                {
                    "evidence_id": entry["evidence_id"],
                    "source": entry["source"],
                    "group_id": entry["group_id"],
                    "text_sha256": entry["text_sha256"],
                    "textbook_id": books[entry["source"]].pk,
                    "chapter_id": lesson.chapter_id,
                    "chapter_number": lesson.chapter.number,
                    "lesson_id": lesson.pk,
                    "chunk_ids": [chunk.pk for chunk in chunks_by_evidence[entry["evidence_id"]]],
                }
            )
        mapping.sort(key=lambda row: row["evidence_id"])
        mapping_hash = sha256(b"".join(canonical_bytes(row) for row in mapping))
        linked = []
        for row in questions:
            entries = [evidence_to_lesson[identifier] for identifier in row["metadata"]["evidence_ids"]]
            chapter = entries[0].chapter
            linked.append(
                {
                    **row,
                    "textbook_id": chapter.textbook_id,
                    "scope_max_chapter": chapter.number,
                    "lesson_id": entries[0].pk,
                    "metadata": {
                        **row["metadata"],
                        "requires_slice_review": True,
                        "scope_not_validated": True,
                        "scope_max_chapter_id": chapter.pk,
                        "linked_evidence_lesson_ids": [lesson.pk for lesson in entries],
                        "corpus_version_id": corpus.pk,
                        "curriculum_mapping_sha256": mapping_hash,
                        "normalization_manifest_sha256": manifest["manifest_sha256"],
                        "scope_assignment_method": "mechanical_source_group_order_not_validated_syllabus",
                    },
                }
            )
        output.mkdir(parents=True, exist_ok=False)
        mapping_info = _write_rows(output / "evidence-db-map.jsonl", mapping)
        linked_info = _write_rows(output / "linked-questions.jsonl", linked)
        result = {
            "schema_version": 1,
            "prefix": prefix,
            "subject_id": subject.pk,
            "textbook_ids": {source: book.pk for source, book in books.items()},
            "corpus_version_id": corpus.pk,
            "normalization_manifest_sha256": manifest["manifest_sha256"],
            "counts": {**counts, "held_out_lessons": len(held_out_lessons)},
            "held_out_lesson_ids": sorted(lesson.pk for lesson in held_out_lessons),
            "files": {mapping_info["file"]: mapping_info, linked_info["file"]: linked_info},
            "research_ready": False,
            "status": "new_provisional_evidence_only_curriculum",
            "notes": [
                "No research datasets or human labels were created.",
                "Only evidence text became chunks; questions, choices and gold remain outside the corpus.",
                "Chapter order and scopes are mechanical source-group mappings, not pedagogical annotations.",
                "Review slice/scope/answerability/premise labels before any strict research experiment.",
                "Corpus remains draft; freeze separately after reviewing books and held-out lessons.",
            ],
        }
        result["manifest_sha256"] = sha256(canonical_bytes(result))
        with (output / "curriculum-import-manifest.json").open("xb") as stream:
            stream.write(canonical_bytes(result))
    return result
