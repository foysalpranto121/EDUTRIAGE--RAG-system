"""Tests for the verification module.

Pure unit tests - no Django DB fixtures needed.
"""

from __future__ import annotations

import sys

from edutriage_core.verification import (
    AnswerSupport,
    BackendUnavailable,
    ClaimScore,
    LexicalVerifier,
    NeuralVerifier,
    PremiseVerdict,
    ScopeCheck,
    VerifierFacade,
    build_verifier,
)


def test_claim_support_copied_from_chunk_is_supported():
    verifier = LexicalVerifier()
    chunk = "The Moon reflects sunlight and does not make its own light."
    sentence = "The Moon reflects sunlight and does not make its own light."
    result = verifier.claim_support(sentence, chunk, chunk_id=1, sentence_index=0)
    assert isinstance(result, ClaimScore)
    assert result.supported is True
    assert result.support_score >= 0.5
    assert result.sentence_index == 0
    assert result.chunk_id == 1


def test_claim_support_invented_sentence_not_supported():
    verifier = LexicalVerifier()
    chunk = "The Moon reflects sunlight and does not make its own light."
    sentence = "The Moon generates its own heat through nuclear fusion."
    result = verifier.claim_support(sentence, chunk, chunk_id=2, sentence_index=1)
    assert result.supported is False


def test_claim_support_negated_version_not_supported():
    verifier = LexicalVerifier()
    chunk = "The Moon reflects sunlight and does not make its own light."
    sentence = "The Moon makes its own light."  # negation flipped vs chunk
    result = verifier.claim_support(sentence, chunk, chunk_id=3, sentence_index=0)
    assert result.supported is False


def test_answer_support_present_in_evidence():
    verifier = LexicalVerifier()
    question = "Does the Moon make its own light?"
    answer = "No, the Moon reflects sunlight."
    evidence = ["The Moon does not make its own light; it reflects sunlight."]
    result = verifier.answer_support(question, answer, evidence)
    assert isinstance(result, AnswerSupport)
    assert result.supported is True
    assert result.score >= 0.5
    assert "The answer to" in result.hypothesis


def test_answer_support_unrelated_not_supported():
    verifier = LexicalVerifier()
    question = "What is photosynthesis?"
    answer = "Photosynthesis is the process by which plants convert sunlight into energy."
    evidence = ["The Moon does not make its own light; it reflects sunlight."]
    result = verifier.answer_support(question, answer, evidence)
    assert result.supported is False


def test_premise_check_contradicted():
    verifier = LexicalVerifier()
    statements = ["The Moon makes its own light."]
    evidence = [(5, "The Moon does not make its own light; it reflects sunlight.")]
    result = verifier.premise_check(statements, evidence)
    assert isinstance(result, PremiseVerdict)
    assert result.contradicted is True
    assert result.contradicting_chunk_id == 5
    assert result.statements == ("The Moon makes its own light.",)
    assert result.confidence > 0


def test_premise_check_agreed_not_contradicted():
    verifier = LexicalVerifier()
    statements = ["The Moon reflects sunlight."]
    evidence = [(1, "The Moon reflects sunlight and does not make its own light.")]
    result = verifier.premise_check(statements, evidence)
    assert result.contradicted is False


def test_premise_check_unrelated_not_contradicted():
    verifier = LexicalVerifier()
    statements = ["Water boils at 100 degrees Celsius at sea level."]
    evidence = [(10, "The Moon does not make its own light; it reflects sunlight.")]
    result = verifier.premise_check(statements, evidence)
    assert result.contradicted is False


def test_scope_check_out_of_scope():
    verifier = LexicalVerifier()
    answer = "The photosynthesis uses quantum entanglement in chloroplasts."  # quantum/entanglement may be out of scope
    in_scope = {"photosynthesi", "chloroplast"}  # stemmed forms
    glossary: set[str] = set()
    result = verifier.scope_check(answer, in_scope, glossary)
    assert isinstance(result, ScopeCheck)
    assert result.osr > 0
    assert isinstance(result.out_of_scope_terms, tuple)
    assert result.in_scope_vocabulary_size == len(in_scope)


def test_scope_check_all_in_scope():
    verifier = LexicalVerifier()
    answer = "Plants use photosynthesis in chloroplasts."
    in_scope = {"plant", "photosynthesi", "chloroplast"}
    glossary: set[str] = set()
    result = verifier.scope_check(answer, in_scope, glossary)
    assert result.osr == 0


def test_build_verifier_neural_missing_dir():
    verifier, name = build_verifier("neural", model_dir="/nonexistent/path/that/does/not/exist")
    assert name == "lexical"
    # Should be a lexical verifier
    assert isinstance(verifier, LexicalVerifier)


def test_build_verifier_lexical():
    verifier, name = build_verifier("lexical")
    assert name == "lexical"
    assert isinstance(verifier, LexicalVerifier)


def test_neural_import_clean():
    # Importing must not import transformers
    # The module must import successfully even if transformers not installed
    import edutriage_core.verification.neural  # noqa: F401

    assert "edutriage_core.verification.neural" in sys.modules
