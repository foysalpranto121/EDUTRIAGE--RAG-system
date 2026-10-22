"""Prepare a blinded study from real frozen runs; never manufacture ratings."""

from __future__ import annotations

import json
import random
from pathlib import Path

from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction
from edutriage_core.datasets.release import parse_source, verify_release
from edutriage_core.metrics.judge import gold_text
from edutriage_core.retrieval.documents import Document
from edutriage_core.retrieval.semantic import document_fingerprint
from edutriage_core.triage.training import canonical_sha256

from apps.accounts.models import User
from apps.annotation.models import AnnotationItem, AnnotationTask, Assignment
from apps.curriculum.retrieval import read_index_artifact
from apps.research.models import Experiment
from apps.research.readiness import assess_experiment

SYSTEMS = ("B3", "B9", "edutriage")
RESPONSES_PER_SYSTEM = 150
JUDGE_UNITS = 200


def _verified_source(result, cache):
    """Use the frozen source, not mutable question/gold text silently edited later."""
    item, provenance = result.dataset_item, result.pipeline_run.runtime_provenance or {}
    snapshot = provenance.get("dataset_snapshot", {})
    metadata = snapshot.get("metadata", {})
    directory = metadata.get("release_directory")
    manifest_hash = metadata.get("release_manifest_sha256")
    if not directory or not manifest_hash or snapshot.get("split") != "test":
        raise ValueError("Human-study sources need their recorded frozen TEST release")
    key = (str(Path(directory).resolve()), manifest_hash)
    if key not in cache:
        manifest = verify_release(directory)
        if manifest["manifest_sha256"] != manifest_hash:
            raise ValueError("The recorded dataset release identity changed")
        path = Path(directory) / manifest["splits"]["test"]["file"]
        records = parse_source(path.read_bytes(), path.name)
        cache[key] = (manifest, {(row["source"], row["external_id"]): row for row in records})
    manifest, records = cache[key]
    if snapshot.get("content_sha256") != manifest["splits"]["test"]["sha256"]:
        raise ValueError("The dataset snapshot does not match the frozen test bytes")
    source_id = (metadata.get("original_source"), metadata.get("source_record_id"))
    record = records.get(source_id)
    if record is None:
        raise ValueError("A source result cannot be resolved to its frozen original record")
    for name in ("question", "gold_answer", "gold_option", "options", "is_answerable", "has_false_premise"):
        current = getattr(item, name)
        frozen = record.get(name, [] if name == "options" else "")
        if current != frozen:
            raise ValueError(f"Frozen source field changed after execution: item {item.pk}, {name}")
    return record


def _verified_documents(run, cache):
    identity = (run.runtime_provenance or {}).get("configuration_identity", {})
    expected = identity.get("corpus_content_sha256")
    key = (run.corpus_version_id, expected)
    if key not in cache:
        payload = read_index_artifact(run.corpus_version_id) if run.corpus_version_id else None
        if not payload or not expected:
            raise ValueError("Human-study evidence requires the actual frozen corpus snapshot")
        documents = [Document.from_dict(row) for row in payload.get("documents", [])]
        if document_fingerprint(documents) != expected:
            raise ValueError("Corpus evidence changed since the recorded experiment")
        cache[key] = {document.chunk_id: document for document in documents}
    return cache[key]


def _payload(result, source_cache, corpus_cache):
    source = _verified_source(result, source_cache)
    run, response = result.pipeline_run, result.pipeline_run.response
    documents = _verified_documents(run, corpus_cache)
    ids = set()
    for step in run.trace_steps.all():
        ids.update((step.payload or {}).get("chunk_ids") or [])
    for sentence in response.explanation:
        ids.update(citation.get("chunk_id") for citation in sentence.get("citations", []))
    # Preserve an invalid citation in the response content; only actual frozen
    # passages can appear as evidence. Filter to the recorded learner scope.
    chapter = result.dataset_item.scope_max_chapter
    allowed = [
        document
        for identifier, document in sorted(documents.items())
        if identifier in ids
        and chapter is not None
        and document.textbook_id == chapter.textbook_id
        and document.chapter_number <= chapter.number
    ]
    grade = chapter.textbook.grade_level if chapter else None
    reference = gold_text(
        source.get("gold_answer", ""), source.get("gold_option") or None, source.get("options")
    )
    note = f"Learner grade: {grade}. " if grade is not None else ""
    if not source["is_answerable"]:
        note += "The supplied gold protocol marks this question unanswerable within the learner's scope."
    return {
        "question": source["question"],
        "options": source.get("options", []),
        "response": {
            "system_label": None,
            "short_answer": response.short_answer or response.deferral_message,
            "explanation": [sentence.get("text", "") for sentence in response.explanation],
            "outcome": response.outcome,
        },
        "statement": source.get("false_premise_statement", ""),
        "gold_answer": reference,
        "note": note,
        "evidence": [
            {"text": document.text, "source": f"Textbook passage {index + 1}"}
            for index, document in enumerate(allowed)
        ],
    }


def _plan(experiments, seed):
    by_system, source_cache, corpus_cache = {}, {}, {}
    models, corpora = set(), set()
    for experiment in experiments:
        key = experiment.system_config.key
        if key not in SYSTEMS or experiment.status != "succeeded":
            raise ValueError("Use completed actual B3, B9 and edutriage experiments only")
        snapshot = experiment.metric_snapshots.order_by("-computed_at").first()
        if snapshot is None or not snapshot.metrics.get("provenance", {}).get("research_ready"):
            raise ValueError("Demo/development runs cannot be used to claim the proposal's human study")
        assessment = assess_experiment(experiment)
        if not assessment.research_ready:
            raise ValueError("Persisted study runs are no longer eligible: " + ", ".join(assessment.reasons))
        if assessment.provenance.get("evidence_scope") != "test":
            raise ValueError("The human study rates TEST runs only, not development-split ablations")
        if experiment.seed in by_system.setdefault(key, {}):
            raise ValueError("Provide only one experiment per system/generation seed")
        results = list(
            experiment.item_results.select_related(
                "dataset_item__dataset", "dataset_item__scope_max_chapter__textbook", "pipeline_run__response"
            )
            .prefetch_related("pipeline_run__trace_steps")
            .order_by("dataset_item_id")
        )
        expected = set(experiment.datasets.values_list("items__pk", flat=True)) - {None}
        if not results or {row.dataset_item_id for row in results} != expected:
            raise ValueError("Every selected experiment must contain exactly its frozen source items")
        for result in results:
            run = result.pipeline_run
            provenance = run.runtime_provenance if run else {}
            if (
                run is None
                or run.status != "succeeded"
                or provenance.get("pipeline_mode") != "real"
                or not provenance.get("generator_artifact", {}).get("sha256")
                or provenance.get("research_purpose") != "test"
                or not provenance.get("research_strict")
                or not provenance.get("generator_server", {}).get("bound_to_artifact")
                or provenance.get("generator", {}).get("seed") != experiment.seed
                or run.llm_calls < 1
            ):
                raise ValueError("Every study response needs a completed, model-attested real pipeline run")
            chapter = result.dataset_item.scope_max_chapter
            if chapter is None or chapter.textbook.grade_level is None:
                raise ValueError(
                    "Grade-appropriateness ratings require the recorded learner scope and textbook grade"
                )
            try:
                _ = run.response
            except Exception as exc:
                raise ValueError("A study source has no recorded actual response") from exc
            _verified_source(result, source_cache)
            _verified_documents(run, corpus_cache)
            models.add(provenance["generator_artifact"]["sha256"])
            corpora.add(provenance.get("configuration_identity", {}).get("corpus_content_sha256"))
        by_system[key][experiment.seed] = {row.dataset_item_id: row for row in results}
    if set(by_system) != set(SYSTEMS):
        raise ValueError("Supply B3, B9 and edutriage; all three systems are required")
    seed_sets = [set(by_system[key]) for key in SYSTEMS]
    if any(selected != seed_sets[0] for selected in seed_sets):
        raise ValueError("Human comparisons require exactly matching generation-seed sets")
    item_sets = [set(items) for seeded in by_system.values() for items in seeded.values()]
    if any(selected != item_sets[0] for selected in item_sets):
        raise ValueError(
            "Human comparisons require exactly matching frozen question IDs, not an intersection"
        )
    if len(models) != 1 or len(corpora) != 1:
        raise ValueError("Prepare separate studies for different generator families or corpus versions")
    if len(item_sets[0]) < RESPONSES_PER_SYSTEM:
        raise ValueError("Need at least 150 untouched source questions for each system")
    rng = random.Random(seed)
    question_ids = rng.sample(sorted(item_sets[0]), RESPONSES_PER_SYSTEM)
    generation_seeds = sorted(seed_sets[0])
    selected = []
    for item_id in question_ids:
        generation_seed = rng.choice(generation_seeds)
        selected.extend(by_system[key][generation_seed][item_id] for key in SYSTEMS)
    rng.shuffle(selected)
    judge_pool = sorted(
        (
            row
            for seeded in by_system.values()
            for items in seeded.values()
            for row in items.values()
            if type(row.is_correct) is bool and not row.abstained
        ),
        key=lambda row: row.pk,
    )
    if len(judge_pool) < JUDGE_UNITS:
        raise ValueError(
            "Need at least 200 actual automatically scored released responses for judge validation"
        )
    judges = rng.sample(judge_pool, JUDGE_UNITS)
    plan = {
        "schema_version": 1,
        "selection_method": "paired_question_simple_random_v1",
        "seed": seed,
        "generation_seeds": generation_seeds,
        "source_experiments": sorted(str(experiment.pk) for experiment in experiments),
        "candidate_pool_sha256": canonical_sha256(
            sorted(
                row.pk for seeded in by_system.values() for items in seeded.values() for row in items.values()
            )
        ),
        "response_result_ids": [row.pk for row in selected],
        "judge_result_ids": [row.pk for row in judges],
        "responses_per_system": RESPONSES_PER_SYSTEM,
        "response_items": len(selected),
        "judge_items": len(judges),
        "automatic_judgements_sha256": canonical_sha256(sorted([row.pk, row.is_correct] for row in judges)),
        "ratings_required_per_item": 2,
        "ratings_created": 0,
        "human_evaluation_complete": False,
    }
    plan["selection_sha256"] = canonical_sha256(plan)
    payloads = {row.pk: _payload(row, source_cache, corpus_cache) for row in selected + judges}
    return plan, selected, judges, payloads


def _rating_schema():
    return {
        "kind": "ratings",
        "allow_comment": True,
        "scales": [
            {"key": key, "label": label, "min": 1, "max": 5, "low_label": "Poor", "high_label": "Excellent"}
            for key, label in (
                ("correctness", "Correctness"),
                ("helpfulness", "Helpfulness"),
                ("premise", "Premise handling"),
                ("grade", "Grade appropriateness"),
            )
        ],
    }


class Command(BaseCommand):
    help = (
        "Plan 150 blinded responses/system and 200 judge-validation units from real frozen runs; "
        "--create writes tasks."
    )

    def add_arguments(self, parser):
        parser.add_argument("--experiment", action="append", required=True)
        parser.add_argument(
            "--seed", type=int, default=42, help="Predeclared study sampling seed, not a generation seed."
        )
        parser.add_argument(
            "--create", action="store_true", help="Create draft tasks; never create human ratings."
        )
        parser.add_argument(
            "--annotator",
            action="append",
            default=[],
            help="Existing active annotator email; repeat 2–3 times.",
        )
        parser.add_argument("--created-by", help="Existing active researcher/admin email.")
        parser.add_argument(
            "--activate",
            action="store_true",
            help="Explicitly activate tasks after assigning 2–3 annotators.",
        )

    def handle(self, *args, **options):
        try:
            ids = options["experiment"]
            if len(set(ids)) != len(ids):
                raise ValueError("Experiment IDs cannot be repeated")
            experiments = list(Experiment.objects.filter(pk__in=ids).select_related("system_config"))
            if len(experiments) != len(ids):
                raise ValueError("A requested experiment does not exist")
            emails = [email.strip().lower() for email in options["annotator"]]
            if emails and (len(set(emails)) != len(emails) or not 2 <= len(emails) <= 3):
                raise ValueError("Select two or three distinct existing annotators")
            annotators = list(User.objects.filter(email__in=emails, is_active=True, role=User.Role.ANNOTATOR))
            if len(annotators) != len(emails):
                raise ValueError("Each supplied email must identify an active annotator account")
            if options["activate"] and (not options["create"] or not annotators):
                raise ValueError("Activation requires --create and two or three explicit annotators")
            creator = None
            if options["created_by"]:
                creator = User.objects.filter(email__iexact=options["created_by"], is_active=True).first()
                if creator is None or not creator.has_role(User.Role.RESEARCHER):
                    raise ValueError("--created-by must identify an active researcher/admin")
            plan, selected, judges, payloads = _plan(experiments, options["seed"])
            digest = plan["selection_sha256"]
            marker = "study:" + digest
            existing = list(
                AnnotationTask.objects.filter(description__contains=marker).values_list("pk", flat=True)
            )
            plan["already_created_task_ids"] = existing
            plan["requested_annotator_ids"] = [user.pk for user in annotators]
            plan["created_task_ids"] = {}
            plan["state"] = "plan_only"
            if options["create"]:
                with transaction.atomic():
                    if connection.vendor == "postgresql":
                        with connection.cursor() as cursor:
                            cursor.execute("SELECT pg_advisory_xact_lock(%s)", [int(digest[:15], 16)])
                    if AnnotationTask.objects.filter(description__contains=marker).exists():
                        raise ValueError(
                            "This exact blinded study already exists; reuse its tasks "
                            "rather than duplicating ratings"
                        )
                    for task_type, sources in (("response_rating", selected), ("judge_validation", judges)):
                        schema = (
                            _rating_schema()
                            if task_type == "response_rating"
                            else {
                                "kind": "choice",
                                "allow_comment": True,
                                "options": [
                                    {"value": "true", "label": "Correct", "shortcut": "1"},
                                    {"value": "false", "label": "Incorrect", "shortcut": "2"},
                                ],
                            }
                        )
                        # Metadata contains hashes only: never expose system/result
                        # identities or automatic verdicts through the rater schema.
                        schema["study_protocol"] = {
                            "selection_sha256": digest,
                            "sampling_seed": options["seed"],
                            "candidate_pool_sha256": plan["candidate_pool_sha256"],
                            "automatic_judgements_sha256": plan["automatic_judgements_sha256"]
                            if task_type == "judge_validation"
                            else None,
                        }
                        task = AnnotationTask.objects.create(
                            type=task_type,
                            title=f"Blinded {task_type.replace('_', ' ')} {digest[:10]}",
                            description=f"Pending human judgements; {marker}",
                            created_by=creator,
                            blind=True,
                            status="active" if options["activate"] else "draft",
                            label_schema=schema,
                            guidelines=(
                                "Rate the observed response independently using the supplied gold reference, "
                                "learner grade and evidence. Use all four 1–5 scales; "
                                "rate deferrals as observed, "
                                "without guessing the generating system."
                                if task_type == "response_rating"
                                else "Independently decide whether the short answer is semantically correct "
                                "against the supplied gold reference and learner scope. "
                                "Judge the short answer, not the explanation's style. "
                                "For an unanswerable scoped question, an asserted "
                                "answer is incorrect. The automatic verdict is hidden; "
                                "do not discuss ratings until both raters finish."
                            ),
                        )
                        AnnotationItem.objects.bulk_create(
                            [
                                AnnotationItem(
                                    task=task,
                                    source_item_result=row,
                                    display_order=position,
                                    payload=payloads[row.pk],
                                )
                                for position, row in enumerate(sources, 1)
                            ]
                        )
                        Assignment.objects.bulk_create(
                            [
                                Assignment(task=task, annotator=user, target_count=len(sources))
                                for user in annotators
                            ]
                        )
                        plan["created_task_ids"][task_type] = task.pk
                plan["state"] = (
                    "active_pending_human_annotations"
                    if options["activate"]
                    else "draft_pending_human_annotations"
                )
        except (ValueError, TypeError, OSError, ValidationError) as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write(json.dumps(plan, indent=2, allow_nan=False))
