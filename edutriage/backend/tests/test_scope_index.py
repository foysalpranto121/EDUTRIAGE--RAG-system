"""The precomputed scope index gives the on-the-fly scope check's result, and is refused when stale."""

from __future__ import annotations

import hashlib
from types import SimpleNamespace

import pytest
from edutriage_core.verification.neural import BackendUnavailable, NeuralVerifier, SemanticScopeChecker
from edutriage_core.verification.scope_index import ScopeIndex


class NLP:
    """Whitespace tokens; a text's noun phrases are listed, or the whole text."""

    def __init__(self, noun_phrases=None, lemmas=None):
        self.noun_phrases = noun_phrases or {}
        self.lemmas = lemmas or {}

    def __call__(self, text):
        doc = [self.token(word) for word in text.split()]
        chunks = [
            [self.token(word) for word in phrase.split()] for phrase in self.noun_phrases.get(text, [text])
        ]
        return _Doc(doc, chunks)

    def token(self, word):
        return SimpleNamespace(
            text=word, lemma_=self.lemmas.get(word, word), is_stop=word in {"the", "and"}, is_punct=False
        )


class _Doc(list):
    def __init__(self, tokens, chunks):
        super().__init__(tokens)
        self.noun_chunks = chunks


class Encoder:
    """Deterministic pseudo-random vectors, with chosen paraphrases pointing the same way."""

    model_sha256 = "embedding-sha"

    def __init__(self, same=None):
        self.same = same or {}
        self.calls = []

    def encode(self, texts, *, query=False):
        self.calls.append(tuple(texts))
        return [self._vector(self.same.get(text, text)) for text in texts]

    @staticmethod
    def _vector(text):
        digest = hashlib.sha256(text.encode("utf-8")).digest()
        return [byte - 127.5 for byte in digest[:6]]


DOCUMENTS = ("water cycle", "plant leaves", "the sun and rain")
NLP_FIXTURE = NLP(
    {
        "the sun and rain": ["the sun", "rain"],
        "solar energy and stock prices": ["solar energy", "stock prices"],
    },
    {"leaves": "leaf"},
)
ENCODER_SAME = {"hydrologic cycle": "water cycle", "solar energy": "sun", "green foliage": "plant leaves"}
ANSWERS = (
    "hydrologic cycle",
    "solar energy and stock prices",
    "the leaves",
    "green foliage",
    "nuclear physics",
    "rain",
    "photosynthesis",
)
VOCABULARY = {"evaporation", "sun"}
GLOSSARY = {"photosynthesis"}


def _index(tmp_path, *, documents=DOCUMENTS, extra_terms=VOCABULARY | GLOSSARY, stem="scope"):
    strings, lemmas, vectors, text_ids = ScopeIndex.build(
        list(documents), nlp=NLP_FIXTURE, encode=Encoder(ENCODER_SAME).encode, extra_terms=sorted(extra_terms)
    )
    meta = {"embedding_sha256": Encoder.model_sha256, "scope_nlp_sha256": "nlp-sha", "corpus_version_id": 1}
    ScopeIndex.save(
        tmp_path, stem, strings=strings, lemmas=lemmas, vectors=vectors, text_ids=text_ids, meta=meta
    )
    return ScopeIndex.load(tmp_path, stem)


def _check(answer, *, index=None, require_index=False, documents=DOCUMENTS, vocabulary=VOCABULARY):
    checker = SemanticScopeChecker(
        Encoder(ENCODER_SAME),
        NLP_FIXTURE,
        scope_documents=documents,
        index=index,
        require_index=require_index,
    )
    return checker.check(answer, vocabulary, GLOSSARY)


@pytest.mark.parametrize("answer", ANSWERS)
def test_indexed_check_equals_the_on_the_fly_check(tmp_path, answer):
    index = _index(tmp_path)
    expected = _check(answer)
    actual = _check(answer, index=index, require_index=True)
    assert (actual.osr, actual.out_of_scope_terms) == (expected.osr, expected.out_of_scope_terms)


def test_fixture_exercises_both_outcomes(tmp_path):
    results = {answer: _check(answer, index=_index(tmp_path)) for answer in ANSWERS}
    assert results["solar energy and stock prices"].out_of_scope_terms == ("stock prices",)
    assert results["hydrologic cycle"].osr == 0.0 and results["green foliage"].osr == 0.0
    assert results["nuclear physics"].osr == 1.0


def test_reference_terms_missing_from_the_index_are_embedded_identically(tmp_path):
    index = _index(tmp_path, extra_terms=set())
    for answer in ANSWERS:
        expected = _check(answer)
        actual = _check(answer, index=index, require_index=True)
        assert (actual.osr, actual.out_of_scope_terms) == (expected.osr, expected.out_of_scope_terms)


def test_indexed_check_only_encodes_the_answer(tmp_path):
    index = _index(tmp_path)
    encoder = Encoder(ENCODER_SAME)
    checker = SemanticScopeChecker(encoder, NLP_FIXTURE, scope_documents=DOCUMENTS, index=index)
    checker.check("solar energy and stock prices", VOCABULARY, GLOSSARY)
    assert encoder.calls == [("solar energy", "stock prices")]


def test_a_strict_check_needs_an_index_holding_every_scoped_chunk(tmp_path):
    with pytest.raises(BackendUnavailable, match="scope index"):
        _check("nuclear physics", require_index=True)
    partial = _index(tmp_path, documents=DOCUMENTS[:2])
    with pytest.raises(BackendUnavailable, match="scope index"):
        _check("nuclear physics", index=partial, require_index=True)
    # Outside research mode an unindexed chunk falls back to the on-the-fly check.
    assert _check("stock prices", index=partial).osr == _check("stock prices").osr


def test_a_changed_index_file_is_refused(tmp_path):
    _index(tmp_path)
    strings = tmp_path / "scope.strings.json"
    strings.write_text(
        strings.read_text(encoding="utf-8").replace("water cycle", "water cycles"), encoding="utf-8"
    )
    with pytest.raises(ValueError, match="changed after it was built"):
        ScopeIndex.load(tmp_path, "scope")


def test_an_index_built_with_other_models_is_refused(tmp_path):
    index = _index(tmp_path)
    verifier = object.__new__(NeuralVerifier)
    verifier._scope_encoder = Encoder()
    verifier.model_artifacts = {"scope_nlp": "nlp-sha"}
    assert verifier.for_scope(list(DOCUMENTS), scope_index=index).scope_index is index
    verifier.model_artifacts = {"scope_nlp": "other-nlp"}
    with pytest.raises(BackendUnavailable, match="different embedding or spaCy"):
        verifier.for_scope(list(DOCUMENTS), scope_index=index)


@pytest.mark.django_db
def test_backend_builds_and_loads_a_corpus_scope_index(settings, tmp_path, monkeypatch):
    from apps.curriculum import retrieval
    from tests.factories import ChunkFactory, GlossaryTermFactory

    settings.DATA_DIR = tmp_path
    nlp_dir = tmp_path / "scope_nlp"
    nlp_dir.mkdir()
    (nlp_dir / "meta.json").write_text("{}", encoding="utf-8")
    settings.SCOPE_NLP_MODEL_PATH = nlp_dir
    chunks = [ChunkFactory(text=text) for text in ("water cycle", "plant leaves")]
    textbook = chunks[0].lesson.chapter.textbook
    GlossaryTermFactory(textbook=textbook, term="photosynthesis")
    corpus = retrieval.CorpusVersion.objects.create(name="scope-indexed")
    corpus.textbooks.set({chunk.lesson.chapter.textbook for chunk in chunks})
    monkeypatch.setattr("spacy.load", lambda path, exclude=None: NLP_FIXTURE)
    monkeypatch.setattr(retrieval, "configured_embedder", lambda: Encoder(ENCODER_SAME))

    assert retrieval.load_scope_index(corpus.pk, Encoder.model_sha256, "missing") is None
    meta = retrieval.build_scope_index(corpus.pk)
    index = retrieval.load_scope_index(corpus.pk, Encoder.model_sha256, meta["scope_nlp_sha256"])

    assert meta["texts"] == 2 and meta["corpus_version_id"] == corpus.pk
    assert index.ids_for_documents([chunk.text for chunk in chunks]) is not None
    assert index.ids_for_terms(["photosynthesis", "water"])[1] == []
    assert retrieval.load_scope_index(corpus.pk, Encoder.model_sha256, meta["scope_nlp_sha256"]) is index


class _ScopedVerifier:
    backend_name = "neural"
    scope_models = (Encoder.model_sha256, "nlp-sha")

    def __init__(self):
        self.scoped = None

    def for_scope(self, documents, scope_index=None):
        self.scoped = (tuple(documents), scope_index)
        return self

    def provenance(self):
        return {}


def test_a_neural_verifier_names_the_models_its_scope_index_needs():
    verifier = object.__new__(NeuralVerifier)
    verifier._scope_encoder = Encoder()
    verifier.model_artifacts = {"scope_nlp": "nlp-sha"}
    assert verifier.scope_models == (Encoder.model_sha256, "nlp-sha")


@pytest.mark.django_db
def test_the_runtime_hands_the_corpus_scope_index_to_the_verifier(monkeypatch):
    from edutriage_core.retrieval.documents import Document

    from apps.curriculum import retrieval
    from pipeline_adapter import runtime

    corpus = retrieval.CorpusVersion.objects.create(name="runtime-scope")
    verifier = _ScopedVerifier()
    sentinel = object()
    calls = []
    monkeypatch.setattr(runtime, "get_verifier", lambda strict=False: (verifier, "neural"))
    monkeypatch.setattr(retrieval, "load_scope_index", lambda *args: calls.append(args) or sentinel)
    document = Document(chunk_id=1, text="water cycle", lesson_id=1, chapter_number=1, textbook_id=1)

    runtime.build_runtime(system_key="edutriage", documents=[document], corpus_version_id=corpus.pk)

    assert calls == [(corpus.pk, Encoder.model_sha256, "nlp-sha")]
    assert verifier.scoped == (("water cycle",), sentinel)
