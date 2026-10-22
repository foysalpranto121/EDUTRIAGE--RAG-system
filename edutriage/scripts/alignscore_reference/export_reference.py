"""Score the fixed parity cases with the official AlignScore code (run inside the upstream environment).

This runs the unmodified upstream package, ``AlignScore(...).score(...)`` with
``evaluation_mode="nli_sp"``, on CPU, and writes the evaluator-reference
export that ``manage.py validate_evaluator`` compares against the local adapter.

Execution notes recorded in the export:

* Lightning loads a weights-only copy of the official checkpoint
  (slim_checkpoint.py: state dict, hyper-parameters and Lightning version;
  the 4.9 GB official file also holds optimizer state) through
  ``torch.load(mmap=True)``: with two RoBERTa-large copies built while the
  checkpoint is mapped, the official file exceeds this laptop's memory. The
  export refuses to run unless every loaded tensor has the digest the copy's
  sidecar recorded from the official file, and it records the official
  file's SHA-256 as the checkpoint identity.
* Upstream builds the network from pretrained RoBERTa weights and then loads
  the checkpoint's state dict over them, so the hub weights are only an
  initialisation. The tokenizer and config come from a hub snapshot whose
  files are verified to be byte-identical to the local base-model directory.
* Sentence splitting uses the pinned local NLTK ``punkt_tab`` parameters.

Python 3.9 syntax: this file runs in the upstream environment, not the backend's.
"""

import argparse
import hashlib
import json
import os
import platform
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

TOKENIZER_FILES = ("config.json", "merges.txt", "vocab.json", "tokenizer.json", "tokenizer_config.json")
PACKAGES = (
    "torch",
    "transformers",
    "tokenizers",
    "pytorch_lightning",
    "nltk",
    "spacy",
    "numpy",
    "safetensors",
)


def file_sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def directory_fingerprint(path):
    """Same digest as edutriage_core.retrieval.semantic.checkpoint_fingerprint."""
    root = Path(path).resolve()
    files = sorted(item for item in root.rglob("*") if item.is_file())
    if not files:
        raise SystemExit(f"{root} is empty")
    digest = hashlib.sha256()
    for item in files:
        digest.update(item.relative_to(root).as_posix().encode("utf-8"))
        digest.update(b"\0")
        with item.open("rb") as stream:
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(block)
        digest.update(b"\0")
    return digest.hexdigest()


def git(repository, *args):
    return subprocess.run(
        ["git", "-C", str(repository), *args], check=True, capture_output=True, text=True
    ).stdout.strip()


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--upstream", type=Path, required=True, help="The cloned yuh-zha/AlignScore repository."
    )
    parser.add_argument("--cases", type=Path, required=True)
    parser.add_argument("--checkpoint", type=Path, required=True, help="The official AlignScore-large.ckpt")
    parser.add_argument(
        "--weights-only", type=Path, required=True, help="slim_checkpoint.py's copy (with its .json sidecar)."
    )
    parser.add_argument("--base-model", type=Path, required=True, help="The local roberta-large directory.")
    parser.add_argument(
        "--hub-snapshot", type=Path, required=True, help="Hub roberta-large snapshot passed to upstream."
    )
    parser.add_argument("--nltk-data", type=Path, required=True, help="The pinned local nltk_data directory.")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--batch-size", type=int, default=1)
    options = parser.parse_args()

    if options.output.exists():
        raise SystemExit(f"{options.output} exists; reference exports are never overwritten")
    # NLTK reads its search path at import time.
    os.environ["NLTK_DATA"] = str(options.nltk_data.resolve())
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"

    for name in TOKENIZER_FILES:
        local, hub = options.base_model / name, options.hub_snapshot / name
        if file_sha256(local) != file_sha256(hub):
            raise SystemExit(f"{name} differs between {options.base_model} and the hub snapshot")
    if "roberta" not in str(options.hub_snapshot):
        raise SystemExit("Upstream selects RoBERTa by the substring 'roberta' in the model path")
    if git(options.upstream, "status", "--porcelain"):
        raise SystemExit("The upstream checkout has local modifications")

    import nltk
    import torch

    punkt = Path(nltk.data.find("tokenizers/punkt_tab/english").path).resolve()
    if not str(punkt).startswith(str(options.nltk_data.resolve())):
        raise SystemExit(f"NLTK resolved punkt_tab outside the pinned directory: {punkt}")

    sys.path.insert(0, str((options.upstream / "src").resolve()))
    import pytorch_lightning.core.saving as saving
    from alignscore import AlignScore

    sys.path.insert(0, str(Path(__file__).resolve().parent))  # this folder's slim_checkpoint (run with -I)
    from slim_checkpoint import state_dict_sha256

    sidecar = json.loads(options.weights_only.with_suffix(".json").read_text(encoding="utf-8"))
    official_sha256 = file_sha256(options.checkpoint)
    if sidecar["source_sha256"] != official_sha256:
        raise SystemExit("The weights-only copy was not made from this official checkpoint")
    if file_sha256(options.weights_only) != sidecar["weights_only_sha256"]:
        raise SystemExit("The weights-only copy changed after it was written")
    loads = []

    def mmap_load(path_or_url, map_location=None):
        loads.append(str(path_or_url))
        checkpoint = torch.load(str(path_or_url), map_location=map_location, mmap=True)
        if state_dict_sha256(checkpoint["state_dict"]) != sidecar["state_dict_sha256"]:
            raise SystemExit("Loaded tensors differ from the official checkpoint's tensors")
        return checkpoint

    saving.pl_load = mmap_load

    cases = json.loads(options.cases.read_text(encoding="utf-8"))["cases"]
    scorer = AlignScore(
        model=str(options.hub_snapshot),
        batch_size=options.batch_size,
        device="cpu",
        ckpt_path=str(options.weights_only),
        evaluation_mode="nli_sp",
        verbose=False,
    )
    if loads != [str(options.weights_only)]:
        raise SystemExit(f"Expected one memory-mapped checkpoint load, saw {loads}")
    scores = scorer.score(
        contexts=[case["context"] for case in cases], claims=[case["claim"] for case in cases]
    )

    source_files = sorted((options.upstream / "src" / "alignscore").glob("*.py"))
    source_digest = hashlib.sha256()
    for path in source_files:
        source_digest.update(path.name.encode("utf-8") + b"\0" + path.read_bytes() + b"\0")
    from importlib.metadata import version

    export = {
        "schema_version": 1,
        "kind": "alignscore_official_reference_export",
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "reference_execution": {
            "kind": "upstream_model_inference",
            "implementation": "yuh-zha/AlignScore",
            "entrypoint": "AlignScore.score",
            "evaluation_mode": "nli_sp",
            "source_url": "https://github.com/yuh-zha/AlignScore",
            "source_revision": git(options.upstream, "rev-parse", "HEAD"),
            "source_code_sha256": source_digest.hexdigest(),
            "source_files_sha256": {path.name: file_sha256(path) for path in source_files},
            "checkpoint_sha256": official_sha256,
            "checkpoint_as_loaded": {
                "weights_only_sha256": sidecar["weights_only_sha256"],
                "state_dict_sha256": sidecar["state_dict_sha256"],
                "state_dict_tensors": sidecar["state_dict_tensors"],
                "dropped_keys": sidecar["dropped_keys"],
                "verified": "every loaded tensor matched the official checkpoint's digest",
            },
            "base_model_sha256": directory_fingerprint(options.base_model),
            "base_model_files_verified_identical": list(TOKENIZER_FILES),
            "pretrained_initialisation": {
                "hub_snapshot": options.hub_snapshot.name,
                "model_safetensors_sha256": file_sha256(options.hub_snapshot / "model.safetensors"),
                "note": "Initial RoBERTa weights; upstream loads the checkpoint state dict over them.",
            },
            "sentence_tokenizer_sha256": directory_fingerprint(punkt),
            "checkpoint_loading": "weights-only copy via torch.load(mmap=True) in place of Lightning's read",
            "package_versions": {name: version(name) for name in PACKAGES},
            "runtime": {
                "python": platform.python_version(),
                "platform": platform.platform(),
                "device": "cpu",
                "torch_threads": torch.get_num_threads(),
                "batch_size": options.batch_size,
            },
        },
        "cases": [{**case, "reference_score": float(score)} for case, score in zip(cases, scores)],
    }
    options.output.parent.mkdir(parents=True, exist_ok=True)
    with options.output.open("x", encoding="utf-8") as handle:
        json.dump(export, handle, indent=2, ensure_ascii=False)
        handle.write("\n")
    for case, score in zip(cases, scores):
        print(f"{score:.6f}  {case['id']}")
    print(options.output)


if __name__ == "__main__":
    main()
