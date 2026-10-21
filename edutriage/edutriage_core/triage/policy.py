"""Learned triage policy."""

from __future__ import annotations

import hashlib
import json
import math
import os
from dataclasses import dataclass, field
from typing import Any

from edutriage_core.contract.schemas import TriageDecision

from .signals import SIGNAL_NAMES, TriageSignals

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
GENERIC_ACTIONS: tuple[str, ...] = tuple(
    action for action in ACTIONS if action not in {"correct_premise", "rescope"}
)
EDUCATION_SIGNALS = frozenset(
    {"false_premise_prob", "osr", "in_scope_evidence_share", "cited_chunk_in_scope", "scope_evidence_share"}
)
GENERIC_SIGNAL_NAMES: tuple[str, ...] = tuple(name for name in SIGNAL_NAMES if name not in EDUCATION_SIGNALS)


def schema_for_variant(variant: str) -> tuple[tuple[str, ...], tuple[str, ...]]:
    if variant == "full":
        return ACTIONS, SIGNAL_NAMES
    if variant == "generic":
        return GENERIC_ACTIONS, GENERIC_SIGNAL_NAMES
    raise ValueError("Triage variant must be full or generic.")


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
    model_type: str = "linear"
    feature_names: tuple[str, ...] = SIGNAL_NAMES
    class_actions: tuple[str, ...] = ()
    metadata: dict[str, Any] = field(default_factory=dict)
    booster: Any = field(default=None, repr=False, compare=False)

    @classmethod
    def load(cls, path: str | os.PathLike[str]) -> TriagePolicy:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            raise ValueError("A triage-policy artifact must be a JSON object.")
        if data.get("model_type") == "lightgbm_multiclass":
            return cls._load_booster(data)
        if data.get("model_type", "linear") != "linear":
            raise ValueError("Unknown triage-policy model type.")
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
    def _load_booster(cls, data: dict[str, Any]) -> TriagePolicy:
        """Load only LightGBM's text format; never deserialize executable pickle objects."""
        training = data.get("training")
        if not isinstance(training, dict) or training.get("split") != "train":
            raise ValueError("A trained policy must identify a train-only training split.")
        source = training.get("source", {})
        cv_metrics = data.get("cv_metrics", {})
        if not isinstance(source, dict) or not isinstance(cv_metrics, dict):
            raise ValueError("The trained policy provenance must contain JSON objects.")
        variant = data.get("variant", "full")
        expected_actions, feature_names = schema_for_variant(variant)
        source_variant = source.get("variant", variant)
        if source_variant != variant or cv_metrics.get("variant", variant) != variant:
            raise ValueError("The policy variant disagrees with its training provenance.")
        if tuple(data.get("feature_names", ())) != feature_names:
            raise ValueError("The trained policy feature schema does not match this pipeline.")
        actions = tuple(data.get("actions", ()))
        class_actions = tuple(data.get("class_actions", ()))
        if (
            actions != expected_actions
            or len(class_actions) < 2
            or len(set(class_actions)) != len(class_actions)
        ):
            raise ValueError("The trained policy action schema is invalid.")
        if not set(class_actions) <= set(expected_actions):
            raise ValueError("The trained policy contains unknown actions.")
        model_text = data.get("model_text")
        if not isinstance(model_text, str) or not model_text.strip():
            raise ValueError("The trained policy has no model text.")
        expected = hashlib.sha256(model_text.encode("utf-8")).hexdigest()
        if data.get("model_sha256") != expected:
            raise ValueError("The trained policy model checksum does not match.")
        payload = {key: value for key, value in data.items() if key != "artifact_sha256"}
        digest = hashlib.sha256(
            json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
        ).hexdigest()
        if data.get("artifact_sha256") != digest:
            raise ValueError("The trained policy artifact checksum does not match.")
        try:
            from lightgbm import Booster
        except (ImportError, OSError) as exc:
            raise ValueError("LightGBM is required to load this trained policy.") from exc
        try:
            booster = Booster(model_str=model_text)
        except Exception as exc:
            raise ValueError("The trained policy booster text could not be loaded.") from exc
        if booster.num_feature() != len(feature_names):
            raise ValueError("The trained booster has an incompatible feature count.")
        if tuple(booster.feature_name()) != feature_names:
            raise ValueError("The trained booster has incompatible feature names.")
        return cls(
            name=str(data.get("name", "trained_lightgbm")),
            actions=expected_actions,
            weights={},
            bias={},
            model_type="lightgbm_multiclass",
            feature_names=feature_names,
            class_actions=class_actions,
            metadata={
                "variant": variant,
                "training": data["training"],
                "cv_metrics": data.get("cv_metrics", {}),
                "model_sha256": expected,
                "artifact_sha256": digest,
            },
            booster=booster,
        )

    def provenance(self) -> dict[str, Any]:
        return {"name": self.name, "model_type": self.model_type, **self.metadata}

    @classmethod
    def rule_based(cls, variant: str = "full") -> TriagePolicy:
        allowed_actions, feature_names = schema_for_variant(variant)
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
        return cls(
            name="rule_based",
            actions=allowed_actions,
            weights={
                action: {name: value for name, value in w[action].items() if name in feature_names}
                for action in allowed_actions
            },
            bias={action: b[action] for action in allowed_actions},
            feature_names=feature_names,
            metadata={"variant": variant},
        )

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
        if self.booster is not None:
            return {
                action: math.log(max(prob, 1e-300)) for action, prob in self.probabilities(signals).items()
            }
        out: dict[str, float] = {}
        for a in self.actions:
            s = self.bias.get(a, 0.0)
            for sig, ww in self.weights.get(a, {}).items():
                s += ww * signals.get(sig, 0.0)
            out[a] = float(s)
        return out

    def probabilities(self, signals: TriageSignals) -> dict[str, float]:
        if self.booster is not None:
            vector = [signals.get(name, 0.0) for name in self.feature_names]
            if not all(math.isfinite(value) for value in vector):
                raise ValueError("Triage signals must be finite numbers.")
            values = [float(value) for value in self.booster.predict([vector], num_threads=1)[0]]
            if len(values) != len(self.class_actions):
                raise ValueError("The trained booster returned an incompatible probability shape.")
            if any(not math.isfinite(value) or value < 0 for value in values) or sum(values) <= 0:
                raise ValueError("The trained booster returned invalid probabilities.")
            total = sum(values)
            out = dict.fromkeys(self.actions, 0.0)
            out.update(
                {action: value / total for action, value in zip(self.class_actions, values, strict=True)}
            )
            return out
        sc = self.scores(signals)
        vals = [sc[a] for a in self.actions]
        m = max(vals) if vals else 0.0
        exps = [math.exp(v - m) for v in vals]
        total = sum(exps)
        return {a: float(e / total) for a, e in zip(self.actions, exps, strict=False)}

    def decide(self, signals: TriageSignals, question: str = "") -> TriageDecision:
        probs = self.probabilities(signals)
        best_action = max(self.actions, key=lambda action: probs[action])
        ft = ACTION_FAILURE_TYPES.get(best_action, "")
        if best_action == "defer" and self.metadata.get("variant") == "generic":
            ft = "low_reliability"
        return TriageDecision(
            kind="triage", chosen=best_action, failure_type=ft if ft != "" else None, probabilities=probs
        )


def decide(signals: TriageSignals, policy: TriagePolicy) -> TriageDecision:
    return policy.decide(signals)
