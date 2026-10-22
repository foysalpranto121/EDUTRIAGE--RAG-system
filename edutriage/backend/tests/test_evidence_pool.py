"""Independent faithfulness scores each claim against a bounded evidence pool, not every in-scope chunk."""

from __future__ import annotations

from types import SimpleNamespace

from edutriage_core.metrics.faithfulness import score_faithfulness
from edutriage_core.retrieval.documents import Document

from pipeline_adapter import evaluation


class CountingScorer:
    def __init__(self):
        self.contexts = []

    def __call__(self, context, claim):
        self.contexts.append(context)
        return 0.9 if "sugar" in context and "sugar" in claim else 0.1

    def provenance(self):
        return {"independent": True}


def test_a_claim_is_scored_against_its_pool_and_citations():
    documents = {1: "Plants make sugar.", 2: "Rocks erode.", 3: "Rivers flow."}
    scorer = CountingScorer()
    result = score_faithfulness(
        [{"text": "Plants make sugar.", "citations": [{"chunk_id": 3}]}],
        documents,
        scorer,
        evidence=lambda text: {1: documents[1]},
    )
    assert result["claim_support_rate"] == 1.0
    assert "Rocks erode." not in scorer.contexts


def test_evaluate_response_bounds_the_evidence_pool(settings, monkeypatch):
    settings.EVALUATION_EVIDENCE_TOP_K = 2
    scorer = CountingScorer()
    monkeypatch.setattr(evaluation, "get_faithfulness_scorer", lambda: scorer)
    documents = [Document(1, "Plants make sugar from light.", 1, 1, 1)] + [
        Document(i, f"Unrelated passage number {i} about rocks.", 1, 1, 1) for i in range(2, 40)
    ]
    response = SimpleNamespace(
        short_answer="sugar",
        explanation=[{"text": "Plants make sugar.", "citations": [{"chunk_id": 1}]}],
        released=True,
    )

    result = evaluation.evaluate_response(response, documents)

    assert result["evidence_pool"] == {
        "method": evaluation.EVIDENCE_POOL_METHOD,
        "top_k": 2,
        "scope_chunks": 39,
    }
    assert result["claim_support_rate"] == 1.0 and result["answer_faithfulness_score"] == 0.9
    # At most k pool chunks plus the citation per scoring pass, never all 39 chunks.
    assert len(scorer.contexts) < 15


def test_alignscore_reuses_a_repeated_pair():
    from pipeline_adapter.evaluation import LocalAlignScore

    scorer = object.__new__(LocalAlignScore)
    scorer.sentence_split = lambda text: [text]
    calls = []

    def pair_scores(pairs):
        calls.extend(pairs)
        return [0.8] * len(pairs)

    scorer._pair_scores = pair_scores
    assert scorer("Plants make sugar.", "Plants make sugar.") == 0.8
    assert scorer("Plants make sugar.", "Plants make sugar.") == 0.8
    assert len(calls) == 1
