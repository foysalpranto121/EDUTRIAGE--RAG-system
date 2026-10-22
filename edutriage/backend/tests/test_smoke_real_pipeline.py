"""The end-to-end smoke command, against the stub generator (not a measurement)."""

import io
import json

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from edutriage_core.testing.stub_llama_server import StubLlamaServer

from apps.curriculum.public_import import import_public_curriculum
from tests.test_public_curriculum_import_v2 import make_bundle

pytestmark = pytest.mark.django_db


def test_the_smoke_runs_one_question_per_stratum_end_to_end(settings, tmp_path):
    (bundle, _), linked = make_bundle(tmp_path), tmp_path / "linked"
    result = import_public_curriculum(bundle, linked, prefix="fixture-smoke")
    output = tmp_path / "smoke.json"
    with StubLlamaServer() as stub:
        settings.PIPELINE_MODE = "real"
        settings.LLM_SERVER_URL = stub.base_url
        settings.LLM_MODEL = "stub-model"
        call_command(
            "smoke_real_pipeline",
            bundle=linked,
            corpus=result["corpus_version_id"],
            output=output,
            stdout=io.StringIO(),
            stderr=io.StringIO(),
        )
    report = json.loads(output.read_text())
    assert report["status"] == "smoke_check_not_research_evidence"
    strata = {(run["source"], run["slice"]) for run in report["runs"]}
    assert strata == {("TQA", "S1"), ("SciQ", "S1"), ("OpenBookQA", "S2")}
    for run in report["runs"]:
        assert run["error"] is None
        assert [step["stage"] for step in run["trace"]][0] == "retrieve"
        assert run["llm_calls"] >= 1


def test_the_smoke_refuses_the_mock_pipeline(settings, tmp_path):
    settings.PIPELINE_MODE = "mock"
    with pytest.raises(CommandError, match="PIPELINE_MODE=real"):
        call_command("smoke_real_pipeline", bundle=tmp_path, corpus=1, stdout=io.StringIO())
