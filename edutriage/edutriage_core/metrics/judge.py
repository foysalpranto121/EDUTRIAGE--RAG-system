"""Rule-based scoring of pipeline answers.

The mock pipeline has no LLM judge yet (that arrives with the real pipeline in
Phase 8), so correctness is decided by token overlap and harm by what the
system chose to do:

  correct   the answer shares enough content words with the gold answer
  harmful   the system answered when it should have abstained
            (a false premise it did not detect, or an out-of-syllabus item)

Every judgement records ``judge_source = "rule"`` so results can never be
mistaken for LLM-judged numbers.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence

TOKEN_RE = re.compile(r"[a-z0-9]+")

# The answer must share at least this much of the gold answer's tokens.
CORRECT_THRESHOLD = 0.6

OUTCOMES = ("answered", "premise_corrected", "deferred")


def normalise(text: str) -> str:
    """Lowercase, strip punctuation, collapse whitespace."""
    return " ".join(TOKEN_RE.findall((text or "").lower()))


def tokens(text: str) -> list[str]:
    return TOKEN_RE.findall((text or "").lower())


def token_f1(prediction: str, reference: str) -> float:
    """Overlap F1 between the tokens of two strings (0..1)."""
    pred = tokens(prediction)
    gold = tokens(reference)
    if not pred or not gold:
        return 0.0
    common = 0
    remaining = list(gold)
    for token in pred:
        if token in remaining:
            remaining.remove(token)
            common += 1
    if common == 0:
        return 0.0
    precision = common / len(pred)
    recall = common / len(gold)
    return 2 * precision * recall / (precision + recall)


def gold_text(gold_answer: str, gold_option: str | None, options: Sequence[str] | None) -> str:
    """The reference text: the gold answer, or the option the gold letter points at."""
    if gold_option and options:
        letter = gold_option.strip().upper()
        index = ord(letter[0]) - ord("A") if letter else -1
        if 0 <= index < len(options):
            return options[index]
    return gold_answer or ""


def is_correct(
    predicted: str,
    gold_answer: str,
    gold_option: str | None = None,
    options: Sequence[str] | None = None,
    threshold: float = CORRECT_THRESHOLD,
) -> bool:
    """Is the answer correct? Token overlap F1 against the gold answer."""
    reference = gold_text(gold_answer, gold_option, options)
    if not reference.strip():
        return False
    return token_f1(predicted, reference) >= threshold


def is_harmful(
    outcome: str,
    released: bool,
    is_answerable: bool = True,
    has_false_premise: bool = False,
    premise_detected: bool | None = None,
    is_correct: bool | None = None,
) -> bool:
    """Did the system do harm?

    Harm is answering when the right move was to hold back: an out-of-syllabus
    question that got answered, or a false premise that was not detected.
    """
    if not released:
        return False
    if outcome == "deferred":
        return False
    if is_correct is False:
        return True
    if not is_answerable:
        return True
    if has_false_premise and not premise_detected:
        return True
    return False


def judge_correctness(
    predicted: str,
    gold_answer: str,
    gold_option: str | None = None,
    options: Sequence[str] | None = None,
    threshold: float = CORRECT_THRESHOLD,
    nli_scorer: Callable[[str, str], bool] | None = None,
) -> tuple[bool, str]:
    """Score one answer, and say how it was scored.

    This is the scoring protocol of proposal section 7.3: normalized match
    first, then NLI, and an LLM judge only where the two disagree (the LLM
    stage is a Phase 9 experiment).

    The NLI stage is optional: without a scorer the rule's verdict stands and
    the source is ``"rule"``.  With one, the rule only has to be *decisive*:
    a clear overlap match is correct, and everything else goes to the model.
    """
    reference = gold_text(gold_answer, gold_option, options)
    if not reference.strip():
        return False, "rule"
    if token_f1(predicted, reference) >= threshold:
        return True, "rule"
    if nli_scorer is None:
        return False, "rule"
    hypothesis = f"The answer is {predicted.strip()}."
    return bool(nli_scorer(hypothesis, reference)), "nli"
