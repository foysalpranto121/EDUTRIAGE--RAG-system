"""Which system answers students, and which corpus their questions search."""

import pytest

from apps.curriculum.models import CorpusVersion
from pipeline_adapter.context import resolve_corpus_version
from pipeline_adapter.registry import tutor_system
from tests.factories import SystemConfigFactory, TextbookFactory

pytestmark = pytest.mark.django_db


def test_the_mock_answers_students_unless_the_real_pipeline_runs(settings):
    settings.PIPELINE_MODE = "mock"
    assert tutor_system() == ("mock", "Mock pipeline")


def test_edutriage_answers_students_in_real_mode(settings):
    settings.PIPELINE_MODE = "real"
    SystemConfigFactory(key="edutriage", name="EduTriage (ours)")
    assert tutor_system() == ("edutriage", "EduTriage (ours)")


def test_a_question_asked_in_real_mode_goes_to_edutriage(settings, monkeypatch):
    from rest_framework.test import APIClient

    from apps.tutor.models import PipelineRun
    from apps.tutor.views import ConversationViewSet
    from tests.factories import ChapterFactory, UserFactory

    settings.PIPELINE_MODE = "real"
    monkeypatch.setattr(ConversationViewSet, "_enqueue", staticmethod(lambda run: None))
    student = UserFactory(role="student")
    chapter = ChapterFactory()
    client = APIClient()
    client.force_authenticate(student)

    response = client.post(
        "/api/v1/conversations/",
        {
            "textbook_id": chapter.textbook_id,
            "scope_max_chapter": chapter.number,
            "question": "Why is the sky blue?",
        },
        format="json",
    )

    assert response.status_code == 201, response.content
    assert PipelineRun.objects.get().system_key == "edutriage"


def test_a_textbook_searches_its_ready_corpus_first_then_its_newest_draft():
    textbook = TextbookFactory()
    draft = CorpusVersion.objects.create(name="public import (draft)")
    draft.textbooks.set([textbook])
    failed = CorpusVersion.objects.create(name="failed build", status=CorpusVersion.Status.FAILED)
    failed.textbooks.set([textbook])
    assert resolve_corpus_version(textbook) == draft

    ready = CorpusVersion.objects.create(name="frozen", status=CorpusVersion.Status.READY)
    ready.textbooks.set([textbook])
    assert resolve_corpus_version(textbook) == ready
    assert resolve_corpus_version(textbook, corpus_version_id=draft.pk) == draft
