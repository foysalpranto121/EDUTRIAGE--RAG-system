"""A precomputed scope index: the semantic scope check's references, computed once per corpus.

The scope check (proposal §5.2) compares an answer's noun phrases with the
noun phrases of every chunk in the learner's scope.  Parsing thousands of
chunks with spaCy and embedding their phrases on every check cost minutes per
question on a laptop CPU.  The index stores, per corpus and per model pair:

* the noun phrases of every chunk (as phrase ids, keyed by chunk text hash),
* every distinct reference string - those phrases plus every corpus token,
  which the pipeline passes as in-scope vocabulary - with its lemma, computed
  exactly as the on-the-fly check lemmatises a reference, and
* each string's normalised embedding, float32, in a memory-mapped file so the
  operating system pages it in and out instead of holding it in RAM.

A check then looks references up by id and scores them with one blocked
matrix product, with the same references, lemmas and vectors as before.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

FORMAT = "edutriage_scope_index_v1"
BLOCK = 8192


def text_sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def document_phrases(doc) -> list[str]:
    """A parsed document's noun phrases, exactly as ``SemanticScopeChecker`` extracts them."""
    phrases = []
    for span in doc.noun_chunks:
        tokens = [token for token in span if not token.is_stop and not token.is_punct]
        lemma = " ".join((token.lemma_ or token.text).lower() for token in tokens).strip()
        phrase = " ".join(token.text for token in tokens).strip()
        if lemma and phrase:
            phrases.append(phrase)
    return phrases


def reference_lemma(doc) -> str:
    """A reference string's lemma, exactly as ``SemanticScopeChecker._lemmas`` computes it."""
    return " ".join(
        (token.lemma_ or token.text).lower() for token in doc if not token.is_stop and not token.is_punct
    ).strip()


class ScopeIndex:
    """Phrase ids per chunk text, plus each reference string's lemma and memory-mapped vector."""

    def __init__(self, *, strings, lemmas, vectors, text_ids: dict[str, Any], meta: dict) -> None:
        self.strings = strings
        self.lemmas = lemmas
        self.vectors = vectors
        self.text_ids = text_ids
        self.meta = meta
        self.string_id = {str(value): index for index, value in enumerate(strings)}

    @property
    def model_sha256(self) -> str:
        return self.meta["embedding_sha256"]

    def ids_for_documents(self, texts: Iterable[str]):
        """Phrase ids of these chunk texts, or None when any text is not indexed."""
        import numpy

        parts = []
        for text in texts:
            ids = self.text_ids.get(text_sha256(text))
            if ids is None:
                return None
            parts.append(numpy.asarray(ids, dtype=numpy.int64))
        if not parts:
            return numpy.zeros(0, dtype=numpy.int64)
        return numpy.unique(numpy.concatenate(parts))

    def ids_for_terms(self, terms: Iterable[str]) -> tuple[list[int], list[str]]:
        """Indexed ids of reference terms, and the terms the index does not hold."""
        found, missing = [], []
        for term in terms:
            index = self.string_id.get(term)
            if index is None:
                missing.append(term)
            else:
                found.append(index)
        return found, missing

    def max_similarity(self, ids, candidates) -> Any:
        """For each candidate vector, its highest cosine with the referenced vectors."""
        import numpy

        best = numpy.full(candidates.shape[0], -1.0)
        for start in range(0, len(ids), BLOCK):
            block = numpy.asarray(self.vectors[ids[start : start + BLOCK]], dtype=numpy.float64)
            best = numpy.maximum(best, (block @ candidates.T).max(axis=0))
        return best

    def provenance(self) -> dict:
        return {
            key: self.meta.get(key) for key in ("format", "corpus_version_id", "files", "strings", "texts")
        }

    # ------------------------------------------------------------------
    # Saving and loading
    # ------------------------------------------------------------------

    @classmethod
    def build(
        cls,
        texts: list[str],
        *,
        nlp,
        encode: Callable[[list[str]], Any],
        extra_terms: Iterable[str] = (),
        progress: Callable[[str, int, int], None] | None = None,
        batch: int = 512,
    ) -> tuple[list[str], list[str], Any, dict[str, list[int]]]:
        """Parse every chunk, then lemmatise and embed every distinct reference string once."""
        import numpy

        from edutriage_core.retrieval.semantic import normalise_vectors

        string_id: dict[str, int] = {}
        strings: list[str] = []

        def intern(value: str) -> int:
            index = string_id.get(value)
            if index is None:
                index = string_id[value] = len(strings)
                strings.append(value)
            return index

        distinct = list(dict.fromkeys(texts))
        text_ids: dict[str, list[int]] = {}
        for position, doc in enumerate(_parse(nlp, distinct, 64)):
            text_ids[text_sha256(distinct[position])] = sorted({intern(p) for p in document_phrases(doc)})
            if progress and position % 500 == 0:
                progress("parse", position, len(distinct))
        for term in extra_terms:
            if term.strip():
                intern(term.strip())
        lemmas = []
        for position, doc in enumerate(_parse(nlp, strings, 256)):
            lemmas.append(reference_lemma(doc))
            if progress and position % 5000 == 0:
                progress("lemmatise", position, len(strings))
        vectors = numpy.zeros((len(strings), 0), dtype=numpy.float32)
        rows = []
        for start in range(0, len(strings), batch):
            chunk = strings[start : start + batch]
            rows.append(
                numpy.asarray(
                    normalise_vectors(encode(chunk), expected_count=len(chunk)), dtype=numpy.float32
                )
            )
            if progress:
                progress("embed", start + len(chunk), len(strings))
        if rows:
            vectors = numpy.vstack(rows)
        return strings, lemmas, vectors, text_ids

    @staticmethod
    def save(directory: Path, stem: str, *, strings, lemmas, vectors, text_ids, meta: dict) -> dict:
        import numpy

        directory.mkdir(parents=True, exist_ok=True)
        hashes = sorted(text_ids)
        offsets = numpy.zeros(len(hashes) + 1, dtype=numpy.int64)
        flat: list[int] = []
        for position, digest in enumerate(hashes):
            flat.extend(text_ids[digest])
            offsets[position + 1] = len(flat)
        tables = directory / f"{stem}.npz"
        string_file = directory / f"{stem}.strings.json"
        vector_file = directory / f"{stem}.vectors.npy"
        for target in (tables, string_file, vector_file):
            if target.exists():
                target.unlink()
        # Strings go to JSON: a fixed-width numpy string array pads every row to the longest phrase.
        string_file.write_text(
            json.dumps({"strings": list(strings), "lemmas": list(lemmas)}, ensure_ascii=False),
            encoding="utf-8",
        )
        numpy.savez(
            tables,
            text_sha256=numpy.asarray(hashes, dtype="<U64"),
            offsets=offsets,
            phrase_ids=numpy.asarray(flat, dtype=numpy.int64),
        )
        numpy.save(vector_file, numpy.ascontiguousarray(vectors, dtype=numpy.float32))
        meta = {
            **meta,
            "format": FORMAT,
            "strings": len(strings),
            "texts": len(hashes),
            "dimensions": int(vectors.shape[1]) if vectors.ndim == 2 and vectors.size else 0,
            "files": {
                tables.name: _file_sha256(tables),
                string_file.name: _file_sha256(string_file),
                vector_file.name: _file_sha256(vector_file),
            },
        }
        (directory / f"{stem}.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
        return meta

    @classmethod
    def load(cls, directory: Path, stem: str) -> ScopeIndex:
        import numpy

        sidecar = directory / f"{stem}.json"
        meta = json.loads(sidecar.read_text(encoding="utf-8"))
        if meta.get("format") != FORMAT:
            raise ValueError(f"{sidecar} is not a scope index")
        for name, digest in meta["files"].items():
            if not (directory / name).is_file() or _file_sha256(directory / name) != digest:
                raise ValueError(f"The scope index file {name} changed after it was built")
        table = json.loads((directory / f"{stem}.strings.json").read_text(encoding="utf-8"))
        strings, lemmas = table["strings"], table["lemmas"]
        with numpy.load(directory / f"{stem}.npz", allow_pickle=False) as tables:
            hashes = [str(value) for value in tables["text_sha256"]]
            offsets = tables["offsets"]
            flat = tables["phrase_ids"]
        text_ids = {digest: flat[offsets[i] : offsets[i + 1]] for i, digest in enumerate(hashes)}
        vectors = numpy.load(directory / f"{stem}.vectors.npy", mmap_mode="r")
        return cls(strings=strings, lemmas=lemmas, vectors=vectors, text_ids=text_ids, meta=meta)


def _parse(nlp, texts: list[str], batch_size: int):
    return nlp.pipe(texts, batch_size=batch_size) if hasattr(nlp, "pipe") else map(nlp, texts)


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


__all__ = ["FORMAT", "ScopeIndex", "document_phrases", "reference_lemma", "text_sha256"]
