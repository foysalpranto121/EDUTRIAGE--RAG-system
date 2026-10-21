"""Tests for the optional NLI correctness stage.

These tests use fakes so they remain independent of downloaded transformer
weights and GPU availability.
"""

from __future__ import annotations

import contextlib
import sys
from types import SimpleNamespace

import pytest

from pipeline_adapter.nli import _entailment_index, _make_scorer


class _FakeTensor:
    def __init__(self, value: int):
        self.value = value

    def __getitem__(self, _index):
        return self

    def argmax(self):
        return self

    def item(self):
        return self.value


class _FakeTokenizer:
    def __init__(self):
        self.calls = []

    def __call__(self, reference, hypothesis, **kwargs):
        self.calls.append((reference, hypothesis, kwargs))
        return {"input_ids": [1, 2, 3]}


class _FakeModel:
    config = SimpleNamespace(
        id2label={0: "contradiction", 1: "neutral", 2: "entailment"},
        label2id={"contradiction": 0, "neutral": 1, "entailment": 2},
    )

    def __call__(self, **_inputs):
        return SimpleNamespace(logits=_FakeTensor(2))


def test_entailment_index_reads_checkpoint_labels_not_map_order():
    config = SimpleNamespace(id2label={0: "contradiction", 1: "neutral", 2: "entailment"})

    assert _entailment_index(config) == 2


def test_entailment_index_rejects_ambiguous_checkpoint_labels():
    with pytest.raises(ValueError, match="entailment"):
        _entailment_index(SimpleNamespace(id2label={0: "LABEL_0", 1: "LABEL_1"}))


def test_nli_scorer_places_evidence_before_hypothesis(monkeypatch):
    monkeypatch.setitem(sys.modules, "torch", SimpleNamespace(no_grad=contextlib.nullcontext))
    tokenizer = _FakeTokenizer()
    scorer = _make_scorer(tokenizer, _FakeModel())

    assert scorer("The Moon reflects sunlight.", "The Moon reflects light from the Sun.") is True
    assert tokenizer.calls == [
        (
            "The Moon reflects light from the Sun.",
            "The Moon reflects sunlight.",
            {"return_tensors": "pt", "truncation": True, "max_length": 512},
        )
    ]
