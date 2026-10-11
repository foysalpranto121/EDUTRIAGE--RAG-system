import pytest

from apps.accounts.models import User
from tests.factories import PASSWORD, UserFactory

pytestmark = pytest.mark.django_db

REGISTER = "/api/v1/auth/register/"
TOKEN = "/api/v1/auth/token/"
REFRESH = "/api/v1/auth/token/refresh/"
ME = "/api/v1/auth/me/"


def register_body(**overrides):
    body = {
        "display_name": "Asha Rahman",
        "email": "Asha@Example.com",
        "password": PASSWORD,
        "grade_level": 7,
        "institution": "Dhaka Model School",
    }
    return body | overrides


def test_register_creates_a_student(api):
    res = api.post(REGISTER, register_body(role="admin"))

    assert res.status_code == 201
    assert res.json() == {
        "id": res.json()["id"],
        "email": "asha@example.com",
        "display_name": "Asha Rahman",
        "role": "student",
        "grade_level": 7,
        "institution": "Dhaka Model School",
    }
    user = User.objects.get(email="asha@example.com")
    assert user.role == User.Role.STUDENT
    assert user.check_password(PASSWORD)


def test_register_blank_institution_is_null(api):
    res = api.post(REGISTER, register_body(institution="", grade_level=None))

    assert res.status_code == 201
    assert res.json()["institution"] is None
    assert res.json()["grade_level"] is None


def test_register_rejects_duplicate_email_case_insensitively(api):
    UserFactory(email="asha@example.com")

    res = api.post(REGISTER, register_body(email="ASHA@example.com"))

    assert res.status_code == 400
    body = res.json()
    assert body["code"] == "validation_error"
    assert body["message"] == "Check the highlighted fields."
    assert body["field_errors"]["email"] == ["An account with this email already exists."]


def test_register_validates_password_and_name(api):
    res = api.post(REGISTER, register_body(password="short", display_name="  "))

    assert res.status_code == 400
    errors = res.json()["field_errors"]
    assert errors["display_name"] == ["Enter your name."]
    assert "password" not in errors  # object-level checks run only after field checks pass

    res = api.post(REGISTER, register_body(password="short"))
    assert res.status_code == 400
    assert any("too short" in m for m in res.json()["field_errors"]["password"])


def test_login_returns_token_pair_and_me_works_with_bearer(api):
    UserFactory(email="teacher@example.com", role=User.Role.TEACHER)

    res = api.post(TOKEN, {"email": "Teacher@Example.com", "password": PASSWORD})

    assert res.status_code == 200
    tokens = res.json()
    assert set(tokens) == {"access", "refresh"}

    api.credentials(HTTP_AUTHORIZATION=f"Bearer {tokens['access']}")
    me = api.get(ME)
    assert me.status_code == 200
    assert me.json()["email"] == "teacher@example.com"
    assert me.json()["role"] == "teacher"


def test_login_with_wrong_password_gives_one_generic_error(api):
    UserFactory(email="teacher@example.com")

    wrong_password = api.post(TOKEN, {"email": "teacher@example.com", "password": "nope"})
    unknown_email = api.post(TOKEN, {"email": "nobody@example.com", "password": "nope"})

    for res in (wrong_password, unknown_email):
        assert res.status_code == 401
        assert res.json() == {"code": "invalid_credentials", "message": "Email or password is incorrect."}


def test_inactive_user_cannot_log_in(api):
    UserFactory(email="gone@example.com", is_active=False)

    res = api.post(TOKEN, {"email": "gone@example.com", "password": PASSWORD})

    assert res.status_code == 401


def test_refresh_returns_new_access_token(api):
    UserFactory(email="s@example.com")
    refresh = api.post(TOKEN, {"email": "s@example.com", "password": PASSWORD}).json()["refresh"]

    res = api.post(REFRESH, {"refresh": refresh})

    assert res.status_code == 200
    assert "access" in res.json()


def test_refresh_with_bad_token_is_401_in_api_format(api):
    res = api.post(REFRESH, {"refresh": "not-a-token"})

    assert res.status_code == 401
    assert res.json()["code"] == "token_not_valid"
    assert res.json()["message"]


def test_me_requires_authentication(api):
    res = api.get(ME)

    assert res.status_code == 401
    assert res.json()["code"] == "not_authenticated"


def test_me_rejects_garbage_bearer_token(api):
    api.credentials(HTTP_AUTHORIZATION="Bearer garbage")

    res = api.get(ME)

    assert res.status_code == 401
    assert res.json()["code"] == "token_not_valid"


def test_superuser_defaults_to_admin_role():
    user = User.objects.create_superuser("root@example.com", PASSWORD, display_name="Root")

    assert user.role == User.Role.ADMIN
    assert user.has_role(User.Role.RESEARCHER)
