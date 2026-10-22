"""Unit tests for neural-verifier label handling without model downloads."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from edutriage_core.verification.neural import NeuralVerifier, _label_index, _support_label_index


def test_label_index_uses_checkpoint_label_names():
    config = SimpleNamespace(label2id={"contradiction": 0, "neutral": 1, "entailment": 2})

    assert _label_index(config, "entail") == 2
    assert _label_index(config, "contradict") == 0


def test_support_label_index_accepts_supported_labels():
    config = SimpleNamespace(id2label={0: "unsupported", 1: "supported"})

    assert _support_label_index(config) == 1


def test_label_index_does_not_assume_a_generic_label_order():
    config = SimpleNamespace(id2label={0: "LABEL_0", 1: "LABEL_1"})

    assert _label_index(config, "entail") is None
    assert _support_label_index(config) is None


def test_active_checks_reports_only_real_model_backed_checks():
    verifier = object.__new__(NeuralVerifier)
    verifier.available = {
        "claim_support": True,
        "answer_support": False,
        "premise_check": True,
        "scope_check": False,
    }

    assert verifier.active_checks == ("claim_support", "premise_check")


def test_verifier_precision_is_validated_and_mapped():
    import torch
    from edutriage_core.verification.neural import NeuralVerifier, _torch_dtype

    assert _torch_dtype("float32") is None
    assert _torch_dtype("float16") is torch.float16
    assert _torch_dtype("bfloat16") is torch.bfloat16
    with pytest.raises(ValueError, match="dtype must be"):
        NeuralVerifier(model_dir="unused", dtype="int8")
