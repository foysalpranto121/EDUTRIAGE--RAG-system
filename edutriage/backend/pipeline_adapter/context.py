"""Builds the pipeline input for a run.

This is the Django side of the contract: it resolves the corpus version and
the learner scope, loads the retrievable text and hands it to the pipeline.
The pipeline itself never touches the database.
"""

from __future__ import annotations

import logging

from edutriage_core.contract.schemas import PipelineInput, PipelineScope, PipelineSystem

from apps.curriculum.models import CorpusVersion, Textbook
from apps.curriculum.retrieval import documents_for_scope

logger = logging.getLogger(__name__)


def resolve_corpus_version(textbook: Textbook, corpus_version_id: int | None = None) -> CorpusVersion | None:
    """The corpus version a run searches.

    The explicit one; else the newest ready one for the textbook; else the
    newest draft. Imported public corpora stay drafts until the human review
    freezes them, yet their content is complete and their precomputed
    retrieval and scope indexes are what make an answer take seconds, not
    minutes. Research runs always name their frozen corpus explicitly.
    """
    if corpus_version_id:
        corpus = CorpusVersion.objects.filter(pk=corpus_version_id).first()
        if corpus is not None:
            return corpus
        logger.warning("Corpus version %s not found; falling back to the textbook", corpus_version_id)
    corpora = (
        CorpusVersion.objects.filter(textbooks=textbook)
        .prefetch_related("textbooks", "held_out_lessons")
        .order_by("-built_at", "-id")
    )
    return (
        corpora.filter(status=CorpusVersion.Status.READY).first()
        or corpora.filter(status=CorpusVersion.Status.DRAFT).first()
    )


def build_pipeline_input(
    *,
    run_id: str,
    question: str,
    textbook: Textbook,
    max_chapter: int,
    system_key: str,
    corpus_version_id: int | None = None,
    params: dict | None = None,
    options: list[str] | None = None,
) -> PipelineInput:
    """Assemble the PipelineInput for one run."""
    corpus = resolve_corpus_version(textbook, corpus_version_id)
    documents = documents_for_scope(corpus, textbook, max_chapter=max_chapter)
    logger.info(
        "Run %s: system=%s textbook=%s scope<=chapter %s corpus=%s documents=%d",
        run_id,
        system_key,
        textbook.id,
        max_chapter,
        corpus.name if corpus else "none",
        len(documents),
    )
    return PipelineInput(
        run_id=run_id,
        question=question,
        scope=PipelineScope(textbook_id=textbook.id, max_chapter=max_chapter),
        system=PipelineSystem(key=system_key, params=params or {}),
        corpus_version_id=corpus.id if corpus else None,
        options=options,
        documents=documents,
    )
