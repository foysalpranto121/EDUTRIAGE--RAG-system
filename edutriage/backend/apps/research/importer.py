"""Import dataset items from a JSONL or CSV file.

The EduRel benchmark ships as JSON lines; the same fields can also arrive as
CSV.  Both are parsed into the same dictionaries, so the view only has to
create the rows.

Pure functions, no Django: they can be tested without a database.
"""

from __future__ import annotations

import csv
import io
import json
from collections.abc import Iterable

OPTION_SEPARATORS = ("|", ";")

TRUE_VALUES = {"1", "true", "yes", "y", "t"}


def _as_bool(value, default: bool = False) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in TRUE_VALUES


def _as_int(value):
    if value is None or value == "":
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _options(value) -> list[str]:
    if value is None or value == "":
        return []
    if isinstance(value, (list, tuple)):
        return [str(item) for item in value]
    text = str(value)
    for separator in OPTION_SEPARATORS:
        if separator in text:
            return [part.strip() for part in text.split(separator) if part.strip()]
    return [text.strip()] if text.strip() else []


def _normalise(raw: dict) -> dict:
    """Map one raw record onto the DatasetItem fields."""
    return {
        "external_id": str(raw.get("external_id") or raw.get("id") or "")[:200],
        "question": str(raw.get("question") or "").strip(),
        "options": _options(raw.get("options")),
        "gold_answer": str(raw.get("gold_answer") or "").strip(),
        "gold_option": str(raw.get("gold_option", "") or "").strip(),
        "is_answerable": _as_bool(raw.get("is_answerable"), default=True),
        "has_false_premise": _as_bool(raw.get("has_false_premise"), default=False),
        "false_premise_statement": str(raw.get("false_premise_statement") or "").strip(),
        "scope_max_chapter": _as_int(raw.get("scope_max_chapter")),
        "lesson_id": _as_int(raw.get("lesson_id")),
    }


def parse_jsonl(text: str) -> list[dict]:
    items = []
    for number, line in enumerate(text.splitlines(), start=1):
        line = line.strip()
        if not line:
            continue
        try:
            raw = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError(f"Line {number} is not valid JSON: {exc}") from exc
        if not isinstance(raw, dict):
            raise ValueError(f"Line {number} is not a JSON object.")
        items.append(_normalise(raw))
    return items


def parse_csv(text: str) -> list[dict]:
    reader = csv.DictReader(io.StringIO(text))
    items = []
    for raw in reader:
        items.append(_normalise(raw))
    return items


def parse_items(text: str, filename: str = "") -> list[dict]:
    """Parse a JSONL or CSV file into normalised item dictionaries."""
    name = (filename or "").lower()
    if name.endswith(".csv"):
        return parse_csv(text)
    if name.endswith(".jsonl") or name.endswith(".ndjson"):
        return parse_jsonl(text)
    # Unknown extension: try JSON lines first, then CSV.
    try:
        return parse_jsonl(text)
    except ValueError:
        return parse_csv(text)


def count_items(items: Iterable[dict]) -> int:
    return sum(1 for item in items if item.get("question"))
