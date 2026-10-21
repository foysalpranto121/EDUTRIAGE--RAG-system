"""Deterministic, grouped data splits and byte-verifiable release manifests.

Input records must retain their original source identifier and an evidence group
(normally a textbook or lesson). Group hashes, rather than individual question
hashes, determine splits. This prevents questions sharing evidence from leaking
between training, model selection, calibration and final evaluation.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import math
import re
import unicodedata
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

SPLITS = ("train", "dev", "calibration", "test")
DEFAULT_RATIOS = {"train": 0.6, "dev": 0.1, "calibration": 0.15, "test": 0.15}


def canonical_bytes(value: Any) -> bytes:
    return (
        json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False) + "\n"
    ).encode("utf-8")


def sha256(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def question_key(question: str) -> str:
    """Ignore Unicode presentation, case, punctuation and whitespace differences."""
    return " ".join(re.findall(r"[^\W_]+", unicodedata.normalize("NFKC", question).casefold()))


def parse_source(data: bytes, filename: str) -> list[dict]:
    """Read UTF-8 JSONL/CSV without discarding source metadata."""
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValueError("Research input must be UTF-8; convert the original file explicitly.") from exc
    records = []
    if Path(filename).suffix.lower() == ".csv":
        rows = csv.DictReader(io.StringIO(text))
    elif Path(filename).suffix.lower() in {".jsonl", ".ndjson"}:
        try:
            rows = [json.loads(line) for line in text.splitlines() if line.strip()]
        except json.JSONDecodeError as exc:
            raise ValueError(f"Invalid JSONL: {exc}") from exc
    else:
        raise ValueError("Research input must be .jsonl, .ndjson or .csv.")
    for index, raw in enumerate(rows, 1):
        if not isinstance(raw, dict):
            raise ValueError(f"Record {index} is not an object.")
        row = dict(raw)
        for field in ("options", "metadata"):
            if isinstance(row.get(field), str) and row[field].strip():
                try:
                    row[field] = json.loads(row[field])
                except json.JSONDecodeError as exc:
                    raise ValueError(f"Record {index}: {field} must contain valid JSON.") from exc
        records.append(row)
    return records


def _bool(value: Any, *, default: bool) -> bool:
    if value is None or value == "":
        return default
    if isinstance(value, bool):
        return value
    if str(value).strip().casefold() in {"true", "1", "yes"}:
        return True
    if str(value).strip().casefold() in {"false", "0", "no"}:
        return False
    raise ValueError(f"Invalid boolean: {value!r}.")


def _normalise(raw: Mapping, source: str) -> dict:
    record = dict(raw)
    item_source = str(raw.get("source") or source).strip()
    external_id = str(raw.get("external_id") or raw.get("id") or "").strip()
    question = str(raw.get("question") or "").strip()
    group = str(raw.get("group_id") or raw.get("textbook_id") or raw.get("lesson_group") or "").strip()
    if not external_id or len(external_id) > 200:
        raise ValueError("Every record requires an original external_id of 1–200 characters.")
    if not question_key(question):
        raise ValueError(f"Record {external_id}: question is empty.")
    if not group:
        raise ValueError(f"Record {external_id}: group_id (textbook/lesson evidence group) is required.")
    if raw.get("slice") not in {"S1", "S2", "S3", "S4", "S5"}:
        raise ValueError(f"Record {external_id}: slice must be S1, S2, S3, S4 or S5.")
    split = str(raw.get("split") or "").strip()
    if split and split not in SPLITS:
        raise ValueError(f"Record {external_id}: unknown split {split!r}.")
    if not isinstance(raw.get("metadata", {}), dict):
        raise ValueError(f"Record {external_id}: metadata must be an object.")
    options = raw.get("options") or []
    if not isinstance(options, list) or any(not isinstance(option, str) for option in options):
        raise ValueError(f"Record {external_id}: options must be a JSON array of strings.")
    record.update(
        external_id=external_id,
        question=question,
        source=item_source,
        group_id=group,
        group_key=f"{item_source}:{group}",
        split=split,
        options=options,
        is_answerable=_bool(raw.get("is_answerable"), default=True),
        has_false_premise=_bool(raw.get("has_false_premise"), default=False),
    )
    if record["has_false_premise"] and not str(record.get("false_premise_statement") or "").strip():
        raise ValueError(f"Record {external_id}: a false premise requires its explicit statement.")
    if record["is_answerable"] and not (record.get("gold_answer") or record.get("gold_option")):
        raise ValueError(f"Record {external_id}: an answerable question requires a gold answer or option.")
    return record


@dataclass(frozen=True)
class FrozenRelease:
    records: tuple[dict, ...]
    manifest: dict

    def split_bytes(self, split: str) -> bytes:
        return b"".join(canonical_bytes(record) for record in self.records if record["split"] == split)

    def write(self, directory: str | Path) -> Path:
        """Write a new release once. Never replace an existing release directory."""
        path = Path(directory)
        path.mkdir(parents=True, exist_ok=False)
        for split in SPLITS:
            with (path / f"{split}.jsonl").open("xb") as handle:
                handle.write(self.split_bytes(split))
        manifest_path = path / "manifest.json"
        with manifest_path.open("xb") as handle:
            handle.write(canonical_bytes(self.manifest))
        return manifest_path


def freeze_release(
    rows: Sequence[Mapping],
    *,
    name: str,
    source: str,
    source_revision: str,
    license_note: str,
    source_sha256: str,
    seed: int = 42,
    ratios: Mapping[str, float] | None = None,
) -> FrozenRelease:
    """Freeze records with source provenance and consistent group-wise splits.

    Explicit official splits are retained. A group with any explicit split
    inherits that split for every row. Conflicting group assignments or repeated
    normalised questions are errors, including duplicates across two sources.
    """
    if not all(str(value).strip() for value in (name, source, source_revision, license_note)):
        raise ValueError("Release name, source revision and license attribution are required.")
    if not re.fullmatch(r"[0-9a-f]{64}", source_sha256):
        raise ValueError("source_sha256 must identify the exact original input bytes.")
    ratio_map = dict(DEFAULT_RATIOS if ratios is None else ratios)
    if (
        set(ratio_map) != set(SPLITS)
        or any(not math.isfinite(value) or value < 0 for value in ratio_map.values())
        or not math.isclose(sum(ratio_map.values()), 1.0, abs_tol=1e-9)
    ):
        raise ValueError(
            "Split ratios must be finite, nonnegative train/dev/calibration/test values summing to 1."
        )
    records = [_normalise(row, source) for row in rows]
    if not records:
        raise ValueError("The release contains no questions.")
    ids: set[str] = set()
    questions: set[str] = set()
    group_splits: dict[str, str] = {}
    for record in records:
        record_id = f"{record['source']}:{record['external_id']}"
        if record_id in ids:
            raise ValueError(f"Duplicate original external_id {record['external_id']!r}.")
        key = question_key(record["question"])
        if key in questions:
            raise ValueError(f"Duplicate normalised question: {record['external_id']}.")
        ids.add(record_id)
        questions.add(key)
        if record["source"] != source and not (record.get("source_revision") and record.get("license_note")):
            raise ValueError("Mixed-source rows require their own source_revision and license_note.")
        record["source_revision"] = record.get("source_revision") or source_revision
        record["license_note"] = record.get("license_note") or license_note
        group, split = record["group_key"], record["split"]
        if split:
            if group in group_splits and group_splits[group] != split:
                raise ValueError(f"Evidence group {group!r} leaks across splits.")
            group_splits[group] = split
    for record in records:
        group = record["group_key"]
        if group not in group_splits:
            value = int(sha256(canonical_bytes([seed, group])), 16) / (1 << 256)
            cumulative = 0.0
            for split in SPLITS:
                cumulative += ratio_map[split]
                if value < cumulative:
                    group_splits[group] = split
                    break
            else:  # Floating point accumulation at 1.0.
                group_splits[group] = "test"
        record["split"] = group_splits[group]
    calibration_roles = {}
    for record in records:
        role = (record.get("metadata") or {}).get("calibration_role", "")
        if role and (record["split"] != "calibration" or role not in {"platt_fit", "gate_calibration"}):
            raise ValueError("calibration_role must be platt_fit/gate_calibration on calibration rows only")
        if record["split"] == "calibration":
            group = record["group_key"]
            if group in calibration_roles and calibration_roles[group] != role:
                raise ValueError("One source group cannot cross Platt-fit and CRC calibration roles")
            calibration_roles[group] = role
    records.sort(key=lambda record: (record["split"], record["source"], record["external_id"]))
    split_files = {}
    for split in SPLITS:
        selected = [record for record in records if record["split"] == split]
        split_files[split] = {
            "file": f"{split}.jsonl",
            "count": len(selected),
            "sha256": sha256(b"".join(canonical_bytes(record) for record in selected)),
        }
    manifest = {
        "schema_version": 1,
        "release_name": name,
        "source": source,
        "source_revision": source_revision,
        "license_note": license_note,
        "source_sha256": source_sha256,
        "sources": [
            {"source": name, "revision": revision, "license_note": license_text}
            for name, revision, license_text in sorted(
                {(row["source"], row["source_revision"], row["license_note"]) for row in records}
            )
        ],
        "seed": seed,
        "split_method": "sha256_group_v1_with_preserved_explicit_splits",
        "ratios": {split: ratio_map[split] for split in SPLITS},
        "record_count": len(records),
        "group_count": len(group_splits),
        "calibration_role_group_counts": dict(
            sorted(Counter(role or "unassigned" for role in calibration_roles.values()).items())
        ),
        "slice_counts": dict(sorted(Counter(record["slice"] for record in records).items())),
        "splits": split_files,
    }
    manifest["manifest_sha256"] = sha256(canonical_bytes(manifest))
    return FrozenRelease(tuple(records), manifest)


def verify_release(directory: str | Path) -> dict:
    """Verify both the manifest identity and every split's exact bytes."""
    path = Path(directory)
    manifest = json.loads((path / "manifest.json").read_text(encoding="utf-8"))
    claimed = manifest.get("manifest_sha256")
    body = {key: value for key, value in manifest.items() if key != "manifest_sha256"}
    if claimed != sha256(canonical_bytes(body)):
        raise ValueError("Release manifest SHA-256 does not match its content.")
    if set(manifest.get("splits", {})) != set(SPLITS):
        raise ValueError("Release manifest must describe all four splits.")
    all_rows = []
    for split in SPLITS:
        info = manifest["splits"][split]
        if info["file"] != f"{split}.jsonl":
            raise ValueError("Unexpected split filename in release manifest.")
        raw = (path / info["file"]).read_bytes()
        if sha256(raw) != info["sha256"]:
            raise ValueError(f"Frozen {split} file no longer matches its release manifest.")
        rows = parse_source(raw, info["file"])
        if len(rows) != info["count"] or any(row.get("split") != split for row in rows):
            raise ValueError(f"Frozen {split} rows/count do not match the manifest.")
        all_rows.extend(rows)
    rebuilt = freeze_release(
        all_rows,
        name=manifest["release_name"],
        source=manifest["source"],
        source_revision=manifest["source_revision"],
        license_note=manifest["license_note"],
        source_sha256=manifest["source_sha256"],
        seed=manifest["seed"],
        ratios=manifest["ratios"],
    )
    if rebuilt.manifest != manifest:
        raise ValueError("Release metadata, counts, groups or row identities are inconsistent.")
    return manifest
