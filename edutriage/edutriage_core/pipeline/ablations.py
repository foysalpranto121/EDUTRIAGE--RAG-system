"""
The ablations of proposal section 7.2.

Each ablation is the full EduTriage method with exactly one part removed or
replaced.  Every ablation reuses the full method's trained triage policy,
fitted reliability calibrator and certified release threshold, so a
difference against ``edutriage`` on the same development items is the
contribution of that one part.

The finite-sample guarantee of the release gate is certified for the full
method only.  An ablation that changes the reliability distribution (for
example the one without the premise check) runs under the full method's
threshold; its realized risk is a measurement, not a certified bound.

The verifier swap, generator-scale and second-family studies change the model
stack rather than the control loop.  They run as separate experiments with a
different generator or verifier configuration, not as system keys.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .common import ALL_ACTIONS, Variant

#: The system keys of the full method's family.
FULL_METHOD_KEY = "edutriage"
GENERIC_METHOD_KEY = "B9"

TRIAGE_TRAINED = "trained"
TRIAGE_RULES = "rules"
TRIAGE_LLM = "llm"


@dataclass(frozen=True)
class Ablation:
    """One ablation: which part of the method it removes, and how."""

    key: str
    label: str
    removes: str
    variant: Variant = field(default_factory=Variant)
    budget: int | None = None
    triage: str = TRIAGE_TRAINED

    @property
    def required_inference(self) -> frozenset[str]:
        """The neural checks a strict run of this ablation must execute."""
        checks = {"claim_support", "answer_support", "premise_check"}
        if not self.variant.premise_check:
            checks.discard("premise_check")
        if self.variant.verifier != "external":
            checks -= {"claim_support", "answer_support"}
        return frozenset(checks)


def _without(*actions: str) -> tuple[str, ...]:
    return tuple(action for action in ALL_ACTIONS if action not in actions)


ABLATIONS: dict[str, Ablation] = {
    ablation.key: ablation
    for ablation in (
        Ablation(
            key="abl_no_premise",
            label="Without premise check and premise correction",
            removes="premise_check",
            variant=Variant(
                name="no_premise", premise_check=False, allowed_actions=_without("correct_premise")
            ),
        ),
        Ablation(
            key="abl_no_scope",
            label="Without scope check and rescoping",
            removes="scope_check",
            variant=Variant(name="no_scope", scope_check=False, allowed_actions=_without("rescope")),
        ),
        Ablation(
            key="abl_no_gate",
            label="Without the conformal release gate",
            removes="release_gate",
            variant=Variant(name="no_gate", gate=False),
        ),
        Ablation(
            key="abl_rules_triage",
            label="Learned triage replaced by rule thresholds",
            removes="learned_triage",
            triage=TRIAGE_RULES,
        ),
        Ablation(
            key="abl_llm_triage",
            label="Learned triage replaced by the generator triaging itself",
            removes="learned_triage",
            triage=TRIAGE_LLM,
        ),
        Ablation(
            key="abl_self_critique",
            label="External verifier replaced by self-critique",
            removes="external_verifier",
            variant=Variant(name="self_critique", verifier="self_critique"),
        ),
        Ablation(
            key="abl_whole_regen",
            label="Claim-level repair replaced by regenerating the whole answer",
            removes="claim_level_repair",
            variant=Variant(name="whole_regen", claim_repair="whole"),
        ),
        Ablation(key="abl_b0", label="Repair budget B = 0", removes="repair_budget", budget=0),
        Ablation(key="abl_b1", label="Repair budget B = 1", removes="repair_budget", budget=1),
        Ablation(key="abl_b3", label="Repair budget B = 3", removes="repair_budget", budget=3),
    )
}


def ablation_for(system_key: str) -> Ablation | None:
    return ABLATIONS.get(system_key)


def method_family(system_key: str) -> str | None:
    """``"full"`` for EduTriage and its ablations, ``"generic"`` for B9, else None.

    A family shares one trained triage policy, one reliability calibrator and
    one certified gate, which are registered under the family's base key.
    """
    if system_key == FULL_METHOD_KEY or system_key in ABLATIONS:
        return "full"
    if system_key == GENERIC_METHOD_KEY:
        return "generic"
    return None


def family_base_key(system_key: str) -> str:
    """The system key whose policy, calibrator and gate a run inherits."""
    return FULL_METHOD_KEY if system_key in ABLATIONS else system_key


__all__ = [
    "ABLATIONS",
    "Ablation",
    "FULL_METHOD_KEY",
    "GENERIC_METHOD_KEY",
    "TRIAGE_LLM",
    "TRIAGE_RULES",
    "TRIAGE_TRAINED",
    "ablation_for",
    "family_base_key",
    "method_family",
]
