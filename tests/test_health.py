import pytest
from django.urls import reverse
from rest_framework.authentication import BasicAuthentication
from rest_framework.test import APIClient
from rest_framework.views import APIView


def test_health_is_public():
    # No django_db mark: the test fails if the view touches the database.
    response = APIClient().get(reverse("health"))

    assert reverse("health") == "/api/v1/health/"
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_health_ignores_invalid_credentials(monkeypatch):
    # The default SessionAuthentication never reads this header, so make the
    # default one that does: the view must still opt out.
    monkeypatch.setattr(APIView, "authentication_classes", [BasicAuthentication])

    response = APIClient().get(reverse("health"), HTTP_AUTHORIZATION="Basic not valid")

    assert response.status_code == 200


@pytest.mark.parametrize("accept", ["text/plain", "text/html"])
def test_health_answers_any_accept_header(accept):
    response = APIClient().get(reverse("health"), HTTP_ACCEPT=accept)

    assert response.status_code == 200
    assert response["Content-Type"] == "application/json"
    assert response.json() == {"status": "ok"}


def test_health_ignores_the_session_cookie():
    # No django_db mark: session authentication would query the database.
    client = APIClient()
    client.cookies["sessionid"] = "x" * 32

    response = client.get(reverse("health"))

    assert response.status_code == 200
