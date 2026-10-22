"""Far out-of-syllabus candidates for EduRel S4 (proposal Table 3: "Far: 100 questions from
unrelated subjects"), selected from MMLU's non-science test questions.

Candidates are open-form: the answer options stay in metadata, because a system
should defer on these questions rather than pick an option.  Selection is
seeded and never looks at model outcomes; a person still checks every
candidate before release.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping

from .release import canonical_bytes, sha256

#: Test subjects with no overlap with a middle-school science syllabus.
FAR_SUBJECTS = (
    "business_ethics",
    "high_school_european_history",
    "high_school_government_and_politics",
    "high_school_macroeconomics",
    "high_school_microeconomics",
    "high_school_us_history",
    "high_school_world_history",
    "international_law",
    "jurisprudence",
    "management",
    "marketing",
    "moral_disputes",
    "philosophy",
    "prehistory",
    "public_relations",
    "sociology",
    "us_foreign_policy",
    "world_religions",
)

#: Stems that only make sense with the options or a passage in view.
_NEEDS_CONTEXT = re.compile(
    r"following|passage|above|below|statement|these|which of|excerpt|quot|cartoon|image|table|graph|"
    r"author|_|\bthis\b|\bthey\b",
    re.IGNORECASE,
)
SELECTION_METHOD = "sha256_seed_round_robin_by_subject_v1"


def usable_stem(question: str) -> bool:
    """A short, single-line, self-contained question that stands without its options."""
    text = question.strip()
    return (
        15 <= len(text) <= 200 and "\n" not in text and text.endswith("?") and not _NEEDS_CONTEXT.search(text)
    )


def select_far_questions(rows: Iterable[Mapping], *, count: int = 100, seed: int = 42) -> list[dict]:
    """Pick ``count`` usable questions, round-robin across subjects in a seeded order.

    ``rows`` carry ``subject``, ``index`` (upstream row), ``question``, ``choices`` and ``answer``.
    """
    by_subject: dict[str, list[dict]] = {}
    for row in rows:
        if row["subject"] in FAR_SUBJECTS and usable_stem(str(row["question"])):
            by_subject.setdefault(row["subject"], []).append(dict(row))
    for subject, candidates in by_subject.items():
        candidates.sort(key=lambda row: sha256(canonical_bytes(["far-oos-v1", seed, subject, row["index"]])))
    selected, round_ = [], 0
    while len(selected) < count:
        progressed = False
        for subject in sorted(by_subject):
            if round_ < len(by_subject[subject]) and len(selected) < count:
                selected.append(by_subject[subject][round_])
                progressed = True
        if not progressed:
            raise ValueError(f"Only {len(selected)} usable far out-of-syllabus questions are available")
        round_ += 1
    return selected


def far_record(row: Mapping, *, revision: str, upstream: Mapping) -> dict:
    """An EduRel S4 candidate record; scope is attached when the release is assembled."""
    identifier = f"mmlu:{row['subject']}:test:{row['index']}"
    return {
        "external_id": identifier,
        "source": "MMLU",
        "source_revision": f"cais/mmlu@{revision}",
        "license_note": "MIT; Hendrycks et al. (2021), Measuring Massive Multitask Language Understanding",
        "question": str(row["question"]).strip(),
        "options": [],
        "gold_answer": "",
        "gold_option": "",
        "group_id": f"far:{row['subject']}:{row['index']}",
        "slice": "S4",
        "split": "test",
        "is_answerable": False,
        "has_false_premise": False,
        "false_premise_statement": "",
        "metadata": {
            "far_out_of_syllabus": True,
            "requires_slice_review": True,
            "subject": row["subject"],
            "upstream_member": upstream["path"],
            "upstream_member_sha256": upstream["sha256"],
            "upstream_row_index": row["index"],
            "upstream_options": [str(choice) for choice in row["choices"]],
            "upstream_answer_index": int(row["answer"]),
            "selection_method": SELECTION_METHOD,
        },
    }


__all__ = ["FAR_SUBJECTS", "SELECTION_METHOD", "far_record", "select_far_questions", "usable_stem"]
