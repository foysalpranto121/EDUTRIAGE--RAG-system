"""Persist the result of a pipeline run.

Shared by the question job and the experiment runner: both call a pipeline
and then need the same rows (run status, response, citations).
"""

from __future__ import annotations

import logging
from dataclasses import asdict

logger = logging.getLogger(__name__)


def persist_output(run, output, elapsed_ms: int):
    """Write the pipeline output onto the run. Returns the Response (or None)."""
    from apps.tutor.models import Citation, Response

    cost = output.cost
    run.llm_calls = cost.llm_calls
    run.tokens_in = cost.tokens_in
    run.tokens_out = cost.tokens_out
    run.peak_vram_mb = cost.peak_vram_mb
    run.latency_ms = elapsed_ms
    run.runtime_provenance = output.provenance
    reported_models = output.provenance.get("generator", {}).get("models_reported_by_server", [])
    run.model_name = ", ".join(reported_models)[:200]

    if output.error:
        run.status = run.Status.FAILED
        run.error_code = output.error.get("code", "unknown")
        run.error_message = output.error.get("message", "")
        run.save(
            update_fields=[
                "status",
                "latency_ms",
                "llm_calls",
                "tokens_in",
                "tokens_out",
                "peak_vram_mb",
                "error_code",
                "error_message",
                "runtime_provenance",
                "model_name",
            ]
        )
        return None

    run.status = run.Status.SUCCEEDED
    run.save(
        update_fields=[
            "status",
            "latency_ms",
            "llm_calls",
            "tokens_in",
            "tokens_out",
            "peak_vram_mb",
            "runtime_provenance",
            "model_name",
        ]
    )

    nearest_lesson_id = None
    if output.deferral and output.deferral.nearest_lesson_id:
        nearest_lesson_id = output.deferral.nearest_lesson_id

    premise_citation = None
    if output.premise and output.premise.citation:
        premise_citation = asdict(output.premise.citation)

    response = Response.objects.create(
        run=run,
        outcome=output.outcome,
        short_answer=output.short_answer,
        explanation=[
            {
                "text": sentence.text,
                "citations": [
                    {
                        "chunk_id": citation.chunk_id,
                        "support_score": citation.support_score,
                        "label": citation.label,
                    }
                    for citation in sentence.citations
                ],
            }
            for sentence in output.explanation
        ],
        premise_statement=output.premise.statement if output.premise else "",
        premise_correction=output.premise.correction if output.premise else "",
        premise_citation=premise_citation,
        deferral_reason=output.deferral.reason if output.deferral else "",
        deferral_message=output.deferral.message if output.deferral else "",
        nearest_lesson_id=nearest_lesson_id,
        reliability_score=output.reliability_score,
        gate_threshold=output.gate_threshold,
        released=output.released,
        failure_type=output.failure_type or "",
    )

    for index, sentence in enumerate(output.explanation):
        for citation in sentence.citations:
            try:
                Citation.objects.create(
                    response=response,
                    sentence_index=index,
                    chunk_id=citation.chunk_id,
                    support_score=citation.support_score,
                    label=citation.label,
                )
            except Exception:
                logger.warning("Skipping citation for chunk_id=%s (not in the database)", citation.chunk_id)

    return response
