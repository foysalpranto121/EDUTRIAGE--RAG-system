"""Content identities for frozen research artifacts; never load executable pickles."""

from __future__ import annotations

import hashlib
from functools import lru_cache
from pathlib import Path


@lru_cache(maxsize=128)
def _digest(path: str, size: int, modified: int) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def artifact_identity(path: str | Path) -> dict:
    """Hash the artifact bytes, caching only while its size/mtime stay unchanged."""
    target = Path(path).resolve()
    if not target.is_file():
        return {"path": str(target), "available": False, "sha256": None}
    stat = target.stat()
    return {
        "path": str(target),
        "available": True,
        "size_bytes": stat.st_size,
        "sha256": _digest(str(target), stat.st_size, stat.st_mtime_ns),
    }


class ResearchConfigurationError(ValueError):
    """A requested research run lacks a mandatory measured/validated component."""


def attest_local_server(client, expected_path) -> dict:
    """Bind llama-server's reported absolute GGUF path to the hashed artifact."""
    expected = artifact_identity(expected_path)
    props = client.props()
    reported_path = props.get("model_path")
    if not isinstance(reported_path, str) or not Path(reported_path).is_absolute():
        raise ResearchConfigurationError(
            "Start the local model server with an absolute GGUF path; /props must report it"
        )
    served = artifact_identity(reported_path)
    if not expected.get("sha256") or served.get("sha256") != expected["sha256"]:
        raise ResearchConfigurationError("The server's GGUF does not match the recorded model artifact")
    return {
        "bound_to_artifact": True,
        "model_path": reported_path,
        "sha256": served["sha256"],
        "build_info": props.get("build_info"),
    }
