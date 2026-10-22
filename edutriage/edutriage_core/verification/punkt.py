"""Pinned English Punkt sentence splitting from a local directory; never downloaded."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path


def load_punkt_splitter(directory: str | Path) -> Callable[[str], list[str]]:
    """The Punkt splitter for these non-pickle ``punkt_tab`` parameters.

    NLTK 3.10 reads data files only under its registered data roots, so the
    pinned directory is registered (appended, so it never shadows another root)
    before its parameters are read.
    """
    import nltk.data
    from nltk.data import FileSystemPathPointer
    from nltk.tokenize.punkt import PunktSentenceTokenizer, load_punkt_params

    resolved = str(Path(directory).resolve())
    if resolved not in nltk.data.path:
        nltk.data.path.append(resolved)
    return PunktSentenceTokenizer(load_punkt_params(FileSystemPathPointer(resolved))).tokenize
