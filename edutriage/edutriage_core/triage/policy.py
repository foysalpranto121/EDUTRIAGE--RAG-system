"""Learned triage policy."""

from __future__ import annotations

import json
import math
import os
from dataclasses import dataclass

from edutriage_core.contract.schemas import TriageDecision

from .signals import TriageSignals

ACTIONS: tuple[str, ...] = (
    "accept",
    "re_retrieve",
    "reground",
    "decompose",
    "repair_claims",
    "correct_premise",
    "rescope",
    "defer",
)
FAILURE_TYPES: tuple[str, ...] = (
    "retrieval_miss",
    "grounding_failure",
    "compositional_gap",
    "partial_hallucination",
    "false_premise",
    "scope_drift",
    "out_of_syllabus",
)
ACTION_FAILURE_TYPES: dict[str, str] = {
    "accept": "",
    "re_retrieve": "retrieval_miss",
    "reground": "grounding_failure",
    "decompose": "compositional_gap",
    "repair_claims": "partial_hallucination",
    "correct_premise": "false_premise",
    "rescope": "scope_drift",
    "defer": "out_of_syllabus",
}


@dataclass(frozen=True)
class TriagePolicy:
    name: str
    actions: tuple[str, ...]
    weights: dict[str, dict[str, float]]
    bias: dict[str, float]

    @classmethod
    def load(cls, path: str | os.PathLike[str]) -> TriagePolicy:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        name = data.get("name", "loaded")
        actions = tuple(data.get("actions", list(ACTIONS)))
        raw_weights = data.get("weights", {})
        raw_bias = data.get("bias", {})
        weights: dict[str, dict[str, float]] = {}
        bias: dict[str, float] = {}
        for a in actions:
            w = raw_weights.get(a, {})
            # ignore unknown signal names? spec says ignore unknown signal names in file
            weights[a] = {k: float(v) for k, v in w.items()}
            bias[a] = float(raw_bias.get(a, 0.0))
        return cls(name=name, actions=actions, weights=weights, bias=bias)

    @classmethod
    def rule_based(cls) -> TriagePolicy:
        w: dict[str, dict[str, float]] = {a: {} for a in ACTIONS}
        b: dict[str, float] = {a: 0.0 for a in ACTIONS}
        # correct_premise when false_premise_prob >= 0.5
        w["correct_premise"]["false_premise_prob"] = 10.0
        b["correct_premise"] = -4.0
        # defer when osr >= 0.5 or top_rerank_score < 0.15
        w["defer"]["osr"] = 10.0
        b["defer"] = -5.0
        w["defer"]["top_rerank_score"] = -10.0
        # re_retrieve when bm25_dense_agreement < 0.3 and top_margin < 0.05
        w["re_retrieve"]["bm25_dense_agreement"] = -10.0
        b["re_retrieve"] = -2.0
        w["re_retrieve"]["top_margin"] = -10.0
        # decompose when evidence_coverage high, top_margin small, question long
        w["decompose"]["evidence_coverage"] = 5.0
        w["decompose"]["top_margin"] = -5.0
        w["decompose"]["question_length"] = 0.5
        b["decompose"] = -6.0
        # repair_claims when unsupported_claim_share > 0 and claim_support_mean >= 0.5
        w["repair_claims"]["unsupported_claim_share"] = 10.0
        w["repair_claims"]["claim_support_mean"] = 5.0
        b["repair_claims"] = -6.0
        # reground when answer_support < 0.5 and claim_support_mean < 0.5
        w["reground"]["answer_support"] = -5.0
        w["reground"]["claim_support_mean"] = -5.0
        b["reground"] = 2.0
        # accept otherwise: bias high
        b["accept"] = 0.0
        return cls(name="rule_based", actions=ACTIONS, weights=w, bias=b)

    @classmethod
    def from_weights(cls, weights, bias, name="custom"):
        w = {a: dict(weights.get(a, {})) for a in (weights.keys() | bias.keys() | set(ACTIONS))}
        # ensure all actions present
        for a in ACTIONS:
            w.setdefault(a, {})
        b = {a: float(bias.get(a, 0.0)) for a in ACTIONS}
        actions = ACTIONS
        return cls(name=name, actions=actions, weights=w, bias=b)

    def scores(self, signals: TriageSignals) -> dict[str, float]:
        out: dict[str, float] = {}
        for a in self.actions:
            s = self.bias.get(a, 0.0)
            for sig, ww in self.weights.get(a, {}).items():
                s += ww * signals.get(sig, 0.0)
            out[a] = float(s)
        return out

    def probabilities(self, signals: TriageSignals) -> dict[str, float]:
        sc = self.scores(signals)
        vals = [sc[a] for a in self.actions]
        m = max(vals) if vals else 0.0
        exps = [math.exp(v - m) for v in vals]
        total = sum(exps)
        return {a: float(e / total) for a, e in zip(self.actions, exps, strict=False)}

    def decide(self, signals: TriageSignals, question: str = "") -> TriageDecision:
        probs = self.probabilities(signals)
        best_action = self.actions[0]
        best_score = None
        sc = self.scores(signals)
        for a in self.actions:
            if best_score is None or sc[a] > best_score:
                best_score = sc[a]
                best_action = a
        ft = ACTION_FAILURE_TYPES.get(best_action, "")
        return TriageDecision(
            kind="triage", chosen=best_action, failure_type=ft if ft != "" else None, probabilities=probs
        )


def decide(signals: TriageSignals, policy: TriagePolicy) -> TriageDecision:
    return policy.decide(signals)
