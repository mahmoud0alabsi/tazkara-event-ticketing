import base64

import pytest
from django.urls import reverse


def test_health_is_public(client):
    response = client.get("/api/v1/health/")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    assert reverse("health") == "/api/v1/health/"


@pytest.mark.parametrize(
    "header",
    ["Basic " + base64.b64encode(b"nobody@x.com:wrong").decode(), "Basic !!!"],
)
def test_health_ignores_invalid_credentials(client, header):
    response = client.get("/api/v1/health/", headers={"authorization": header})

    assert response.status_code == 200
