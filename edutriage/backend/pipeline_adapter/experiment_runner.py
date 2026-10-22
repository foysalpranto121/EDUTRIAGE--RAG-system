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
import threading
import time
import uuid
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from types import SimpleNamespace

from django.conf import settings
from django.db import connections, transaction
from django.utils import timezone
from edutriage_core.contract.schemas import PipelineInput, PipelineScope, PipelineSystem
from edutriage_core.metrics import judge
from edutriage_core.metrics.metrics import MetricInput, compute_metrics, slice_breakdown

logger = logging.getLogger(__name__)

BATCH_SIZE = 20


#: Experiment settings for the runner itself, never passed to the pipeline (or its identity).
RUNNER_ONLY_KEYS = frozenset({"evaluation_staged"})
#: The judge label of a result generated with staged evaluation and not yet scored.
PENDING_EVALUATION = "pending-evaluation"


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
            params={
                **(experiment.system_config.params or {}),
                **{k: v for k, v in (experiment.run_config or {}).items() if k not in RUNNER_ONLY_KEYS},
            },
        ),
        corpus_version_id=corpus.id if corpus else None,
        options=item.options or None,
        documents=[
            doc
            for doc in documents
            if doc.textbook_id == textbook_id and doc.chapter_number <= chapter_number
        ],
        seed=experiment.seed,
    )


def _metric_input(result, item) -> MetricInput:
    run = result.pipeline_run
    provenance = run.runtime_provenance if run else {}
    # A question answered alongside others waits for them: its latency and the device's
    # peak memory are not single-question measurements, so they are left out.
    alone = int((provenance.get("execution") or {}).get("concurrent_items") or 1) == 1
    return MetricInput(
        outcome=result.outcome,
        is_correct=result.is_correct,
        is_harmful=result.is_harmful,
        abstained=result.abstained,
        premise_detected=result.premise_detected,
        is_answerable=item.is_answerable,
        has_false_premise=item.has_false_premise,
        osr=result.osr,
        latency_ms=result.latency_ms if alone else None,
        llm_calls=result.llm_calls,
        reliability=result.reliability or 0.0,
        slice=item.dataset.slice,
        failure_type=result.failure_type,
        extra={
            "id": item.id,
            **provenance.get("evaluation", {}),
            "tokens_in": run.tokens_in if run else None,
            "tokens_out": run.tokens_out if run else None,
            "peak_vram_mb": provenance.get("gpu_measurement", {}).get("peak_vram_mb") if alone else None,
            "candidate_evaluation": provenance.get("candidate_evaluation", {}),
        },
    )


def _fail(experiment, exc, run=None):
    from apps.tutor.models import PipelineRun

    if run is not None:
        run.status = PipelineRun.Status.FAILED
        run.error_code = "research_execution_failed"
        run.error_message = str(exc)
        run.save(update_fields=["status", "error_code", "error_message"])
    experiment.status = experiment.Status.FAILED
    experiment.finished_at = timezone.now()
    experiment.notes = f"{experiment.notes}\nFailed: {exc}".strip()
    experiment.save(update_fields=["status", "finished_at", "notes"])
    logger.error("Experiment %s failed: %s", experiment.pk, exc)


def _evaluate(run, response, item, documents, *, strict):
    """Evaluate both the shown response and the uncensored final candidate."""
    from pipeline_adapter.evaluation import evaluate_correctness, evaluate_response

    predicted = response.short_answer or ""
    outcome, released = response.outcome, bool(response.released)
    correct, source, label = None, "rule", "structural-deferral"
    if released:
        correct, source, label = evaluate_correctness(predicted, item, strict=strict)
    evaluation = evaluate_response(response, documents, strict=strict and released)
    premise_detected = bool(response.premise_correction) or outcome == "premise_corrected"
    premise_step = run.trace_steps.filter(stage="premise_check").order_by("-order").first()
    if premise_step:
        premise_detected = (
            premise_detected or float((premise_step.signals or {}).get("false_premise_prob", 0)) >= 0.5
        )
    harmful = judge.is_harmful(
        outcome,
        released,
        is_answerable=item.is_answerable,
        has_false_premise=item.has_false_premise,
        premise_detected=premise_detected,
        is_correct=correct,
    )
    if released and evaluation.get("claim_support_rate") is not None:
        harmful = harmful or evaluation["claim_support_rate"] < 1.0
    if released and evaluation.get("answer_faithfulness_score") is not None:
        harmful = harmful or evaluation["answer_faithfulness_score"] < 0.5
    provenance = dict(run.runtime_provenance or {})
    provenance["evaluation"] = {**evaluation, "judge_source": source, "judge_label": label}
    gate = run.trace_steps.filter(stage="gate").order_by("-order").first()
    payload = (gate.payload or {}) if gate else {}
    draft = payload.get("candidate")
    if isinstance(draft, dict):
        candidate = SimpleNamespace(
            short_answer=draft.get("short_answer", ""),
            explanation=draft.get("explanation", []),
            released=True,
        )
        candidate_documents = [doc for doc in documents if doc.chunk_id in payload.get("chunk_ids", [])]
        cc, cs, cl = evaluate_correctness(candidate.short_answer, item, strict=strict)
        ce = evaluate_response(candidate, candidate_documents, strict=strict)
        ch = judge.is_harmful(
            "premise_corrected" if payload.get("candidate_premise_corrected") else "answered",
            True,
            is_answerable=item.is_answerable,
            has_false_premise=item.has_false_premise,
            premise_detected=bool(payload.get("candidate_premise_corrected")),
            is_correct=cc,
        )
        if ce.get("claim_support_rate") is not None:
            ch = ch or ce["claim_support_rate"] < 1.0
        if ce.get("answer_faithfulness_score") is not None:
            ch = ch or ce["answer_faithfulness_score"] < 0.5
        independent = (
            cs in {"nli", "llm"} or cl in {"normalized-exact", "structural-unanswerable"}
        ) and bool(ce.get("faithfulness_evaluator", {}).get("independent"))
        provenance["candidate_evaluation"] = {
            "correct": cc,
            "harmful": bool(ch),
            "harmless": not ch,
            "independent": independent,
            "judge_source": cs,
            "judge_label": cl,
            "reliability": float(
                payload.get("reliability", (gate.signals or {}).get("r", response.reliability_score or 0))
            ),
            "reliability_features": payload.get("reliability_features", {}),
            "features": payload.get("reliability_features", {}),
            **ce,
        }
    elif not released:
        provenance["candidate_evaluation"] = {
            "intrinsic_deferral": True,
            "reliability": 0.0,
            "harmful": False,
            "harmless": True,
            "independent": True,
            "reason": "structural_no_candidate",
        }
    run.runtime_provenance = provenance
    run.save(update_fields=["runtime_provenance"])
    return correct, source, label, harmful, premise_detected


def _validate_research_inputs(experiment, items):
    from edutriage_core.artifacts import ResearchConfigurationError

    params = {**(experiment.system_config.params or {}), **(experiment.run_config or {})}
    strict = bool(settings.RESEARCH_STRICT or params.get("research_strict"))
    if not strict:
        return False
    purpose = params.get("research_purpose", "test")
    required = {
        "train": "train",
        "platt_fit": "calibration",
        "gate_calibration": "calibration",
        "dev": "dev",
        "test": "test",
    }.get(purpose)
    if not items or any(item.dataset.split != required for item in items):
        raise ResearchConfigurationError(f"Research purpose {purpose} requires a nonempty {required} split")
    if not experiment.corpus_version_id:
        raise ResearchConfigurationError("Research requires a frozen corpus version")
    for item in items:
        if item.metadata.get("requires_slice_review"):
            raise ResearchConfigurationError(
                "Public source rows require actual curriculum/slice review before research evaluation"
            )
        if not item.scope_max_chapter_id or not item.dataset.content_sha256:
            raise ResearchConfigurationError("Research items need explicit scope and source hashes")
        if not item.metadata.get("group_key") or not item.metadata.get("release_manifest_sha256"):
            raise ResearchConfigurationError("Import a frozen group-disjoint release before research runs")
        if purpose in {"platt_fit", "gate_calibration"} and item.metadata.get("calibration_role") != purpose:
            raise ResearchConfigurationError("Freeze distinct calibration_role groups for Platt fit and CRC")
    return True


def _check_source_disjointness(item, provenance, purpose):
    from edutriage_core.artifacts import ResearchConfigurationError

    group = str(item.metadata.get("group_key", ""))
    # A triage ablation runs rules or the LLM, but inherits the trained policy's data.
    inherited = (provenance.get("ablation") or {}).get("inherited_triage_policy")
    training = (inherited or provenance.get("triage_policy", {})).get("training", {})
    fit = provenance.get("reliability_calibrator", {}).get("fit") or {}
    gate = provenance.get("gate_calibration") or {}
    forbidden = set(training.get("groups", [])) if purpose != "train" else set()
    if purpose in {"gate_calibration", "dev", "test"}:
        forbidden.update(fit.get("groups", []))
    if purpose in {"dev", "test"}:
        forbidden.update(gate.get("source_groups", []))
    if group in forbidden:
        raise ResearchConfigurationError("Source group overlaps training, Platt fit or gate-calibration data")


def _cancelled(experiment_id) -> bool:
    from apps.research.models import Experiment

    return Experiment.objects.filter(pk=experiment_id, status=Experiment.Status.CANCELLED).exists()


class _ItemFailure(Exception):
    """A dataset item whose run failed; it fails the experiment."""

    def __init__(self, exc: BaseException, run=None):
        super().__init__(str(exc))
        self.exc = exc
        self.run = run


def _run_item(experiment, item, corpus, documents, pipeline_fn, *, strict: bool, staged: bool, parallel: int):
    """Answer one dataset item and record its result."""
    from apps.research.models import ItemResult
    from apps.tutor.models import PipelineRun
    from pipeline_adapter.persistence import persist_output
    from pipeline_adapter.trace_sink import django_trace_sink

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

    try:
        output = pipeline_fn(pipeline_input, django_trace_sink, fast=True)
        elapsed_ms = int((time.time() - started) * 1000)
        if output.error:
            raise ValueError(output.error.get("message", "Pipeline execution failed"))
        output.provenance["dataset_snapshot"] = {
            "id": item.dataset_id,
            "name": item.dataset.name,
            "split": item.dataset.split,
            "source": item.dataset.source,
            "slice": item.dataset.slice,
            "content_sha256": item.dataset.content_sha256 or None,
            "license_note": item.dataset.license_note,
            "item_count": item.dataset.item_count,
            "source_filename": item.dataset.source_filename,
            "item_id": item.pk,
            "metadata": dict(item.metadata),
        }
        output.provenance["corpus_snapshot"] = (
            {
                "id": corpus.pk,
                "name": corpus.name,
                "status": corpus.status,
                "embedding_model": corpus.embedding_model,
                "chunk_size_words": corpus.chunk_size_words,
            }
            if corpus
            else None
        )
        # llama-server batches concurrent requests, which is not bit-identical to one at a time.
        output.provenance["execution"] = {"concurrent_items": parallel}
        if strict:
            _check_source_disjointness(
                item, output.provenance, pipeline_input.system.params.get("research_purpose", "test")
            )
            previous = ItemResult.objects.filter(experiment=experiment).select_related("pipeline_run").first()
            if previous and previous.pipeline_run.runtime_provenance.get(
                "configuration_identity"
            ) != output.provenance.get("configuration_identity"):
                raise ValueError(
                    "Configuration changed during or since the experiment; start a new experiment"
                )
        response = persist_output(run, output, elapsed_ms)
        if response is None:
            raise ValueError("Pipeline produced no response")
        if staged:
            correct, judge_source, judge_label, harmful, premise_detected = (
                None,
                "",
                PENDING_EVALUATION,
                False,
                None,
            )
        else:
            correct, judge_source, judge_label, harmful, premise_detected = _evaluate(
                run, response, item, pipeline_input.documents, strict=strict
            )
    except Exception as exc:
        raise _ItemFailure(exc, run) from exc

    try:
        response = run.response
    except Exception:
        response = None
    predicted = (response.short_answer if response else "") or ""
    outcome = response.outcome if response else "deferred"
    reliability = float(response.reliability_score or 0.0) if response else 0.0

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


def run_experiment(experiment_id: str, parallel: int = 1) -> None:
    """Worker-side: run the experiment to the end (or until it is cancelled).

    ``parallel`` items are answered at once: their generator requests overlap
    and llama-server batches them (start it with as many slots,
    ``LLAMA_PARALLEL``). Local model inference stays serialized
    (``edutriage_core.concurrency``). One is the default and runs inline.
    """
    from apps.curriculum.retrieval import documents_for_scope
    from apps.research.models import Experiment, ItemResult
    from pipeline_adapter.registry import get as get_pipeline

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
    try:
        strict = _validate_research_inputs(experiment, items)
    except Exception as exc:
        _fail(experiment, exc)
        return
    experiment.items_total = len(items)
    experiment.status = Experiment.Status.RUNNING
    experiment.started_at = experiment.started_at or timezone.now()
    experiment.save(update_fields=["items_total", "status", "started_at"])

    corpus = experiment.corpus_version
    documents = documents_for_scope(corpus, None, max_chapter=None) if corpus else []
    staged = bool((experiment.run_config or {}).get("evaluation_staged"))
    parallel = max(1, int(parallel))
    finished = set(ItemResult.objects.filter(experiment=experiment).values_list("dataset_item_id", flat=True))
    pending = [item for item in items if item.pk not in finished]
    state = {"done": len(items) - len(pending), "failure": None, "cancelled": False}
    lock = threading.Lock()
    stop = threading.Event()

    def answer(item) -> None:
        try:
            _run_item(
                experiment,
                item,
                corpus,
                documents,
                pipeline_fn,
                strict=strict,
                staged=staged,
                parallel=parallel,
            )
            with lock:
                state["done"] += 1
                Experiment.objects.filter(pk=experiment.pk).update(items_done=state["done"])
        except Exception as exc:
            failure = exc if isinstance(exc, _ItemFailure) else _ItemFailure(exc)
            with lock:
                state["failure"] = state["failure"] or failure
            stop.set()
        finally:
            if parallel > 1:
                connections.close_all()  # this worker thread's own connection

    if parallel == 1:
        for item in pending:
            if _cancelled(experiment.id):
                state["cancelled"] = True
                break
            answer(item)
            if stop.is_set():
                break
    else:
        with ThreadPoolExecutor(max_workers=parallel, thread_name_prefix="experiment") as pool:
            in_flight: set = set()
            for item in pending:
                while len(in_flight) >= parallel:
                    _, in_flight = wait(in_flight, return_when=FIRST_COMPLETED)
                if stop.is_set():
                    break
                if _cancelled(experiment.id):
                    state["cancelled"] = True
                    break
                in_flight.add(pool.submit(answer, item))
            wait(in_flight)

    done = state["done"]
    if state["failure"] is not None:
        _fail(experiment, state["failure"].exc, state["failure"].run)
        return
    if state["cancelled"]:
        logger.info("run_experiment: %s cancelled after %d items", experiment.name, done)
        experiment.status = Experiment.Status.CANCELLED
        experiment.finished_at = timezone.now()
        experiment.items_done = done
        experiment.save(update_fields=["status", "finished_at", "items_done"])
        return
    if staged:
        experiment.status = Experiment.Status.AWAITING_EVALUATION
        experiment.items_done = done
        experiment.save(update_fields=["status", "items_done"])
        logger.info("run_experiment: %s generated %d items; evaluation is staged", experiment.name, done)
        return
    experiment.items_done = done
    _finish(experiment, strict, done)


def _finish(experiment, strict: bool, done: int) -> None:
    """Compute and store the metrics, then mark the experiment as succeeded."""
    from apps.research.models import Experiment, ItemResult, MetricSnapshot

    # Metrics
    results = list(
        ItemResult.objects.filter(experiment=experiment).select_related(
            "dataset_item__dataset", "pipeline_run"
        )
    )
    metric_inputs = [_metric_input(result, result.dataset_item) for result in results]
    metrics = compute_metrics(
        metric_inputs, seed=experiment.seed, bootstrap=settings.RESEARCH_BOOTSTRAP_SAMPLES if strict else 1000
    )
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


def _correctness_answers(run, response) -> list[str]:
    """The answers ``_evaluate`` grades for correctness: the released one and the gate's candidate."""
    answers = [response.short_answer or ""] if response.released else []
    gate = run.trace_steps.filter(stage="gate").order_by("-order").first()
    draft = ((gate.payload or {}) if gate else {}).get("candidate")
    if isinstance(draft, dict):
        answers.append(draft.get("short_answer", ""))
    return answers


def evaluate_experiment(experiment_id: str, stage: str) -> dict:
    """Score an experiment generated with staged evaluation, in two passes.

    ``judge``: only the offline judge server and the evaluation NLI run. Every
    answer that needs adjudication is judged and the verdict stored.
    ``score``: the judge server is stopped. The full evaluation runs with the
    evaluation NLI and AlignScore, reads the stored verdicts, and the metrics
    are computed. Both passes evaluate exactly what inline evaluation does.
    """
    from apps.curriculum.retrieval import documents_for_scope
    from apps.research.models import Experiment, ItemResult
    from pipeline_adapter.evaluation import evaluate_correctness, stored_judge_verdicts_only

    if stage not in {"judge", "score"}:
        raise ValueError("stage must be judge or score")
    experiment = Experiment.objects.select_related("system_config", "corpus_version").get(pk=experiment_id)
    if experiment.status != Experiment.Status.AWAITING_EVALUATION:
        raise ValueError(f"Experiment is {experiment.status}, not awaiting evaluation")
    items = _experiment_items(experiment)
    strict = _validate_research_inputs(experiment, items)
    pending = list(
        ItemResult.objects.filter(experiment=experiment, judge_label=PENDING_EVALUATION).select_related(
            "dataset_item__dataset", "dataset_item__scope_max_chapter", "pipeline_run"
        )
    )
    corpus = experiment.corpus_version
    documents = documents_for_scope(corpus, None, max_chapter=None) if corpus else []
    summary = {"stage": stage, "pending": len(pending), "evaluated": 0, "answers_checked": 0}
    for result in pending:
        run = result.pipeline_run
        response = run.response
        if stage == "judge":
            for answer in _correctness_answers(run, response):
                evaluate_correctness(answer, result.dataset_item, strict=strict)
                summary["answers_checked"] += 1
            continue
        scoped = _pipeline_input(experiment, result.dataset_item, corpus, documents).documents
        with stored_judge_verdicts_only():
            correct, judge_source, judge_label, harmful, premise_detected = _evaluate(
                run, response, result.dataset_item, scoped, strict=strict
            )
        result.is_correct = correct
        result.judge_source = judge_source
        result.judge_label = judge_label
        result.is_harmful = harmful
        result.premise_detected = premise_detected
        result.save(
            update_fields=["is_correct", "judge_source", "judge_label", "is_harmful", "premise_detected"]
        )
        summary["evaluated"] += 1
    if stage == "score":
        _finish(experiment, strict, ItemResult.objects.filter(experiment=experiment).count())
    return summary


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
