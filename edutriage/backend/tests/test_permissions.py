"""The permission matrix of plan §7.5 for the endpoints that exist so far. Admins pass every check."""

import pytest

from apps.curriculum.models import CorpusVersion, IngestionJob

pytestmark = pytest.mark.django_db

ROLES = ["student", "teacher", "researcher", "annotator", "admin"]


def allowed_for(*roles):
    return {role: role in roles or role == "admin" for role in ROLES}


EVERYONE = allowed_for(*ROLES)
CURRICULUM_STAFF = allowed_for("teacher", "researcher")
RESEARCHERS = allowed_for("researcher")


@pytest.fixture
def ids(textbook):
    corpus = CorpusVersion.objects.create(name="Corpus")
    corpus.textbooks.set([textbook])
    lesson = textbook.chapters.get(number=1).lessons.get(title="The Moon")
    return {
        "textbook": textbook.id,
        "lesson": lesson.id,
        "chunk": lesson.chunks.first().id,
        "corpus": corpus.id,
        "job": IngestionJob.objects.create(textbook=textbook).id,
    }


CASES = [
    ("get", "auth/me/", None, EVERYONE),
    ("get", "textbooks/", None, EVERYONE),
    ("get", "textbooks/{textbook}/structure/", None, EVERYONE),
    ("get", "textbooks/{textbook}/glossary/", None, EVERYONE),
    ("get", "textbooks/{textbook}/suggested-questions/", None, EVERYONE),
    ("get", "lessons/{lesson}/", None, EVERYONE),
    ("get", "chunks/{chunk}/", None, EVERYONE),
    ("post", "textbooks/", {"title": "New", "subject": "Biology"}, CURRICULUM_STAFF),
    ("patch", "textbooks/{textbook}/", {"title": "Renamed"}, CURRICULUM_STAFF),
    ("get", "ingestion-jobs/{job}/", None, CURRICULUM_STAFF),
    ("get", "corpus-versions/", None, CURRICULUM_STAFF),
    ("post", "corpus-versions/", {"name": "New", "textbook_ids": ["{textbook}"]}, RESEARCHERS),
    ("get", "system/health/", None, RESEARCHERS),
]


def _fill(value, ids):
    if isinstance(value, str):
        return value.format(**ids)
    if isinstance(value, list):
        return [int(_fill(v, ids)) if isinstance(v, str) else v for v in value]
    if isinstance(value, dict):
        return {k: _fill(v, ids) for k, v in value.items()}
    return value


@pytest.mark.parametrize("method,path,body,expected", CASES, ids=[f"{m} {p}" for m, p, _, _ in CASES])
@pytest.mark.parametrize("role", ROLES)
def test_permission_matrix(client_for, ids, role, method, path, body, expected):
    client = client_for(role)
    url = "/api/v1/" + _fill(path, ids)

    res = getattr(client, method)(url, _fill(body, ids)) if body is not None else getattr(client, method)(url)

    if expected[role]:
        assert res.status_code in (200, 201), res.json()
    else:
        assert res.status_code == 403
        assert res.json() == {
            "code": "permission_denied",
            "message": "You don't have access to this resource.",
        }


@pytest.mark.parametrize("path", ["auth/me/", "textbooks/", "corpus-versions/", "system/health/"])
def test_anonymous_requests_get_401(api, path):
    res = api.get("/api/v1/" + path)

    assert res.status_code == 401
    assert res.json()["code"] == "not_authenticated"
