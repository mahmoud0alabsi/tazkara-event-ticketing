"""Asking for a reset link and using it."""

import re
from datetime import datetime, timedelta
from urllib.parse import parse_qs, urlsplit

import pytest
from django.contrib.auth.tokens import default_token_generator
from django.urls import reverse

from apps.accounts.models import User
from apps.accounts.tasks import send_password_reset_email

pytestmark = pytest.mark.django_db

PASSWORD = "a-Long-test-passphrase-42"
NEW_PASSWORD = "another-Long-passphrase-43"


def post(client, route, data):
    return client.post(reverse(route), data, content_type="application/json")


@pytest.fixture
def user():
    return User.objects.create_user("ann@x.com", PASSWORD, full_name="Ann Lee")


def link_in(message):
    url = urlsplit(re.search(r"http\S+", message.body).group())
    assert f"{url.scheme}://{url.netloc}{url.path}" == (
        "http://front.example/reset-password"
    )
    return {name: values[0] for name, values in parse_qs(url.query).items()}


@pytest.fixture
def link(user, mailoutbox):
    send_password_reset_email(user.email)
    return link_in(mailoutbox[-1])


def confirm(client, link, password=NEW_PASSWORD):
    data = {**link, "new_password": password}
    return post(client, "auth-password-reset-confirm", data)


def test_request_sends_a_link_to_an_active_account(client, user, mailoutbox):
    response = post(client, "auth-password-reset", {"email": "ANN@X.com"})

    assert response.status_code == 204
    [message] = mailoutbox
    assert message.to == ["ann@x.com"]
    assert message.from_email == "noreply@tazkara.test"
    assert set(link_in(message)) == {"uid", "token"}


@pytest.mark.parametrize("state", ["unknown", "inactive", "no-password"])
def test_request_answers_the_same_and_sends_nothing(client, user, mailoutbox, state):
    email = user.email
    if state == "unknown":
        email = "nobody@x.com"
    elif state == "inactive":
        User.objects.update(is_active=False)
    else:
        user.set_unusable_password()
        user.save()

    response = post(client, "auth-password-reset", {"email": email})

    assert response.status_code == 204
    assert not response.content
    assert not mailoutbox


def test_link_works_once(client, user, link):
    assert confirm(client, link).status_code == 204
    user.refresh_from_db()
    assert user.check_password(NEW_PASSWORD)

    response = confirm(client, link, "yet-another-passphrase-44")

    assert response.status_code == 400
    assert list(response.json()["fields"]) == ["token"]
    user.refresh_from_db()
    assert user.check_password(NEW_PASSWORD)


def test_link_expires(client, link, monkeypatch):
    later = datetime.now() + timedelta(hours=1, seconds=5)
    monkeypatch.setattr(default_token_generator, "_now", lambda: later)

    assert confirm(client, link).status_code == 400


@pytest.mark.parametrize(
    "change",
    [
        {"token": "abc-123"},
        {"token": "nonsense"},
        {"uid": "!!!"},
        {"uid": "YWJj"},  # "abc"
        {"uid": "OTk5OTk5"},  # no such user
        {"uid": "OTk5OTk5OTk5OTk5OTk5OTk5OTk5OTk5OTk5"},  # too big for the database
    ],
)
def test_altered_link_is_refused(client, user, link, change):
    response = confirm(client, {**link, **change})

    assert response.status_code == 400
    assert list(response.json()["fields"]) == ["token"]


def test_weak_password_leaves_the_link_usable(client, link):
    response = confirm(client, link, "short")

    assert response.status_code == 400
    assert list(response.json()["fields"]) == ["new_password"]
    assert confirm(client, link).status_code == 204


def test_reset_ends_earlier_sessions(client, user, link):
    credentials = {"email": user.email, "password": PASSWORD}
    tokens = [post(client, "auth-login", credentials).json() for _ in range(2)]
    # One is already logged out, which must not get in the way.
    post(client, "auth-logout", {"refresh": tokens[0]["refresh"]})

    assert confirm(client, link).status_code == 204

    for pair in tokens:
        data = {"refresh": pair["refresh"]}
        assert post(client, "auth-refresh", data).status_code == 401


@pytest.mark.parametrize(
    ("route", "limit"),
    [
        ("auth-login", 10),
        ("auth-register", 10),
        ("auth-password-reset", 5),
        ("auth-password-reset-confirm", 5),
    ],
)
def test_rate_limits_ignore_forwarded_for(client, route, limit):
    def attempt(number):
        return client.post(
            reverse(route),
            {},
            content_type="application/json",
            headers={"x-forwarded-for": f"10.0.0.{number}"},
        )

    for number in range(limit):
        assert attempt(number).status_code == 400

    response = attempt(limit)

    assert response.status_code == 429
    assert response.json()["code"] == "throttled"
