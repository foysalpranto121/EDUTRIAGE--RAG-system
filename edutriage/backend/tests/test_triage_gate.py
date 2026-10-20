import json

import pytest
from edutriage_core.gate import lambda_hat_from_reliability, platt_scale, release_decision
from edutriage_core.triage import (
    SIGNAL_NAMES,
    LlmTriagePolicy,
    TriagePolicy,
    TriageSignals,
    extract_signals,
)


def _signals(**overrides):
    base = {n: 0.0 for n in SIGNAL_NAMES}
    base.update(overrides)
    return TriageSignals(values=base)


def test_extract_signals_all_names():
    s = extract_signals(
        question="hello world",
        retrieved=[],
        draft=None,
        claim_scores=[],
        answer_support=0.5,
        premise=None,
        scope=None,
        confidence=None,
    )
    assert set(s.as_dict().keys()) == set(SIGNAL_NAMES)
    assert s["n_retrieved"] == 0.0


def test_extract_signals_concrete():
    retrieved = [
        {
            "chunk_id": 1,
            "text": "t",
            "lesson_id": 1,
            "chapter_number": 2,
            "score": 0.9,
            "bm25": 0.7,
            "relevance": 0.8,
        }
    ]

    # claim score object
    class CS:
        sentence_index = 0
        chunk_id = 1
        supported = False
        support_score = 0.3

    s = extract_signals(
        question="a b c d",
        retrieved=retrieved,
        draft={
            "short_answer": "x",
            "explanation": [{"text": "y", "citations": [{"chunk_id": 1, "support_score": 0.5}]}],
        },
        claim_scores=[CS()],
        answer_support=0.4,
        premise=None,
        scope=None,
        confidence=0.6,
        in_scope_chunk_ids={1},
    )
    assert s["n_retrieved"] == 1.0
    assert s["unsupported_claim_share"] == 1.0
    assert s["claim_support_min"] == 0.3


def test_from_weights_decide():
    w = {"accept": {"answer_support": -5.0}, "repair_claims": {"answer_support": 5.0}}
    b = {"accept": 0.0, "repair_claims": 0.0}
    p = TriagePolicy.from_weights(w, b)
    sig = _signals(answer_support=0.9)
    d = p.decide(sig)
    assert d.chosen == "repair_claims"
    assert abs(sum(d.probabilities.values()) - 1.0) < 1e-9
    assert d.kind == "triage"


def test_rule_based():
    p = TriagePolicy.rule_based()
    # false premise
    d = p.decide(_signals(false_premise_prob=0.9))
    assert d.chosen == "correct_premise"
    # osr
    d = p.decide(_signals(osr=0.8))
    assert d.chosen == "defer"
    # healthy
    d = p.decide(
        _signals(
            top_rerank_score=0.9,
            answer_support=0.9,
            claim_support_mean=0.9,
            evidence_coverage=0.9,
            top_margin=0.5,
        )
    )
    assert d.chosen == "accept"


def test_load(tmp_path):
    data = {
        "version": 1,
        "name": "x",
        "actions": list(__import__("edutriage_core.triage.policy", fromlist=["ACTIONS"]).ACTIONS),
        "weights": {"accept": {"answer_support": 1.0, "bogus_signal": 2.0}},
        "bias": {"accept": 0.5},
    }
    path = tmp_path / "p.json"
    path.write_text(json.dumps(data))
    p = TriagePolicy.load(str(path))
    assert p.name == "x"
    with pytest.raises(FileNotFoundError):
        TriagePolicy.load(str(tmp_path / "missing.json"))


def test_platt():
    high = platt_scale({"answer_support": 1.0})
    low = platt_scale({"answer_support": 0.0})
    assert high > low
    assert 0.0 <= high <= 1.0


def test_lambda():
    lam, n = lambda_hat_from_reliability([0.9, 0.8, 0.7, 0.6], [False, True, False, True], 0.2)
    assert lam == 0.9
    assert n == 4
    with pytest.raises(ValueError):
        lambda_hat_from_reliability([0.9], [False], 1.5)
    with pytest.raises(ValueError):
        lambda_hat_from_reliability([0.9, 0.8], [False], 0.2)


def test_release_decision():
    assert release_decision(0.9, 0.8) == (True, "released")
    assert release_decision(0.7, 0.8) == (False, "below_threshold")


class FakeResp:
    def __init__(self, data):
        self.data = data


class FakeClient:
    def __init__(self, data=None, raise_=False):
        self.data = data
        self.raise_ = raise_

    def chat(self, messages, *, json_schema=None, **kw):
        if self.raise_:
            raise RuntimeError("boom")
        return FakeResp(self.data)


def test_llm():
    c = FakeClient(data={"action": "defer", "failure_type": "out_of_syllabus"})
    pol = LlmTriagePolicy(c)
    d = pol.decide(_signals())
    assert d.chosen == "defer"
    c2 = FakeClient(raise_=True)
    pol2 = LlmTriagePolicy(c2, fallback=TriagePolicy.rule_based())
    d2 = pol2.decide(_signals())
    assert d2.chosen is not None
