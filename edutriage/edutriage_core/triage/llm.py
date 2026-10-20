"""LLM-as-triager ablation."""

from __future__ import annotations

from edutriage_core.contract.schemas import TriageDecision
from edutriage_core.generation.prompts import build_triage_messages
from edutriage_core.generation.schemas import TRIAGE_SCHEMA

from .policy import TriagePolicy
from .signals import TriageSignals


class LlmTriagePolicy:
    def __init__(self, client, fallback: TriagePolicy | None = None) -> None:
        self._client = client
        self._fallback = fallback

    @property
    def name(self) -> str:
        return "llm_triage"

    def decide(self, signals: TriageSignals, question: str = "") -> TriageDecision:
        try:
            resp = self._client.chat(
                build_triage_messages(signals.as_dict(), question), json_schema=TRIAGE_SCHEMA
            )
            data = getattr(resp, "data", None)
            if not isinstance(data, dict):
                raise ValueError("missing data")
            action = data.get("action", "accept")
            failure_type = data.get("failure_type", "")
            if failure_type == "":
                failure_type = None
            probs = {a: (1.0 if a == action else 0.0) for a in TriagePolicy.rule_based().actions}
            # use all actions list
            from .policy import ACTIONS

            probs = {a: (1.0 if a == action else 0.0) for a in ACTIONS}
            return TriageDecision(
                kind="triage", chosen=action, failure_type=failure_type, probabilities=probs
            )
        except Exception:
            fb = self._fallback if self._fallback is not None else TriagePolicy.rule_based()
            return fb.decide(signals, question)
