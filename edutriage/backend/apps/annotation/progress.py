"""Live progress of an annotation campaign, for the researcher's progress page.

Everything is read from the database on each request: how many reviews are
done and still needed, which items wait for adjudication, progress per
slice/split stratum, the running S1/S2 audit error rate, reviewer activity
and a throughput-based finish estimate.  Nothing here changes a review.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import timedelta

from django.utils import timezone

from .models import Annotation, AnnotationItem, AnnotationTask, Assignment, DatasetReviewDecision
from .release_assembly import AUDITED_FIELDS, FAR_LABEL, _same, wilson_upper
from .review_queue import queue_summary

#: Below this many adjudicated audit items the running error rate is shown but not judged.
AUDIT_MIN_FOR_STATUS = 10


def _required_reviewers(task) -> int:
    protocol = (task.label_schema or {}).get("review_protocol") or {}
    return int(protocol.get("required_reviewers", 2))


def _throughput(times, remaining_reviews: int, now) -> dict:
    last_hour = sum(1 for moment in times if moment >= now - timedelta(hours=1))
    last_day = sum(1 for moment in times if moment >= now - timedelta(hours=24))
    rate = last_day / 24
    return {
        "last_hour": last_hour,
        "last_24h": last_day,
        "per_hour_24h": round(rate, 2),
        "remaining_reviews": remaining_reviews,
        "eta_hours": round(remaining_reviews / rate, 1) if rate > 0 and remaining_reviews else None,
    }


def _reviewers(task, annotations, now) -> list[dict]:
    by_annotator: dict[int, list] = defaultdict(list)
    for row in annotations:
        by_annotator[row["annotator_id"]].append(row["created_at"])
    total = task.items.count()
    reviewers = []
    for assignment in (
        Assignment.objects.filter(task=task).select_related("annotator").order_by("annotator_id")
    ):
        times = by_annotator.get(assignment.annotator_id, [])
        reviewers.append(
            {
                "id": assignment.annotator_id,
                "name": assignment.annotator.display_name,
                "done": len(times),
                "target": assignment.target_count or total,
                "last_active": max(times).isoformat() if times else None,
                "last_hour": sum(1 for moment in times if moment >= now - timedelta(hours=1)),
            }
        )
    return reviewers


def _audit(task, decisions: dict[int, dict], records: dict[int, dict]) -> list[dict] | None:
    pool = ((task.label_schema or {}).get("review_protocol") or {}).get("release_pool")
    if not pool:
        return None
    audit_keys = {tuple(key) for key in pool["audit_record_keys"]}
    threshold = 0.10
    counts: dict[str, Counter] = {slice_: Counter() for slice_ in pool["audit_sizes"]}
    for item_id, record in records.items():
        if (record.get("source"), record.get("external_id")) not in audit_keys:
            continue
        bucket = counts.setdefault(record.get("slice"), Counter())
        decision = decisions.get(item_id)
        if decision is None:
            continue
        bucket["adjudicated"] += 1
        if decision.get("decision") == "reject":
            bucket["rejected"] += 1
        elif any(not _same(field, record.get(field), decision.get(field)) for field in AUDITED_FIELDS):
            bucket["corrected"] += 1
    rows = []
    for slice_, size in sorted(pool["audit_sizes"].items()):
        bucket = counts[slice_]
        done, errors = bucket["adjudicated"], bucket["rejected"] + bucket["corrected"]
        rate = errors / done if done else None
        if not done:
            state = "not_started"
        elif done >= size:
            state = "passed" if rate <= threshold else "failed"
        elif done < AUDIT_MIN_FOR_STATUS:
            state = "too_early"
        else:
            state = "on_track" if rate <= threshold else "at_risk"
        rows.append(
            {
                "slice": slice_,
                "sample": size,
                "adjudicated": done,
                "rejected": bucket["rejected"],
                "corrected": bucket["corrected"],
                "error_rate": rate,
                "error_rate_upper_95": wilson_upper(errors, done) if done else None,
                "threshold": threshold,
                "state": state,
            }
        )
    return rows


def campaign_progress(task: AnnotationTask) -> dict:
    now = timezone.now()
    required = _required_reviewers(task)
    annotations = list(
        Annotation.objects.filter(item__task=task).values("item_id", "annotator_id", "created_at")
    )
    reviews_per_item = Counter(row["item_id"] for row in annotations)
    item_ids = list(task.items.values_list("pk", flat=True))
    total = len(item_ids)
    remaining = sum(max(0, required - reviews_per_item.get(item_id, 0)) for item_id in item_ids)
    body = {
        "task": {"id": task.pk, "title": task.title, "type": task.type, "status": task.status},
        "generated_at": now.isoformat(),
        "required_reviewers": required,
        "reviewers": _reviewers(task, annotations, now),
        "throughput": _throughput([row["created_at"] for row in annotations], remaining, now),
        "strata": None,
        "audit": None,
        "labels": None,
    }
    stages = Counter()
    if task.type == AnnotationTask.TaskType.DATASET_REVIEW:
        decisions = {
            row["item_id"]: row["labels"]
            for row in DatasetReviewDecision.objects.filter(item__task=task).values("item_id", "labels")
        }
        records = {
            row["pk"]: row["payload__public_review__record"] or {}
            for row in AnnotationItem.objects.filter(task=task).values("pk", "payload__public_review__record")
        }
        strata: dict[str, Counter] = defaultdict(Counter)
        for item_id in item_ids:
            record = records.get(item_id, {})
            key = f"{record.get('slice', '?')}:{record.get('split', '?')}"
            bucket = strata[key]
            bucket["items"] += 1
            reviews = reviews_per_item.get(item_id, 0)
            decision = (decisions.get(item_id) or {}).get("decision")
            if decision:
                stage = "approved" if decision == "approve" else "rejected"
                bucket[stage] += 1
            elif reviews >= required:
                stage = "awaiting_adjudication"
            elif reviews:
                stage = "partly_reviewed"
            else:
                stage = "not_started"
            if reviews >= required:
                bucket["reviewed"] += 1
            stages[stage] += 1
        body["strata"] = [
            {
                "stratum": key,
                "items": bucket["items"],
                "reviewed": bucket["reviewed"],
                "approved": bucket["approved"],
                "rejected": bucket["rejected"],
            }
            for key, bucket in sorted(strata.items())
        ]
        body["audit"] = _audit(task, decisions, records)
        adjudicated = stages["approved"] + stages["rejected"]
        blockers = []
        if adjudicated < total:
            blockers.append(f"{total - adjudicated} questions are not adjudicated yet")
        if len(body["reviewers"]) < required:
            blockers.append(f"assign at least {required} reviewers")
        if task.status != AnnotationTask.Status.ACTIVE and adjudicated < total:
            blockers.append("the campaign is not active")
        for row in body["audit"] or []:
            if row["state"] == "failed":
                blockers.append(f"the {row['slice']} audit failed: review that slice in full")
        queue = body["queue"] = queue_summary(task)
        if queue["held_items"]:
            held = ", ".join(queue["held_slices"])
            blockers.append(
                f"{held} on hold ({queue['held_items']} questions): release with review_queue --release"
            )
        body["export_ready"] = not blockers
        body["blockers"] = blockers
    else:
        labels = Counter()
        per_item: dict[int, list[str]] = defaultdict(list)
        for item_id, raw in Annotation.objects.filter(item__task=task).values_list("item_id", "labels"):
            label = str((raw or {}).get("label", "")) if isinstance(raw, dict) else ""
            labels[label] += 1
            per_item[item_id].append(label)
        for item_id in item_ids:
            given = per_item.get(item_id, [])
            if len(given) >= required:
                stages["confirmed" if all(label == FAR_LABEL for label in given) else "not_unanimous"] += 1
            elif given:
                stages["partly_reviewed"] += 1
            else:
                stages["not_started"] += 1
        body["labels"] = [{"label": label, "count": count} for label, count in labels.most_common()]
        body["export_ready"] = stages["confirmed"] + stages["not_unanimous"] == total
        body["blockers"] = [] if body["export_ready"] else ["some questions have fewer than two checks"]
    body["stages"] = dict(stages)
    body["totals"] = {
        "items": total,
        "reviews_done": len(annotations),
        "reviews_needed": total * required,
        "items_with_reviews": sum(1 for item_id in item_ids if reviews_per_item.get(item_id)),
    }
    return body


__all__ = ["campaign_progress"]
