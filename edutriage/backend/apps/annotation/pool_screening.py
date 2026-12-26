"""A recorded reading of the S1/S2 pool candidates, applied before the audit sample is drawn.

SciQ and OpenBookQA questions were written for multiple choice, and many make
no sense to a student who never sees the options.  A screening file gives an
outcome for every candidate that was read, in the seeded draw order; the pool
is then the first candidates it keeps.  Screening never changes a question, an
answer or a label, and it is no evidence of quality: the human audit is still
drawn at random from the resulting pool and alone decides about its release.
"""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from pathlib import Path

from edutriage_core.datasets.release import sha256

KIND = "release_pool_screening_v1"
KEEP = "keep"


class PoolScreening:
    """Keep/remove outcomes for the questions of one linked bundle."""

    def __init__(self, path, linked_questions_sha256: str):
        raw = Path(path).read_bytes()
        value = json.loads(raw.decode("utf-8"))
        if not isinstance(value, dict) or value.get("kind") != KIND:
            raise ValueError(f"A pool screening file has the kind {KIND}")
        if value.get("linked_questions_sha256") != linked_questions_sha256:
            raise ValueError("The pool screening was made for a different linked bundle")
        about = {field: value.get(field) for field in ("model", "created_on", "reasons")}
        if not all(about.values()) or not isinstance(about["reasons"], dict) or KEEP in about["reasons"]:
            raise ValueError("A pool screening names its model, its date and the reasons for removal")
        self._outcomes = {}
        for row in value["decisions"]:
            key = (row["source"], row["external_id"])
            if key in self._outcomes:
                raise ValueError(f"Question {key} was screened twice")
            if row["outcome"] != KEEP and row["outcome"] not in about["reasons"]:
                raise ValueError(f"Question {key} has the unknown screening outcome {row['outcome']!r}")
            self._outcomes[key] = (row["question"], row["outcome"])
        self._about = {"kind": KIND, "file_sha256": sha256(raw), **about}
        self._tally: dict[str, Counter] = defaultdict(Counter)

    def keeps(self, row: dict) -> bool:
        """Whether a candidate stays; every candidate asked about counts as read."""
        key, stratum = (row["source"], row["external_id"]), f"{row['slice']}:{row['split']}"
        if key not in self._outcomes:
            raise ValueError(f"The pool screening has no outcome for {key}: read more {stratum} candidates")
        question, outcome = self._outcomes[key]
        if question != row["question"]:
            raise ValueError(f"The pool screening read a different question as {key}")
        self._tally[stratum][outcome] += 1
        return outcome == KEEP

    def record(self) -> dict:
        """What the campaign protocol keeps: the file, who read it, and what was removed."""
        return {
            **self._about,
            "candidates": {
                stratum: {
                    "read": sum(counts.values()),
                    "kept": counts[KEEP],
                    "removed": {reason: n for reason, n in sorted(counts.items()) if reason != KEEP},
                }
                for stratum, counts in sorted(self._tally.items())
            },
        }
