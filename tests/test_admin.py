import pytest
from django.urls import reverse

from apps.accounts.models import User

pytestmark = pytest.mark.django_db

PASSWORD = "a-Long-test-passphrase-42"
DUPLICATE_MESSAGE = "A user with that email already exists."


@pytest.fixture
def superuser():
    return User.objects.create_superuser("boss@x.com", PASSWORD)


@pytest.fixture
def admin(client, superuser):
    client.force_login(superuser)
    return client


def add_user(client, email):
    return client.post(
        reverse("admin:accounts_user_add"),
        {
            "email": email,
            "usable_password": "true",
            "password1": PASSWORD,
            "password2": PASSWORD,
        },
    )


def change_data(user, email):
    return {
        "email": email,
        "is_active": "on",
        "date_joined_0": user.date_joined.strftime("%Y-%m-%d"),
        "date_joined_1": user.date_joined.strftime("%H:%M:%S"),
    }


def test_anonymous_is_sent_to_login(client):
    response = client.get("/admin/")

    assert response.status_code == 302
    assert response.url.startswith(reverse("admin:login"))


@pytest.mark.parametrize("email", ["boss@x.com", "BOSS@X.COM", "Boss@x.Com"])
def test_superuser_logs_in_with_email_in_any_case(client, superuser, email):
    response = client.post(
        "/admin/login/?next=/admin/", {"username": email, "password": PASSWORD}
    )

    assert response.status_code == 302
    assert response.url == "/admin/"
    assert client.get("/admin/").status_code == 200


def test_non_staff_cannot_open_admin(client):
    client.force_login(User.objects.create_user("ann@x.com", PASSWORD))

    response = client.get("/admin/")

    assert response.status_code == 302
    assert response.url.startswith(reverse("admin:login"))


def test_user_list_and_search(admin):
    User.objects.create_user("ann@x.com", PASSWORD)
    User.objects.create_user("bob@x.com", PASSWORD)

    url = reverse("admin:accounts_user_changelist")
    assert admin.get(url).status_code == 200
    response = admin.get(url, {"q": "ANN@"})

    assert [u.email for u in response.context["cl"].result_list] == ["ann@x.com"]


def test_add_user(admin):
    assert admin.get(reverse("admin:accounts_user_add")).status_code == 200

    response = add_user(admin, "New@X.com")

    assert response.status_code == 302
    assert User.objects.get(email="new@x.com").check_password(PASSWORD)


def test_add_case_duplicate_shows_form_error(admin):
    response = add_user(admin, "BOSS@X.com")

    assert response.status_code == 200
    assert DUPLICATE_MESSAGE in response.content.decode()
    assert User.objects.count() == 1


def test_edit_user(admin):
    user = User.objects.create_user("ann@x.com", PASSWORD)
    url = reverse("admin:accounts_user_change", args=[user.pk])
    assert admin.get(url).status_code == 200

    response = admin.post(url, change_data(user, "Anna@X.com"))

    assert response.status_code == 302
    user.refresh_from_db()
    assert user.email == "anna@x.com"
    assert user.check_password(PASSWORD)


def test_edit_to_case_duplicate_shows_form_error(admin):
    user = User.objects.create_user("ann@x.com", PASSWORD)
    url = reverse("admin:accounts_user_change", args=[user.pk])

    response = admin.post(url, change_data(user, "BOSS@X.com"))

    assert response.status_code == 200
    assert DUPLICATE_MESSAGE in response.content.decode()
    user.refresh_from_db()
    assert user.email == "ann@x.com"
