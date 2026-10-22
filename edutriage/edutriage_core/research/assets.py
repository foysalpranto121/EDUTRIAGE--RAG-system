"""Pinned, resumable Hugging Face asset acquisition; no remote Python execution."""

from __future__ import annotations

import hashlib
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

CATALOG = {
    "embedding": ("BAAI/bge-small-en-v1.5", "models/embedding", "transformer"),
    "reranker": ("cross-encoder/ms-marco-MiniLM-L-6-v2", "models/reranker", "transformer"),
    "nli": ("MoritzLaurer/DeBERTa-v3-base-mnli-fever-anli", "models/nli", "transformer"),
    "claim_support": ("lytang/MiniCheck-RoBERTa-Large", "models/claim_support", "transformer"),
    "evaluation_nli": ("cross-encoder/nli-deberta-v3-small", "evaluation/nli", "transformer"),
    "alignscore_base": ("FacebookAI/roberta-large", "evaluation/roberta-large", "tokenizer_only"),
    "alignscore": ("yzha/AlignScore", "evaluation/alignscore", "AlignScore-large.ckpt"),
    "generator": (
        "Qwen/Qwen2.5-3B-Instruct-GGUF",
        "models/qwen-generator",
        "qwen2.5-3b-instruct-q4_k_m.gguf",
    ),
    "offline_judge": (
        "Qwen/Qwen2.5-7B-Instruct-GGUF",
        "evaluation/judge",
        "qwen2.5-7b-instruct-q4_k_m-0000*-of-00002.gguf",
    ),
    # Proposal §7.2 generator studies; each runs as its own experiment with its own server.
    "generator_scale_1_5b": (
        "Qwen/Qwen2.5-1.5B-Instruct-GGUF",
        "models/qwen2.5-1.5b-generator",
        "qwen2.5-1.5b-instruct-q4_k_m.gguf",
    ),
    # Qwen publishes no Qwen3-4B-Instruct GGUF; serve this hybrid model non-thinking
    # (llama-server --reasoning-budget 0) to match the proposal's non-thinking variant.
    "generator_scale_4b": ("Qwen/Qwen3-4B-GGUF", "models/qwen3-4b-generator", "Qwen3-4B-Q4_K_M.gguf"),
    "generator_second_family": (
        "bartowski/Llama-3.2-3B-Instruct-GGUF",
        "models/llama-3.2-3b-generator",
        "Llama-3.2-3B-Instruct-Q4_K_M.gguf",
    ),
}


def _open(url, headers=None):
    for attempt in range(3):
        try:
            return urllib.request.urlopen(
                urllib.request.Request(
                    url, headers={"User-Agent": "EduTriage-research-assets/1", **(headers or {})}
                ),
                timeout=90,
            )
        except urllib.error.HTTPError as exc:
            if exc.code not in {408, 429, 500, 502, 503, 504} or attempt == 2:
                raise
        except OSError:
            if attempt == 2:
                raise
        time.sleep(2**attempt)


def select_files(metadata: dict, kind: str) -> list[dict]:
    from fnmatch import fnmatch

    siblings = metadata.get("siblings", [])
    has_safe = any(row["rfilename"] == "model.safetensors" for row in siblings)
    selected = []
    for row in siblings:
        filename = row["rfilename"]
        if filename.startswith(("onnx/", "openvino/", ".")):
            continue
        small = filename.endswith((".json", ".txt", ".model")) or filename in {"README.md", "LICENSE"}
        weights = filename == ("model.safetensors" if has_safe else "pytorch_model.bin")
        keep = (
            (small or weights)
            if kind == "transformer"
            else small
            if kind == "tokenizer_only"
            else fnmatch(filename, kind) or filename in {"README.md", "LICENSE"}
        )
        if keep:
            selected.append(row)
    if not selected or (
        kind not in {"transformer", "tokenizer_only"}
        and not any(fnmatch(r["rfilename"], kind) for r in selected)
    ):
        raise ValueError("The expected model files are not present in the pinned repository")
    return selected


def plan_asset(role: str, data_dir: Path) -> dict:
    repo, relative, kind = CATALOG[role]
    output = Path(data_dir) / relative
    plan_path = output / "asset-plan.json"
    if plan_path.is_file():
        return json.loads(plan_path.read_text(encoding="utf-8"))
    with _open("https://huggingface.co/api/models/" + repo + "?blobs=true") as response:
        metadata = json.load(response)
    revision = metadata.get("sha", "")
    if not re.fullmatch(r"[0-9a-f]{40}", revision) or metadata.get("gated"):
        raise ValueError("Assets require a public, ungated model with an immutable commit identity")
    files = select_files(metadata, kind)
    plan = {
        "schema_version": 1,
        "role": role,
        "repository": repo,
        "revision": revision,
        "license": (metadata.get("cardData") or {}).get("license"),
        "license_name": (metadata.get("cardData") or {}).get("license_name"),
        "output_directory": str(output.resolve()),
        "files": files,
        "bytes": sum(row.get("size", (row.get("lfs") or {}).get("size", 0)) for row in files),
    }
    output.mkdir(parents=True, exist_ok=True)
    with plan_path.open("x", encoding="utf-8") as handle:
        json.dump(plan, handle, indent=2, sort_keys=True)
    return plan


def _hash(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _verify_blob(path: Path, row: dict) -> None:
    """Verify small Git blobs as well as the SHA-256 checked LFS weights."""
    blob_id = row.get("blobId")
    if not row.get("lfs") and blob_id:
        digest = hashlib.sha1(f"blob {path.stat().st_size}\0".encode())
        with path.open("rb") as stream:
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(block)
        if digest.hexdigest() != blob_id:
            raise ValueError(f"Model Git blob checksum mismatch: {path}")


def acquire_asset(plan: dict, progress=None) -> dict:
    output = Path(plan["output_directory"])
    complete_path = output / "asset-manifest.json"
    existing = json.loads(complete_path.read_text(encoding="utf-8")) if complete_path.is_file() else None
    recorded = {row["file"]: row for row in (existing or {}).get("files", [])}
    verified = []
    for row in plan["files"]:
        relative = Path(row["rfilename"])
        if relative.is_absolute() or ".." in relative.parts:
            raise ValueError("Unsafe model repository path")
        target = output / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        expected_size = row.get("size", (row.get("lfs") or {}).get("size"))
        expected_sha = (row.get("lfs") or {}).get("sha256") or (recorded.get(relative.as_posix()) or {}).get(
            "sha256"
        )
        if target.exists():
            if expected_size is not None and target.stat().st_size != expected_size:
                raise ValueError(f"Existing asset has unexpected size; preserve it and inspect {target}")
            actual = _hash(target)
            if expected_sha and actual != expected_sha:
                raise ValueError(f"Existing asset checksum changed: {target}")
            _verify_blob(target, row)
        else:
            partial = target.with_name(target.name + ".partial")
            offset = partial.stat().st_size if partial.exists() else 0
            if expected_size is not None and offset > expected_size:
                raise ValueError("Oversized partial model download; bytes retained for inspection")
            headers = {"Range": f"bytes={offset}-"} if offset else {}
            url = (
                "https://huggingface.co/"
                + plan["repository"]
                + "/resolve/"
                + plan["revision"]
                + "/"
                + urllib.parse.quote(relative.as_posix())
            )
            if progress:
                progress(
                    f"Downloading {plan['role']}/{relative.as_posix()} "
                    f"({expected_size or '?'} bytes; resume={offset})"
                )
            if expected_size is None or offset != expected_size or not partial.exists():
                with _open(url, headers) as response:
                    if offset and response.status != 206:
                        raise ValueError("Download server did not honor resume; partial bytes retained")
                    with partial.open("ab" if partial.exists() else "xb") as handle:
                        while block := response.read(1024 * 1024):
                            handle.write(block)
            if expected_size is not None and partial.stat().st_size != expected_size:
                raise ValueError("Model download length mismatch; partial download retained for resume")
            actual = _hash(partial)
            if expected_sha and actual != expected_sha:
                raise ValueError("Model download SHA-256 mismatch; partial bytes retained for inspection")
            _verify_blob(partial, row)
            partial.rename(target)
        verified.append({"file": relative.as_posix(), "bytes": target.stat().st_size, "sha256": actual})
    result = {
        "schema_version": 1,
        "role": plan["role"],
        "repository": plan["repository"],
        "revision": plan["revision"],
        "license": plan.get("license"),
        "files": verified,
    }
    if not complete_path.exists():
        with complete_path.open("x", encoding="utf-8") as handle:
            json.dump(result, handle, indent=2, sort_keys=True)
    return result
