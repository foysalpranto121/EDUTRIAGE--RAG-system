"""Compact, question-only Adaptive-RAG routing, not an exact T5/IRCoT reproduction.

The original paper learns three-route complexity labels from actual model
outcomes. This laptop variant preserves that principle, using grouped CV and
TF-IDF/logistic regression instead of upstream T5-large. Only plain, validated
JSON coefficients are loaded at inference; gold answers never enter features.
Reference: https://github.com/starsuzi/Adaptive-RAG
"""

from __future__ import annotations

import json
import math
import re
from collections import Counter
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from edutriage_core.triage.training import canonical_sha256, grouped_folds

NO_RETRIEVAL = "no_retrieval"
SINGLE_STEP = "single_step"
MULTI_STEP = "multi_step"
ROUTES = (NO_RETRIEVAL, SINGLE_STEP, MULTI_STEP)
TOKEN_PATTERN = r"(?u)\b\w\w+\b"


def silver_label(outcomes: Sequence[Mapping[str, Any]]) -> str | None:
    """Choose the least-complex independently successful route; exclude failures.

    Actual finite costs are retained for auditing, but wall-clock noise does
    not reorder the declared no/single/multi complexity preference.
    """
    by_route = {}
    for outcome in outcomes:
        route = outcome.get("route")
        if route not in ROUTES or route in by_route:
            raise ValueError("Supply each of the three distinct routing outcomes exactly once")
        if outcome.get("independent") is not True:
            raise ValueError("Router labels require independent candidate judgements")
        if type(outcome.get("correct")) is not bool or type(outcome.get("harmful")) is not bool:
            raise ValueError("Router candidates require explicit boolean correctness and harm")
        cost = float(outcome.get("cost", math.nan))
        if not math.isfinite(cost) or cost < 0:
            raise ValueError("Router outcomes need finite nonnegative measured cost")
        source, label = outcome.get("judge_source"), outcome.get("judge_label")
        if source not in {"nli", "llm", "human", "independent_nli", "independent_llm"} and label not in {
            "normalized-exact",
            "structural-unanswerable",
        }:
            raise ValueError("Heuristic/overlap router supervision is not accepted")
        by_route[route] = outcome
    if set(by_route) != set(ROUTES):
        raise ValueError("Collect every routing strategy before assigning a silver label")
    return next(
        (route for route in ROUTES if by_route[route]["correct"] and not by_route[route]["harmful"]), None
    )


def _metrics(gold, predicted):
    matrix = [[0] * len(ROUTES) for _ in ROUTES]
    for target, guess in zip(gold, predicted, strict=True):
        matrix[ROUTES.index(target)][ROUTES.index(guess)] += 1
    f1 = []
    for index in range(len(ROUTES)):
        tp = matrix[index][index]
        fp = sum(row[index] for row in matrix) - tp
        fn = sum(matrix[index]) - tp
        f1.append(2 * tp / (2 * tp + fp + fn) if 2 * tp + fp + fn else 0.0)
    return {
        "accuracy": sum(a == b for a, b in zip(gold, predicted, strict=True)) / len(gold),
        "macro_f1": sum(f1) / len(f1),
        "confusion_matrix": matrix,
    }


def _fit(questions, labels, *, seed, max_features):
    try:
        from sklearn.feature_extraction.text import TfidfVectorizer
        from sklearn.linear_model import LogisticRegression
    except ImportError as exc:
        raise ValueError("Install the optional research scikit-learn dependency") from exc
    vectorizer = TfidfVectorizer(
        token_pattern=TOKEN_PATTERN,
        ngram_range=(1, 2),
        max_features=max_features,
        sublinear_tf=True,
        norm="l2",
    )
    vectors = vectorizer.fit_transform(questions)
    classifier = LogisticRegression(random_state=seed, max_iter=1000, C=2.0)
    classifier.fit(vectors, labels)
    if max(int(value) for value in classifier.n_iter_) >= classifier.max_iter:
        raise ValueError("Router logistic-regression fitting did not converge")
    return vectorizer, classifier


def train_router(
    rows: Sequence[Mapping[str, Any]],
    *,
    split: str,
    seed: int = 42,
    n_folds: int = 5,
    max_features: int = 4096,
    source: Mapping[str, Any] | None = None,
) -> dict:
    """Train only on three-route silver TRAIN outcomes, with group-isolated CV."""
    if split != "train":
        raise ValueError("Adaptive router training only accepts the train split")
    if not rows or not 3 <= max_features <= 32768:
        raise ValueError("Supply training rows and max_features between 3 and 32768")
    selected, excluded, seen = [], [], set()
    for row in rows:
        question, group = row.get("question"), row.get("group")
        if (
            not isinstance(question, str)
            or not question.strip()
            or not isinstance(group, str)
            or not group.strip()
        ):
            raise ValueError("Every routing row requires its original question and source group")
        key = " ".join(question.lower().split())
        if key in seen:
            raise ValueError("Duplicate normalized questions cannot enter router cross-validation")
        seen.add(key)
        route = silver_label(row.get("outcomes", []))
        normalized = {"question": question, "group": group, "route": route, "outcomes": list(row["outcomes"])}
        if route is None:
            excluded.append(normalized)
        else:
            selected.append(normalized)
    if set(row["route"] for row in selected) != set(ROUTES):
        raise ValueError("Collect at least one successful silver example of every routing class")
    questions = [row["question"] for row in selected]
    labels = [row["route"] for row in selected]
    groups = [row["group"] for row in selected]
    predictions = [None] * len(selected)
    folds = []
    for number, (train, validation) in enumerate(grouped_folds(groups, n_folds=n_folds, seed=seed)):
        if {labels[index] for index in train} != set(ROUTES):
            raise ValueError(
                "Every training fold must contain all three routing classes; collect more groups"
            )
        vectorizer, classifier = _fit(
            [questions[index] for index in train],
            [labels[index] for index in train],
            seed=seed,
            max_features=max_features,
        )
        guessed = [
            str(value)
            for value in classifier.predict(vectorizer.transform([questions[index] for index in validation]))
        ]
        for index, guess in zip(validation, guessed, strict=True):
            predictions[index] = str(guess)
        folds.append(
            {
                "fold": number,
                "n_train": len(train),
                "n_validation": len(validation),
                "train_groups_sha256": canonical_sha256(sorted({groups[index] for index in train})),
                "validation_groups_sha256": canonical_sha256(sorted({groups[index] for index in validation})),
                **_metrics([labels[index] for index in validation], guessed),
            }
        )
    vectorizer, classifier = _fit(questions, labels, seed=seed, max_features=max_features)
    artifact = {
        "format_version": 1,
        "model_type": "question_tfidf_logistic_router",
        "variant": "adaptive_rag_compact_reproduction",
        "exact_upstream_reproduction": False,
        "question_only": True,
        "routes": list(ROUTES),
        "class_routes": classifier.classes_.tolist(),
        "vectorizer": {
            "token_pattern": TOKEN_PATTERN,
            "ngram_range": [1, 2],
            "sublinear_tf": True,
            "norm": "l2",
            "vocabulary": {str(term): int(index) for term, index in vectorizer.vocabulary_.items()},
            "idf": vectorizer.idf_.tolist(),
        },
        "coefficients": classifier.coef_.tolist(),
        "intercepts": classifier.intercept_.tolist(),
        "training": {
            "split": split,
            "label_method": "independent_three_route_silver",
            "seed": seed,
            "n": len(selected),
            "n_unresolved_excluded": len(excluded),
            "groups": sorted(set(groups)),
            "label_counts": dict(Counter(labels)),
            "rows_sha256": canonical_sha256(selected),
            "excluded_sha256": canonical_sha256(excluded),
            "source": dict(source or {}),
        },
        "cv_metrics": {
            "scheme": "group_kfold_shuffled",
            "n_folds": n_folds,
            "n_oof": len(predictions),
            "folds": folds,
            **_metrics(labels, predictions),
        },
    }
    artifact["artifact_sha256"] = canonical_sha256(artifact)
    return artifact


class LearnedRouter:
    """Pure-Python inference from a checksum-verified question-only JSON model."""

    learned = True
    collection_only = False

    def __init__(self, artifact: Mapping[str, Any]):
        body = {key: value for key, value in artifact.items() if key != "artifact_sha256"}
        if artifact.get("artifact_sha256") != canonical_sha256(body):
            raise ValueError("Router artifact checksum does not match")
        if (
            artifact.get("format_version") != 1
            or artifact.get("model_type") != "question_tfidf_logistic_router"
            or artifact.get("question_only") is not True
            or artifact.get("variant") != "adaptive_rag_compact_reproduction"
            or artifact.get("exact_upstream_reproduction") is not False
            or set(artifact.get("class_routes", [])) != set(ROUTES)
            or len(artifact["class_routes"]) != len(ROUTES)
        ):
            raise ValueError("Unsupported or non-question-only router artifact")
        training = artifact.get("training", {})
        if (
            training.get("split") != "train"
            or training.get("label_method") != "independent_three_route_silver"
        ):
            raise ValueError("Router artifact must attest train-only independent silver labels")
        vectorizer = artifact.get("vectorizer", {})
        if (
            vectorizer.get("token_pattern") != TOKEN_PATTERN
            or vectorizer.get("ngram_range") != [1, 2]
            or vectorizer.get("sublinear_tf") is not True
            or vectorizer.get("norm") != "l2"
        ):
            raise ValueError("Unsupported router feature encoding")
        vocabulary, idf = vectorizer.get("vocabulary", {}), vectorizer.get("idf", [])
        if (
            not isinstance(vocabulary, dict)
            or not vocabulary
            or len(vocabulary) > 32768
            or set(vocabulary.values()) != set(range(len(vocabulary)))
            or any(type(index) is not int or not isinstance(term, str) for term, index in vocabulary.items())
            or len(idf) != len(vocabulary)
        ):
            raise ValueError("Invalid router vocabulary")
        coefficients, intercepts = artifact.get("coefficients", []), artifact.get("intercepts", [])
        if (
            len(coefficients) != 3
            or len(intercepts) != 3
            or any(len(row) != len(vocabulary) for row in coefficients)
        ):
            raise ValueError("Invalid router coefficient shape")
        if (
            any(type(value) not in {int, float} or not math.isfinite(value) or value <= 0 for value in idf)
            or any(
                type(value) not in {int, float} or not math.isfinite(value)
                for row in coefficients
                for value in row
            )
            or any(type(value) not in {int, float} or not math.isfinite(value) for value in intercepts)
        ):
            raise ValueError("Router coefficients must be finite and IDF must be positive")
        self.artifact = dict(artifact)
        self.executed = 0
        self.last_probabilities: dict[str, float] = {}

    @classmethod
    def load(cls, path: str | Path):
        with Path(path).open(encoding="utf-8") as stream:
            return cls(json.load(stream))

    def for_run(self):
        """Keep mutable execution evidence isolated between simultaneous questions."""
        return type(self)(self.artifact)

    def probabilities(self, question: str) -> dict[str, float]:
        if not isinstance(question, str) or not question.strip():
            raise ValueError("Routing requires a nonempty question")
        tokens = re.findall(TOKEN_PATTERN, question.lower())
        counts = Counter(tokens + [" ".join(pair) for pair in zip(tokens, tokens[1:], strict=False)])
        vectorizer = self.artifact["vectorizer"]
        values = {
            index: (1 + math.log(counts[term])) * vectorizer["idf"][index]
            for term, index in vectorizer["vocabulary"].items()
            if counts[term]
        }
        norm = math.sqrt(sum(value * value for value in values.values()))
        scores = [
            float(bias) + sum(weights[index] * value / norm for index, value in values.items())
            for weights, bias in zip(self.artifact["coefficients"], self.artifact["intercepts"], strict=True)
        ]
        maximum = max(scores)
        exps = [math.exp(value - maximum) for value in scores]
        total = sum(exps)
        return dict(zip(self.artifact["class_routes"], [value / total for value in exps], strict=True))

    def route(self, question: str) -> str:
        self.last_probabilities = self.probabilities(question)
        self.executed += 1
        return max(ROUTES, key=lambda route: self.last_probabilities[route])

    def signals(self, question: str) -> dict[str, Any]:
        return {
            "route_probabilities": self.last_probabilities or self.probabilities(question),
            "question_only": True,
        }

    def provenance(self) -> dict:
        return {
            "backend": "tfidf_multinomial_logistic_regression",
            "learned": True,
            "question_only": True,
            "variant": self.artifact["variant"],
            "exact_upstream_reproduction": False,
            "artifact_sha256": self.artifact["artifact_sha256"],
            "training": self.artifact["training"],
            "cv_metrics": self.artifact["cv_metrics"],
            "executed": bool(self.executed),
            "route_probabilities": dict(self.last_probabilities),
        }


class FixedRouter:
    """Explicit replay selector allowed only while collecting TRAIN supervision."""

    learned = False
    collection_only = True

    def __init__(self, route):
        if route not in ROUTES:
            raise ValueError("Unknown fixed route")
        self.selected = route

    def route(self, question):
        return self.selected

    def signals(self, question):
        return {"fixed_collection_route": self.selected}

    def provenance(self):
        return {
            "backend": "fixed_training_replay",
            "learned": False,
            "collection_only": True,
            "route": self.selected,
            "exact_upstream_reproduction": False,
        }


def collect_router_outcomes(pipeline_input, runtime_factory, evaluate=None) -> list[dict]:
    """Replay each route using fresh per-route runtime state and independent evaluation.

    The factory must use identical frozen models, corpus and generation seed.
    Model/token measurements are kept separately from offline judge latency.
    ``evaluate(outcome)`` receives each stored route outcome. With
    ``evaluate=None`` the routes only run; :func:`label_router_outcomes`
    evaluates the stored answers later (staged evaluation).
    """
    import time

    from .b7_adaptive_rag import run_b7_adaptive_rag

    outcomes = []
    for route in ROUTES:
        runtime = runtime_factory()
        if runtime.provenance.get("research_purpose") != "train":
            raise ValueError("Routing counterfactuals can only be collected on TRAIN")
        started = time.perf_counter()
        output = run_b7_adaptive_rag(pipeline_input, runtime=runtime, router=FixedRouter(route))
        elapsed_ms = (time.perf_counter() - started) * 1000
        if output.error or not output.released:
            raise ValueError("A failed routing execution must not become an unsuccessful silver label")
        candidate = {
            "route": route,
            "cost": elapsed_ms,
            "cost_unit": "pipeline_latency_ms",
            "short_answer": output.short_answer,
            "explanation": [
                {"text": sentence.text, "citations": [citation.chunk_id for citation in sentence.citations]}
                for sentence in output.explanation
            ],
            "outcome": output.outcome,
            "released": bool(output.released),
            "premise_detected": output.premise is not None,
            "runtime": dict(runtime.provenance),
            "generator": runtime.client.provenance(),
        }
        outcomes.append(candidate)
    identities = {canonical_sha256(row["runtime"].get("configuration_identity", {})) for row in outcomes}
    if len(identities) != 1 or not all(row["runtime"].get("configuration_identity") for row in outcomes):
        raise ValueError("Routing outcomes must share one attested frozen runtime identity")
    return label_router_outcomes(outcomes, evaluate) if evaluate is not None else outcomes


def label_router_outcomes(outcomes: list[dict], evaluate) -> list[dict]:
    """Add each stored route's independent verdict; validate before any data is saved."""
    labelled = [{**outcome, **evaluate(outcome)} for outcome in outcomes]
    silver_label(labelled)
    return labelled
