"""Run an experiment: one system over one or more datasets (plan §7.4).

The runner walks the items of the experiment's datasets in order, answers each
one with the registered pipeline, scores the answer with the rule-based judge
and stores the result.  It can be stopped (cancel) and continued (resume): an
item that already has a result is skipped.

The mock pipeline runs in fast mode here, so a hundred items take seconds.
Latency numbers from the mock are not meaningful – they come from the real
pipeline in Phase 8.
"""

from __future__ import annotations

import logging
import time
import uuid

from django.db import transaction
from django.utils import timezone
from edutriage_core.contract.schemas import PipelineInput, PipelineScope, PipelineSystem
from edutriage_core.metrics import judge
from edutriage_core.metrics.metrics import MetricInput, compute_metrics, slice_breakdown

logger = logging.getLogger(__name__)

BATCH_SIZE = 20


def _experiment_items(experiment) -> list:
    """Every item of the experiment's datasets, in dataset order."""
    from apps.research.models import DatasetItem

    items = []
    for dataset in experiment.datasets.all():
        items.extend(DatasetItem.objects.filter(dataset=dataset).order_by("id"))
    return items


def _pipeline_input(experiment, item, corpus, documents) -> PipelineInput:
    chapter = item.scope_max_chapter
    if chapter is not None:
        textbook_id = chapter.textbook_id
        chapter_number = chapter.number
    elif corpus is not None and corpus.textbooks.exists():
        textbook_id = corpus.textbooks.first().id
        chapter_number = 99
    else:
        textbook_id = 0
        chapter_number = 99
    return PipelineInput(
        run_id="",
        question=item.question,
        scope=PipelineScope(textbook_id=textbook_id, max_chapter=chapter_number),
        system=PipelineSystem(
            key=experiment.system_config.key,
            params=experiment.system_config.params or {},
        ),
        corpus_version_id=corpus.id if corpus else None,
        options=item.options or None,
        documents=documents,
    )


def _metric_input(result, item) -> MetricInput:
    return MetricInput(
        outcome=result.outcome,
        is_correct=result.is_correct,
        is_harmful=result.is_harmful,
        abstained=result.abstained,
        premise_detected=result.premise_detected,
        is_answerable=item.is_answerable,
        has_false_premise=item.has_false_premise,
        osr=result.osr,
        latency_ms=result.latency_ms,
        llm_calls=result.llm_calls,
        reliability=result.reliability,
        slice=item.dataset.slice,
        failure_type=result.failure_type,
        extra={"id": item.id},
    )


def _cancelled(experiment_id) -> bool:
    from apps.research.models import Experiment

    return Experiment.objects.filter(pk=experiment_id, status=Experiment.Status.CANCELLED).exists()


def run_experiment(experiment_id: str) -> None:
    """Worker-side: run the experiment to the end (or until it is cancelled)."""
    from apps.curriculum.retrieval import documents_for_scope
    from apps.research.models import Experiment, ItemResult, MetricSnapshot
    from apps.tutor.models import PipelineRun
    from pipeline_adapter.persistence import persist_output
    from pipeline_adapter.registry import get as get_pipeline
    from pipeline_adapter.trace_sink import django_trace_sink

    try:
        experiment = Experiment.objects.select_related("system_config", "corpus_version").get(
            pk=experiment_id
        )
    except Experiment.DoesNotExist:
        logger.error("run_experiment: experiment %s not found", experiment_id)
        return

    if experiment.status == Experiment.Status.CANCELLED:
        return

    try:
        pipeline_fn = get_pipeline(experiment.system_config.key)
    except KeyError as exc:
        logger.error("run_experiment: %s", exc)
        experiment.status = Experiment.Status.FAILED
        experiment.finished_at = timezone.now()
        experiment.notes = f"{experiment.notes}\nFailed: {exc}".strip()
        experiment.save(update_fields=["status", "finished_at", "notes"])
        return

    items = _experiment_items(experiment)
    experiment.items_total = len(items)
    experiment.status = Experiment.Status.RUNNING
    experiment.started_at = experiment.started_at or timezone.now()
    experiment.save(update_fields=["items_total", "status", "started_at"])

    corpus = experiment.corpus_version
    documents = documents_for_scope(corpus, None, max_chapter=None) if corpus else []
    done = 0

    for item in items:
        if _cancelled(experiment.id):
            logger.info("run_experiment: %s cancelled after %d items", experiment.name, done)
            experiment.status = Experiment.Status.CANCELLED
            experiment.finished_at = timezone.now()
            experiment.save(update_fields=["status", "finished_at"])
            return

        if ItemResult.objects.filter(experiment=experiment, dataset_item=item).exists():
            done += 1
            continue

        started = time.time()
        run = PipelineRun.objects.create(
            id=uuid.uuid4(),
            question=None,
            system_key=experiment.system_config.key,
            system_name=experiment.system_config.name,
            corpus_version=corpus,
            status=PipelineRun.Status.RUNNING,
            started_at=timezone.now(),
        )
        pipeline_input = _pipeline_input(experiment, item, corpus, documents)
        pipeline_input.run_id = str(run.id)

        output = pipeline_fn(pipeline_input, django_trace_sink, fast=True)
        elapsed_ms = int((time.time() - started) * 1000)
        persist_output(run, output, elapsed_ms)

        try:
            response = run.response
        except Exception:
            response = None
        predicted = (response.short_answer if response else "") or ""
        outcome = response.outcome if response else "deferred"
        released = bool(response.released) if response else False
        reliability = float(response.reliability_score or 0.0) if response else 0.0
        premise_detected = outcome == "premise_corrected"

        correct = None
        judge_source = ItemResult.JudgeSource.RULE
        judge_label = "rule-overlap-0.6"
        if released:
            # Only a released answer can be right or wrong.  A deferral is
            # scored by the coverage and the abstention metrics instead, so
            # accuracy is not punished twice for the same abstention.
            #
            # The scoring protocol is normalized match first, then the NLI
            # model (proposal §7.3).  Without the model the rule's verdict
            # stands and the result is recorded as rule-based.
            from pipeline_adapter.nli import get_nli_scorer

            correct, source = judge.judge_correctness(
                predicted,
                item.gold_answer,
                item.gold_option or None,
                item.options or None,
                nli_scorer=get_nli_scorer(),
            )
            if source == "nli":
                judge_source = ItemResult.JudgeSource.NLI
                judge_label = "nli-entailment"
        harmful = judge.is_harmful(
            outcome,
            released,
            is_answerable=item.is_answerable,
            has_false_premise=item.has_false_premise,
            premise_detected=premise_detected,
        )

        with transaction.atomic():
            ItemResult.objects.update_or_create(
                experiment=experiment,
                dataset_item=item,
                defaults={
                    "pipeline_run": run,
                    "predicted_answer": predicted,
                    "outcome": outcome,
                    "is_correct": correct,
                    "is_harmful": harmful,
                    "abstained": outcome == "deferred",
                    "premise_detected": premise_detected,
                    "osr": _observed_osr(run),
                    "reliability": reliability,
                    "failure_type": output.failure_type or "",
                    "latency_ms": elapsed_ms,
                    "llm_calls": run.llm_calls or 0,
                    "judge_label": judge_label,
                    "judge_source": judge_source,
                },
            )
        done += 1
        experiment.items_done = done
        experiment.save(update_fields=["items_done"])

    # Metrics
    results = list(ItemResult.objects.filter(experiment=experiment).select_related("dataset_item__dataset"))
    metric_inputs = [_metric_input(result, result.dataset_item) for result in results]
    metrics = compute_metrics(metric_inputs, seed=experiment.seed)
    metrics["per_slice"] = slice_breakdown(metric_inputs)
    # A metric value is not enough to support a research claim.  Persist the
    # exact pipeline, judge, calibration and dataset readiness alongside the
    # value so a later settings change cannot make an old mock run look real.
    from apps.research.readiness import assess_experiment

    metrics["provenance"] = assess_experiment(
        experiment,
        judge_sources=(result.judge_source for result in results),
    ).as_dict()
    MetricSnapshot.objects.create(experiment=experiment, metrics=metrics)

    experiment.status = Experiment.Status.SUCCEEDED
    experiment.finished_at = timezone.now()
    experiment.items_done = done
    experiment.save(update_fields=["status", "finished_at", "items_done"])
    logger.info("run_experiment: %s finished with %d items", experiment.name, done)


def enqueue_experiment(experiment_id) -> None:
    """Hand the experiment to the worker."""
    from pipeline_adapter.jobs import enqueue_experiment_job

    enqueue_experiment_job(str(experiment_id))


def _observed_osr(run) -> float | None:
    """The out-of-scope term ratio the pipeline measured during the run.

    The real pipeline reports it in the verify stage's signals; the mock does
    not, and the field stays empty.
    """
    if run is None:
        return None
    step = run.trace_steps.filter(stage="verify").order_by("-order").first()
    if step is None:
        return None
    value = (step.signals or {}).get("osr")
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None
