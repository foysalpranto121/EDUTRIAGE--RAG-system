"""Export genuinely reviewed questions without rewriting their source release.

This produces a new attributed JSONL input for ``import_edurel``. It neither
freezes the provisional curriculum nor claims trained/evaluated research
evidence. Human decisions and their source snapshots are revalidated at export.
"""

from __future__ import annotations

from collections import Counter
from copy import deepcopy

from django.core.exceptions import ObjectDoesNotExist, ValidationError
from edutriage_core.datasets.release import canonical_bytes, sha256

from apps.curriculum.models import Chapter

from .review_service import public_review_snapshot, validate_review_decision


def _reviewed_record(item, decision, snapshot: dict, labels: dict) -> dict:
    record = deepcopy(snapshot["record"])
    chapter = Chapter.objects.select_related("textbook").get(pk=labels["scope_max_chapter_id"])
    corrected = {
        key: labels[key]
        for key in (
            "slice",
            "is_answerable",
            "has_false_premise",
            "false_premise_statement",
            "gold_answer",
            "gold_option",
        )
    }
    original_labels = {
        key: deepcopy(record.get(key)) for key in (*corrected, "textbook_id", "scope_max_chapter")
    }
    original_metadata = deepcopy(record.get("metadata") or {})
    record.update(corrected)
    record["textbook_id"] = chapter.textbook_id
    record["scope_max_chapter"] = chapter.number
    record["metadata"] = {
        **original_metadata,
        "requires_slice_review": False,
        "scope_not_validated": False,
        "answerability_not_validated": False,
        "premise_not_validated": False,
        "scope_max_chapter_id": chapter.pk,
        "scope_assignment_method": "human_reviewed_and_independently_adjudicated_v1",
        "dataset_review": {
            "protocol": "dataset_review_v1",
            "task_id": item.task_id,
            "annotation_item_id": item.pk,
            "decision_id": decision.pk,
            "source_sha256": decision.source_sha256,
            "review_sha256": decision.review_sha256,
            "source_record_sha256": snapshot["record_sha256"],
            "source_manifest_sha256": snapshot["source_manifest_sha256"],
            "supporting_annotations": deepcopy(decision.supporting_annotations),
            "adjudicated_by_id": decision.adjudicated_by_id,
            "adjudicated_at": decision.created_at.isoformat(),
            "rationale": decision.rationale,
            "original_labels": original_labels,
            "original_scope_max_chapter_id": original_metadata.get("scope_max_chapter_id"),
            "evidence_verified": True,
            "scope_verified": True,
        },
    }
    return record


def build_reviewed_records(task, *, allow_partial: bool = False) -> tuple[list[dict], dict]:
    """Return ``(approved_records, manifest)`` after rechecking every decision.

    A rejected item is resolved but excluded. By default *any* unadjudicated
    item blocks the export. ``allow_partial`` is an explicit subset export,
    never a declaration that the entire campaign or benchmark is complete.
    """
    if task.type != "dataset_review" or (task.label_schema or {}).get("kind") != "dataset_review":
        raise ValidationError("Use a prepared dataset-review task, not a generic annotation task.")
    items = task.items.select_related("review_decision__adjudicated_by").order_by("display_order", "id")
    records, audits, source_manifests = [], [], set()
    counts = Counter(total=0, approved=0, rejected=0, pending=0)
    for item in items.iterator(chunk_size=200):
        counts["total"] += 1
        snapshot = public_review_snapshot(item)
        source_manifests.add(snapshot["source_manifest_sha256"])
        try:
            decision = item.review_decision
        except ObjectDoesNotExist:
            counts["pending"] += 1
            continue
        labels = validate_review_decision(decision)
        audits.append(
            {
                "item_id": item.pk,
                "decision_id": decision.pk,
                "source_sha256": decision.source_sha256,
                "review_sha256": decision.review_sha256,
                "decision": labels["decision"],
                "supporting_annotations": decision.supporting_annotations,
                "adjudicated_by_id": decision.adjudicated_by_id,
                "adjudicated_at": decision.created_at.isoformat(),
            }
        )
        if labels["decision"] == "reject":
            counts["rejected"] += 1
            continue
        records.append(_reviewed_record(item, decision, snapshot, labels))
        counts["approved"] += 1
    if not counts["total"]:
        raise ValidationError("The dataset-review task contains no source questions.")
    if counts["pending"] and not allow_partial:
        raise ValidationError(
            f"{counts['pending']} questions are not independently adjudicated; "
            "finish review or explicitly use --allow-partial for a reviewed subset."
        )
    if not records:
        raise ValidationError("No independently approved questions are available to export.")
    if len(source_manifests) != 1:
        raise ValidationError("A review campaign cannot mix source-import manifest identities.")
    data = b"".join(canonical_bytes(record) for record in records)
    manifest = {
        "schema_version": 1,
        "kind": "human_reviewed_question_export_v1",
        "task_id": task.pk,
        "source_manifest_sha256": next(iter(source_manifests)),
        "counts": dict(counts),
        "allow_partial": bool(allow_partial),
        "campaign_complete": not counts["pending"],
        "records_sha256": sha256(data),
        "review_decisions_sha256": sha256(canonical_bytes(audits)),
        "splits": dict(sorted(Counter(row["split"] for row in records).items())),
        "slices": dict(sorted(Counter(row["slice"] for row in records).items())),
        "calibration_roles": dict(
            sorted(
                Counter(
                    row["metadata"]["calibration_role"] for row in records if row["split"] == "calibration"
                ).items()
            )
        ),
        "research_ready": False,
        "status": "reviewed_question_export_not_frozen_corpus_or_benchmark_evidence",
        "notes": [
            "Only independently adjudicated approved records are exported.",
            "Rejected and pending questions never become reviewed records.",
            "Original identifiers, source groups, official splits, calibration roles and licenses "
            "are retained.",
            "The original provisional corpus and source files were not modified or frozen.",
            "Import this attributed input into a new release only after separately reviewing its corpus.",
        ],
    }
    manifest["manifest_sha256"] = sha256(canonical_bytes(manifest))
    return records, manifest
