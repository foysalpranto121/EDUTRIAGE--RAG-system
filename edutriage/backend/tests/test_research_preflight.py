"""Preflight checks files and attestations, never executes a research model."""

import json
from io import StringIO
from types import SimpleNamespace

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from apps.research.management.commands.research_preflight import _directory_artifact, _policy_inventory


def write_files(root, names):
    for name in names:
        target = root / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("fixture", encoding="utf-8")


def test_plan_readme_partial_do_not_count_as_transformer_weights(tmp_path):
    write_files(tmp_path, ["asset-plan.json", "README.md", "model.safetensors.partial"])
    assert _directory_artifact(tmp_path, "transformer")["available"] is False
    write_files(tmp_path, ["config.json", "tokenizer.json"])
    assert _directory_artifact(tmp_path, "transformer")["available"] is False


def test_zero_length_weight_is_not_usable(tmp_path):
    write_files(tmp_path, ["config.json", "tokenizer.json"])
    (tmp_path / "model.safetensors").touch()
    assert _directory_artifact(tmp_path, "transformer")["available"] is False


def test_sharded_transformer_requires_every_indexed_shard(tmp_path):
    write_files(tmp_path, ["config.json", "tokenizer.json", "part-one.safetensors"])
    (tmp_path / "model.safetensors.index.json").write_text(
        json.dumps({"weight_map": {"a": "part-one.safetensors", "b": "part-two.safetensors"}}),
        encoding="utf-8",
    )
    assert _directory_artifact(tmp_path, "transformer")["available"] is False
    write_files(tmp_path, ["part-two.safetensors"])
    result = _directory_artifact(tmp_path, "transformer")
    assert result["available"] is True and len(result["sha256"]) == 64
    assert result["check"] == "structure_and_content_hash_only"


def test_alignscore_base_needs_tokenizer_but_no_duplicate_encoder_weights(tmp_path):
    write_files(tmp_path, ["config.json", "vocab.json", "merges.txt"])
    assert _directory_artifact(tmp_path, "tokenizer_only")["available"] is True
    assert _directory_artifact(tmp_path, "transformer")["available"] is False


def test_spacy_plan_is_not_a_pipeline(tmp_path):
    write_files(tmp_path, ["config.cfg", "meta.json"])
    assert _directory_artifact(tmp_path, "spacy")["available"] is False
    write_files(tmp_path, ["tokenizer", "vocab/strings.json"])
    assert _directory_artifact(tmp_path, "spacy")["available"] is True


def test_punkt_checks_local_english_parameter_files(tmp_path):
    root = tmp_path / "tokenizers" / "punkt_tab" / "english"
    write_files(root, ["abbrev_types.txt", "collocations.tab", "sent_starters.txt"])
    assert _directory_artifact(tmp_path, "punkt")["available"] is False
    write_files(root, ["ortho_context.tab"])
    assert _directory_artifact(tmp_path, "punkt")["available"] is True


def test_zero_length_english_punkt_parameter_is_incomplete(tmp_path):
    root = tmp_path / "tokenizers" / "punkt_tab" / "english"
    write_files(root, ["abbrev_types.txt", "collocations.tab", "sent_starters.txt"])
    (root / "ortho_context.tab").touch()
    assert _directory_artifact(tmp_path, "punkt")["available"] is False


def test_registered_policy_is_not_validated_from_cv_flag_alone(tmp_path):
    path = tmp_path / "generic.json"
    path.write_text(json.dumps({"model_type": "rules", "variant": "generic"}), encoding="utf-8")
    result = _policy_inventory(SimpleNamespace(pk=12, file_path=str(path)), "generic")
    assert result["available"] is False
    assert "attestation missing" in result["reason"]


@pytest.fixture
def inventory_settings(settings, tmp_path):
    for name in (
        "GENERATOR_MODEL_PATH",
        "EMBEDDING_MODEL_PATH",
        "RERANKER_MODEL_PATH",
        "VERIFIER_MODEL_DIR",
        "SCOPE_NLP_MODEL_PATH",
        "EVALUATION_NLI_MODEL_DIR",
        "EVALUATION_ALIGN_CHECKPOINT",
        "EVALUATION_ALIGN_BASE_MODEL",
        "RELIABILITY_CALIBRATOR_PATH",
        "GENERIC_RELIABILITY_CALIBRATOR_PATH",
        "ADAPTIVE_ROUTER_PATH",
        "EVALUATION_ALIGN_VALIDATION_PATH",
        "EVALUATION_SENTENCE_TOKENIZER_PATH",
        "CLAIM_SUPPORT_SENTENCE_TOKENIZER_PATH",
        "EVALUATION_JUDGE_MODEL_PATH",
    ):
        setattr(settings, name, tmp_path / name.lower())
    return settings


@pytest.mark.django_db
def test_inventory_names_separate_generic_and_router_prerequisites(inventory_settings):
    output = StringIO()
    call_command("research_preflight", stdout=output)
    result = json.loads(output.getvalue())
    assert result["research_ready"] is False
    assert result["execution_status"] == "not_executed_by_preflight"
    assert "missing_artifact:adaptive_router" in result["reasons"]
    assert "missing_artifact:generic_reliability" in result["reasons"]
    assert "missing_artifact:alignscore_validation" in result["reasons"]
    assert "trained_triage_not_registered:full" in result["reasons"]
    assert "trained_triage_not_registered:generic" in result["reasons"]
    assert not result["prerequisites_present"]


@pytest.mark.django_db
def test_strict_inventory_fails_on_missing_files_and_wrong_minicheck_format(inventory_settings):
    inventory_settings.CLAIM_SUPPORT_INPUT_FORMAT = "pair"
    output = StringIO()
    with pytest.raises(CommandError, match="incomplete"):
        call_command("research_preflight", strict=True, stdout=output)
    result = json.loads(output.getvalue())
    assert "native_minicheck_format_or_supported_class_not_selected" in result["reasons"]
