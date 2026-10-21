"""Scope noun phrases, lemma exemption, cosine threshold, and run isolation."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from edutriage_core.verification.checks import build_verifier
from edutriage_core.verification.lexical import LexicalVerifier
from edutriage_core.verification.neural import (
    BackendUnavailable,
    NeuralVerifier,
    SemanticScopeChecker,
    _explicit_label_index,
)


class NLP:
    def __init__(self, noun_phrases=None, lemmas=None):
        self.noun_phrases = noun_phrases or {}
        self.lemmas = lemmas or {}

    def __call__(self, text):
        tokens = [self.token(word) for word in text.split()]
        return FakeDoc(
            tokens,
            [[self.token(word) for word in phrase.split()] for phrase in self.noun_phrases.get(text, [text])],
        )

    def token(self, word):
        return SimpleNamespace(
            text=word,
            lemma_=self.lemmas.get(word, word),
            is_stop=word in {"the", "and"},
            is_punct=False,
        )


class FakeDoc(list):
    def __init__(self, tokens, chunks):
        super().__init__(tokens)
        self.noun_chunks = chunks


class Encoder:
    def __init__(self, vectors):
        self.vectors = vectors
        self.calls = []

    def encode(self, texts):
        self.calls.append(tuple(texts))
        return [self.vectors[text] for text in texts]


def test_scope_flags_only_nouns_without_lemma_or_semantic_match():
    answer = "solar energy and stock prices"
    nlp = NLP({answer: ["solar energy", "stock prices"]})
    encoder = Encoder({"sunlight": [1, 0], "solar energy": [1, 0], "stock prices": [0, 1]})
    checker = SemanticScopeChecker(encoder, nlp)

    result = checker.check(answer, {"sunlight"}, set())

    assert result.osr == 0.5
    assert result.out_of_scope_terms == ("stock prices",)
    assert checker.inferred is True


def test_lemma_match_needs_no_embedding_call():
    encoder = Encoder({})
    checker = SemanticScopeChecker(encoder, NLP(lemmas={"leaves": "leaf"}))

    assert checker.check("the leaves", {"leaf"}, set()).osr == 0.0
    assert encoder.calls == []


def test_cosine_exactly_point_eight_is_in_scope():
    encoder = Encoder({"known": [1, 0], "paraphrase": [0.8, 0.6]})
    checker = SemanticScopeChecker(encoder, NLP(), threshold=0.8)

    assert checker.check("paraphrase", {"known"}, set()).osr == 0.0


def test_glossary_and_scoped_text_supply_semantic_references():
    encoder = Encoder({"water cycle": [1, 0], "hydrologic cycle": [1, 0]})
    checker = SemanticScopeChecker(encoder, NLP(), scope_documents=("water cycle",))

    result = checker.check("hydrologic cycle", set(), {"water cycle"})

    assert result.out_of_scope_terms == ()
    assert encoder.calls[0] == ("water cycle",)


def test_no_scope_reference_cannot_pass_a_research_check():
    checker = SemanticScopeChecker(Encoder({}), NLP())
    with pytest.raises(BackendUnavailable, match="No in-scope"):
        checker.check("nuclear physics", set(), set())


def test_verifier_run_context_isolation():
    original = object.__new__(NeuralVerifier)
    original.scope_documents = ()
    original.executed_checks = set()
    original.neural_inference_checks = set()
    original.fallback_checks = set()
    first = original.for_scope(["chapter one"])
    second = original.for_scope(["chapter two"])

    first._record("scope_check", inferred=True)

    assert first.scope_documents == ("chapter one",)
    assert second.scope_documents == ("chapter two",)
    assert second.executed_checks == set()
    assert original.executed_checks == set()


def test_strict_verifier_never_uses_lexical_check():
    verifier = object.__new__(NeuralVerifier)
    verifier.strict = True
    verifier.available = {"claim_support": False}
    verifier._lexical = LexicalVerifier()

    with pytest.raises(BackendUnavailable, match="claim_support"):
        verifier.claim_support("answer", "evidence", 1, 0)
    assert verifier.fallback_checks == {"claim_support"}


def test_configured_positive_label_is_explicit_and_bounds_checked():
    config = SimpleNamespace(num_labels=2)
    assert _explicit_label_index(config, 1) == 1
    with pytest.raises(ValueError):
        _explicit_label_index(config, 2)
    with pytest.raises(ValueError):
        _explicit_label_index(config, True)
    with pytest.raises(ValueError):
        _explicit_label_index(SimpleNamespace(num_labels=1), 0)


def test_strict_factory_rejects_unavailable_or_lexical_backend(tmp_path):
    with pytest.raises(BackendUnavailable):
        build_verifier("neural", str(tmp_path), strict=True)
    with pytest.raises(BackendUnavailable, match="VERIFIER_BACKEND=neural"):
        build_verifier("lexical", strict=True)
