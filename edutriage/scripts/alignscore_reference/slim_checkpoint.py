"""Write a weights-only copy of the official AlignScore checkpoint for the upstream reference run.

The official AlignScore-large.ckpt (4.9 GB) also holds optimizer and training-loop
state that inference never reads. Upstream's loader builds two RoBERTa-large
copies while the checkpoint is mapped, which exceeds this laptop's memory. The
copy keeps exactly what Lightning's ``load_from_checkpoint`` uses (state dict,
hyper-parameters, Lightning version) and a sidecar records a digest of every
tensor of the *official* file; export_reference.py refuses to run unless the
tensors it loads have the same digest.

Python 3.9 syntax: this file runs in the upstream environment.
"""

import argparse
import hashlib
import json
from pathlib import Path

KEEP = ("state_dict", "hyper_parameters", "hparams_name", "pytorch-lightning_version")


def file_sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def state_dict_sha256(state):
    """Digest of every tensor: name, dtype, shape and bytes, in key order."""
    import torch

    digest = hashlib.sha256()
    for key in sorted(state):
        tensor = state[key]
        if not isinstance(tensor, torch.Tensor):
            raise SystemExit(f"{key} is not a tensor")
        digest.update(key.encode("utf-8") + b"\0")
        digest.update(f"{tensor.dtype}|{tuple(tensor.shape)}".encode() + b"\0")
        digest.update(tensor.detach().contiguous().cpu().numpy().tobytes())
    return digest.hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--checkpoint", type=Path, required=True, help="The official AlignScore-large.ckpt")
    parser.add_argument("--output", type=Path, required=True)
    options = parser.parse_args()
    if options.output.exists():
        raise SystemExit(f"{options.output} exists")

    import torch

    official = torch.load(str(options.checkpoint), map_location="cpu", mmap=True)
    kept = {key: official[key] for key in KEEP if key in official}
    digest = state_dict_sha256(kept["state_dict"])
    options.output.parent.mkdir(parents=True, exist_ok=True)
    torch.save(kept, str(options.output))
    sidecar = {
        "kind": "alignscore_weights_only_checkpoint",
        "source_file": options.checkpoint.name,
        "source_sha256": file_sha256(options.checkpoint),
        "source_bytes": options.checkpoint.stat().st_size,
        "kept_keys": sorted(kept),
        "dropped_keys": sorted(set(official) - set(kept)),
        "state_dict_tensors": len(kept["state_dict"]),
        "state_dict_sha256": digest,
        "weights_only_sha256": file_sha256(options.output),
    }
    sidecar_path = options.output.with_suffix(".json")
    sidecar_path.write_text(json.dumps(sidecar, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(sidecar, indent=2))


if __name__ == "__main__":
    main()
