import pytest
from rest_framework.test import APIClient

from tests.factories import ChapterFactory, ChunkFactory, LessonFactory, TextbookFactory, UserFactory


@pytest.fixture
def api():
    """Anonymous API client."""
    return APIClient()


@pytest.fixture
def client_for(db):
    """client_for("teacher") -> an API client logged in as a new user with that role."""

    def make(role: str, **user_fields) -> APIClient:
        user = UserFactory(role=role, **user_fields)
        client = APIClient()
        client.force_authenticate(user)
        client.user = user
        return client

    return make


@pytest.fixture
def textbook(db):
    """A ready textbook with 2 chapters; chapter 1 has 2 lessons, the first with 2 chunks."""
    book = TextbookFactory(title="Earth Science")
    ch1 = ChapterFactory(textbook=book, number=1, title="Earth, the Moon, and the Sun")
    ch2 = ChapterFactory(textbook=book, number=2, title="Weather and Water")
    moon = LessonFactory(chapter=ch1, order=1, title="The Moon")
    LessonFactory(chapter=ch1, order=2, title="Seasons")
    LessonFactory(chapter=ch2, order=1, title="The Water Cycle")
    ChunkFactory(lesson=moon, order=1)
    ChunkFactory(lesson=moon, order=2, text="One cycle of phases takes about 29.5 days.")
    return book
