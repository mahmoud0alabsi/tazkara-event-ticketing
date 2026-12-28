import pytest
from django.urls import reverse

from apps.accounts.models import User

pytestmark = pytest.mark.django_db

PASSWORD = "a-long-test-password"


def add_user(client, email, password=PASSWORD):
    return client.post(
        reverse("admin:accounts_user_add"),
        {
            "email": email,
            "usable_password": "true",
            "password1": password,
            "password2": password,
        },
    )


def test_anonymous_is_sent_to_the_login_page(client):
    response = client.get("/admin/")

    assert response.status_code == 302
    assert response.url.startswith(reverse("admin:login"))


def test_log_in_through_the_admin_form(client, admin_user):
    response = client.post(
        reverse("admin:login") + "?next=/admin/",
        {"username": "Admin@Example.com", "password": "password"},
    )

    assert response.status_code == 302
    assert response.url == "/admin/"


def test_superuser_sees_the_index(admin_client):
    assert admin_client.get("/admin/").status_code == 200


def test_search_users_by_email(admin_client):
    User.objects.create_user("findme@x.com")
    User.objects.create_user("other@x.com")

    url = reverse("admin:accounts_user_changelist")

    response = admin_client.get(url, {"q": "FindMe"})

    assert response.status_code == 200
    assert [u.email for u in response.context["cl"].result_list] == ["findme@x.com"]


def test_add_user_by_email(admin_client):
    assert admin_client.get(reverse("admin:accounts_user_add")).status_code == 200

    response = add_user(admin_client, "New@X.com")

    assert response.status_code == 302
    assert User.objects.get(email="new@x.com").check_password(PASSWORD)


def test_duplicate_email_in_another_case_is_a_form_error(admin_client):
    User.objects.create_user("sam@x.com")

    response = add_user(admin_client, "SAM@x.com")

    assert response.status_code == 200
    assert "email" in response.context["adminform"].form.errors
    assert User.objects.filter(email="sam@x.com").count() == 1


def test_weak_password_is_a_form_error(admin_client):
    response = add_user(admin_client, "weak@x.com", password="12345678")

    assert response.status_code == 200
    assert "password2" in response.context["adminform"].form.errors
    assert not User.objects.filter(email="weak@x.com").exists()


def test_edit_user(admin_client):
    user = User.objects.create_user("sam@x.com", PASSWORD)
    url = reverse("admin:accounts_user_change", args=[user.pk])
    assert admin_client.get(url).status_code == 200

    response = admin_client.post(
        url,
        {
            "email": "Sam.New@X.com",
            "is_active": "on",
            "date_joined_0": "2026-01-01",
            "date_joined_1": "00:00:00",
        },
    )

    assert response.status_code == 302
    user.refresh_from_db()
    assert user.email == "sam.new@x.com"
    assert user.check_password(PASSWORD)
