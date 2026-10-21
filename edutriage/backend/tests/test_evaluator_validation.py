"""Algorithm/guardrail tests only; fixture scores are NOT real model evidence."""

import json
from contextlib import nullcontext
from types import SimpleNamespace

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from edutriage_core.artifacts import ResearchConfigurationError
from edutriage_core.research.evaluator_validation import (
    ALIGN_ALGORITHM,
    alignscore_nli_sp,
    alignscore_segments,
    build_validation_artifact,
    canonical_sha256,
    validate_reference,
    verify_validation_artifact,
)


def split_pipe(text):
    return [sentence.strip() for sentence in text.split("|") if sentence.strip()]


def test_nli_sp_averages_sentence_maxima_not_one_global_max():
    context = " ".join(["word"] * 360) + " | Second evidence sentence."
    observed = []

    def scores(pairs):
        observed.extend(pairs)
        return [0.9, 0.1, 0.2, 0.7]

    actual = alignscore_nli_sp(context, "First claim. | Second claim.", split_pipe, scores)
    assert actual == pytest.approx(0.8)
    assert len(observed) == 4
    assert observed[0][1] == "First claim."
    assert observed[1][1] == "Second claim."


def test_sentence_grouping_uses_350_word_count_heuristic():
    sentence = " ".join(["word"] * 95) + "."
    chunks, hypotheses = alignscore_segments(" | ".join([sentence] * 8), "One. | Two.", split_pipe)
    # 768 whitespace tokens (including separators) -> rough count 3, so two
    # whole context sentences per chunk, not raw fixed-word slices.
    assert len(chunks) == 4
    assert all(chunk.count(".") == 2 for chunk in chunks)
    assert hypotheses == ["One.", "Two."]


def test_empty_inputs_have_explicit_zero_guard():
    def must_not_execute(_):
        raise AssertionError("Empty input should not invoke a model")

    assert alignscore_nli_sp("", "claim", split_pipe, must_not_execute) == 0
    assert alignscore_nli_sp("evidence", " ", split_pipe, must_not_execute) == 0


@pytest.mark.parametrize("scores", [[float("nan")], [1.1], [-0.1], [True], []])
def test_aggregation_rejects_invalid_or_missing_pair_probabilities(scores):
    with pytest.raises(ValueError):
        alignscore_nli_sp("evidence", "claim", split_pipe, lambda _: scores)


@pytest.fixture
def evaluator_identity():
    return {
        "algorithm": ALIGN_ALGORITHM,
        "checkpoint_sha256": "a" * 64,
        "base_model_sha256": "b" * 64,
        "sentence_tokenizer_sha256": "c" * 64,
        "implementation_sha256": "d" * 64,
        "package_versions": {"torch": "test-only"},
    }


@pytest.fixture
def reference(evaluator_identity):
    # These artificial values exercise validation code. They are marked
    # test_only, and production loading of the resulting artifact is refused.
    rows = []
    for index in range(8):
        rows.append(
            {
                "id": f"test-{index}",
                "context": f"Evidence example {index}.",
                "claim": f"Claim example {index}.",
                "reference_score": index / 10,
                "case_kinds": ["short"],
                "source": "artificial unit-test fixture, not model inference",
            }
        )
    rows[1]["context"] = " ".join(["long"] * 360) + "."
    rows[1]["case_kinds"] = ["long_context"]
    rows[2]["claim"] = "First sentence. Second sentence."
    rows[2]["case_kinds"] = ["multi_sentence_claim"]
    rows[3]["case_kinds"] = ["contradiction"]
    rows[4]["context"] = "Dr. Smith observes the Moon. It reflects sunlight."
    rows[4]["case_kinds"] = ["abbreviation"]
    return {
        "schema_version": 1,
        "test_only": True,
        "reference_execution": {
            "kind": "upstream_model_inference",
            "implementation": "yuh-zha/AlignScore",
            "entrypoint": "AlignScore.score",
            "evaluation_mode": "nli_sp",
            "source_url": "https://github.com/yuh-zha/AlignScore",
            "source_revision": "1" * 40,
            "source_code_sha256": "2" * 64,
            "runtime": "artificial-test-fixture",
            "package_versions": {"alignscore": "test-only"},
            **{
                key: evaluator_identity[key]
                for key in ("checkpoint_sha256", "base_model_sha256", "sentence_tokenizer_sha256")
            },
        },
        "cases": rows,
    }


def make_artifact(reference, evaluator_identity, **kwargs):
    return build_validation_artifact(
        reference,
        [row["reference_score"] for row in reference["cases"]],
        evaluator_identity,
        reference_file_sha256="e" * 64,
        **kwargs,
    )


def test_unit_fixture_cannot_be_used_as_a_production_certificate(reference, evaluator_identity):
    artifact = make_artifact(reference, evaluator_identity)
    assert artifact["passed"] is True
    with pytest.raises(ValueError, match="Test fixtures"):
        verify_validation_artifact(artifact, evaluator_identity)
    summary = verify_validation_artifact(artifact, evaluator_identity, allow_test_fixture=True)
    assert summary["n_cases"] == 8


def test_validation_fails_on_reference_model_mismatch(reference, evaluator_identity):
    reference["reference_execution"]["checkpoint_sha256"] = "f" * 64
    with pytest.raises(ValueError, match="checkpoint_sha256 differs"):
        validate_reference(reference, evaluator_identity)


def test_reference_rejects_fakes_missing_attribution_or_coverage(reference, evaluator_identity):
    reference["reference_execution"]["kind"] = "test_double"
    with pytest.raises(ValueError, match="actual upstream"):
        validate_reference(reference, evaluator_identity)


def test_reference_rejects_duplicate_pairs(reference, evaluator_identity):
    reference["cases"][1]["context"] = reference["cases"][0]["context"]
    reference["cases"][1]["claim"] = reference["cases"][0]["claim"]
    with pytest.raises(ValueError, match="Duplicated"):
        validate_reference(reference, evaluator_identity)


def test_reference_requires_actual_long_input(reference, evaluator_identity):
    reference["cases"][1]["context"] = "Short."
    with pytest.raises(ValueError, match="actually exceed"):
        validate_reference(reference, evaluator_identity)


def test_validation_records_a_real_numerical_failure(reference, evaluator_identity):
    scores = [row["reference_score"] for row in reference["cases"]]
    scores[3] += 0.05
    artifact = build_validation_artifact(
        reference, scores, evaluator_identity, reference_file_sha256="e" * 64
    )
    assert artifact["passed"] is False
    assert artifact["max_absolute_error"] == pytest.approx(0.05)
    with pytest.raises(ValueError, match="did not pass"):
        verify_validation_artifact(artifact, evaluator_identity, allow_test_fixture=True)


@pytest.mark.parametrize("tolerance", [0, -0.1, 0.01, float("nan"), float("inf")])
def test_validation_refuses_arbitrarily_loose_tolerance(reference, evaluator_identity, tolerance):
    with pytest.raises(ValueError, match="tolerance"):
        make_artifact(reference, evaluator_identity, absolute_tolerance=tolerance)


def test_validation_detects_tampering_and_changed_implementation(reference, evaluator_identity):
    artifact = make_artifact(reference, evaluator_identity)
    artifact["n_cases"] = 99
    with pytest.raises(ValueError, match="checksum"):
        verify_validation_artifact(artifact, evaluator_identity, allow_test_fixture=True)
    artifact = make_artifact(reference, evaluator_identity)
    identity = {**evaluator_identity, "implementation_sha256": "f" * 64}
    with pytest.raises(ValueError, match="changed since validation"):
        verify_validation_artifact(artifact, identity, allow_test_fixture=True)


def test_recomputed_checksum_cannot_hide_inconsistent_errors(reference, evaluator_identity):
    artifact = make_artifact(reference, evaluator_identity)
    artifact["paired_scores"][0]["local_score"] = 0.6
    artifact["artifact_sha256"] = canonical_sha256(
        {key: value for key, value in artifact.items() if key != "artifact_sha256"}
    )
    with pytest.raises(ValueError, match="error calculations"):
        verify_validation_artifact(artifact, evaluator_identity, allow_test_fixture=True)


def test_strict_research_rejects_unvalidated_evaluator(monkeypatch):
    from pipeline_adapter import evaluation

    scorer = SimpleNamespace(provenance=lambda: {"independent": True, "validated_against_official": False})
    monkeypatch.setattr(evaluation, "get_faithfulness_scorer", lambda: scorer)
    response = SimpleNamespace(short_answer="answer", explanation=[], released=True)
    with pytest.raises(ResearchConfigurationError, match="official-reference fidelity validation"):
        evaluation.evaluate_response(response, [], strict=True)


def test_command_rejects_test_only_reference_without_loading_models(tmp_path, reference, monkeypatch):
    from apps.research.management.commands import validate_evaluator

    path = tmp_path / "test-reference.json"
    path.write_text(json.dumps(reference), encoding="utf-8")

    def must_not_load(*args, **kwargs):
        raise AssertionError("Test-only references must be rejected before model loading")

    monkeypatch.setattr(validate_evaluator, "LocalAlignScore", must_not_load)
    with pytest.raises(CommandError, match="Test fixtures"):
        call_command("validate_evaluator", reference=path, output=tmp_path / "validation.json")


def test_offline_judge_provenance_cannot_leak_between_exact_answers():
    from pipeline_adapter.evaluation import _correctness_evidence, evaluate_correctness

    _correctness_evidence.set({"backend": "previous-llm-judge", "independent": True})
    item = SimpleNamespace(gold_answer="The Sun", gold_option="", options=[], is_answerable=True)
    assert evaluate_correctness("the sun", item, strict=True) == (True, "rule", "normalized-exact")
    assert _correctness_evidence.get()["backend"] == "normalized_exact"


def test_cache_key_tracks_changed_model_or_validation_bytes(tmp_path):
    from pipeline_adapter.evaluation import _stat_signature

    path = tmp_path / "validation.json"
    path.write_text("old", encoding="utf-8")
    before = _stat_signature(path)
    path.write_text("different new content", encoding="utf-8")
    assert _stat_signature(path) != before


def test_pair_tokenization_preserves_claim_then_falls_back_for_long_claim():
    from pipeline_adapter.evaluation import LocalAlignScore

    calls = []

    class Tokenizer:
        model_max_length = 512

        def __call__(self, contexts, claims, **kwargs):
            calls.append(kwargs)
            if kwargs["truncation"] == "only_first":
                raise Exception("Truncation error: sequence to truncate too short")
            return {"count": len(contexts)}

    class Probabilities:
        def __init__(self, n):
            self.n = n

        def __getitem__(self, key):
            assert key[1] == 0
            return SimpleNamespace(tolist=lambda: [0.7] * self.n)

    scorer = LocalAlignScore.__new__(LocalAlignScore)
    scorer.batch_size = 1
    scorer.tokenizer = Tokenizer()
    scorer.encoder = lambda **kwargs: SimpleNamespace(pooler_output=kwargs["count"])
    scorer.head = lambda n: n
    scorer.torch = SimpleNamespace(inference_mode=nullcontext, softmax=lambda n, **kw: Probabilities(n))
    assert scorer._pair_scores([("context", "long hypothesis")]) == [0.7]
    assert [call["truncation"] for call in calls] == ["only_first", True]
    assert all(call["max_length"] == 512 and call["padding"] == "max_length" for call in calls)
