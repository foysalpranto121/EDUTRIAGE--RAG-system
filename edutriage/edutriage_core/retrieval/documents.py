"""Documents handed to the retrieval layer.

The pipeline never touches the database: the Django side loads chunks and hands
them over as plain objects (plan §6.1 – the contract owns the input).
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Document:
    """One retrievable chunk."""

    chunk_id: int
    text: str
    lesson_id: int = 0
    chapter_number: int = 0
    textbook_id: int = 0

    def to_dict(self) -> dict:
        return {
            "chunk_id": self.chunk_id,
            "text": self.text,
            "lesson_id": self.lesson_id,
            "chapter_number": self.chapter_number,
            "textbook_id": self.textbook_id,
        }

    @classmethod
    def from_dict(cls, raw: dict) -> "Document":
        return cls(
            chunk_id=int(raw["chunk_id"]),
            text=raw.get("text", ""),
            lesson_id=int(raw.get("lesson_id", 0)),
            chapter_number=int(raw.get("chapter_number", 0)),
            textbook_id=int(raw.get("textbook_id", 0)),
        )
