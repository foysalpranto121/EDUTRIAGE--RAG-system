"""MiniCheck input-protocol fixtures, not measured checkpoint parity evidence."""

import sys
from contextlib import nullcontext
from types import SimpleNamespace

import pytest
from edutriage_core.verification import neural
from edutriage_core.verification.neural import (
    BackendUnavailable,
    MiniCheckSupportScorer,
    NeuralVerifier,
    _local_claim_sentence_tokenizer,
    _single_sequence_probability,
)


class Tokenizer:
    eos_token = "</s>"

    def __init__(self):
        self.calls = []

    def __call__(self, *args, **kwargs):
        self.calls.append((args, kwargs))
        if kwargs.get("return_tensors"):
            return {"input_ids": "test-inputs"}
        words = args[0].split()
        count = 1 if args[0] == "\n" else len(words)
        return {"input_ids": list(range(min(count, kwargs.get("max_length", count))))}


def split_test(text):
    return [piece.strip() for piece in text.split("|") if piece.strip()]


def scorer(tokenizer=None):
    model = SimpleNamespace(config=SimpleNamespace(num_labels=2))
    return MiniCheckSupportScorer(
        tokenizer or Tokenizer(), model, split_test, sentence_tokenizer_sha256="a" * 64
    )


def test_native_serialization_is_single_eos_not_a_roberta_pair():
    value = scorer()
    assert value.serialized_chunks("A textbook fact.", "An unsplit claim. Another sentence.") == [
        "A textbook fact.</s>An unsplit claim. Another sentence."
    ]
    assert value.provenance()["claim_sentence_split"] is False


def test_complete_sentences_are_grouped_at_400_token_budget():
    first, second, third = " ".join(["first"] * 240), " ".join(["second"] * 160), "third"
    value = scorer()
    chunks = value.document_chunks(" | ".join([first, second, third]))
    assert chunks == [first + " " + second, third]
    token_calls = value.tokenizer.calls
    assert all(call[1]["add_special_tokens"] is False for call in token_calls)
    assert all(call[1]["max_length"] == 512 for call in token_calls)


def test_newlines_are_preserved_not_collapsed_to_spaces():
    assert scorer().document_chunks("First textbook line.\nSecond textbook line.") == [
        "First textbook line.\nSecond textbook line."
    ]


def test_very_long_sentence_policy_matches_documented_upstream_behavior():
    document = " ".join(["long"] * 650)
    value = scorer()
    assert value.document_chunks(document) == [document]
    assert value.provenance()["overlong_sentence_policy"] == "retain_then_tokenizer_truncate_like_official"
    assert value.provenance()["numerical_parity_validated"] is False


def test_maximum_support_is_taken_across_every_document_chunk(monkeypatch):
    first, second = " ".join(["first"] * 250), " ".join(["second"] * 250)
    observed = []

    def probability(tokenizer, model, *, text, positive_index, max_length):
        observed.append(text)
        assert positive_index == 1 and max_length == 512
        return 0.2 if text.startswith("first") else 0.9

    monkeypatch.setattr(neural, "_single_sequence_probability", probability)
    value = scorer()
    assert value(first + " | " + second, "Claim stays intact.") == 0.9
    assert len(observed) == 2
    assert all(text.endswith("</s>Claim stays intact.") for text in observed)


def test_missing_chunk_inference_does_not_become_a_fake_zero(monkeypatch):
    monkeypatch.setattr(neural, "_single_sequence_probability", lambda *a, **kw: None)
    assert scorer()("Document", "Claim") is None


@pytest.mark.parametrize("bad", [None, ""])
def test_native_input_requires_checkpoint_eos_token(bad):
    tokenizer = Tokenizer()
    tokenizer.eos_token = bad
    with pytest.raises(ValueError, match="eos_token"):
        scorer(tokenizer)


def test_native_support_requires_binary_class_one_model():
    with pytest.raises(ValueError, match="binary"):
        MiniCheckSupportScorer(Tokenizer(), SimpleNamespace(config=SimpleNamespace(num_labels=3)), split_test)


def test_missing_local_sentence_parameters_never_trigger_a_download(tmp_path):
    with pytest.raises(BackendUnavailable, match="configured local"):
        _local_claim_sentence_tokenizer(None)
    with pytest.raises(BackendUnavailable, match="missing"):
        _local_claim_sentence_tokenizer(str(tmp_path))


def test_native_helper_calls_tokenizer_with_only_one_serialized_sequence(monkeypatch):
    tokenizer = Tokenizer()
    positive_classes = []

    class Probabilities:
        def __getitem__(self, index):
            positive_classes.append(index)
            return SimpleNamespace(item=lambda: 0.8123456789)

    torch = SimpleNamespace(no_grad=nullcontext, softmax=lambda *a, **kw: Probabilities())
    monkeypatch.setitem(sys.modules, "torch", torch)

    def model(**kw):
        return SimpleNamespace(logits=[[0.0, 1.0]])

    probability = _single_sequence_probability(
        tokenizer, model, text="document</s>claim", positive_index=1, max_length=512
    )
    assert probability == 0.8123456789
    args, kwargs = tokenizer.calls[-1]
    assert args == (["document</s>claim"],)
    assert kwargs == {"max_length": 512, "truncation": True, "padding": True, "return_tensors": "pt"}
    assert positive_classes == [1]


@pytest.mark.parametrize("probability", [float("nan"), float("inf"), -0.1, 1.1])
def test_invalid_native_model_probabilities_fail_closed(monkeypatch, probability):
    class Probabilities:
        def __getitem__(self, index):
            return SimpleNamespace(item=lambda: probability)

    monkeypatch.setitem(
        sys.modules, "torch", SimpleNamespace(no_grad=nullcontext, softmax=lambda *a, **kw: Probabilities())
    )

    def model(**kw):
        return SimpleNamespace(logits=[[0.0, 1.0]])

    assert (
        _single_sequence_probability(
            Tokenizer(), model, text="doc</s>claim", positive_index=1, max_length=512
        )
        is None
    )


def verifier(native=False, probability=0.5):
    value = NeuralVerifier.__new__(NeuralVerifier)
    value.strict = True
    value.scope_threshold = 0.8
    value.available = {"claim_support": True}
    value.claim_support_input_format = "minicheck" if native else "pair"
    value._claim_support_adapter = scorer() if native else None
    if native:
        # A callable fixture, never presented as measured model inference.
        value._claim_support_adapter = lambda *a: probability
    value._claim_tokenizer = Tokenizer()
    value._claim_model = SimpleNamespace(config=SimpleNamespace(num_labels=2))
    value._claim_support_index = 1
    return value


def test_generic_pair_path_and_native_threshold_are_distinct(monkeypatch):
    monkeypatch.setattr(neural, "_pair_probability", lambda *a, **kw: 0.5)
    assert verifier().claim_support("claim", "evidence", 1, 0).supported is True
    value = verifier(native=True)
    assert value.claim_support("claim", "evidence", 1, 0).supported is False
    assert value.neural_inference_checks == {"claim_support"}
    assert value.fallback_checks == set()


def test_native_failure_does_not_silently_fall_back_in_strict_mode():
    value = verifier(native=True, probability=None)
    with pytest.raises(BackendUnavailable, match="claim_support"):
        value.claim_support("claim", "evidence", 1, 0)
    assert value.fallback_checks == {"claim_support"}


def test_empty_evidence_is_structural_zero_not_a_model_failure():
    value = verifier(native=True)
    result = value.claim_support("claim", "", 1, 0)
    assert result.support_score == 0 and result.supported is False
    assert value.executed_checks == {"claim_support"}
    assert value.neural_inference_checks == set()


def test_provenance_keeps_protocol_and_tokenizer_identity():
    value = verifier()
    value.claim_support_input_format = "minicheck"
    value._claim_support_adapter = scorer()
    protocol = value.provenance()["claim_support"]
    assert protocol["serialization"] == "document_eos_claim_single_sequence"
    assert protocol["sentence_tokenizer_sha256"] == "a" * 64
    assert protocol["positive_index"] == 1
