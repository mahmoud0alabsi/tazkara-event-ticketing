"""Register, log in, call me, refresh and log out."""

from datetime import timedelta

import pytest
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.urls import reverse
from rest_framework_simplejwt.token_blacklist.models import OutstandingToken
from rest_framework_simplejwt.tokens import AccessToken, RefreshToken

from apps.accounts.models import User
from apps.accounts.serializers import LoginSerializer, RegisterSerializer

pytestmark = pytest.mark.django_db

PASSWORD = "a-Long-test-passphrase-42"
NEW_ACCOUNT = {"email": "ann@x.com", "full_name": "Ann Lee", "password": PASSWORD}


def post(client, route, data, **extra):
    return client.post(reverse(route), data, content_type="application/json", **extra)


def me(client, token):
    return client.get(reverse("auth-me"), headers={"authorization": f"Bearer {token}"})


@pytest.fixture
def user():
    return User.objects.create_user("ann@x.com", PASSWORD, full_name="Ann Lee")


def log_in(client, email="ann@x.com", password=PASSWORD):
    return post(client, "auth-login", {"email": email, "password": password})


def test_register_login_me_refresh_logout(client):
    response = post(client, "auth-register", NEW_ACCOUNT)
    assert response.status_code == 201
    created = User.objects.get()
    body = {"id": created.pk, "email": "ann@x.com", "full_name": "Ann Lee"}
    assert response.json() == body

    tokens = log_in(client).json()
    assert set(tokens) == {"access", "refresh"}
    assert me(client, tokens["access"]).json() == {**body, "organizer_status": None}

    refresh = {"refresh": tokens["refresh"]}
    response = post(client, "auth-refresh", refresh)
    assert response.status_code == 200
    assert list(response.json()) == ["access"]
    assert me(client, response.json()["access"]).status_code == 200

    response = post(client, "auth-logout", refresh)
    assert response.status_code == 204
    assert not response.content
    for route in ("auth-refresh", "auth-logout"):
        assert post(client, route, refresh).status_code == 401


@pytest.mark.parametrize("field", ["email", "full_name", "password"])
def test_registration_requires_every_field(client, field):
    data = {k: v for k, v in NEW_ACCOUNT.items() if k != field}

    response = post(client, "auth-register", data)

    assert response.status_code == 400
    assert list(response.json()["fields"]) == [field]


@pytest.mark.parametrize(
    "password",
    ["short-1", "password123", "8294017365", "christopher@x.com", "Montgomery1"],
    ids=["short", "common", "numeric", "like-email", "like-name"],
)
def test_registration_refuses_weak_passwords(client, password):
    data = {
        "email": "christopher@x.com",
        "full_name": "Montgomery",
        "password": password,
    }

    response = post(client, "auth-register", data)

    assert response.status_code == 400
    assert list(response.json()["fields"]) == ["password"]
    assert not User.objects.exists()


def test_email_is_unique_ignoring_case(client, user):
    response = post(client, "auth-register", {**NEW_ACCOUNT, "email": "ANN@X.com"})

    assert response.status_code == 400
    assert list(response.json()["fields"]) == ["email"]


def test_email_taken_after_the_check_is_a_validation_error(client, monkeypatch, user):
    # As when two requests register the same address at once.
    monkeypatch.setattr(RegisterSerializer, "validate_email", lambda self, email: email)

    response = post(client, "auth-register", NEW_ACCOUNT)

    assert response.status_code == 400
    assert list(response.json()["fields"]) == ["email"]


def test_registration_grants_no_rights(client):
    data = {
        **NEW_ACCOUNT,
        "is_staff": True,
        "is_superuser": True,
        "groups": [1],
        "role": "organizer",
    }

    assert post(client, "auth-register", data).status_code == 201

    created = User.objects.get()
    assert not created.is_staff
    assert not created.is_superuser
    assert not created.groups.exists()
    assert not created.user_permissions.exists()


def test_login_ignores_email_case(client, user):
    assert log_in(client, email="ANN@X.com").status_code == 200


def test_spaces_are_part_of_the_password(client):
    password = f"  {PASSWORD}  "
    post(client, "auth-register", {**NEW_ACCOUNT, "password": password})

    assert log_in(client, password=password).status_code == 200
    assert log_in(client, password=PASSWORD).status_code == 401


def test_wrong_password_and_unknown_email_answer_the_same(client, user):
    wrong = log_in(client, password="not-the-password")
    unknown = log_in(client, email="nobody@x.com")

    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()


def test_token_lifetimes(client, user):
    tokens = log_in(client).json()

    for token, lifetime in (
        (AccessToken(tokens["access"]), timedelta(minutes=15)),
        (RefreshToken(tokens["refresh"]), timedelta(days=7)),
    ):
        assert token["exp"] - token["iat"] == lifetime.total_seconds()


@pytest.mark.parametrize("change", ["deactivate", "delete"])
def test_refresh_is_refused_for_a_gone_user(client, user, change):
    refresh = log_in(client).json()["refresh"]
    if change == "delete":
        user.delete()
    else:
        User.objects.update(is_active=False)

    response = post(client, "auth-refresh", {"refresh": refresh})

    assert response.status_code == 401
    assert set(response.json()) == {"code", "detail", "fields"}


def change_password(user):
    user = User.objects.get(pk=user.pk)
    user.set_password("another-Long-passphrase-43")
    user.save()


def assert_refused(client, tokens):
    assert me(client, tokens["access"]).status_code == 401
    response = post(client, "auth-refresh", {"refresh": tokens["refresh"]})
    assert response.status_code == 401
    assert set(response.json()) == {"code", "detail", "fields"}


def test_a_password_change_ends_earlier_sessions(client, user):
    tokens = log_in(client).json()

    change_password(user)

    assert_refused(client, tokens)


def test_an_admin_password_change_ends_earlier_sessions(client, admin_client, user):
    tokens = log_in(client).json()

    response = admin_client.post(
        reverse("admin:auth_user_password_change", args=[user.pk]),
        {
            "usable_password": "true",
            "password1": "another-Long-passphrase-43",
            "password2": "another-Long-passphrase-43",
        },
    )

    assert response.status_code == 302
    assert_refused(client, tokens)


def test_a_password_change_during_login_refuses_its_tokens(client, user, monkeypatch):
    def get_token(cls, authenticated):
        # After the old password was accepted, before the token exists.
        change_password(authenticated)
        return RefreshToken.for_user(authenticated)

    monkeypatch.setattr(LoginSerializer, "get_token", classmethod(get_token))

    response = log_in(client)

    assert response.status_code == 200
    assert_refused(client, response.json())


def test_admin_does_not_show_refresh_tokens(client, admin_client, user):
    log_in(client)
    pk = OutstandingToken.objects.get().pk

    for path in ("", f"{pk}/change/"):
        url = f"/admin/token_blacklist/outstandingtoken/{path}"
        assert admin_client.get(url).status_code == 404


@pytest.mark.parametrize("authorization", [None, "Bearer nonsense", "Bearer a b"])
def test_me_needs_a_valid_token(client, authorization):
    headers = {"authorization": authorization} if authorization else {}

    response = client.get(reverse("auth-me"), headers=headers)

    assert response.status_code == 401
    assert response["WWW-Authenticate"].startswith("Bearer")
    assert set(response.json()) == {"code", "detail", "fields"}


def test_session_sign_in_is_not_accepted(client, user):
    client.force_login(user)

    assert client.get(reverse("auth-me")).status_code == 401


def test_a_stale_token_does_not_block_login(client, user):
    response = post(
        client,
        "auth-login",
        {"email": "ann@x.com", "password": PASSWORD},
        headers={"authorization": "Bearer nonsense"},
    )

    assert response.status_code == 200


@pytest.mark.django_db(transaction=True)
def test_migration_joins_first_and_last_names():
    old, new = ("accounts", "0001_initial"), ("accounts", "0002_user_full_name")
    executor = MigrationExecutor(connection)
    leaves = executor.loader.graph.leaf_nodes()
    try:
        executor.migrate([old])
        OldUser = executor.loader.project_state([old]).apps.get_model(*old[:1], "User")
        OldUser.objects.create(email="a@x.com", first_name="Ann", last_name="Lee")
        OldUser.objects.create(email="b@x.com", last_name="Lee")
        OldUser.objects.create(email="c@x.com")

        executor = MigrationExecutor(connection)
        executor.migrate([new])

        names = dict(User.objects.values_list("email", "full_name"))
        assert names == {"a@x.com": "Ann Lee", "b@x.com": "Lee", "c@x.com": ""}
    finally:
        MigrationExecutor(connection).migrate(leaves)
