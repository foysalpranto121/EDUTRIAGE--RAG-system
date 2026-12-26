"""Prepare human review of public questions without inventing approvals or labels."""

from __future__ import annotations

import hashlib
import json
from collections import Counter, defaultdict
from itertools import islice
from pathlib import Path

from django.contrib.auth import get_user_model
from django.db import transaction
from edutriage_core.datasets.release import canonical_bytes, sha256

from apps.curriculum.ingest import _chunk_text
from apps.curriculum.models import Chapter, Chunk, CorpusVersion
from apps.curriculum.public_import import evidence_belongs_to, shared_corpus_sources, verify_normalized_bundle

from .models import AnnotationItem, AnnotationTask, Assignment
from .pool_screening import PoolScreening

REVIEW_TYPE = "dataset_review"
LINK_FILES = {"linked-questions.jsonl", "evidence-db-map.jsonl"}


def _read_rows(path: Path, expected: dict) -> list[dict]:
    raw = path.read_bytes()
    if sha256(raw) != expected.get("sha256"):
        raise ValueError(f"Public curriculum file checksum mismatch: {path.name}")
    rows = [json.loads(line) for line in raw.decode("utf-8").splitlines() if line.strip()]
    if len(rows) != expected.get("count") or any(not isinstance(row, dict) for row in rows):
        raise ValueError(f"Public curriculum record count/type mismatch: {path.name}")
    return rows


def _normalization_directory(directory: Path, supplied, expected_hash: str) -> Path:
    if supplied is not None:
        return Path(supplied)
    matches = []
    for candidate in directory.parent.iterdir():
        manifest = candidate / "normalization-manifest.json"
        if candidate.is_dir() and manifest.is_file():
            value = json.loads(manifest.read_text(encoding="utf-8"))
            if value.get("manifest_sha256") == expected_hash:
                matches.append(candidate)
    if len(matches) != 1:
        raise ValueError("Supply --normalized-bundle pointing to the exact original normalized evidence")
    return matches[0]


def verify_imported_public_bundle(directory, normalized_directory=None) -> dict:
    """Check source files, original evidence and current DB chunks before writes."""
    root = Path(directory)
    manifest = json.loads((root / "curriculum-import-manifest.json").read_text(encoding="utf-8"))
    body = {key: value for key, value in manifest.items() if key != "manifest_sha256"}
    if manifest.get("schema_version") != 1 or manifest.get("manifest_sha256") != sha256(
        canonical_bytes(body)
    ):
        raise ValueError("Public curriculum import manifest checksum/schema mismatch")
    if set(manifest.get("files", {})) != LINK_FILES:
        raise ValueError("Public curriculum manifest must describe the two expected link files")
    files = manifest["files"]
    rows = _read_rows(root / "linked-questions.jsonl", files["linked-questions.jsonl"])
    mapping = _read_rows(root / "evidence-db-map.jsonl", files["evidence-db-map.jsonl"])
    if not rows or not mapping:
        raise ValueError("Dataset review requires nonempty public questions and evidence")
    expected_normalized = manifest.get("normalization_manifest_sha256")
    normalized_dir = _normalization_directory(root, normalized_directory, expected_normalized)
    normalized, original_questions, evidence = verify_normalized_bundle(normalized_dir)
    if normalized.get("manifest_sha256") != expected_normalized:
        raise ValueError("Normalized evidence belongs to a different public curriculum import")
    shared = shared_corpus_sources(normalized)
    original_by_id = {(row["source"], row["external_id"]): row for row in original_questions}
    if len(original_by_id) != len(original_questions):
        raise ValueError("Original public question identifiers are duplicated")
    try:
        corpus = CorpusVersion.objects.get(pk=manifest.get("corpus_version_id"))
    except CorpusVersion.DoesNotExist as exc:
        raise ValueError("Imported public corpus no longer exists") from exc
    books = {book.pk: book for book in corpus.textbooks.all()}
    if set(books) != set(manifest.get("textbook_ids", {}).values()):
        raise ValueError("Public corpus textbook membership changed after import")
    for source, identifier in manifest["textbook_ids"].items():
        if books[identifier].source != source:
            raise ValueError("Public textbook source attribution changed after import")
    chunks = list(
        Chunk.objects.filter(lesson__chapter__textbook_id__in=books)
        .select_related("lesson__chapter")
        .order_by("lesson_id", "order", "id")
    )
    by_lesson = defaultdict(list)
    for chunk in chunks:
        by_lesson[chunk.lesson_id].append(chunk)
    chapters = {chapter.pk: chapter for chapter in Chapter.objects.filter(textbook_id__in=books)}
    evidence_by_id = {entry["evidence_id"]: entry for entry in evidence}
    mapped, used_lessons = {}, set()
    for entry in mapping:
        identifier = entry.get("evidence_id")
        original = evidence_by_id.get(identifier)
        if original is None or identifier in mapped:
            raise ValueError("Imported evidence identities are missing or duplicated")
        lesson_id = entry.get("lesson_id")
        if lesson_id in used_lessons:
            raise ValueError("Different evidence records cannot share an imported lesson")
        used_lessons.add(lesson_id)
        selected = by_lesson.get(lesson_id, [])
        expected_texts = _chunk_text(original["text"], corpus.chunk_size_words)
        if (
            [chunk.pk for chunk in selected] != entry.get("chunk_ids")
            or [chunk.order for chunk in selected] != list(range(1, len(expected_texts) + 1))
            or [chunk.text for chunk in selected] != expected_texts
            or entry.get("text_sha256") != original["text_sha256"]
            or entry.get("source") != original["source"]
            or entry.get("group_id") != original["group_id"]
        ):
            raise ValueError("Imported evidence text, order or mapping changed after import")
        chapter = chapters.get(entry.get("chapter_id"))
        if (
            chapter is None
            or chapter.textbook_id != entry.get("textbook_id")
            or chapter.number != entry.get("chapter_number")
            or books[chapter.textbook_id].source != original["source"]
            or any(chunk.lesson.chapter_id != chapter.pk for chunk in selected)
        ):
            raise ValueError("Imported evidence chapter/textbook mapping changed after import")
        for chunk in selected:
            metadata = chunk.metadata or {}
            if (
                metadata.get("evidence_id") != identifier
                or metadata.get("source") != original["source"]
                or metadata.get("group_id") != original["group_id"]
                or metadata.get("evidence_text_sha256") != original["text_sha256"]
                or metadata.get("normalization_manifest_sha256") != expected_normalized
                or metadata.get("qa_fields_excluded") is not True
            ):
                raise ValueError("Imported chunk provenance changed after import")
        mapped[identifier] = {"mapping": entry, "chunks": selected}
    if set(mapped) != set(evidence_by_id) or set(by_lesson) != used_lessons:
        raise ValueError("Public curriculum gained or lost evidence lessons after import")
    seen = set()
    for row in rows:
        key = (row.get("source"), row.get("external_id"))
        original = original_by_id.get(key)
        if key in seen or original is None:
            raise ValueError("Public question identity is missing or duplicated")
        seen.add(key)
        # Import only adds the explicit local curriculum linkage below.
        original_view = {
            k: v
            for k, v in row.items()
            if k not in {"metadata", "textbook_id", "scope_max_chapter", "lesson_id"}
        }
        expected_view = {k: v for k, v in original.items() if k != "metadata"}
        if original_view != expected_view:
            raise ValueError("Linked public question changed from its original normalized source")
        metadata = row.get("metadata", {})
        if not isinstance(metadata, dict) or any(
            metadata.get(k) != v for k, v in original["metadata"].items()
        ):
            raise ValueError("Linked public question lost original provenance")
        ids = metadata.get("evidence_ids", [])
        if not ids or any(identifier not in mapped for identifier in ids):
            raise ValueError("Public question has invalid evidence identities")
        entries = [mapped[identifier]["mapping"] for identifier in ids]
        first = entries[0]
        if (
            metadata.get("requires_slice_review") is not True
            or metadata.get("scope_not_validated") is not True
            or metadata.get("corpus_version_id") != corpus.pk
            or metadata.get("curriculum_mapping_sha256") != files["evidence-db-map.jsonl"]["sha256"]
            or metadata.get("normalization_manifest_sha256") != expected_normalized
            or row.get("textbook_id") != first["textbook_id"]
            or row.get("lesson_id") != first["lesson_id"]
            or row.get("scope_max_chapter") != first["chapter_number"]
            or metadata.get("scope_max_chapter_id") != first["chapter_id"]
            or metadata.get("linked_evidence_lesson_ids") != [entry["lesson_id"] for entry in entries]
            or any(not evidence_belongs_to(row, entry, shared) for entry in entries)
        ):
            raise ValueError("Public question curriculum scope/linkage changed after import")
    if seen != set(original_by_id):
        raise ValueError("Linked public questions no longer match the complete normalized source")
    return {
        "manifest": manifest,
        "records": rows,
        "corpus": corpus,
        "books": books,
        "chapters": chapters,
        "evidence": mapped,
    }


def public_review_payload(row: dict, verified: dict) -> dict:
    manifest, corpus = verified["manifest"], verified["corpus"]
    book = verified["books"][row["textbook_id"]]
    chapter = verified["chapters"][row["metadata"]["scope_max_chapter_id"]]
    evidence = []
    for identifier in row["metadata"]["evidence_ids"]:
        for chunk in verified["evidence"][identifier]["chunks"]:
            evidence.append(
                {
                    "chunk_id": chunk.pk,
                    "lesson_id": chunk.lesson_id,
                    "chapter_id": chunk.lesson.chapter_id,
                    "text": chunk.text,
                    "source": row["source"],
                    "text_sha256": sha256(chunk.text.encode("utf-8")),
                    "metadata": chunk.metadata,
                    "metadata_sha256": sha256(canonical_bytes(chunk.metadata)),
                }
            )
    snapshot = {
        "schema_version": 1,
        "record": row,
        "record_sha256": sha256(canonical_bytes(row)),
        "corpus_version_id": corpus.pk,
        "source_manifest_sha256": manifest["manifest_sha256"],
        "textbook": {"id": book.pk, "title": book.title},
        "original_scope": {"id": chapter.pk, "number": chapter.number, "title": chapter.title},
        "evidence": evidence,
    }
    snapshot["snapshot_sha256"] = sha256(canonical_bytes(snapshot))
    return {
        "question": row["question"],
        "options": row.get("options", []),
        "gold_answer": row.get("gold_answer", ""),
        "public_review": snapshot,
        "evidence": [{"text": entry["text"], "source": entry["source"]} for entry in evidence],
    }


def _annotators(emails) -> list:
    normalized = [str(email).strip().casefold() for email in emails]
    if len(set(normalized)) != len(normalized):
        raise ValueError("Provide distinct annotator accounts")
    users = []
    user_model = get_user_model()
    for email in normalized:
        user = user_model.objects.filter(email__iexact=email, is_active=True).first()
        if user is None or user.role not in {user_model.Role.ANNOTATOR, user_model.Role.RESEARCHER}:
            raise ValueError("Every reviewer must be an existing active annotator or researcher account")
        users.append(user)
    return users


def prepare_dataset_review(
    directory,
    *,
    normalized_directory=None,
    title=None,
    seed=42,
    limit=None,
    annotator_emails=(),
    activate=False,
    dry_run=False,
    created_by=None,
    quotas=None,
    pool_quotas=None,
    audit=None,
    screening=None,
) -> dict:
    """Create a dataset-review campaign over imported public questions.

    ``quotas`` maps ``"S1:test"``-style slice/split keys to item counts, so a
    campaign reviews the proposal's slice mix instead of a uniform sample of
    a source-heavy pool.  Selection within each stratum follows the same
    seeded hash order, never model outcomes.  Set quotas above the targets:
    reviewers reject unusable items.

    ``pool_quotas`` fixes a release pool of strata that keep their upstream
    gold (S1/S2) instead of being reviewed in full, and ``audit`` (slice ->
    count) puts a seeded random sample of that pool into the campaign.  The
    pool and the audit sample are recorded in the protocol, so a release
    built later can prove the audit was drawn from exactly what it releases.

    ``screening`` is a file with a keep/remove outcome for each pool candidate
    (see ``pool_screening``).  Removed candidates are passed over before the
    audit sample is drawn; the other strata are untouched.
    """
    if type(seed) is not int or (limit is not None and (type(limit) is not int or limit < 1)):
        raise ValueError("Use an integer seed and a positive optional limit")
    quotas, pool_quotas, audit = dict(quotas or {}), dict(pool_quotas or {}), dict(audit or {})
    for key, count in (*quotas.items(), *pool_quotas.items()):
        slice_, _, split = str(key).partition(":")
        if slice_ not in {"S1", "S2", "S3", "S4", "S5"} or not split or type(count) is not int or count < 1:
            raise ValueError("Quotas look like S1:test=1300 with a positive count")
    if set(quotas) & set(pool_quotas):
        raise ValueError("A stratum is either reviewed in full or part of the audited pool, not both")
    pool_slices = {key.partition(":")[0] for key in pool_quotas}
    if any(slice_ not in pool_slices or type(size) is not int or size < 1 for slice_, size in audit.items()):
        raise ValueError("Audit sizes look like S1=100 and must name a slice of the pool")
    if pool_quotas and (limit is not None or not audit or set(audit) != pool_slices):
        raise ValueError("A release pool needs an audit size for each pool slice and no --limit")
    if screening is not None and not pool_quotas:
        raise ValueError("A pool screening needs a release pool")
    users = _annotators(annotator_emails)
    if activate and len(users) < 2:
        raise ValueError("Activating dataset review requires at least two distinct active reviewers")
    if created_by is not None and (not created_by.is_active or not created_by.has_role("researcher")):
        raise ValueError("The campaign creator must be an active researcher or administrator")
    verified = verify_imported_public_bundle(directory, normalized_directory)
    manifest = verified["manifest"]
    records = sorted(
        verified["records"],
        key=lambda row: (
            hashlib.sha256(canonical_bytes([seed, row["source"], row["external_id"]])).hexdigest(),
            row["source"],
            row["external_id"],
        ),
    )
    screened = None
    if screening is not None:
        screened = PoolScreening(screening, manifest["files"]["linked-questions.jsonl"]["sha256"])
    available, taken, pool, audited = Counter(), Counter(), [], []
    all_quotas = {**quotas, **pool_quotas}
    if all_quotas:
        stratified = []
        for row in records:
            key = f"{row.get('slice')}:{row.get('split')}"
            available[key] += 1
            if taken[key] >= all_quotas.get(key, 0):
                continue
            if key in pool_quotas and screened and not screened.keeps(row):
                continue
            taken[key] += 1
            (pool if key in pool_quotas else stratified).append(row)
        for slice_, size in sorted(audit.items()):
            candidates = sorted(
                (row for row in pool if row.get("slice") == slice_),
                key=lambda row: sha256(
                    canonical_bytes(["audit-v1", seed, row["source"], row["external_id"]])
                ),
            )
            if len(candidates) < size:
                raise ValueError(f"The {slice_} pool holds only {len(candidates)} questions to audit")
            audited.extend(candidates[:size])
        campaign_keys = {(row["source"], row["external_id"]) for row in (*stratified, *audited)}
        records = [row for row in records if (row["source"], row["external_id"]) in campaign_keys]
    if limit is not None:
        records = records[:limit]
    selection_hash = sha256(canonical_bytes([sha256(canonical_bytes(row)) for row in records]))
    protocol = {
        "version": 1,
        "required_reviewers": 2,
        "source_manifest_sha256": manifest["manifest_sha256"],
        "corpus_version_id": verified["corpus"].pk,
        "linked_questions_sha256": manifest["files"]["linked-questions.jsonl"]["sha256"],
        "seed": seed,
        "limit": limit,
        "selection_sha256": selection_hash,
        "selection_method": (
            "sha256_seed_stratified_quota_with_screened_audited_release_pool_v1"
            if screened
            else "sha256_seed_stratified_quota_with_audited_release_pool_v1"
            if pool_quotas
            else "sha256_seed_stratified_slice_split_quota_v1"
            if quotas
            else "sha256_seed_source_original_id_no_model_outcomes"
        ),
    }
    if quotas:
        protocol["quotas"] = dict(sorted(quotas.items()))
    if pool_quotas:
        protocol["release_pool"] = {
            "quotas": dict(sorted(pool_quotas.items())),
            "audit_sizes": dict(sorted(audit.items())),
            "audit_method": "sha256_seed_audit_v1_within_pool_slice",
            "record_keys": sorted([row["source"], row["external_id"]] for row in pool),
            "audit_record_keys": sorted([row["source"], row["external_id"]] for row in audited),
            "selection_sha256": sha256(canonical_bytes([sha256(canonical_bytes(row)) for row in pool])),
        }
        if screened:
            protocol["release_pool"]["screening"] = screened.record()
    protocol["campaign_sha256"] = sha256(canonical_bytes(protocol))
    title = (
        title or f"Public dataset review {manifest['manifest_sha256'][:12]} ({limit or 'all'}, seed {seed})"
    )
    if not isinstance(title, str) or not title.strip() or len(title) > 200:
        raise ValueError("Use a nonempty review title of at most 200 characters")
    if (
        AnnotationTask.objects.filter(type=REVIEW_TYPE)
        .filter(label_schema__review_protocol__campaign_sha256=protocol["campaign_sha256"])
        .exists()
        or AnnotationTask.objects.filter(type=REVIEW_TYPE, title=title).exists()
    ):
        raise ValueError("This public review campaign already exists; existing work is never overwritten")
    result = {
        "dry_run": dry_run,
        "source_question_count": len(verified["records"]),
        "selected_count": len(records),
        "selected_by_stratum": dict(
            sorted(Counter(f"{row.get('slice')}:{row.get('split')}" for row in records).items())
        ),
        "quota_shortfalls": {
            key: {"quota": count, "available": available[key]}
            | ({"kept": taken[key]} if screened and key in pool_quotas else {})
            for key, count in sorted(all_quotas.items())
            if taken[key] < count
        },
        "release_pool_count": len(pool),
        "release_pool_by_stratum": dict(
            sorted(Counter(f"{row.get('slice')}:{row.get('split')}" for row in pool).items())
        ),
        "audit_by_slice": dict(sorted(Counter(row.get("slice") for row in audited).items())),
        "title": title,
        "status": "active" if activate else "draft",
        "annotator_count": len(users),
        "review_protocol": protocol,
        "research_ready": False,
        "annotations_created": 0,
        "approvals_created": 0,
        "writes_performed": not dry_run,
    }
    if dry_run:
        return result
    with transaction.atomic():
        # The manifest identifies a corpus; serialize preparations for that corpus.
        CorpusVersion.objects.select_for_update().get(pk=verified["corpus"].pk)
        if (
            AnnotationTask.objects.filter(type=REVIEW_TYPE)
            .filter(label_schema__review_protocol__campaign_sha256=protocol["campaign_sha256"])
            .exists()
            or AnnotationTask.objects.filter(type=REVIEW_TYPE, title=title).exists()
        ):
            raise ValueError("This public review campaign already exists; existing work is never overwritten")
        task = AnnotationTask.objects.create(
            type=REVIEW_TYPE,
            title=title,
            created_by=created_by,
            description="Review source gold, learner scope, answerability, premises and S1–S5 labels.",
            guidelines=(
                "Review each public question against the displayed source evidence. "
                "Confirm or correct the answer, learner scope, answerability, "
                "false-premise statement and S1–S5 slice. "
                "Source chapter numbering is mechanical, not a validated pedagogical syllabus. "
                "Every prefilled slice is a provisional candidate; do not infer approval from it or from "
                "an upstream answer key. "
                "S3 (false premise): approve only if the statement is false according to the textbook "
                "and the question really takes it for granted; correct the gold answer to the textbook fact. "
                "S4 (out of syllabus): the question's lesson is held out of the corpus; approve only after "
                "searching the remaining corpus and confirming it cannot answer the question. "
                "Give a rationale; reject unusable or unnatural questions. At least two real reviewers and "
                "researcher adjudication are required before export. No labels or approvals are generated "
                "automatically."
            ),
            label_schema={"kind": REVIEW_TYPE, "allow_comment": True, "review_protocol": protocol},
            blind=False,
            status=AnnotationTask.Status.ACTIVE if activate else AnnotationTask.Status.DRAFT,
        )
        pending = (
            AnnotationItem(task=task, display_order=index, payload=public_review_payload(row, verified))
            for index, row in enumerate(records)
        )
        while batch := list(islice(pending, 500)):
            AnnotationItem.objects.bulk_create(batch, batch_size=500)
        Assignment.objects.bulk_create(
            [Assignment(task=task, annotator=user, target_count=len(records)) for user in users]
        )
        result["task_id"] = task.pk
    return result
