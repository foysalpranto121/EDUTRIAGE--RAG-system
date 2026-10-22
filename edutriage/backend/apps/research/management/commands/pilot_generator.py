"""The week-1 pilot (proposal §8.2 and Table 7, W1): generator speed, latency and VRAM.

It measures the running llama-server on this laptop with the pipeline's real
draft and presupposition prompts under their JSON schemas, so the compute
plan (35-55 generated tokens/s, about 2.6-2.8 GB of VRAM) and the H4 latency
target can be checked before the main runs.  These are pilot measurements,
not benchmark results.  The command never starts, downloads or loads a model.
"""

from __future__ import annotations

import json
import statistics
import time
from datetime import date
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from edutriage_core.artifacts import ResearchConfigurationError, attest_local_server
from edutriage_core.generation import prompts
from edutriage_core.generation.client import LlamaClient
from edutriage_core.generation.errors import LLMError
from edutriage_core.generation.measurement import DeviceMemorySampler
from edutriage_core.generation.schemas import DRAFT_SCHEMA, PRESUPPOSITION_SCHEMA

PASSAGES = [
    {
        "chunk_id": 1,
        "text": (
            "Plants make their own food by photosynthesis. In the chloroplasts, the pigment "
            "chlorophyll absorbs light energy, which the plant uses to turn carbon dioxide and "
            "water into glucose and oxygen."
        ),
    },
    {
        "chunk_id": 2,
        "text": (
            "The Moon does not produce its own light. We see the Moon because its surface "
            "reflects light from the Sun, and its phases depend on how much of the lit half faces Earth."
        ),
    },
    {
        "chunk_id": 3,
        "text": (
            "Ice is less dense than liquid water, so it floats. A layer of ice on a lake insulates "
            "the water below, which lets fish survive the winter."
        ),
    },
]
QUESTIONS = [
    "Why do plants need sunlight?",
    "Why does the Moon make its own light?",
    "Why does ice float, and what does that mean for lakes in winter?",
]

#: Proposal §8.1-8.2 estimates, recorded next to the measurement for comparison.
PROPOSAL_ESTIMATES = {
    "generated_tokens_per_second": [35, 55],
    "prompt_tokens_per_second": [800, 1500],
    "gpu_subtotal_gb": [2.6, 2.8],
    "mean_seconds_per_question_target_h4": 15,
}


def _percentile(values, quantile):
    ordered = sorted(values)
    if not ordered:
        return None
    position = quantile * (len(ordered) - 1)
    low = int(position)
    high = min(low + 1, len(ordered) - 1)
    return ordered[low] + (ordered[high] - ordered[low]) * (position - low)


def _summary(values):
    values = [value for value in values if value is not None]
    if not values:
        return None
    return {
        "mean": round(statistics.fmean(values), 2),
        "p50": round(_percentile(values, 0.5), 2),
        "p95": round(_percentile(values, 0.95), 2),
        "n": len(values),
    }


class Command(BaseCommand):
    help = "Measure the running generator server's speed, latency and VRAM (pilot, not a benchmark)."

    def add_arguments(self, parser):
        parser.add_argument("--rounds", type=int, default=3, help="Passes over the fixed prompt set.")
        parser.add_argument("--output", type=Path, help="New JSON file; never overwritten.")
        parser.add_argument(
            "--attest", action="store_true", help="Bind /props model_path to GENERATOR_MODEL_PATH's hash."
        )

    def handle(self, *args, **options):
        rounds = options["rounds"]
        if rounds < 1:
            raise CommandError("Use at least one round")
        output = options["output"] or (
            Path(settings.DATA_DIR) / "evaluation" / f"pilot-generator-{date.today():%Y%m%d}.json"
        )
        if output.exists():
            raise CommandError(f"{output} exists; pilot evidence is never overwritten")
        client = LlamaClient(
            base_url=settings.LLM_SERVER_URL,
            model=settings.LLM_MODEL,
            timeout=settings.LLM_TIMEOUT,
            api_key=settings.LLM_API_KEY or None,
        )
        health = client.health()
        if health.get("status") != "ok":
            raise CommandError(
                f"The generator at {settings.LLM_SERVER_URL} is not ready ({health.get('status')}): "
                "start it with scripts\\start_llama_server.cmd"
            )
        attestation = None
        if options["attest"]:
            try:
                attestation = attest_local_server(client, settings.GENERATOR_MODEL_PATH)
            except ResearchConfigurationError as exc:
                raise CommandError(str(exc)) from exc
        workload = []
        for question in QUESTIONS:
            workload.append(
                ("presupposition", prompts.build_presupposition_messages(question), PRESUPPOSITION_SCHEMA)
            )
            workload.append(("draft", prompts.build_draft_messages(question, PASSAGES), DRAFT_SCHEMA))
        # One unmeasured call loads the weights and warms the KV cache.
        try:
            client.chat(workload[0][1], json_schema=workload[0][2])
        except LLMError as exc:
            raise CommandError(f"Warm-up call failed: {exc.message}") from exc

        calls = []
        sampler = DeviceMemorySampler(enabled=True, interval=0.5).start()
        started = time.perf_counter()
        try:
            for round_ in range(rounds):
                for kind, messages, schema in workload:
                    # The client leaves Completion.latency_ms at 0, so time the request here.
                    call_started = time.perf_counter()
                    try:
                        completion = client.chat(messages, json_schema=schema)
                    except LLMError as exc:
                        calls.append({"round": round_, "kind": kind, "error": exc.message})
                        continue
                    latency_ms = (time.perf_counter() - call_started) * 1000
                    timings = completion.raw.get("timings") or {}
                    required = schema.get("required", [])
                    calls.append(
                        {
                            "round": round_,
                            "kind": kind,
                            "latency_ms": round(latency_ms, 1),
                            "tokens_in": completion.tokens_in,
                            "tokens_out": completion.tokens_out,
                            "json_valid": isinstance(completion.data, dict)
                            and all(key in completion.data for key in required),
                            "logprobs": completion.mean_logprob is not None,
                            "generated_tokens_per_second": timings.get("predicted_per_second")
                            or round(completion.tokens_out / (latency_ms / 1000), 2),
                            "prompt_tokens_per_second": timings.get("prompt_per_second"),
                            "server_prompt_ms": timings.get("prompt_ms"),
                            "server_generation_ms": timings.get("predicted_ms"),
                        }
                    )
        finally:
            memory = sampler.finish()
        wall_seconds = time.perf_counter() - started
        ok = [call for call in calls if "error" not in call]
        drafts = [call for call in ok if call["kind"] == "draft"]
        props = client.props()
        result = {
            "schema_version": 1,
            "kind": "generator_pilot_measurement",
            "status": "pilot_measurement_not_benchmark_evidence",
            "date": date.today().isoformat(),
            "server": {
                "url": settings.LLM_SERVER_URL,
                "configured_alias": settings.LLM_MODEL,
                "reported_model": client.model_info().as_dict(),
                "build_info": props.get("build_info"),
                "model_path": props.get("model_path"),
                "artifact_attestation": attestation,
            },
            "workload": {
                "rounds": rounds,
                "prompts": ["presupposition", "draft"],
                "questions": QUESTIONS,
                "decoding": "greedy, temperature 0, JSON-schema constrained, logprobs on",
            },
            "calls": len(calls),
            "errors": len(calls) - len(ok),
            "json_valid_rate": round(sum(call["json_valid"] for call in ok) / len(ok), 4) if ok else None,
            "logprobs_rate": round(sum(call["logprobs"] for call in ok) / len(ok), 4) if ok else None,
            "latency_ms": _summary([call["latency_ms"] for call in ok]),
            "draft_latency_ms": _summary([call["latency_ms"] for call in drafts]),
            "generated_tokens_per_second": _summary([call["generated_tokens_per_second"] for call in ok]),
            "prompt_tokens_per_second": _summary([call["prompt_tokens_per_second"] for call in ok]),
            "tokens_out": _summary([call["tokens_out"] for call in ok]),
            "wall_seconds": round(wall_seconds, 2),
            "gpu_memory": memory,
            "proposal_estimates": PROPOSAL_ESTIMATES,
            "notes": [
                "VRAM is GPU-0 device total from nvidia-smi, including the display and other processes.",
                "A full EduTriage question adds retrieval, verifiers and up to B repairs to these calls.",
            ],
            "call_records": calls,
        }
        output.parent.mkdir(parents=True, exist_ok=True)
        with output.open("x", encoding="utf-8") as handle:
            json.dump(result, handle, indent=2)
        summary = {key: value for key, value in result.items() if key != "call_records"}
        summary["output"] = str(output)
        self.stdout.write(json.dumps(summary, indent=2))
