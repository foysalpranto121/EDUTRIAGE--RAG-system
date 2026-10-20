"""Turn an uploaded textbook into chapters, lessons and chunks.

Only plain text and Markdown are supported for now: they need no extra
dependency and cover the demo corpus.  PDF and DOCX parsing arrives with the
importers of Phase 4.

The parser is a pure function of the file text, so it can be tested without a
database.
"""

from __future__ import annotations

import re

CHAPTER_RE = re.compile(r"^#\s+(.+?)\s*$")
LESSON_RE = re.compile(r"^#{2,}\s+(.+?)\s*$")
DEFAULT_CHUNK_WORDS = 150
WORDS_PER_LESSON = 600


def _chunk_text(text: str, chunk_size_words: int = DEFAULT_CHUNK_WORDS) -> list[str]:
    """Split a block of text into chunks of about ``chunk_size_words`` words."""
    words = text.split()
    if not words:
        return []
    chunks = []
    for start in range(0, len(words), chunk_size_words):
        piece = words[start : start + chunk_size_words]
        if piece:
            chunks.append(" ".join(piece))
    return chunks


def _split_into_lessons(text: str) -> list[dict]:
    """No headings at all: cut the text into equal lessons."""
    words = text.split()
    if not words:
        return []
    lessons = []
    for number, start in enumerate(range(0, len(words), WORDS_PER_LESSON), start=1):
        piece = words[start : start + WORDS_PER_LESSON]
        lessons.append(
            {
                "title": f"Part {number}",
                "chunks": _chunk_text(" ".join(piece)),
            }
        )
    return lessons


def parse_textbook_text(text: str, chunk_size_words: int = DEFAULT_CHUNK_WORDS) -> list[dict]:
    """Parse Markdown-ish text into ``[{title, lessons: [{title, chunks}]}]``."""
    chapters: list[dict] = []
    current_chapter: dict | None = None
    current_lesson: dict | None = None
    buffer: list[str] = []

    def flush_lesson() -> None:
        nonlocal current_lesson, buffer
        if current_lesson is None:
            return
        body = "\n".join(buffer).strip()
        if body:
            current_lesson["chunks"].extend(_chunk_text(body, chunk_size_words))
        buffer = []

    def flush_chapter() -> None:
        nonlocal current_chapter, current_lesson
        flush_lesson()
        if current_chapter is not None:
            chapters.append(current_chapter)
        current_lesson = None
        current_chapter = None

    for raw_line in (text or "").splitlines():
        line = raw_line.rstrip()

        chapter_match = CHAPTER_RE.match(line)
        if chapter_match:
            flush_chapter()
            current_chapter = {"title": chapter_match.group(1).strip(), "lessons": []}
            continue

        lesson_match = LESSON_RE.match(line)
        if lesson_match:
            flush_lesson()
            if current_chapter is None:
                current_chapter = {"title": "Chapter 1", "lessons": []}
            current_lesson = {"title": lesson_match.group(1).strip(), "chunks": []}
            current_chapter["lessons"].append(current_lesson)
            continue

        if current_lesson is not None:
            buffer.append(line)
        elif line.strip():
            # Text before any heading: treat it as the first lesson.
            if current_chapter is None:
                current_chapter = {"title": "Chapter 1", "lessons": []}
            current_lesson = {"title": "Overview", "chunks": []}
            current_chapter["lessons"].append(current_lesson)
            buffer.append(line)

    flush_chapter()

    # A document with headings but no body text still needs its lessons.
    for chapter in chapters:
        if not chapter["lessons"]:
            chapter["lessons"].append({"title": "Overview", "chunks": []})

    if not chapters:
        lessons = _split_into_lessons(text or "")
        if lessons:
            chapters.append({"title": "Chapter 1", "lessons": lessons})

    return chapters


def read_textbook_file(path: str) -> str:
    """Read an uploaded file as text (UTF-8, with a forgiving fallback)."""
    with open(path, "rb") as handle:
        raw = handle.read()
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("latin-1", errors="replace")
