"""Train and audit a compact action policy using counterfactual TRAIN labels.

Training rows contain ``signals``, a supervised ``action``, and a ``group``
identifying the source lesson (or another predeclared leakage unit). Every
cross-validation split keeps those groups intact. No synthetic or rule-derived
labels are produced by the trainer.
"""

from __future__ import annotations

import hashlib
import json
import math
import random
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from .policy import ACTIONS, schema_for_variant
from .signals import SIGNAL_NAMES

REPAIR_ACTIONS = tuple(action for action in ACTIONS if action not in {"accept", "defer"})


def select_counterfactual_label(
    *,
    draft_correct: bool,
    draft_harmful: bool,
    candidates: Sequence[Mapping[str, Any]],
    out_of_syllabus: bool = False,
    variant: str = "full",
) -> str:
    """Choose the cheapest independently judged successful repair (proposal §5.3).

    A good original draft is accepted. Otherwise every repair must have been
    attempted once; missing candidates are rejected rather than mislabeled as
    defer. Equal costs use the declared ACTIONS order as a deterministic tie.
    """
    if type(draft_correct) is not bool or type(draft_harmful) is not bool:
        raise ValueError("The draft needs explicit correctness and harmfulness labels.")
    if type(out_of_syllabus) is not bool:
        raise ValueError("The out-of-syllabus label must be boolean.")
    allowed_actions, _ = schema_for_variant(variant)
    repairs = tuple(action for action in allowed_actions if action not in {"accept", "defer"})
    if out_of_syllabus and variant == "full":
        return "defer"
    if draft_correct and not draft_harmful:
        return "accept"
    by_action: dict[str, Mapping[str, Any]] = {}
    for candidate in candidates:
        action = candidate.get("action")
        if action not in repairs or action in by_action:
            raise ValueError("Counterfactual repairs must have distinct, known actions.")
        if type(candidate.get("correct")) is not bool or type(candidate.get("harmful")) is not bool:
            raise ValueError("Each repair needs explicit correctness and harmfulness labels.")
        cost = float(candidate.get("cost", math.nan))
        if not math.isfinite(cost) or cost < 0:
            raise ValueError("Every counterfactual repair needs a finite nonnegative measured cost.")
        by_action[action] = candidate
    if set(by_action) != set(repairs):
        raise ValueError("Attempt every repair action once before assigning a counterfactual label.")
    successful = [
        action for action in repairs if by_action[action]["correct"] and not by_action[action]["harmful"]
    ]
    return (
        min(successful, key=lambda action: (float(by_action[action]["cost"]), ACTIONS.index(action)))
        if successful
        else "defer"
    )


def canonical_sha256(value: Any) -> str:
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
    ).hexdigest()


def feature_vector(features: Mapping[str, Any], *, variant: str = "full") -> list[float]:
    _, feature_names = schema_for_variant(variant)
    unknown = set(features) - set(feature_names)
    if unknown:
        raise ValueError(f"Unknown feature names: {', '.join(sorted(unknown))}.")
    vector = [float(features.get(name, 0.0)) for name in feature_names]
    if not all(math.isfinite(value) for value in vector):
        raise ValueError("All policy features must be finite numbers.")
    return vector


def grouped_folds(groups: Sequence[str], *, n_folds: int, seed: int) -> list[tuple[list[int], list[int]]]:
    """Deterministic, size-balanced group folds, with no leakage between sides."""
    if n_folds < 2:
        raise ValueError("At least two cross-validation folds are required.")
    grouped: dict[str, list[int]] = defaultdict(list)
    for index, group in enumerate(groups):
        if not isinstance(group, str) or not group.strip():
            raise ValueError("Every row requires a nonempty source group.")
        grouped[group].append(index)
    if len(grouped) < n_folds:
        raise ValueError(f"Need at least {n_folds} distinct source groups for group cross-validation.")
    names = sorted(grouped)
    random.Random(seed).shuffle(names)
    names.sort(key=lambda group: -len(grouped[group]))
    partitions: list[list[int]] = [[] for _ in range(n_folds)]
    for group in names:
        target = min(range(n_folds), key=lambda fold: (len(partitions[fold]), fold))
        partitions[target].extend(grouped[group])
    all_indices = set(range(len(groups)))
    return [(sorted(all_indices - set(test)), sorted(test)) for test in partitions]


def _fit_lightgbm(
    x: list[list[float]], y: list[int], n_classes: int, seed: int, rounds: int, *, feature_names=SIGNAL_NAMES
):
    try:
        import lightgbm as lgb
        import numpy as np
    except ImportError as exc:
        raise ValueError("Install the optional research dependencies to train a LightGBM policy.") from exc
    dataset = lgb.Dataset(np.asarray(x, dtype=float), label=y, feature_name=list(feature_names))
    return lgb.train(
        {
            "objective": "multiclass",
            "num_class": n_classes,
            "metric": "multi_logloss",
            "num_leaves": 15,
            "learning_rate": 0.05,
            "min_data_in_leaf": 5,
            "feature_pre_filter": False,
            "seed": seed,
            "data_random_seed": seed,
            "feature_fraction_seed": seed,
            "bagging_seed": seed,
            "deterministic": True,
            "force_col_wise": True,
            "num_threads": 1,
            "verbosity": -1,
        },
        dataset,
        num_boost_round=rounds,
    )


def _metrics(actual: list[int], predicted: list[int], n_classes: int) -> dict[str, Any]:
    matrix = [[0] * n_classes for _ in range(n_classes)]
    for target, pred in zip(actual, predicted, strict=True):
        matrix[target][pred] += 1
    f1s = []
    for cls in range(n_classes):
        tp = matrix[cls][cls]
        fp = sum(row[cls] for row in matrix) - tp
        fn = sum(matrix[cls]) - tp
        f1s.append(2 * tp / (2 * tp + fp + fn) if 2 * tp + fp + fn else 0.0)
    return {
        "accuracy": sum(a == b for a, b in zip(actual, predicted, strict=True)) / len(actual),
        "macro_f1": sum(f1s) / n_classes,
        "confusion_matrix": matrix,
    }


def train_policy(
    rows: Sequence[Mapping[str, Any]],
    *,
    split: str,
    seed: int = 42,
    n_folds: int = 5,
    rounds: int = 100,
    source: Mapping[str, Any] | None = None,
    label_method: str = "supervised_annotations",
    variant: str = "full",
) -> dict[str, Any]:
    """Fit group-validated LightGBM and return a self-checking JSON artifact."""
    if split != "train":
        raise ValueError("Triage training only accepts the train split.")
    allowed_actions, feature_names = schema_for_variant(variant)
    source = dict(source or {})
    if source.get("variant", variant) != variant:
        raise ValueError("The source supervision belongs to another triage variant.")
    source["variant"] = variant
    if not rows or rounds < 1:
        raise ValueError("Training needs labeled rows and at least one boosting round.")
    if label_method not in {"supervised_annotations", "counterfactual_all_repairs"}:
        raise ValueError("Unknown supervision method; rule-generated labels are not accepted.")
    normalized = []
    for row in rows:
        action = row.get("action")
        if action not in allowed_actions:
            raise ValueError("Every training row requires a known supervised action.")
        features = row.get("signals")
        if not isinstance(features, Mapping) or not features:
            raise ValueError("Every training row requires recorded draft signals.")
        group = row.get("group")
        if not isinstance(group, str) or not group.strip():
            raise ValueError("Every training row requires a source lesson/group identifier.")
        normalized.append(
            {"signals": feature_vector(features, variant=variant), "action": action, "group": group}
        )
    class_actions = tuple(
        action for action in allowed_actions if any(row["action"] == action for row in normalized)
    )
    if len(class_actions) < 2:
        raise ValueError("Training needs at least two distinct action classes.")
    x = [row["signals"] for row in normalized]
    y = [class_actions.index(row["action"]) for row in normalized]
    groups = [row["group"] for row in normalized]
    folds = grouped_folds(groups, n_folds=n_folds, seed=seed)
    predictions: list[int] = [-1] * len(rows)
    fold_results = []
    fit_kwargs = {"feature_names": feature_names} if variant == "generic" else {}
    for fold, (train, test) in enumerate(folds):
        if set(y[index] for index in train) != set(range(len(class_actions))):
            raise ValueError(
                "Each training fold must contain every action class; collect more source groups."
            )
        booster = _fit_lightgbm(
            [x[i] for i in train], [y[i] for i in train], len(class_actions), seed, rounds, **fit_kwargs
        )
        values = booster.predict([x[i] for i in test], num_threads=1)
        predicted = [max(range(len(class_actions)), key=lambda cls: float(value[cls])) for value in values]
        for index, pred in zip(test, predicted, strict=True):
            predictions[index] = pred
        train_groups = sorted({groups[index] for index in train})
        test_groups = sorted({groups[index] for index in test})
        fold_results.append(
            {
                "fold": fold,
                "n_train": len(train),
                "n_validation": len(test),
                "train_groups_sha256": canonical_sha256(train_groups),
                "validation_groups_sha256": canonical_sha256(test_groups),
                **_metrics([y[i] for i in test], predicted, len(class_actions)),
            }
        )
    fitted = _fit_lightgbm(x, y, len(class_actions), seed, rounds, **fit_kwargs)
    text = fitted.model_to_string()
    model_size_bytes = len(text.encode("utf-8"))
    if model_size_bytes >= 1_000_000:
        raise ValueError("The triage booster exceeds the 1 MB budget; reduce boosting rounds or tree size.")
    artifact = {
        "format_version": 1,
        "name": "trained_lightgbm",
        "model_type": "lightgbm_multiclass",
        "variant": variant,
        "actions": list(allowed_actions),
        "class_actions": list(class_actions),
        "feature_names": list(feature_names),
        "model_text": text,
        "model_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
        "training": {
            "split": split,
            "seed": seed,
            "rounds": rounds,
            "model_size_bytes": model_size_bytes,
            "n": len(rows),
            "n_groups": len(set(groups)),
            "groups": sorted(set(groups)),
            "rows_sha256": canonical_sha256(normalized),
            "label_counts": dict(Counter(row["action"] for row in normalized)),
            "label_method": label_method,
            "missing_actions": [action for action in allowed_actions if action not in class_actions],
            "source": source,
        },
        "cv_metrics": {
            "variant": variant,
            "scheme": "group_kfold_shuffled",
            "n_folds": n_folds,
            "seed": seed,
            "class_actions": list(class_actions),
            "n_oof": len(predictions),
            "folds": fold_results,
            **_metrics(y, predictions, len(class_actions)),
        },
    }
    artifact["artifact_sha256"] = canonical_sha256(artifact)
    return artifact


def write_artifact(path: str | Path, artifact: Mapping[str, Any], *, overwrite: bool = False) -> Path:
    """Write finite JSON and refuse to overwrite another research artifact by default."""
    output = Path(path)
    text = json.dumps(artifact, indent=2, sort_keys=True, allow_nan=False) + "\n"
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("w" if overwrite else "x", encoding="utf-8") as stream:
        stream.write(text)
    return output
