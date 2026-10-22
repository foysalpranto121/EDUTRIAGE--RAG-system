"""The health page's measured performance: the generator pilot and recent real runs."""

import json

import pytest
from django.utils import timezone

from apps.system.performance import latest_pilot, recent_real_runs
from apps.tutor.models import PipelineRun
from tests.test_health import make_run

pytestmark = pytest.mark.django_db

PILOT = {
    "schema_version": 1,
    "kind": "generator_pilot_measurement",
    "status": "pilot_measurement_not_benchmark_evidence",
    "date": "2026-10-22",
    "server": {
        "configured_alias": "qwen2.5-3b-instruct",
        "reported_model": {"name": "qwen2.5-3b-instruct"},
        "build_info": "b11493-847f447c3",
        "artifact_attestation": {"bound_to_artifact": True},
    },
    "calls": 18,
    "errors": 0,
    "json_valid_rate": 1.0,
    "draft_latency_ms": {"mean": 1803.4, "p50": 1829.8, "p95": 2446.32, "n": 9},
    "generated_tokens_per_second": {"mean": 53.59, "p50": 57.3, "p95": 68.43, "n": 18},
    "gpu_memory": {"available": True, "peak_vram_mb": 2468},
    "proposal_estimates": {"generated_tokens_per_second": [35, 55], "gpu_subtotal_gb": [2.6, 2.8]},
}


def write_pilot(tmp_path, name, **changes):
    folder = tmp_path / "evaluation"
    folder.mkdir(exist_ok=True)
    (folder / name).write_text(json.dumps({**PILOT, **changes}), encoding="utf-8")


def finished_run(model_name="qwen2.5-3b-instruct", latency_ms=10_000, tokens_out=200, peak_vram_mb=2500):
    run = make_run(status=PipelineRun.Status.SUCCEEDED)
    run.model_name = model_name
    run.latency_ms = latency_ms
    run.tokens_out = tokens_out
    run.peak_vram_mb = peak_vram_mb
    run.finished_at = timezone.now()
    run.save()
    return run


def test_the_pilot_summary_has_the_measured_figures(tmp_path):
    write_pilot(tmp_path, "pilot-generator-20261022.json")

    pilot = latest_pilot()

    assert pilot == {
        "file": "pilot-generator-20261022.json",
        "date": "2026-10-22",
        "model": "qwen2.5-3b-instruct",
        "build": "b11493-847f447c3",
        "attested": True,
        "calls": 18,
        "errors": 0,
        "json_valid_rate": 1.0,
        "generated_tokens_per_second": 53.59,
        "draft_latency_p50_ms": 1829.8,
        "draft_latency_p95_ms": 2446.32,
        "peak_vram_mb": 2468,
        "estimate_tokens_per_second": [35, 55],
        "estimate_vram_gb": [2.6, 2.8],
    }


def test_the_newest_default_named_pilot_wins_and_diagnostic_copies_are_ignored(tmp_path):
    write_pilot(tmp_path, "pilot-generator-20261021.json", date="2026-10-21")
    write_pilot(tmp_path, "pilot-generator-20261022.json", date="2026-10-22")
    write_pilot(tmp_path, "pilot-generator-20261023-localhost-ipv6-fallback.json", date="2026-10-23")

    assert latest_pilot()["file"] == "pilot-generator-20261022.json"


def test_no_pilot_or_an_unreadable_one_shows_nothing(tmp_path):
    assert latest_pilot() is None

    (tmp_path / "evaluation").mkdir()
    (tmp_path / "evaluation" / "pilot-generator-20261022.json").write_text("{not json", encoding="utf-8")
    assert latest_pilot() is None


def test_another_kind_of_json_is_not_a_pilot(tmp_path):
    write_pilot(tmp_path, "pilot-generator-20261022.json", kind="something_else")

    assert latest_pilot() is None


def test_recent_runs_count_only_real_runs():
    finished_run(model_name="", latency_ms=500, tokens_out=128)  # a mock run

    assert recent_real_runs() is None

    finished_run(latency_ms=10_000, tokens_out=200, peak_vram_mb=2400)
    finished_run(latency_ms=20_000, tokens_out=400, peak_vram_mb=2600)
    finished_run(latency_ms=30_000, tokens_out=0, peak_vram_mb=0)

    recent = recent_real_runs()

    assert recent["n"] == 3
    assert recent["latency_p50_ms"] == 20_000
    assert recent["latency_p95_ms"] == pytest.approx(29_000)
    assert recent["tokens_per_second"] == pytest.approx(10.0)
    assert recent["peak_vram_mb"] == 2600


def test_the_health_payload_reports_measured_performance(client_for, tmp_path):
    write_pilot(tmp_path, "pilot-generator-20261022.json")
    finished_run(model_name="", latency_ms=500, tokens_out=128)  # a mock run must not count

    body = client_for("researcher").get("/api/v1/system/health/").json()

    assert body["performance"]["pilot"]["generated_tokens_per_second"] == 53.59
    assert body["performance"]["recent_runs"] is None
    assert body["llm_server"]["tokens_per_second"] is None
