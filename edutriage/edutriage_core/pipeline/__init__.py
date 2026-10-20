"""
The real EduTriage pipeline and the shared pieces it is built from.

The package is split so that the control loop (proposal section 5.3) reads like
the pseudo-code in the proposal:

    E <- GatedRetrieve(q, g, C)
    P <- PremiseCheck(q, E)
    y <- CorrectPremise(q, E) if P.contradicted else Draft(q, E)
    for t = 1 .. B:
        s <- Signals(q, E, y, P)
        a <- Triage(s)
        break if a = ACCEPT
        return Defer(q, E) if a = DEFER
        (E, y) <- Act(a, q, E, y)
    r <- Reliability(Signals(q, E, y, P))
    return y if r >= lambda_hat else Defer(q, E)

``common.py`` holds the pieces every pipeline shares: the runtime (the
generator client, the verifiers, the triage policy, the gate), the retrieval
call, the draft call and the conversion of a draft into the contract's output.
``actions.py`` holds the seven corrective actions.  ``edu.py`` is the control
loop itself, and ``baselines/`` holds the nine baselines of proposal Table 4.

No Django imports anywhere: the Django side builds a ``Runtime`` and hands it
over.
"""

from __future__ import annotations

from .common import Runtime, Variant, deferral_output, output_from_draft
from .edu import run_edu_pipeline

__all__ = [
    "Runtime",
    "Variant",
    "deferral_output",
    "output_from_draft",
    "run_edu_pipeline",
]
