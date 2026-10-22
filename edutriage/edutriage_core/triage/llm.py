"""LLM-as-triager ablation."""

from __future__ import annotations

from edutriage_core.contract.schemas import TriageDecision
from edutriage_core.generation.errors import LLMUnavailable
from edutriage_core.generation.prompts import build_triage_messages
from edutriage_core.generation.schemas import TRIAGE_SCHEMA

from .policy import ACTIONS, TriagePolicy
from .signals import TriageSignals


class LlmTriagePolicy:
    """The generator triages its own draft from the same signals.

    Outside research runs a failed decision falls back to the rule policy, so
    the demo keeps working.  With ``strict=True`` (the ablation) there is no
    fallback: the measured system is the generator triaging itself, so an
    unusable decision becomes ``accept`` and is counted in the provenance,
    and an unreachable server fails the run like any other generator call.
    """

    def __init__(self, client, fallback: TriagePolicy | None = None, strict: bool = False) -> None:
        self._client = client
        self._fallback = fallback
        self._strict = strict
        self.decisions = 0
        self.invalid_decisions = 0

    @property
    def name(self) -> str:
        return "llm_triage"

    def provenance(self) -> dict:
        return {
            "name": self.name,
            "model_type": "llm_triage",
            "strict": self._strict,
            "fallback": None if self._strict else "rule_based",
        }

    def decide(self, signals: TriageSignals, question: str = "") -> TriageDecision:
        self.decisions += 1
        try:
            resp = self._client.chat(
                build_triage_messages(signals.as_dict(), question), json_schema=TRIAGE_SCHEMA
            )
            data = getattr(resp, "data", None)
            if not isinstance(data, dict):
                raise ValueError("missing data")
            action = data.get("action", "accept")
            if action not in ACTIONS:
                raise ValueError(f"unknown action {action!r}")
            failure_type = data.get("failure_type") or None
            probs = {a: (1.0 if a == action else 0.0) for a in ACTIONS}
            return TriageDecision(
                kind="triage", chosen=action, failure_type=failure_type, probabilities=probs
            )
        except LLMUnavailable:
            if self._strict:
                raise
            return self._fallback_decision(signals, question)
        except Exception:
            if self._strict:
                self.invalid_decisions += 1
                probs = {a: (1.0 if a == "accept" else 0.0) for a in ACTIONS}
                return TriageDecision(kind="triage", chosen="accept", failure_type=None, probabilities=probs)
            return self._fallback_decision(signals, question)

    def _fallback_decision(self, signals: TriageSignals, question: str) -> TriageDecision:
        fb = self._fallback if self._fallback is not None else TriagePolicy.rule_based()
        return fb.decide(signals, question)
