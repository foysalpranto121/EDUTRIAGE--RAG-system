"""B9 supervision and artifacts are isolated from the full education policy."""

import json
from types import SimpleNamespace

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from edutriage_core.triage.policy import (
    ACTIONS,
    EDUCATION_SIGNALS,
    GENERIC_ACTIONS,
    GENERIC_SIGNAL_NAMES,
    TriagePolicy,
)
from edutriage_core.triage.signals import TriageSignals
from edutriage_core.triage.training import (
    canonical_sha256,
    select_counterfactual_label,
    train_policy,
    write_artifact,
)


def generic_rows():
    return [
        {"signals": {"question_length": index * 10 + replica}, "action": action, "group": f"lesson:{group}"}
        for group in range(5)
        for index, action in enumerate(GENERIC_ACTIONS)
        for replica in range(3)
    ]


def generic_attempts(success=None):
    return [
        {"action": action, "correct": action == success, "harmful": False, "cost": 1.0}
        for action in GENERIC_ACTIONS
        if action not in {"accept", "defer"}
    ]


def test_generic_schema_excludes_education_actions_and_features():
    assert len(GENERIC_ACTIONS) == 6
    assert len(GENERIC_SIGNAL_NAMES) == 13
    assert not set(GENERIC_SIGNAL_NAMES) & EDUCATION_SIGNALS
    assert not {"correct_premise", "rescope"} & set(GENERIC_ACTIONS)
    with pytest.raises(ValueError, match="Unknown feature"):
        train_policy([{**generic_rows()[0], "signals": {"osr": 0.1}}], split="train", variant="generic")
    with pytest.raises(ValueError, match="known supervised action"):
        train_policy([{**generic_rows()[0], "action": "correct_premise"}], split="train", variant="generic")


def test_generic_labeling_requires_only_the_four_generic_repairs():
    assert (
        select_counterfactual_label(
            draft_correct=False,
            draft_harmful=True,
            candidates=generic_attempts("repair_claims"),
            variant="generic",
        )
        == "repair_claims"
    )
    # Gold out-of-syllabus taxonomy cannot override the generic supervision.
    assert (
        select_counterfactual_label(
            draft_correct=True, draft_harmful=False, candidates=[], out_of_syllabus=True, variant="generic"
        )
        == "accept"
    )
    with pytest.raises(ValueError, match="every repair"):
        select_counterfactual_label(
            draft_correct=False, draft_harmful=True, candidates=generic_attempts()[:-1], variant="generic"
        )


def test_generic_lightgbm_roundtrip_drops_education_features(tmp_path):
    pytest.importorskip("lightgbm")
    artifact = train_policy(generic_rows(), split="train", variant="generic", rounds=4)
    path = write_artifact(tmp_path / "generic.json", artifact)
    policy = TriagePolicy.load(path)
    assert policy.actions == GENERIC_ACTIONS
    assert policy.feature_names == GENERIC_SIGNAL_NAMES
    assert policy.provenance()["variant"] == "generic"
    assert policy.provenance()["training"]["source"]["variant"] == "generic"
    assert artifact["cv_metrics"]["variant"] == "generic"
    assert artifact["training"]["missing_actions"] == []
    first = policy.probabilities(TriageSignals({"question_length": 18, "osr": 0, "false_premise_prob": 0}))
    second = policy.probabilities(TriageSignals({"question_length": 18, "osr": 1, "false_premise_prob": 1}))
    assert first == second
    assert set(first) == set(GENERIC_ACTIONS)
    assert sum(first.values()) == pytest.approx(1)
    artifact["variant"] = "full"
    artifact["artifact_sha256"] = canonical_sha256(
        {k: v for k, v in artifact.items() if k != "artifact_sha256"}
    )
    path.write_text(json.dumps(artifact))
    with pytest.raises(ValueError, match="variant"):
        TriagePolicy.load(path)


def test_generic_rules_do_not_use_scope_or_false_premise_signals():
    policy = TriagePolicy.rule_based(variant="generic")
    assert policy.actions == GENERIC_ACTIONS
    assert all(not set(weights) & EDUCATION_SIGNALS for weights in policy.weights.values())
    assert policy.probabilities(TriageSignals({"osr": 0})) == policy.probabilities(TriageSignals({"osr": 1}))
    assert TriagePolicy.rule_based().actions == ACTIONS


def test_generic_collection_never_calls_premise_or_scope_checks(monkeypatch):
    from edutriage_core.triage import collection

    def forbidden(*a, **kw):
        raise AssertionError("Education-specific check was invoked")

    monkeypatch.setattr(collection, "_presuppositions", forbidden)
    monkeypatch.setattr(collection, "retrieve", lambda *a: [])
    monkeypatch.setattr(
        collection,
        "generate",
        lambda *a: ({"short_answer": "draft", "explanation": []}, SimpleNamespace(mean_logprob=-0.2)),
    )

    def verify(*a, **kw):
        assert kw["scope_check"] is False
        return [], SimpleNamespace(score=0.5), SimpleNamespace(osr=0)

    monkeypatch.setattr(collection, "_verify", verify)
    actions = []

    def repair(action, **kw):
        actions.append(action)
        return SimpleNamespace(passages=None, draft=kw["draft"], changed=True)

    monkeypatch.setattr(collection, "apply_action", repair)
    runtime = SimpleNamespace(
        client=SimpleNamespace(calls=0), provenance={}, verifier=SimpleNamespace(premise_check=forbidden)
    )
    result = collection.collect_counterfactual(
        SimpleNamespace(question="q"),
        runtime,
        lambda *a: {"independent": True, "correct": False, "harmful": True},
        variant="generic",
    )
    assert actions == [a for a in GENERIC_ACTIONS if a not in {"accept", "defer"}]
    assert set(result["signals"]) == set(GENERIC_SIGNAL_NAMES)
    assert result["counterfactual"]["variant"] == "generic"
    assert result["triage_action"] == "defer"


@pytest.mark.django_db
def test_generic_activation_preserves_active_full_policy(tmp_path):
    pytest.importorskip("lightgbm")
    from apps.research.models import TriageModel
    from tests.factories import DatasetFactory, DatasetItemFactory

    full = TriageModel.objects.create(
        version="full-existing", file_path="not-loaded.json", is_active=True, cv_metrics={"variant": "full"}
    )
    legacy = TriageModel.objects.create(
        version="legacy-existing", file_path="not-loaded-either.json", is_active=True
    )
    dataset = DatasetFactory(split="train", content_sha256="b" * 64)
    for group in range(5):
        for index, action in enumerate(GENERIC_ACTIONS):
            DatasetItemFactory(
                dataset=dataset,
                question=f"Generic {group}-{action}",
                metadata={
                    "group_key": f"source:{group}",
                    "signals": {"osr": 0.9},
                    "generic_triage": {
                        "signals": {"question_length": index * 10},
                        "counterfactual": {
                            "variant": "generic",
                            "draft_correct": action == "accept",
                            "draft_harmful": False,
                            "judge_source": "independent_nli",
                            "candidates": generic_attempts(action),
                        },
                    },
                },
            )
    path = tmp_path / "generic-command.json"
    call_command(
        "train_triage",
        dataset=dataset.pk,
        variant="generic",
        rounds=2,
        output=path,
        model_version="generic-test",
        activate=True,
    )
    full.refresh_from_db()
    legacy.refresh_from_db()
    assert full.is_active is True
    assert legacy.is_active is True
    generic = TriageModel.objects.get(version="generic-test")
    assert generic.is_active is True
    assert generic.cv_metrics["variant"] == "generic"
    assert TriagePolicy.load(path).actions == GENERIC_ACTIONS


@pytest.mark.django_db
def test_generic_training_refuses_primary_supervision(tmp_path):
    from tests.factories import DatasetFactory, DatasetItemFactory

    dataset = DatasetFactory(split="train", content_sha256="a" * 64)
    DatasetItemFactory(
        dataset=dataset, metadata={"signals": {"osr": 1}, "counterfactual": {"variant": "full"}}
    )
    with pytest.raises(CommandError, match="counterfactual"):
        call_command("train_triage", dataset=dataset.pk, variant="generic", output=tmp_path / "bad.json")
