"""Retrieval: BM25 ranking, the index artifact, scope filtering and held-out lessons."""

import pytest
from edutriage_core.retrieval.bm25 import Bm25Index
from edutriage_core.retrieval.documents import Document
from edutriage_core.retrieval.search import Retriever, search
from edutriage_core.retrieval.tokenize import tokenize

from apps.curriculum.models import CorpusVersion
from apps.curriculum.retrieval import (
    corpus_documents,
    documents_for_corpus,
    documents_for_textbook,
    save_index_artifact,
    search_corpus,
)
from tests.factories import ChapterFactory, ChunkFactory, LessonFactory, TextbookFactory

pytestmark = pytest.mark.django_db


def make_documents() -> list[Document]:
    return [
        Document(
            chunk_id=1,
            text="The Moon does not produce its own light. It reflects sunlight.",
            lesson_id=1,
            chapter_number=1,
        ),
        Document(
            chunk_id=2, text="One cycle of phases takes about 29.5 days.", lesson_id=1, chapter_number=1
        ),
        Document(
            chunk_id=3,
            text="The water cycle moves water between the oceans and the land.",
            lesson_id=2,
            chapter_number=2,
        ),
    ]


# ---------------------------------------------------------------------------
# The core, without Django
# ---------------------------------------------------------------------------


def test_tokenize_drops_stopwords_and_stems():
    assert tokenize("The Moons are bright!") == ["moon", "bright"]
    assert tokenize("") == []


def test_bm25_ranks_the_matching_chunk_first():
    documents = make_documents()

    results = Bm25Index.build(documents).search(tokenize("moon light"))

    assert results[0][0] == 1


def test_bm25_ignores_chunks_without_a_query_term():
    documents = make_documents()

    results = Bm25Index.build(documents).search(tokenize("volcano"))

    assert results == []


def test_search_merges_bm25_and_dense():
    documents = make_documents()

    results = search(documents, "moon light", top_k=3)

    assert [chunk_id for chunk_id, _ in results][0] == 1
    assert all(0.0 <= score <= 1.0 for _, score in results)


def test_search_respects_the_weights():
    # Two documents match "moon": the shorter one and the longer one.  BM25
    # and the dense half weight them differently.
    documents = [
        Document(chunk_id=1, text="moon light sunlight", lesson_id=1, chapter_number=1),
        Document(chunk_id=2, text="moon water river ocean lake", lesson_id=1, chapter_number=1),
    ]

    bm25_only = search(documents, "moon light", bm25_weight=1.0, dense_weight=0.0)
    dense_only = search(documents, "moon light", bm25_weight=0.0, dense_weight=1.0)

    assert [chunk_id for chunk_id, _ in bm25_only] == [1, 2]
    assert [chunk_id for chunk_id, _ in dense_only] == [1, 2]
    # The two halves do not score the documents identically.
    assert bm25_only[1][1] != dense_only[1][1]


def test_search_of_nothing():
    assert search([], "moon") == []
    assert search(make_documents(), "") == []


def test_retriever_can_be_reused():
    retriever = Retriever(make_documents())

    first = retriever.search("moon", top_k=2)
    second = retriever.search("moon", top_k=2)

    assert first == second


# ---------------------------------------------------------------------------
# The Django side
# ---------------------------------------------------------------------------


@pytest.fixture
def book():
    textbook = TextbookFactory(title="Retrieval textbook")
    chapter_one = ChapterFactory(textbook=textbook, number=1, title="The Moon")
    chapter_two = ChapterFactory(textbook=textbook, number=2, title="The Water Cycle")
    moon = LessonFactory(chapter=chapter_one, order=1, title="The Moon")
    water = LessonFactory(chapter=chapter_two, order=1, title="The Water Cycle")
    ChunkFactory(lesson=moon, order=1, text="The Moon does not produce its own light.")
    ChunkFactory(lesson=moon, order=2, text="One cycle of phases takes about 29.5 days.")
    ChunkFactory(lesson=water, order=1, text="The water cycle moves water between oceans and land.")
    return textbook


@pytest.fixture
def version(book):
    corpus = CorpusVersion.objects.create(name="Retrieval corpus")
    corpus.textbooks.set([book])
    return corpus


def test_documents_for_corpus_excludes_held_out_lessons(book, version):
    held_out = book.chapters.first().lessons.first()
    version.held_out_lessons.set([held_out])

    documents = documents_for_corpus(version)

    # The held-out lesson holds two of the three chunks.
    assert len(documents) == 1
    assert held_out.id not in {doc.lesson_id for doc in documents}


def test_documents_for_corpus_honours_the_scope(book, version):
    documents = documents_for_corpus(version, max_chapter=1)

    assert {doc.chapter_number for doc in documents} == {1}


def test_documents_for_textbook(book):
    documents = documents_for_textbook(book, max_chapter=2)

    assert len(documents) == 3
    assert {doc.chapter_number for doc in documents} == {1, 2}


def test_search_corpus_ranks_the_matching_chunk_first(version):
    results = search_corpus(version.id, "moon light")

    assert results
    assert results[0][0] == version.textbooks.first().chapters.first().lessons.first().chunks.first().id


def test_the_artifact_and_the_database_give_the_same_ranking(version):
    from_the_database = search_corpus(version.id, "moon light")

    save_index_artifact(version, documents_for_corpus(version))
    from_the_artifact = search_corpus(version.id, "moon light")

    assert from_the_artifact == from_the_database


def test_the_artifact_is_used_when_it_exists(version):
    documents = documents_for_corpus(version)
    path = save_index_artifact(version, documents)

    assert path.exists()
    assert corpus_documents(version.id) == documents


def test_a_stale_artifact_is_rebuilt(version, book):
    save_index_artifact(version, documents_for_corpus(version))
    # A new chunk arrives after the artifact was written.
    ChunkFactory(
        lesson=book.chapters.first().lessons.first(),
        order=3,
        text="Tides are caused by the pull of the Moon.",
    )

    documents = corpus_documents(version.id)

    assert len(documents) == 4
