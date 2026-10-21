"""AlignScore aggregation and recorded official-versus-local fidelity checks.

This implements the algorithm described by AlignScore's public nli_sp
inference path, not a claim that any untested checkpoint is equivalent.
Reference: https://github.com/yuh-zha/AlignScore/blob/main/src/alignscore/inference.py
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from collections.abc import Callable, Mapping, Sequence

ALIGN_ALGORITHM = "alignscore_nli_sp_sentence_max_mean_v1"
UPSTREAM_REPOSITORY = "https://github.com/yuh-zha/AlignScore"
MAX_ABSOLUTE_TOLERANCE = 1e-3
MIN_REFERENCE_CASES = 8
REQUIRED_CASE_KINDS = {"short", "long_context", "multi_sentence_claim", "contradiction", "abbreviation"}


def canonical_sha256(value) -> str:
    payload = json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _probability(value, name="score") -> float:
    if isinstance(value, bool):
        raise ValueError(f"{name} must be a finite probability, not a boolean")
    number = float(value)
    if not math.isfinite(number) or not 0 <= number <= 1:
        raise ValueError(f"{name} must be a finite probability in [0,1]")
    return number


def alignscore_segments(context: str, claim: str, sentence_split: Callable[[str], list[str]]):
    """Group complete context sentences and keep each hypothesis sentence.

    Upstream first derives a rough chunk count from 350-word units, then
    divides the number of context sentences by that count. It does not split
    raw context into fixed 200-word blocks. Sentence boundaries come from the
    same pinned NLTK Punkt parameters used by the reference execution.
    """
    if not context.strip() or not claim.strip():
        return [], []
    context_sentences = sentence_split(context) or [""]
    hypotheses = sentence_split(claim)
    rough_chunks = len(context.strip().split()) // 350 + 1
    sentences_per_chunk = max(len(context_sentences) // rough_chunks, 1)
    chunks = [
        " ".join(context_sentences[start : start + sentences_per_chunk])
        for start in range(0, len(context_sentences), sentences_per_chunk)
    ]
    return chunks, hypotheses


def alignscore_nli_sp(
    context: str,
    claim: str,
    sentence_split: Callable[[str], list[str]],
    pair_scores: Callable[[Sequence[tuple[str, str]]], Sequence[float]],
) -> float:
    """Mean of each hypothesis sentence's maximum context-chunk support.

    Empty input is an explicit zero-support guard. Upstream's empty-hypothesis
    path is undefined; this extension is never advertised as numerical parity
    for an empty input. Every nonempty pair score must be NLI class zero.
    """
    contexts, hypotheses = alignscore_segments(context, claim, sentence_split)
    if not contexts or not hypotheses:
        return 0.0
    pairs = [(context_chunk, hypothesis) for context_chunk in contexts for hypothesis in hypotheses]
    scores = [_probability(value) for value in pair_scores(pairs)]
    if len(scores) != len(pairs):
        raise ValueError("AlignScore pair scorer returned an incompatible number of scores")
    maxima = [
        max(scores[index * len(hypotheses) + column] for index in range(len(contexts)))
        for column in range(len(hypotheses))
    ]
    return sum(maxima) / len(maxima)


def validate_reference(reference: Mapping, evaluator_identity: Mapping) -> list[dict]:
    """Validate a fixed reference export, including its declared real execution.

    This verifies hashes/protocol consistency. Reference provenance remains an
    explicit attestation by whoever executed upstream code, not a cryptographic
    guarantee that an arbitrary supplied JSON document is truthful.
    """
    if not isinstance(reference, Mapping) or reference.get("schema_version") != 1:
        raise ValueError("Use evaluator-reference schema_version=1")
    execution = reference.get("reference_execution") or {}
    if (
        execution.get("kind") != "upstream_model_inference"
        or execution.get("implementation") != "yuh-zha/AlignScore"
        or execution.get("entrypoint") != "AlignScore.score"
        or execution.get("evaluation_mode") != "nli_sp"
    ):
        raise ValueError("Reference scores must come from actual upstream AlignScore.score nli_sp inference")
    if execution.get("source_url") != UPSTREAM_REPOSITORY:
        raise ValueError("Record the official AlignScore repository URL")
    if not re.fullmatch(r"[0-9a-f]{40}", str(execution.get("source_revision", ""))):
        raise ValueError("Record the exact 40-character upstream source commit")
    if not re.fullmatch(r"[0-9a-f]{64}", str(execution.get("source_code_sha256", ""))):
        raise ValueError("Record the SHA-256 of the official inference source")
    if not execution.get("package_versions") or not execution.get("runtime"):
        raise ValueError("Reference execution needs package versions and runtime/device attribution")
    for field in ("checkpoint_sha256", "base_model_sha256", "sentence_tokenizer_sha256"):
        expected = evaluator_identity.get(field)
        if not re.fullmatch(r"[0-9a-f]{64}", str(expected or "")) or execution.get(field) != expected:
            raise ValueError(f"Reference {field} differs from the actual local evaluator")
    rows = reference.get("cases")
    if not isinstance(rows, list) or len(rows) < MIN_REFERENCE_CASES:
        raise ValueError(f"Fidelity validation requires at least {MIN_REFERENCE_CASES} fixed reference cases")
    identifiers, pairs, kinds, normalized = set(), set(), set(), []
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("Every reference case must be an object")
        identifier, context, claim = row.get("id"), row.get("context"), row.get("claim")
        if not isinstance(identifier, str) or not identifier or identifier in identifiers:
            raise ValueError("Reference case IDs must be nonempty and unique")
        if (
            not isinstance(context, str)
            or not context.strip()
            or not isinstance(claim, str)
            or not claim.strip()
        ):
            raise ValueError("Official parity cases need nonempty context and hypothesis")
        if (context, claim) in pairs:
            raise ValueError("Duplicated reference pairs do not provide additional fidelity coverage")
        declared = row.get("case_kinds") or []
        if not isinstance(declared, list) or not all(kind in REQUIRED_CASE_KINDS for kind in declared):
            raise ValueError("Use the declared reference case_kinds schema")
        if "long_context" in declared and len(context.split()) <= 350:
            raise ValueError("A long_context case must actually exceed 350 words")
        if not row.get("source"):
            raise ValueError("Every reference case needs source or fixture attribution")
        identifiers.add(identifier)
        pairs.add((context, claim))
        kinds.update(declared)
        normalized.append(
            {**row, "reference_score": _probability(row.get("reference_score"), "reference_score")}
        )
    if not REQUIRED_CASE_KINDS <= kinds:
        raise ValueError("Reference coverage missing: " + ", ".join(sorted(REQUIRED_CASE_KINDS - kinds)))
    values = [row["reference_score"] for row in normalized]
    if max(values) - min(values) < 0.2:
        raise ValueError(
            "Reference scores must exercise both low and high support, not a constant-output fixture"
        )
    return normalized


def build_validation_artifact(
    reference: Mapping,
    scores: Sequence[float],
    evaluator_identity: Mapping,
    *,
    absolute_tolerance: float = 1e-5,
    reference_file_sha256: str,
) -> dict:
    rows = validate_reference(reference, evaluator_identity)
    if not math.isfinite(absolute_tolerance) or not 0 < absolute_tolerance <= MAX_ABSOLUTE_TOLERANCE:
        raise ValueError(f"Absolute tolerance must be in (0,{MAX_ABSOLUTE_TOLERANCE}]")
    if not re.fullmatch(r"[0-9a-f]{64}", reference_file_sha256):
        raise ValueError("Record the exact reference export file hash")
    if len(scores) != len(rows):
        raise ValueError("Compute exactly one local score per fixed reference pair")
    paired = []
    for row, score in zip(rows, scores, strict=True):
        local = _probability(score, "local_score")
        paired.append(
            {
                "id": row["id"],
                "case_kinds": row["case_kinds"],
                "input_sha256": canonical_sha256({"context": row["context"], "claim": row["claim"]}),
                "reference_score": row["reference_score"],
                "local_score": local,
                "absolute_error": abs(local - row["reference_score"]),
            }
        )
    errors = [row["absolute_error"] for row in paired]
    result = {
        "schema_version": 1,
        "kind": "official_evaluator_fidelity_validation",
        "evaluator_identity": dict(evaluator_identity),
        "reference_execution": dict(reference["reference_execution"]),
        "reference_file_sha256": reference_file_sha256,
        "reference_cases_sha256": canonical_sha256(rows),
        "n_cases": len(rows),
        "absolute_tolerance": absolute_tolerance,
        "mean_absolute_error": sum(errors) / len(errors),
        "max_absolute_error": max(errors),
        "passed": max(errors) <= absolute_tolerance,
        "paired_scores": paired,
        "scope": "numerical_parity_on_fixed_reference_cases_not_human_validity_or_universal_equivalence",
        "test_only": reference.get("test_only") is True,
    }
    result["artifact_sha256"] = canonical_sha256(result)
    return result


def verify_validation_artifact(
    artifact: Mapping, evaluator_identity: Mapping, *, allow_test_fixture: bool = False
) -> dict:
    """Fail closed on failed/stale/tampered certificates, including code changes."""
    if not isinstance(artifact, Mapping) or artifact.get("schema_version") != 1:
        raise ValueError("Invalid evaluator fidelity artifact")
    if artifact.get("kind") != "official_evaluator_fidelity_validation":
        raise ValueError("An official-reference fidelity artifact is required")
    if artifact.get("test_only") is True and not allow_test_fixture:
        raise ValueError("Test fixtures cannot certify production evaluator fidelity")
    body = {key: value for key, value in artifact.items() if key != "artifact_sha256"}
    if artifact.get("artifact_sha256") != canonical_sha256(body):
        raise ValueError("Evaluator fidelity artifact checksum does not match")
    if artifact.get("evaluator_identity") != dict(evaluator_identity):
        raise ValueError("Evaluator model, tokenizer, code or package versions changed since validation")
    if artifact.get("passed") is not True:
        raise ValueError("Evaluator parity validation did not pass")
    tolerance = artifact.get("absolute_tolerance", math.inf)
    if not isinstance(tolerance, (int, float)) or not 0 < tolerance <= MAX_ABSOLUTE_TOLERANCE:
        raise ValueError("Evaluator validation tolerance is not admissible")
    if artifact.get("n_cases", 0) < MIN_REFERENCE_CASES:
        raise ValueError("Evaluator validation does not meet fixed-case coverage policy")
    rows = artifact.get("paired_scores", [])
    if len(rows) != artifact["n_cases"]:
        raise ValueError("Evaluator validation paired score count is inconsistent")
    errors = []
    for row in rows:
        error = abs(_probability(row["local_score"]) - _probability(row["reference_score"]))
        if not math.isclose(error, row.get("absolute_error", math.inf), abs_tol=1e-15):
            raise ValueError("Evaluator validation error calculations are inconsistent")
        errors.append(error)
    if max(errors) > tolerance or not math.isclose(
        max(errors), artifact.get("max_absolute_error", math.inf), abs_tol=1e-15
    ):
        raise ValueError("Evaluator validation exceeds its numerical tolerance")
    return {
        "passed": True,
        "artifact_sha256": artifact["artifact_sha256"],
        "reference_file_sha256": artifact["reference_file_sha256"],
        "n_cases": artifact["n_cases"],
        "absolute_tolerance": tolerance,
        "max_absolute_error": max(errors),
        "source_revision": artifact["reference_execution"]["source_revision"],
        "scope": artifact["scope"],
    }
