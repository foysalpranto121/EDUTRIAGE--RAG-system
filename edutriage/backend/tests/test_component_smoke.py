"""Command guards use mocked inference; no fixture is research model evidence."""

import json
import os
from io import StringIO

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from apps.research.management.commands import smoke_research_component as smoke


def test_offline_environment_is_restored(monkeypatch):
    monkeypatch.setenv("HF_HUB_OFFLINE", "original")
    with smoke.offline_environment():
        assert os.environ["HF_HUB_OFFLINE"] == "1"
        assert os.environ["TRANSFORMERS_OFFLINE"] == "1"
    assert os.environ["HF_HUB_OFFLINE"] == "original"


def test_output_is_new_and_explicitly_nonbenchmark(tmp_path, monkeypatch, settings):
    model_path = tmp_path / "model"
    model_path.mkdir()
    (model_path / "config.json").write_text("{}")
    settings.EMBEDDING_MODEL_PATH = model_path
    output = tmp_path / "smoke.json"
    calls = []

    def fake_run(component, path):
        calls.append((component, path))
        assert os.environ["HF_HUB_OFFLINE"] == "1"
        return {"checks_passed": True, "cosine_scores": [0.9, 0.1]}

    monkeypatch.setattr(smoke, "run_component", fake_run)
    monkeypatch.setattr(smoke.importlib.metadata, "version", lambda name: "fixture")
    call_command("smoke_research_component", component="embedding", output=output, stdout=StringIO())
    value = json.loads(output.read_text())
    assert value["status"] == "component_smoke_only_not_benchmark_evidence"
    assert value["research_ready"] is False and value["offline"] is True
    assert value["artifact"]["sha256"]
    assert calls == [("embedding", model_path)]
    with pytest.raises(CommandError, match="already exists"):
        call_command("smoke_research_component", component="embedding", output=output)
    assert len(calls) == 1


def test_failed_smoke_is_saved_but_not_accepted(tmp_path, monkeypatch, settings):
    settings.SCOPE_NLP_MODEL_PATH = tmp_path
    (tmp_path / "config.cfg").write_text("fixture")
    monkeypatch.setattr(smoke, "run_component", lambda *args: {"checks_passed": False})
    monkeypatch.setattr(smoke.importlib.metadata, "version", lambda name: "fixture")
    output = tmp_path / "failed.json"
    with pytest.raises(CommandError, match="checks failed"):
        call_command("smoke_research_component", component="scope", output=output, stdout=StringIO())
    assert json.loads(output.read_text())["checks_passed"] is False
