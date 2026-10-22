import pytest
from rest_framework.test import APIClient

from apps.curriculum.models import CorpusVersion
from tests.factories import ChapterFactory, ChunkFactory, LessonFactory, TextbookFactory, UserFactory


@pytest.fixture(autouse=True)
def isolated_data_dir(settings, tmp_path):
    """Keep index artifacts, uploads and queues out of the developer's data dir.

    Every test gets its own DATA_DIR, and the in-process retriever cache is
    dropped so one test's corpus never leaks into the next one.
    """
    settings.DATA_DIR = tmp_path
    settings.MEDIA_ROOT = tmp_path / "media"
    # Evaluator paths are computed from the real DATA_DIR at startup; never let a test pick up
    # evaluator weights a developer has downloaded. Tests that need one set it explicitly.
    settings.EVALUATION_NLI_MODEL_DIR = tmp_path / "evaluation" / "nli"
    settings.EVALUATION_ALIGN_CHECKPOINT = tmp_path / "evaluation" / "alignscore" / "AlignScore-large.ckpt"
    settings.EVALUATION_ALIGN_BASE_MODEL = tmp_path / "evaluation" / "roberta-large"
    settings.EVALUATION_JUDGE_MODEL_PATH = tmp_path / "evaluation" / "judge" / "judge.gguf"

    from apps.curriculum.retrieval import clear_retriever_cache
    from pipeline_adapter.nli import reset_cache as reset_nli_cache

    clear_retriever_cache()
    reset_nli_cache()
    yield
    clear_retriever_cache()
    reset_nli_cache()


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
def client_as(db):
    """client_as(user) -> an API client logged in as an existing user."""

    def make(user) -> APIClient:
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


@pytest.fixture
def corpus(db, textbook):
    """A corpus version over the demo textbook."""
    version = CorpusVersion.objects.create(name="Test corpus v1")
    version.textbooks.set([textbook])
    return version
