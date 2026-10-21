"""One-component, local-only CPU smoke checks; these are not benchmark results."""

from __future__ import annotations

import importlib.metadata
import json
import math
import os
import time
from contextlib import contextmanager
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from edutriage_core.artifacts import directory_identity

QUESTION = "What causes the Moon to shine?"
PASSAGES = [
    "The Moon shines because its surface reflects light from the Sun.",
    "Stock markets allow investors to trade shares of publicly listed companies.",
]
OFFLINE_ENV = {
    "HF_HUB_OFFLINE": "1",
    "TRANSFORMERS_OFFLINE": "1",
    "HF_HUB_DISABLE_TELEMETRY": "1",
    "TOKENIZERS_PARALLELISM": "false",
    "OMP_NUM_THREADS": "2",
    "MKL_NUM_THREADS": "2",
}


@contextmanager
def offline_environment():
    previous = {key: os.environ.get(key) for key in OFFLINE_ENV}
    os.environ.update(OFFLINE_ENV)
    try:
        yield
    finally:
        for key, value in previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def run_component(component: str, model_path: Path) -> dict:
    """Load exactly the requested component, never the full pipeline."""
    if component == "scope":
        import spacy

        nlp = spacy.load(model_path, exclude=["ner"])
        document = nlp("The leaves on the plants reflect sunlight.")
        noun_phrases = [span.text for span in document.noun_chunks]
        lemmas = [{"text": token.text, "lemma": token.lemma_} for token in document if not token.is_punct]
        return {
            "input": document.text,
            "noun_phrases": noun_phrases,
            "lemmas": lemmas,
            "checks_passed": bool(noun_phrases)
            and any(token["text"] == "leaves" and token["lemma"] == "leaf" for token in lemmas),
            "scope": "noun_phrase_and_lemma_only_no_semantic_scope_inference",
        }
    import torch

    torch.set_num_threads(2)
    if component == "embedding":
        from edutriage_core.retrieval.semantic import LocalSentenceEncoder, cosine, normalise_vectors

        encoder = LocalSentenceEncoder(model_path, device="cpu")
        inputs = [encoder.query_instruction + QUESTION, *PASSAGES]
        raw = encoder.model.encode(inputs, batch_size=1, normalize_embeddings=True, show_progress_bar=False)
        vectors = normalise_vectors(raw, expected_count=3)
        norms = [math.sqrt(sum(value * value for value in vector)) for vector in vectors]
        scores = [cosine(vectors[0], vector) for vector in vectors[1:]]
        return {
            "question": QUESTION,
            "passages": PASSAGES,
            "cosine_scores": scores,
            "dimensions": len(vectors[0]),
            "vector_norms": norms,
            "checks_passed": scores[0] > scores[1] and all(abs(norm - 1) < 1e-5 for norm in norms),
            "adapter": encoder.provenance(),
        }
    if component == "reranker":
        from edutriage_core.retrieval.semantic import LocalCrossEncoder

        ranker = LocalCrossEncoder(model_path, device="cpu")
        raw = ranker.model.predict(
            [(QUESTION, passage) for passage in PASSAGES],
            batch_size=1,
            activation_fn=torch.nn.Identity(),
            show_progress_bar=False,
            convert_to_numpy=True,
        )
        scores = [float(value) for value in raw]
        if len(scores) != 2 or any(not math.isfinite(value) for value in scores):
            raise ValueError("Reranker returned invalid smoke scores")
        return {
            "question": QUESTION,
            "passages": PASSAGES,
            "raw_logits": scores,
            "checks_passed": scores[0] > scores[1],
            "adapter": ranker.provenance(),
        }
    raise ValueError("Unknown smoke component")


class Command(BaseCommand):
    help = "Run one local-only CPU model smoke check; never produces benchmark/readiness evidence."

    def add_arguments(self, parser):
        parser.add_argument("--component", required=True, choices=("embedding", "reranker", "scope"))
        parser.add_argument(
            "--output", type=Path, required=True, help="New JSON output file; never overwritten."
        )

    def handle(self, *args, **options):
        output = options["output"]
        if output.exists():
            raise CommandError("Smoke output already exists; existing evidence was preserved")
        component = options["component"]
        path = Path(
            {
                "embedding": settings.EMBEDDING_MODEL_PATH,
                "reranker": settings.RERANKER_MODEL_PATH,
                "scope": settings.SCOPE_NLP_MODEL_PATH,
            }[component]
        )
        artifact = directory_identity(path)
        if not artifact["available"]:
            raise CommandError("The local component directory is absent or empty")
        started = time.perf_counter()
        try:
            with offline_environment():
                result = run_component(component, path)
            packages = (
                ("spacy", "en-core-web-sm")
                if component == "scope"
                else (
                    "torch",
                    "transformers",
                    "sentence-transformers",
                )
            )
            result = {
                "schema_version": 1,
                "status": "component_smoke_only_not_benchmark_evidence",
                "research_ready": False,
                "component": component,
                "artifact": artifact,
                "package_versions": {name: importlib.metadata.version(name) for name in packages},
                "elapsed_seconds": time.perf_counter() - started,
                "device": "cpu",
                "cpu_threads": 2,
                "batch_size": 1,
                "offline": True,
                **result,
            }
            output.parent.mkdir(parents=True, exist_ok=True)
            with output.open("x", encoding="utf-8") as stream:
                json.dump(result, stream, indent=2, sort_keys=True, allow_nan=False)
        except (ImportError, OSError, RuntimeError, ValueError) as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write(json.dumps(result, indent=2, allow_nan=False))
        if not result["checks_passed"]:
            raise CommandError(
                "Component loaded but the declared smoke checks failed; inspect the saved artifact"
            )
