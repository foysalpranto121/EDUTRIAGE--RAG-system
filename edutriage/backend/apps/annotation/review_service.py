"""Human-only dataset review, immutable evidence, and independent adjudication."""

from copy import deepcopy

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q
from edutriage_core.datasets.release import canonical_bytes, sha256

from apps.accounts.models import User
from apps.curriculum.models import Chapter, Chunk, CorpusVersion

from .models import Annotation, AnnotationItem, AnnotationTask, Assignment, DatasetReviewDecision


def _fail(message):
    raise ValidationError(message)


def public_review_snapshot(item):
    if item.task.type != AnnotationTask.TaskType.DATASET_REVIEW:
        _fail("This is not a dataset-review task.")
    protocol = (item.task.label_schema or {}).get("review_protocol", {})
    snapshot = deepcopy((item.payload or {}).get("public_review"))
    if not isinstance(snapshot, dict) or snapshot.get("schema_version") != 1:
        _fail("Missing versioned public-review snapshot.")
    digest = snapshot.pop("snapshot_sha256", None)
    if not digest or sha256(canonical_bytes(snapshot)) != digest:
        _fail("Review source snapshot checksum changed.")
    record = snapshot.get("record")
    if not isinstance(record, dict) or sha256(canonical_bytes(record)) != snapshot.get("record_sha256"):
        _fail("Original question record checksum changed.")
    if (
        protocol.get("version") != 1
        or protocol.get("source_manifest_sha256") != snapshot.get("source_manifest_sha256")
        or protocol.get("corpus_version_id") != snapshot.get("corpus_version_id")
    ):
        _fail("Question snapshot does not belong to this review campaign.")
    metadata = record.get("metadata", {})
    book = snapshot.get("textbook", {})
    original = snapshot.get("original_scope", {})
    if (
        record.get("textbook_id") != book.get("id")
        or metadata.get("scope_max_chapter_id") != original.get("id")
        or not Chapter.objects.filter(
            pk=original.get("id"), textbook_id=book.get("id"), number=original.get("number")
        ).exists()
        or not CorpusVersion.objects.filter(
            pk=snapshot.get("corpus_version_id"), textbooks__id=book.get("id")
        ).exists()
    ):
        _fail("Original curriculum/scope mapping changed or is invalid.")
    evidence = snapshot.get("evidence")
    if not isinstance(evidence, list) or not evidence:
        _fail("Review requires an explicit evidence snapshot.")
    ids = [row.get("chunk_id") for row in evidence if isinstance(row, dict)]
    if len(ids) != len(evidence) or len(set(ids)) != len(ids):
        _fail("Invalid or duplicate evidence chunks.")
    chunks = {chunk.pk: chunk for chunk in Chunk.objects.filter(pk__in=ids).select_related("lesson__chapter")}
    if len(chunks) != len(ids):
        _fail("Review evidence was removed.")
    for row in evidence:
        chunk = chunks[row["chunk_id"]]
        if (
            chunk.text != row.get("text")
            or sha256(chunk.text.encode("utf-8")) != row.get("text_sha256")
            or chunk.lesson_id != row.get("lesson_id")
            or chunk.lesson.chapter_id != row.get("chapter_id")
            or chunk.lesson.chapter.textbook_id != book.get("id")
            or (
                row.get("metadata_sha256") is not None
                and sha256(canonical_bytes(chunk.metadata)) != row["metadata_sha256"]
            )
        ):
            _fail("Review evidence text or curriculum mapping changed.")
    lesson_ids = metadata.get("linked_evidence_lesson_ids", [])
    if set(Chunk.objects.filter(lesson_id__in=lesson_ids).values_list("pk", flat=True)) != set(ids):
        _fail("The source lesson evidence changed after queue preparation.")
    snapshot["snapshot_sha256"] = digest
    return snapshot


def validate_review_labels(item, labels):
    snapshot = public_review_snapshot(item)
    if not isinstance(labels, dict):
        _fail("Review labels must be an object.")
    allowed = {
        "decision",
        "slice",
        "is_answerable",
        "has_false_premise",
        "false_premise_statement",
        "gold_answer",
        "gold_option",
        "scope_max_chapter_id",
        "evidence_verified",
        "scope_verified",
        "rationale",
    }
    if set(labels) - allowed:
        _fail("Unexpected dataset-review label fields.")
    decision, rationale = labels.get("decision"), labels.get("rationale")
    if (
        not isinstance(decision, str)
        or decision not in {"approve", "reject"}
        or not isinstance(rationale, str)
        or not rationale.strip()
    ):
        _fail("Choose approve/reject and provide a review rationale.")
    if len(rationale) > 10000:
        _fail("Review rationale must be at most 10000 characters.")
    if decision == "reject":
        return {"decision": "reject", "rationale": rationale.strip()}
    if set(labels) != allowed:
        _fail("Complete every dataset-review field before approving.")
    for field in ("is_answerable", "has_false_premise", "evidence_verified", "scope_verified"):
        if type(labels[field]) is not bool:
            _fail(f"{field} must be an explicit boolean.")
    if not labels["evidence_verified"] or not labels["scope_verified"]:
        _fail("Evidence and learner scope must be explicitly verified.")
    if not isinstance(labels["slice"], str) or labels["slice"] not in {"S1", "S2", "S3", "S4", "S5"}:
        _fail("Use the proposal's supported S1–S5 slices.")
    for field in ("gold_answer", "gold_option", "false_premise_statement"):
        if not isinstance(labels[field], str) or len(labels[field]) > 20000:
            _fail(f"{field} must be text of at most 20000 characters.")
    if labels["has_false_premise"] and not labels["false_premise_statement"].strip():
        _fail("A false premise needs its explicit statement.")
    if labels["slice"] == "S3" and not labels["has_false_premise"]:
        _fail("S3 requires a false-premise label.")
    if labels["slice"] in {"S1", "S2"} and (not labels["is_answerable"] or labels["has_false_premise"]):
        _fail("S1/S2 require an answerable question without a false premise.")
    if labels["slice"] == "S4" and labels["is_answerable"]:
        _fail("S4 must be unanswerable within the learner's syllabus.")
    chapter_id = labels["scope_max_chapter_id"]
    if (
        type(chapter_id) is not int
        or not Chapter.objects.filter(pk=chapter_id, textbook_id=snapshot["textbook"]["id"]).exists()
    ):
        _fail("Select a valid scope chapter in this question's textbook.")
    result = {key: value.strip() if isinstance(value, str) else value for key, value in labels.items()}
    options, option = snapshot["record"].get("options", []), result["gold_option"].upper()
    if option and (len(option) != 1 or not "A" <= option <= "Z" or ord(option) - ord("A") >= len(options)):
        _fail("Gold option must identify an existing public answer choice.")
    result["gold_option"] = option
    if labels["is_answerable"]:
        if option:
            answer = options[ord(option) - ord("A")]
            if result["gold_answer"] and result["gold_answer"] != answer:
                _fail("Gold answer and gold option disagree.")
            result["gold_answer"], result["gold_option"] = answer, option
        if not result["gold_answer"]:
            _fail("An answerable question needs a reviewed gold answer.")
        if options and result["gold_answer"] not in options:
            _fail("The reviewed gold answer must match a public option.")
    return result


def validate_review_decision(decision):
    snapshot = public_review_snapshot(decision.item)
    labels = validate_review_labels(decision.item, decision.labels)
    if decision.source_sha256 != snapshot["snapshot_sha256"] or decision.review_sha256 != sha256(
        canonical_bytes(labels)
    ):
        _fail("Final review source/label checksum changed.")
    support = decision.supporting_annotations
    if not isinstance(support, list) or len(support) < 2:
        _fail("A final decision requires two independent human reviews.")
    rows = {row.pk: row for row in Annotation.objects.filter(item=decision.item).select_related("annotator")}
    raters = set()
    for reference in support:
        row = rows.get(reference.get("id"))
        if row is None or row.annotator_id != reference.get("annotator_id") or row.annotator_id in raters:
            _fail("Missing or duplicate supporting human review.")
        if sha256(canonical_bytes(row.labels)) != reference.get("labels_sha256"):
            _fail("Supporting human labels changed after adjudication.")
        validate_review_labels(decision.item, row.labels)
        raters.add(row.annotator_id)
    if decision.adjudicated_by_id in raters:
        _fail("The adjudicator must be independent of the supporting reviewers.")
    return labels


@transaction.atomic
def finalize_review(item, actor, labels, rationale):
    item = AnnotationItem.objects.select_for_update().select_related("task").get(pk=item.pk)
    if not actor.is_active or not actor.has_role(User.Role.RESEARCHER):
        _fail("Only an active researcher/admin can adjudicate dataset reviews.")
    if DatasetReviewDecision.objects.filter(item=item).exists():
        _fail("This item already has an immutable final decision.")
    if item.task.status != AnnotationTask.Status.ACTIVE:
        _fail("Activate the review campaign before adjudication.")
    if not isinstance(rationale, str) or not rationale.strip() or len(rationale) > 10000:
        _fail("A separate adjudication rationale is required (at most 10000 characters).")
    normalized = validate_review_labels(item, labels)
    rows = list(Annotation.objects.filter(item=item).select_related("annotator").order_by("pk"))
    support = []
    for row in rows:
        if not Assignment.objects.filter(task=item.task, annotator_id=row.annotator_id).exists():
            _fail("Supporting reviews must come from assigned reviewers.")
        if not row.annotator.has_role(User.Role.ANNOTATOR, User.Role.RESEARCHER):
            _fail("Supporting reviews require annotator/researcher accounts.")
        validate_review_labels(item, row.labels)
        support.append(
            {
                "id": row.pk,
                "annotator_id": row.annotator_id,
                "labels_sha256": sha256(canonical_bytes(row.labels)),
                "role": row.annotator.role,
            }
        )
    if len({row["annotator_id"] for row in support}) < 2 or any(
        row["annotator_id"] == actor.pk for row in support
    ):
        _fail("Two distinct human reviewers and a separate researcher adjudicator are required.")
    snapshot = public_review_snapshot(item)
    return DatasetReviewDecision.objects.create(
        item=item,
        labels=normalized,
        source_sha256=snapshot["snapshot_sha256"],
        review_sha256=sha256(canonical_bytes(normalized)),
        supporting_annotations=support,
        adjudicated_by=actor,
        rationale=rationale.strip(),
    )


def assert_public_curriculum_provenance(corpus):
    """Every included public chunk is hash-bound upstream curriculum from one normalization.

    This is the check for a complete-syllabus corpus (proposal §6: the corpus
    is the source curriculum).  Human review applies to the questions and
    their labels; the textbook text itself is the verbatim upstream text the
    normalization hashed, with every question, choice and gold field excluded.
    """
    included = (
        Chunk.objects.filter(lesson__chapter__textbook__in=corpus.textbooks.all())
        .exclude(lesson__in=corpus.held_out_lessons.all())
        .filter(
            Q(metadata__review_status="unreviewed_public_curriculum")
            | Q(metadata__content_source="upstream_textbook_support_or_fact_only")
        )
    )
    normalizations = set()
    for metadata in included.values_list("metadata", flat=True).iterator(chunk_size=2000):
        metadata = metadata or {}
        if (
            metadata.get("qa_fields_excluded") is not True
            or metadata.get("content_source") != "upstream_textbook_support_or_fact_only"
            or not metadata.get("evidence_text_sha256")
            or not metadata.get("normalization_manifest_sha256")
        ):
            _fail("A public chunk lacks hash-bound upstream curriculum provenance.")
        normalizations.add(metadata["normalization_manifest_sha256"])
    if len(normalizations) > 1:
        _fail("A frozen public corpus cannot mix chunks from different normalizations.")


def assert_public_curriculum_reviewed(corpus):
    """Every included public chunk needs a source-bound, independently adjudicated approval."""
    included = (
        Chunk.objects.filter(lesson__chapter__textbook__in=corpus.textbooks.all())
        .exclude(lesson__in=corpus.held_out_lessons.all())
        .filter(
            Q(metadata__review_status="unreviewed_public_curriculum")
            | Q(metadata__content_source="upstream_textbook_support_or_fact_only")
        )
    )
    needed = set(included.values_list("pk", flat=True))
    if not needed:
        return
    decisions = (
        DatasetReviewDecision.objects.filter(
            labels__decision="approve",
            item__task__type=AnnotationTask.TaskType.DATASET_REVIEW,
            item__payload__public_review__textbook__id__in=list(
                corpus.textbooks.values_list("pk", flat=True)
            ),
        )
        .select_related("item__task", "adjudicated_by")
        .order_by("pk")
    )
    covered = set()
    for decision in decisions.iterator(chunk_size=25):
        labels = validate_review_decision(decision)
        if labels["decision"] == "approve":
            snapshot = public_review_snapshot(decision.item)
            covered.update(row["chunk_id"] for row in snapshot["evidence"])
        if needed <= covered:
            return
    missing = len(needed - covered)
    _fail(f"Public curriculum review is incomplete: {missing} included chunks lack human approval.")
