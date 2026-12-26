"""Assemble an EduRel release input from a finished review campaign.

The campaign reviews the false-premise (S3) and out-of-syllabus (S4) strata
in full, as the proposal requires, and audits a seeded random sample of the
release pool of upstream-gold strata (S1/S2).  The pool is released only when
its audit error rate is within the predeclared limit.  The optional far
out-of-syllabus questions enter only with a unanimous human check.

The output is an input file for ``import_edurel``; nothing here writes
database rows, approves anything, or changes the reviewed campaign.
"""

from __future__ import annotations

import hashlib
import json
import math
from collections import Counter
from pathlib import Path

from django.core.exceptions import ObjectDoesNotExist, ValidationError
from edutriage_core.datasets.release import canonical_bytes, question_key, sha256

from apps.curriculum.models import Chapter, CorpusVersion

from .assistance import assistance_summary
from .models import AnnotationTask
from .review_preparation import verify_imported_public_bundle
from .review_release import build_reviewed_records
from .review_service import public_review_snapshot, validate_review_decision

#: A checked label, compared with the upstream label the audit is about.
AUDITED_FIELDS = ("slice", "is_answerable", "has_false_premise", "gold_answer", "gold_option")
FAR_LABEL = "Out of syllabus"


def wilson_upper(errors: int, n: int, z: float = 1.959963984540054) -> float:
    """The upper end of the 95% Wilson score interval for an error rate."""
    if n == 0:
        return 1.0
    p = errors / n
    centre = p + z * z / (2 * n)
    margin = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return min(1.0, (centre + margin) / (1 + z * z / n))


def _same(field: str, original, reviewed) -> bool:
    if field in {"gold_answer"}:
        return question_key(str(original or "")) == question_key(str(reviewed or ""))
    if field == "gold_option":
        return str(original or "").strip().upper() == str(reviewed or "").strip().upper()
    return original == reviewed


def audit_outcomes(task, audit_keys: set[tuple[str, str]]) -> dict[str, dict]:
    """Per pool slice: how many audited questions a reviewer rejected or corrected."""
    counts: dict[str, Counter] = {}
    for item in task.items.select_related("task").order_by("pk"):
        record = public_review_snapshot(item)["record"]
        key = (record["source"], record["external_id"])
        if key not in audit_keys:
            continue
        try:
            labels = validate_review_decision(item.review_decision)
        except ObjectDoesNotExist as exc:
            raise ValidationError(f"Audited question {key} has no final review decision") from exc
        bucket = counts.setdefault(record["slice"], Counter())
        bucket["n"] += 1
        if labels["decision"] == "reject":
            bucket["rejected"] += 1
        elif any(not _same(field, record.get(field), labels[field]) for field in AUDITED_FIELDS):
            bucket["corrected"] += 1
    outcomes = {}
    for slice_, bucket in sorted(counts.items()):
        errors = bucket["rejected"] + bucket["corrected"]
        outcomes[slice_] = {
            "n": bucket["n"],
            "rejected": bucket["rejected"],
            "corrected": bucket["corrected"],
            "error_rate": errors / bucket["n"],
            "error_rate_upper_95_wilson": wilson_upper(errors, bucket["n"]),
        }
    return outcomes


def _pool_selection_sha256(rows: list[dict], seed: int) -> str:
    ordered = sorted(
        rows,
        key=lambda row: (
            hashlib.sha256(canonical_bytes([seed, row["source"], row["external_id"]])).hexdigest(),
            row["source"],
            row["external_id"],
        ),
    )
    return sha256(canonical_bytes([sha256(canonical_bytes(row)) for row in ordered]))


def _far_scope(corpus_version_id: int) -> tuple[int, int]:
    """Far questions are asked of a learner who has studied the whole TQA book."""
    corpus = CorpusVersion.objects.get(pk=corpus_version_id)
    book = corpus.textbooks.filter(source="TQA").order_by("pk").first()
    if book is None:
        raise ValidationError("The review corpus has no TQA textbook to scope far questions to")
    last = Chapter.objects.filter(textbook=book).order_by("-number").first()
    if last is None:
        raise ValidationError("The TQA textbook has no chapters")
    return book.pk, last.number


def far_records(far_file: Path, far_task, corpus_version_id: int) -> tuple[list[dict], dict]:
    """Far out-of-syllabus candidates that every checking annotator (at least two) confirmed."""
    candidates = {}
    for line in Path(far_file).read_text(encoding="utf-8").splitlines():
        if line.strip():
            row = json.loads(line)
            candidates[row["external_id"]] = row
    if far_task.type != AnnotationTask.TaskType.OOS_VERIFICATION:
        raise ValidationError("Far questions are checked in an out-of-syllabus verification task")
    textbook_id, chapter = _far_scope(corpus_version_id)
    kept, counts, seen = [], Counter(), set()
    for item in far_task.items.prefetch_related("annotations").order_by("pk"):
        external_id = (item.payload or {}).get("external_id")
        row = candidates.get(external_id)
        if row is None:
            raise ValidationError(f"Far task item {item.pk} is not in the far candidate file")
        seen.add(external_id)
        if (item.payload or {}).get("question") != row["question"]:
            raise ValidationError(f"Far question {external_id} changed after the task was created")
        labels = [str((annotation.labels or {}).get("label", "")) for annotation in item.annotations.all()]
        counts["checked"] += 1
        if len(labels) < 2:
            counts["fewer_than_two_checks"] += 1
            continue
        if any(label != FAR_LABEL for label in labels):
            counts["not_unanimous"] += 1
            continue
        counts["confirmed"] += 1
        kept.append(
            {
                **row,
                "textbook_id": textbook_id,
                "scope_max_chapter": chapter,
                "metadata": {
                    **row["metadata"],
                    "requires_slice_review": False,
                    "review_basis": "far_out_of_syllabus_unanimous_human_check_v1",
                    "far_check": {"task_id": far_task.pk, "item_id": item.pk, "labels": labels},
                },
            }
        )
    counts["candidates_without_task_item"] = len(set(candidates) - seen)
    return kept, dict(counts)


def assemble_release(
    task,
    linked_directory,
    normalized_directory=None,
    *,
    max_audit_error: float = 0.10,
    far_file=None,
    far_task=None,
) -> tuple[list[dict], dict]:
    """Return ``(records, manifest)`` for ``import_edurel``, or refuse with a reason."""
    if not 0 < max_audit_error < 1:
        raise ValueError("max_audit_error must be in (0, 1)")
    protocol = (task.label_schema or {}).get("review_protocol", {})
    pool_protocol = protocol.get("release_pool")
    if task.type != AnnotationTask.TaskType.DATASET_REVIEW or not pool_protocol:
        raise ValidationError("Use a dataset-review campaign prepared with an audited release pool")
    reviewed, review_manifest = build_reviewed_records(task)
    pool_keys = {tuple(key) for key in pool_protocol["record_keys"]}
    audit_keys = {tuple(key) for key in pool_protocol["audit_record_keys"]}
    outcomes = audit_outcomes(task, audit_keys)
    if set(outcomes) != set(pool_protocol["audit_sizes"]) or any(
        outcomes[slice_]["n"] != size for slice_, size in pool_protocol["audit_sizes"].items()
    ):
        raise ValidationError("The campaign does not hold the complete declared audit sample")
    failed = {slice_: row for slice_, row in outcomes.items() if row["error_rate"] > max_audit_error}
    if failed:
        rates = ", ".join(f"{slice_} {row['error_rate']:.1%}" for slice_, row in sorted(failed.items()))
        raise ValidationError(
            f"Audit error rate above {max_audit_error:.0%} ({rates}): review those slices in full instead"
        )

    verified = verify_imported_public_bundle(linked_directory, normalized_directory)
    if verified["manifest"]["manifest_sha256"] != protocol["source_manifest_sha256"]:
        raise ValidationError("The linked bundle is not the one this campaign was prepared from")
    by_key = {(row["source"], row["external_id"]): row for row in verified["records"]}
    missing = pool_keys - set(by_key)
    if missing:
        raise ValidationError(f"{len(missing)} release-pool questions are missing from the linked bundle")
    pool_rows = [by_key[key] for key in pool_keys]
    if _pool_selection_sha256(pool_rows, protocol["seed"]) != pool_protocol["selection_sha256"]:
        raise ValidationError("The release pool no longer matches the questions selected for the campaign")

    audit_summary = {
        "task_id": task.pk,
        "campaign_sha256": protocol["campaign_sha256"],
        "max_error_rate": max_audit_error,
        "outcomes": outcomes,
    }
    # Reviewers may have seen a model's suggested labels; say so per question and in the manifest.
    assistance = assistance_summary(task)
    assisted_keys = {
        (
            item.payload["public_review"]["record"]["source"],
            item.payload["public_review"]["record"]["external_id"],
        )
        for item in task.items.all()
        if isinstance((item.payload or {}).get("assistance"), dict)
    }
    records = []
    for row in reviewed:
        records.append(
            {
                **row,
                "metadata": {
                    **row["metadata"],
                    "review_basis": "human_reviewed_and_adjudicated_v1",
                    "reviewers_saw_model_suggestion": (row["source"], row["external_id"]) in assisted_keys,
                },
            }
        )
    for key in sorted(pool_keys - audit_keys):
        row = by_key[key]
        records.append(
            {
                **row,
                "metadata": {
                    **row["metadata"],
                    "requires_slice_review": False,
                    "slice_label_status": "upstream_gold_audited",
                    "review_basis": "upstream_gold_with_human_audit_v1",
                    "audit": {**audit_summary, "outcome": outcomes[row["slice"]]},
                },
            }
        )
    far_summary = None
    if far_file is not None or far_task is not None:
        if far_file is None or far_task is None:
            raise ValueError("Give both the far candidate file and its verification task")
        far, far_summary = far_records(Path(far_file), far_task, protocol["corpus_version_id"])
        records.extend(far)
    records.sort(key=lambda row: (row["split"], row["source"], row["external_id"]))
    manifest = {
        "schema_version": 1,
        "kind": "edurel_release_input_reviewed_strata_audited_pool_v1",
        "review_task_id": task.pk,
        "review_campaign_sha256": protocol["campaign_sha256"],
        "review_export_manifest_sha256": review_manifest["manifest_sha256"],
        "source_manifest_sha256": protocol["source_manifest_sha256"],
        "corpus_version_id": protocol["corpus_version_id"],
        "audit": audit_summary,
        "pool_screening": pool_protocol.get("screening"),
        "far_out_of_syllabus": far_summary,
        "record_count": len(records),
        "by_basis": dict(sorted(Counter(row["metadata"]["review_basis"] for row in records).items())),
        "by_slice_split": dict(sorted(Counter(f"{row['slice']}:{row['split']}" for row in records).items())),
        "records_sha256": sha256(b"".join(canonical_bytes(row) for row in records)),
        "research_ready": False,
        "status": "release_input_not_yet_frozen_or_imported",
        "notes": [
            "S3/S4 and the audit sample were reviewed by two people and adjudicated.",
            "The rest of the release pool keeps its upstream gold; the audit bounds its error rate.",
            "Far out-of-syllabus questions need a unanimous check by at least two annotators.",
            "Freeze and import with import_edurel against the frozen reviewed corpus.",
        ],
        "model_assistance": assistance,
    }
    if screening := manifest["pool_screening"]:
        strata = screening["candidates"].values()
        read, kept = sum(row["read"] for row in strata), sum(row["kept"] for row in strata)
        manifest["notes"].insert(
            1,
            f"Before the audit sample was drawn, a model ({screening['model']}) read {read} S1/S2 "
            f"candidates in seeded order and removed {read - kept}; the pool and its audit cover the "
            f"{kept} it kept.",
        )
    if assistance["items_with_suggestion"]:
        manifest["notes"].insert(
            1,
            f"Reviewers saw model-suggested labels for {assistance['items_with_suggestion']} of "
            f"{assistance['items']} questions ({', '.join(assistance['models'])}); "
            f"{assistance['human_reviews_matching_suggestion']} of "
            f"{assistance['human_reviews_of_assisted_items']} human reviews matched the suggestion.",
        )
    manifest["manifest_sha256"] = sha256(canonical_bytes(manifest))
    return records, manifest
