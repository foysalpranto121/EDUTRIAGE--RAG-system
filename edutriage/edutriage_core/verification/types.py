"""Verification result types for the four checks.

Pure Python dataclasses shared by lexical and neural backends (plan §5.2).
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ClaimScore:
    sentence_index: int
    chunk_id: int
    supported: bool
    support_score: float  # 0.0 .. 1.0


@dataclass(frozen=True)
class AnswerSupport:
    score: float  # 0.0 .. 1.0
    hypothesis: str
    supported: bool


@dataclass(frozen=True)
class PremiseVerdict:
    contradicted: bool
    statements: tuple[str, ...]
    contradicting_chunk_id: int | None
    confidence: float  # 0.0 .. 1.0


@dataclass(frozen=True)
class ScopeCheck:
    osr: float  # 0.0 .. 1.0
    out_of_scope_terms: tuple[str, ...]
    in_scope_vocabulary_size: int
