"""Staged collection: generate now, evaluate later, with the same labels as evaluating inline."""

from __future__ import annotations

import copy
import json
from types import SimpleNamespace

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from edutriage_core.baselines import b7_adaptive_rag as b7
from edutriage_core.baselines.routing import collect_router_outcomes, label_router_outcomes
from edutriage_core.pipeline.common import Runtime
from edutriage_core.triage import collection

from apps.curriculum.models import CorpusVersion
from tests.factories import DatasetFactory
from tests.test_adaptive_router import make_input


def _verdict_by_answer(answer):
    """A deterministic stand-in for independent evaluation, keyed by the answer text.

    One repair succeeds, so the label does not depend on measured latency (ties
    between successful repairs go to the cheapest, which varies run to run).
    """
    good = answer in {"reground", "single"}
    return {
        "independent": True,
        "correct": good,
        "harmful": not good,
        "judge_source": "rule",
        "judge_label": "normalized-exact",
    }


@pytest.fixture
def stub_collection(monkeypatch):
    monkeypatch.setattr(collection, "retrieve", lambda *a: [{"chunk_id": 7, "text": "t"}])
    monkeypatch.setattr(collection, "_presuppositions", lambda *a: [])
    monkeypatch.setattr(
        collection,
        "generate",
        lambda *a: ({"short_answer": "original", "explanation": []}, SimpleNamespace(mean_logprob=-0.2)),
    )
    monkeypatch.setattr(
        collection, "_verify", lambda *a: ([], SimpleNamespace(score=0.5), SimpleNamespace(osr=0))
    )

    def repair(action, **kwargs):
        kwargs["draft"]["short_answer"] = action
        return SimpleNamespace(draft=kwargs["draft"], passages=None, changed=True)

    monkeypatch.setattr(collection, "apply_action", repair)


def _runtime():
    return SimpleNamespace(
        client=SimpleNamespace(calls=0),
        provenance={},
        verifier=SimpleNamespace(premise_check=lambda *a: None),
    )


def test_a_pending_counterfactual_labels_like_an_inline_one(stub_collection):
    calls = []

    def evaluate(draft, chunk_ids, corrected):
        calls.append((draft["short_answer"], tuple(chunk_ids), corrected))
        return _verdict_by_answer(draft["short_answer"])

    inline = collection.collect_counterfactual(SimpleNamespace(question="q"), _runtime(), evaluate)
    inline_calls, calls[:] = list(calls), []
    pending = collection.collect_counterfactual(SimpleNamespace(question="q"), _runtime())

    assert pending["pending_evaluation"] is True and "triage_action" not in pending
    assert calls == []
    # The pending record survives a JSON round trip (it is written to a file between stages).
    labelled = collection.label_counterfactual(json.loads(json.dumps(pending)), evaluate)
    strip = {"cost"}
    for record in (inline, labelled):
        for candidate in record["counterfactual"]["candidates"]:
            for key in strip:
                candidate.pop(key)
    assert labelled == inline
    assert calls == inline_calls
    assert ("correct_premise", (7,), True) in calls and ("original", (7,), False) in calls


def test_pending_router_outcomes_label_like_inline_ones(monkeypatch):
    completion = SimpleNamespace(tokens_in=2, tokens_out=3, mean_logprob=-0.1)

    def generate(runtime, messages, schema):
        if "sub_questions" in schema.get("properties", {}):
            return {"sub_questions": ["sub one", "sub two"]}, completion
        return {"short_answer": "single", "explanation": []}, completion

    monkeypatch.setattr(b7, "generate", generate)
    monkeypatch.setattr(b7, "retrieve", lambda *a, **kw: [])

    def factory():
        runtime = Runtime(
            strict_research=True,
            provenance={"research_purpose": "train", "configuration_identity": {"generator_sha256": "fixed"}},
        )
        runtime.client = SimpleNamespace(provenance=lambda: {"llm_calls": 1})
        return runtime

    def evaluate(outcome):
        return _verdict_by_answer(outcome["short_answer"])

    inline = collect_router_outcomes(make_input(), factory, evaluate)
    pending = collect_router_outcomes(make_input(), factory)
    assert all("correct" not in outcome for outcome in pending)
    labelled = label_router_outcomes(json.loads(json.dumps(pending)), evaluate)

    def comparable(outcomes):
        return [{k: v for k, v in copy.deepcopy(o).items() if k != "cost"} for o in outcomes]

    assert comparable(labelled) == comparable(inline)


@pytest.mark.django_db
def test_collection_stages_check_their_files(tmp_path):
    corpus = CorpusVersion.objects.create(name="staged-collection")
    dataset = DatasetFactory(split="train", content_sha256="a" * 64, corpus_version=corpus)
    with pytest.raises(CommandError):
        call_command("collect_counterfactuals", "--dataset", str(dataset.pk), "--stage", "judge")
    with pytest.raises(CommandError, match="--output"):
        call_command("collect_counterfactuals", "--dataset", str(dataset.pk), "--stage", "generate")
    with pytest.raises(CommandError, match="evaluation-stage applies to --collect"):
        call_command("train_router", "--dataset", str(dataset.pk), "--evaluation-stage", "score")
