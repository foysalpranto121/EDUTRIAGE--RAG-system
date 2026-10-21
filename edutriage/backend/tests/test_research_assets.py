"""Acquisition uses tiny mocked bytes, never public model inference evidence."""

import hashlib
from io import BytesIO

import pytest
from edutriage_core.research import assets


class Response(BytesIO):
    status = 200

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()


def plan(tmp_path, content=b"weights", *, lfs=True):
    row = {"rfilename": "model.bin", "size": len(content)}
    if lfs:
        row["lfs"] = {"sha256": hashlib.sha256(content).hexdigest()}
    else:
        row["blobId"] = hashlib.sha1(f"blob {len(content)}\0".encode() + content).hexdigest()
    return {
        "output_directory": str(tmp_path),
        "repository": "official/model",
        "role": "fixture",
        "revision": "a" * 40,
        "files": [row],
    }


def test_zero_byte_partial_can_resume(tmp_path, monkeypatch):
    (tmp_path / "model.bin.partial").touch()
    monkeypatch.setattr(assets, "_open", lambda *a, **kw: Response(b"weights"))
    manifest = assets.acquire_asset(plan(tmp_path))
    assert manifest["files"][0]["sha256"] == hashlib.sha256(b"weights").hexdigest()
    assert (tmp_path / "model.bin").read_bytes() == b"weights"


def test_complete_partial_is_verified_without_impossible_range_request(tmp_path, monkeypatch):
    (tmp_path / "model.bin.partial").write_bytes(b"weights")

    def unexpected_network(*a, **kw):
        raise AssertionError("Complete partial must be verified locally")

    monkeypatch.setattr(assets, "_open", unexpected_network)
    assets.acquire_asset(plan(tmp_path))
    assert (tmp_path / "model.bin").read_bytes() == b"weights"


def test_oversized_partial_is_preserved(tmp_path, monkeypatch):
    (tmp_path / "model.bin.partial").write_bytes(b"weights-plus-bad-bytes")
    with pytest.raises(ValueError, match="Oversized partial"):
        assets.acquire_asset(plan(tmp_path))
    assert not (tmp_path / "model.bin").exists()


def test_corrupt_git_blob_is_preserved_not_accepted(tmp_path, monkeypatch):
    monkeypatch.setattr(assets, "_open", lambda *a, **kw: Response(b"tamper!"))
    with pytest.raises(ValueError, match="Git blob checksum"):
        assets.acquire_asset(plan(tmp_path, lfs=False))
    assert not (tmp_path / "asset-manifest.json").exists()
    assert (tmp_path / "model.bin.partial").read_bytes() == b"tamper!"


def test_resume_requires_partial_content_response(tmp_path, monkeypatch):
    (tmp_path / "model.bin.partial").write_bytes(b"wei")
    monkeypatch.setattr(assets, "_open", lambda *a, **kw: Response(b"weights"))
    with pytest.raises(ValueError, match="honor resume"):
        assets.acquire_asset(plan(tmp_path))
    assert (tmp_path / "model.bin.partial").read_bytes() == b"wei"


def test_existing_verified_file_cannot_silently_change(tmp_path, monkeypatch):
    monkeypatch.setattr(assets, "_open", lambda *a, **kw: Response(b"weights"))
    value = plan(tmp_path)
    assets.acquire_asset(value)
    (tmp_path / "model.bin").write_bytes(b"changed")
    with pytest.raises(ValueError, match="checksum changed"):
        assets.acquire_asset(value)


def test_model_plan_excludes_alternate_executable_formats():
    siblings = [
        {"rfilename": name}
        for name in [
            "config.json",
            "model.safetensors",
            "pytorch_model.bin",
            "model.py",
            "onnx/config.json",
        ]
    ]
    assert [r["rfilename"] for r in assets.select_files({"siblings": siblings}, "transformer")] == [
        "config.json",
        "model.safetensors",
    ]


def test_router_identity_stays_bound_to_generator_and_corpus():
    from pipeline_adapter.runtime import _router_identity

    original = {
        "system_key": "B7",
        "generator_sha256": "fixed",
        "corpus_content_sha256": "frozen",
        "algorithm_params": {"router_collection": True, "top_k": 5},
        "policy_sha256": None,
    }
    deployed = {**original, "policy_sha256": "unrelated", "algorithm_params": {"top_k": 5}}
    assert _router_identity(original) == _router_identity(deployed)
    assert _router_identity(original) != _router_identity({**deployed, "generator_sha256": "changed"})


def test_split_gguf_identity_requires_every_shard(tmp_path):
    from types import SimpleNamespace

    from edutriage_core.artifacts import artifact_identity, attest_local_server

    first = tmp_path / "judge-00001-of-00002.gguf"
    second = tmp_path / "judge-00002-of-00002.gguf"
    first.write_bytes(b"GGUF-first-part")
    assert artifact_identity(first)["available"] is False
    second.write_bytes(b"GGUF-second-part")
    before = artifact_identity(first)
    assert before["available"] and len(before["shards"]) == 2
    assert artifact_identity(second)["available"] is False
    assert attest_local_server(SimpleNamespace(props=lambda: {"model_path": str(first)}), first)[
        "bound_to_artifact"
    ]
    second.write_bytes(b"GGUF-changed-second-part")
    assert artifact_identity(first)["sha256"] != before["sha256"]
