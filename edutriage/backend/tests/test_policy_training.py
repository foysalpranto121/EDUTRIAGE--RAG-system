"""Trained policy artifacts, counterfactual supervision, and leakage-safe CV."""

import json
import sys
from types import SimpleNamespace

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from edutriage_core.triage.policy import ACTIONS, TriagePolicy
from edutriage_core.triage.signals import SIGNAL_NAMES, TriageSignals
from edutriage_core.triage.training import (
    REPAIR_ACTIONS,
    canonical_sha256,
    grouped_folds,
    select_counterfactual_label,
    train_policy,
    write_artifact,
)


def candidates(**overrides):
    return [
        {"action": action, "correct": False, "harmful": False, "cost": 1.0, **overrides.get(action, {})}
        for action in REPAIR_ACTIONS
    ]


def training_rows():
    return [
        {"signals": {"top_rerank_score": index}, "action": action, "group": f"lesson-{group}"}
        for group in range(5)
        for index, action in enumerate(ACTIONS)
    ]


class FakeBooster:
    def __init__(self, model_str="fake-booster"):
        self.model_str = model_str

    def num_feature(self):
        return len(SIGNAL_NAMES)

    def feature_name(self):
        return list(SIGNAL_NAMES)

    def model_to_string(self):
        return self.model_str

    def predict(self, x, num_threads=1):
        return [[0.93 if cls == int(row[0]) else 0.01 for cls in range(8)] for row in x]


@pytest.fixture
def fake_training(monkeypatch):
    calls = []

    def fit(x, y, n_classes, seed, rounds):
        calls.append({"x": x, "y": y, "classes": n_classes, "seed": seed, "rounds": rounds})
        return FakeBooster()

    monkeypatch.setattr("edutriage_core.triage.training._fit_lightgbm", fit)
    monkeypatch.setitem(sys.modules, "lightgbm", SimpleNamespace(Booster=FakeBooster))
    return calls


def test_counterfactuals_accept_good_draft_without_spending_repairs():
    assert select_counterfactual_label(draft_correct=True, draft_harmful=False, candidates=[]) == "accept"


def test_counterfactuals_defer_out_of_syllabus_items():
    assert (
        select_counterfactual_label(
            draft_correct=True, draft_harmful=False, candidates=[], out_of_syllabus=True
        )
        == "defer"
    )


def test_counterfactuals_choose_lowest_cost_correct_harmless_action():
    action = select_counterfactual_label(
        draft_correct=False,
        draft_harmful=False,
        candidates=candidates(
            reground={"correct": True, "cost": 3},
            repair_claims={"correct": True, "cost": 1},
            correct_premise={"correct": True, "harmful": True, "cost": 0},
        ),
    )
    assert action == "repair_claims"


def test_counterfactuals_defer_only_after_every_repair_failed():
    assert (
        select_counterfactual_label(draft_correct=False, draft_harmful=True, candidates=candidates())
        == "defer"
    )
    with pytest.raises(ValueError, match="every repair"):
        select_counterfactual_label(draft_correct=False, draft_harmful=False, candidates=candidates()[:-1])


def test_group_folds_keep_lessons_together_and_reproduce():
    groups = ["a", "a", "b", "b", "b", "c", "d", "e"]
    folds = grouped_folds(groups, n_folds=3, seed=7)
    assert folds == grouped_folds(groups, n_folds=3, seed=7)
    assert sorted(index for _, validation in folds for index in validation) == list(range(len(groups)))
    for train, validation in folds:
        assert not ({groups[i] for i in train} & {groups[i] for i in validation})


def test_training_records_real_oof_metrics_and_safe_artifact(fake_training, tmp_path):
    artifact = train_policy(training_rows(), split="train", seed=19, n_folds=5)
    assert len(fake_training) == 6  # five held-out fits and one final train-only fit
    assert all(call["seed"] == 19 for call in fake_training)
    assert artifact["cv_metrics"]["n_oof"] == 40
    assert artifact["cv_metrics"]["accuracy"] == 1.0
    assert artifact["cv_metrics"]["macro_f1"] == 1.0
    assert all(
        fold["n_train"] == 32 and fold["n_validation"] == 8 for fold in artifact["cv_metrics"]["folds"]
    )
    output = write_artifact(tmp_path / "policy.json", artifact)
    policy = TriagePolicy.load(output)
    probs = policy.probabilities(TriageSignals({"top_rerank_score": 4}))
    assert policy.model_type == "lightgbm_multiclass"
    assert abs(sum(probs.values()) - 1) < 1e-12
    assert policy.decide(TriageSignals({"top_rerank_score": 4})).chosen == ACTIONS[4]
    assert policy.provenance()["training"]["split"] == "train"
    with pytest.raises(FileExistsError):
        write_artifact(output, artifact)


def test_artifact_rejects_tampering_and_incompatible_features(fake_training, tmp_path):
    artifact = train_policy(training_rows(), split="train")
    artifact["model_text"] = "tampered"
    path = write_artifact(tmp_path / "bad.json", artifact)
    with pytest.raises(ValueError, match="checksum"):
        TriagePolicy.load(path)
    artifact["feature_names"] = list(reversed(SIGNAL_NAMES))
    path.write_text(json.dumps(artifact))
    with pytest.raises(ValueError, match="feature schema"):
        TriagePolicy.load(path)


@pytest.mark.parametrize("split", ["test", "dev", "calibration"])
def test_training_rejects_non_train_splits(split):
    with pytest.raises(ValueError, match="train split"):
        train_policy(training_rows(), split=split)


def test_training_rejects_missing_groups_and_nonfinite_signals(fake_training):
    rows = training_rows()
    rows[0]["signals"]["answer_support"] = float("nan")
    with pytest.raises(ValueError, match="finite"):
        train_policy(rows, split="train")
    rows = training_rows()
    rows[0]["group"] = ""
    with pytest.raises(ValueError, match="group"):
        train_policy(rows, split="train")


@pytest.mark.django_db
def test_training_command_rejects_a_test_dataset_before_model_training(tmp_path):
    from tests.factories import DatasetFactory

    dataset = DatasetFactory(split="test", content_sha256="a" * 64)
    with pytest.raises(CommandError, match="train split"):
        call_command("train_triage", dataset=dataset.id, output=tmp_path / "policy.json")


@pytest.mark.django_db
def test_training_command_registers_independent_counterfactual_policy(fake_training, tmp_path):
    from apps.research.models import TriageModel

    from tests.factories import DatasetFactory, DatasetItemFactory

    dataset = DatasetFactory(split="train", content_sha256="c" * 64)
    for group in range(5):
        for index, action in enumerate(ACTIONS):
            attempts = candidates(**({action: {"correct": True}} if action in REPAIR_ACTIONS else {}))
            DatasetItemFactory(
                dataset=dataset,
                question=f"Question {group}-{index}",
                metadata={
                    "group": f"lesson-{group}",
                    "signals": {"top_rerank_score": index},
                    "counterfactual": {
                        "draft_correct": action == "accept",
                        "draft_harmful": False,
                        "judge_source": "independent_nli",
                        "candidates": attempts,
                    },
                },
            )
    output = tmp_path / "registered.json"
    call_command("train_triage", dataset=dataset.id, output=output, model_version="test-v1", activate=True)
    registered = TriageModel.objects.get(version="test-v1")
    assert registered.is_active is True
    assert registered.training_dataset_id == dataset.id
    artifact = json.loads(output.read_text())
    assert artifact["training"]["label_method"] == "counterfactual_all_repairs"
    assert artifact["training"]["missing_actions"] == []
    assert registered.cv_metrics["n_oof"] == 40


def test_real_lightgbm_roundtrip_when_optional_dependencies_available(tmp_path):
    pytest.importorskip("lightgbm")
    rows = [
        {"signals": {"question_length": cls * 10 + replica}, "action": action, "group": f"lesson-{group}"}
        for group in range(5)
        for cls, action in enumerate(ACTIONS)
        for replica in range(4)
    ]
    artifact = train_policy(rows, split="train", rounds=8)
    output = write_artifact(tmp_path / "real.json", artifact)
    loaded = TriagePolicy.load(output)
    values = loaded.probabilities(TriageSignals({"question_length": 12}))
    assert set(values) == set(ACTIONS)
    assert sum(values.values()) == pytest.approx(1)
    assert artifact["artifact_sha256"] == canonical_sha256(
        {key: value for key, value in artifact.items() if key != "artifact_sha256"}
    )
