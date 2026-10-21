"""Content identities for frozen research artifacts; never load executable pickles."""

from __future__ import annotations

import hashlib
import re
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
    split = re.fullmatch(r"(.+)-(\d{5})-of-(\d{5})\.gguf", target.name)
    if split and int(split[3]) > 1:
        count = int(split[3])
        if int(split[2]) != 1 or count > 1024:
            return {
                "path": str(target),
                "available": False,
                "sha256": None,
                "reason": "split_gguf_requires_first_shard_and_at_most_1024_parts",
            }
        digest, shards = hashlib.sha256(b"edutriage-split-gguf-v1\0"), []
        for index in range(1, count + 1):
            part = target.with_name(f"{split[1]}-{index:05d}-of-{count:05d}.gguf")
            if not part.is_file() or part.stat().st_size == 0:
                return {
                    "path": str(target),
                    "available": False,
                    "sha256": None,
                    "reason": "split_gguf_shard_missing_or_empty",
                    "missing": str(part),
                }
            stat = part.stat()
            part_hash = _digest(str(part), stat.st_size, stat.st_mtime_ns)
            digest.update(index.to_bytes(4, "big") + bytes.fromhex(part_hash))
            shards.append({"file": part.name, "sha256": part_hash, "size_bytes": stat.st_size})
        return {
            "path": str(target),
            "available": True,
            "sha256": digest.hexdigest(),
            "identity_method": "ordered_all_gguf_shards_v1",
            "shards": shards,
            "size_bytes": sum(part["size_bytes"] for part in shards),
        }
    stat = target.stat()
    return {
        "path": str(target),
        "available": True,
        "size_bytes": stat.st_size,
        "sha256": _digest(str(target), stat.st_size, stat.st_mtime_ns),
    }


@lru_cache(maxsize=32)
def _directory_digest(root: str, signature: tuple) -> str:
    digest = hashlib.sha256()
    for relative, size, modified in signature:
        digest.update(relative.encode("utf-8") + b"\0")
        digest.update(_digest(str(Path(root) / relative), size, modified).encode("ascii"))
    return digest.hexdigest()


def directory_identity(path: str | Path) -> dict:
    root = Path(path).resolve()
    signature = (
        tuple(
            (file.relative_to(root).as_posix(), file.stat().st_size, file.stat().st_mtime_ns)
            for file in sorted(root.rglob("*"))
            if file.is_file() and not file.name.endswith(".partial")
        )
        if root.is_dir()
        else ()
    )
    return {
        "available": bool(signature),
        "path": str(root),
        "sha256": _directory_digest(str(root), signature) if signature else None,
    }


def pipeline_source_identity() -> str:
    """Bind calibration to saved core Python sources, never mutable bytecode."""
    root = Path(__file__).resolve().parent
    signature = tuple(
        (file.relative_to(root).as_posix(), file.stat().st_size, file.stat().st_mtime_ns)
        for file in sorted(root.rglob("*.py"))
        if not {"testing", "mock", "__pycache__"} & set(file.relative_to(root).parts)
    )
    return _directory_digest(str(root), signature)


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
