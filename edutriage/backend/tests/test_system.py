import io

import pytest
from django.core.management import CommandError, call_command

from apps.accounts.models import User
from apps.curriculum.models import Chunk, CorpusVersion, SuggestedQuestion, Textbook
from tests.factories import UserFactory

pytestmark = pytest.mark.django_db


def test_health_reports_postgres(client_for):
    res = client_for("researcher").get("/api/v1/system/health/")

    assert res.status_code == 200
    body = res.json()
    assert body["mock"] is False  # real measurements, so the frontend hides its "simulated" banner
    assert body["database"]["status"] == "ok"
    assert body["database"]["engine"].startswith("PostgreSQL ")
    assert body["database"]["size_mb"] > 0
    assert body["worker"]["status"] == "offline"
    assert body["llm_server"]["status"] == "not_started"
    assert body["queue"] == {"running": None, "waiting": []}


def test_seed_demo_is_idempotent_and_demo_login_works(api):
    call_command("seed_demo", force=True, stdout=io.StringIO())
    call_command("seed_demo", force=True, stdout=io.StringIO())

    assert User.objects.count() == 6
    assert Textbook.objects.filter(status=Textbook.Status.READY).count() == 5
    assert Chunk.objects.count() == 30
    assert SuggestedQuestion.objects.count() == 13
    held_out = CorpusVersion.objects.get(name="TQA S4 hold-out 10% · v1").held_out_lessons.count()
    assert held_out == 2  # 10% of the 17 TQA lessons
    admin = User.objects.get(email="admin@edutriage.dev")
    assert admin.is_superuser and admin.role == User.Role.ADMIN

    res = api.post("/api/v1/auth/token/", {"email": "student@edutriage.dev", "password": "demo1234"})
    assert res.status_code == 200


def test_seed_demo_refuses_without_debug(settings):
    settings.DEBUG = False

    with pytest.raises(CommandError):
        call_command("seed_demo")


def test_root_page_links_to_the_app_docs_and_admin(client, settings):
    settings.FRONTEND_URL = "http://localhost:5173"

    res = client.get("/")

    assert res.status_code == 200
    html = res.content.decode()
    assert 'href="http://localhost:5173"' in html
    assert 'href="/api/v1/docs/"' in html
    assert 'href="/admin/"' in html


def test_schema_and_swagger_are_served(api):
    schema = api.get("/api/v1/schema/")
    docs = api.get("/api/v1/docs/")

    assert schema.status_code == 200
    assert b"/api/v1/textbooks/{id}/structure/" in schema.content
    assert docs.status_code == 200


@pytest.mark.parametrize(
    "url", ["/admin/accounts/user/", "/admin/accounts/user/add/", "/admin/curriculum/textbook/"]
)
def test_admin_pages_render(client, url):
    client.force_login(UserFactory(role=User.Role.ADMIN, is_staff=True, is_superuser=True))

    assert client.get(url).status_code == 200


def test_admin_user_change_page_renders(client):
    admin = UserFactory(role=User.Role.ADMIN, is_staff=True, is_superuser=True)
    client.force_login(admin)

    assert client.get(f"/admin/accounts/user/{admin.pk}/change/").status_code == 200
