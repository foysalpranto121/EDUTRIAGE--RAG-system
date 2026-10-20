"""Public API for the verification module.

Re-exports all types and main classes/functions as specified.
"""

from __future__ import annotations

from edutriage_core.verification.checks import VerifierFacade, build_verifier
from edutriage_core.verification.lexical import LexicalVerifier
from edutriage_core.verification.neural import BackendUnavailable, NeuralVerifier
from edutriage_core.verification.types import (
    AnswerSupport,
    ClaimScore,
    PremiseVerdict,
    ScopeCheck,
)

__all__ = [
    "AnswerSupport",
    "BackendUnavailable",
    "ClaimScore",
    "LexicalVerifier",
    "NeuralVerifier",
    "PremiseVerdict",
    "ScopeCheck",
    "VerifierFacade",
    "build_verifier",
]
