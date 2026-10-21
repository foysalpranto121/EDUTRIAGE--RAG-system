"""B7 - Adaptive-RAG.

A complexity router decides whether the question needs no retrieval, one
retrieval step, or a multi-step decomposition (proposal Table 4).  The
proposal trains the router on silver labels. A separately trained question-only
router now replaces the development heuristic in strict research execution.
The compact TF-IDF classifier and decomposition strategy are declared as a
laptop reproduction variant, not the upstream T5-large/IRCoT implementation.

The router's decision and the signals behind it are written to the trace, so
the inspector shows why a question was routed the way it was.
"""

from __future__ import annotations

import time
from typing import Any

from edutriage_core.artifacts import ResearchConfigurationError
from edutriage_core.contract.schemas import PipelineInput, PipelineOutput, TraceSink, null_sink
from edutriage_core.generation import prompts
from edutriage_core.generation.schemas import DECOMPOSITION_SCHEMA, DRAFT_SCHEMA
from edutriage_core.retrieval.tokenize import tokenize

from ..pipeline.common import Runtime, emit, generate, output_from_draft, retrieve, runtime_for_input
from .common import CallCounter

NO_RETRIEVAL = "no_retrieval"
SINGLE_STEP = "single_step"
MULTI_STEP = "multi_step"

#: Cues that a question needs more than one hop.
MULTI_HOP_CUES = (
    " and then",
    " and what",
    " compared to",
    " versus ",
    " difference between",
    " how does",
    " why does",
    " what causes",
    " both ",
    " together",
)


class Router:
    """Decides how much work a question needs."""

    def route(self, question: str) -> str:
        raise NotImplementedError

    def signals(self, question: str) -> dict[str, Any]:
        return {}

    def provenance(self) -> dict[str, Any]:
        return {"backend": "unattested_router", "learned": False, "exact_upstream_reproduction": False}


class HeuristicRouter(Router):
    """A cheap router based on the question's shape.

    It is the stand-in for the trained router; the paper's ablation on the
    router itself is a Phase 9 experiment.
    """

    def route(self, question: str) -> str:
        lowered = f" {question.lower()} "
        terms = tokenize(question)
        if any(cue in lowered for cue in MULTI_HOP_CUES) and len(terms) >= 10:
            return MULTI_STEP
        if len(terms) <= 4:
            return NO_RETRIEVAL
        return SINGLE_STEP

    def signals(self, question: str) -> dict[str, Any]:
        lowered = f" {question.lower()} "
        return {
            "n_terms": float(len(tokenize(question))),
            "multi_hop_cue": 1.0 if any(cue in lowered for cue in MULTI_HOP_CUES) else 0.0,
        }

    def provenance(self) -> dict[str, Any]:
        return {
            "backend": "heuristic",
            "learned": False,
            "question_only": True,
            "exact_upstream_reproduction": False,
        }


def run_b7_adaptive_rag(
    pipeline_input: PipelineInput,
    trace_sink: TraceSink = null_sink,
    fast: bool = False,
    runtime: Runtime | None = None,
    router: Router | None = None,
) -> PipelineOutput:
    """Route the question, then answer it with the effort the router asked for."""
    runtime = runtime_for_input(pipeline_input, runtime)
    router = router or getattr(runtime, "router", None) or HeuristicRouter()
    if callable(getattr(router, "for_run", None)):
        router = router.for_run()
    collection = (
        getattr(router, "collection_only", False) and runtime.provenance.get("research_purpose") == "train"
    )
    if runtime.strict_research and not getattr(router, "learned", False) and not collection:
        raise ResearchConfigurationError(
            "B7 research requires a trained question-only router, not the heuristic"
        )
    counter = CallCounter()
    question = pipeline_input.question

    started = time.perf_counter()
    route = router.route(question)
    if route not in {NO_RETRIEVAL, SINGLE_STEP, MULTI_STEP}:
        raise ResearchConfigurationError("The router returned an unknown retrieval strategy")
    runtime.provenance["adaptive_router"] = {**router.provenance(), "selected_route": route}
    emit(
        trace_sink,
        pipeline_input.run_id,
        1,
        "retrieve",
        f"Router: {route}.",
        int((time.perf_counter() - started) * 1000),
        signals=router.signals(question),
        payload={"route": route, "router": router.provenance()},
    )

    passages: list[dict] = []
    if route == NO_RETRIEVAL:
        passages = []
    elif route == MULTI_STEP:
        started = time.perf_counter()
        data, completion = generate(
            runtime, prompts.build_decomposition_messages(question), DECOMPOSITION_SCHEMA
        )
        counter.record(completion)
        sub_questions = [str(item) for item in (data.get("sub_questions") or [])][:2]
        seen = set()
        for sub_question in sub_questions:
            for passage in retrieve(pipeline_input, runtime, query=sub_question, top_k=2):
                if passage["chunk_id"] not in seen:
                    seen.add(passage["chunk_id"])
                    passages.append(passage)
        emit(
            trace_sink,
            pipeline_input.run_id,
            2,
            "action",
            f"Multi-step route: {len(sub_questions)} sub-questions.",
            int((time.perf_counter() - started) * 1000),
            action="decompose",
            payload={"chunk_ids": [passage["chunk_id"] for passage in passages]},
        )
    else:
        started = time.perf_counter()
        passages = retrieve(pipeline_input, runtime)
        emit(
            trace_sink,
            pipeline_input.run_id,
            2,
            "retrieve",
            f"Retrieved {len(passages)} chunks (top score {passages[0]['score']:.2f})."
            if passages
            else "Retrieved 0 chunks.",
            int((time.perf_counter() - started) * 1000),
            signals={
                "top_rerank_score": round(passages[0]["score"], 3) if passages else 0.0,
                "n_chunks": len(passages),
            },
            payload={"chunk_ids": [passage["chunk_id"] for passage in passages]},
        )

    started = time.perf_counter()
    draft, completion = generate(runtime, prompts.build_draft_messages(question, passages), DRAFT_SCHEMA)
    counter.record(completion)
    emit(
        trace_sink,
        pipeline_input.run_id,
        3,
        "draft",
        "Drafted the answer.",
        int((time.perf_counter() - started) * 1000),
        payload={"draft": (draft.get("short_answer") or "")[:280]},
    )
    emit(trace_sink, pipeline_input.run_id, 4, "output", "Response assembled.", 0)
    return output_from_draft(
        draft,
        passages=passages,
        reliability=1.0,
        lambda_hat=0.0,
        cost=counter.cost(),
    )


__all__ = ["HeuristicRouter", "Router", "run_b7_adaptive_rag"]
