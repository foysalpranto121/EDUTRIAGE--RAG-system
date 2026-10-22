"""The generator pilot command, driven against the stub server (not a measurement)."""

import io
import json

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from edutriage_core.testing.stub_llama_server import StubLlamaServer


def test_the_pilot_measures_the_running_server_and_never_overwrites(settings, tmp_path):
    output = tmp_path / "pilot.json"
    with StubLlamaServer() as stub:
        settings.LLM_SERVER_URL = stub.base_url
        settings.LLM_MODEL = "stub-model"
        call_command("pilot_generator", rounds=1, output=output, stdout=io.StringIO())
        result = json.loads(output.read_text())
        assert result["status"] == "pilot_measurement_not_benchmark_evidence"
        assert result["calls"] == 6 and result["errors"] == 0
        assert result["json_valid_rate"] == 1.0
        assert result["latency_ms"]["n"] == 6
        assert result["latency_ms"]["mean"] > 0
        with pytest.raises(CommandError, match="never overwritten"):
            call_command("pilot_generator", rounds=1, output=output, stdout=io.StringIO())


def test_the_pilot_refuses_an_unreachable_server(settings, tmp_path):
    settings.LLM_SERVER_URL = "http://127.0.0.1:9"
    with pytest.raises(CommandError, match="not ready"):
        call_command("pilot_generator", output=tmp_path / "pilot.json", stdout=io.StringIO())
