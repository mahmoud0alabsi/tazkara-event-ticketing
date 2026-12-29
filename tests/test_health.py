import base64
from unittest.mock import MagicMock

import pytest
from django.db import OperationalError
from django.urls import reverse
from redis.exceptions import ConnectionError, TimeoutError

from apps.core import health

ALL_OK = {"status": "ok", "database": "ok", "redis": "ok"}


@pytest.fixture
def services_up(monkeypatch):
    monkeypatch.setattr(health, "check_database", lambda: True)
    monkeypatch.setattr(health, "check_redis", lambda: True)


def test_health_is_public(client, services_up):
    response = client.get("/api/v1/health/")

    assert response.status_code == 200
    assert response.json() == ALL_OK
    assert reverse("health") == "/api/v1/health/"


@pytest.mark.parametrize(
    "header",
    ["Basic " + base64.b64encode(b"nobody@x.com:wrong").decode(), "Basic !!!"],
)
def test_health_ignores_invalid_credentials(client, services_up, header):
    response = client.get("/api/v1/health/", headers={"authorization": header})

    assert response.status_code == 200


@pytest.mark.parametrize("failed", ["database", "redis"])
def test_health_reports_the_service_that_is_down(
    client, services_up, monkeypatch, failed
):
    monkeypatch.setattr(health, f"check_{failed}", lambda: False)

    response = client.get("/api/v1/health/")

    assert response.status_code == 503
    assert response.json() == {
        **ALL_OK,
        "status": "unavailable",
        failed: "unavailable",
    }


def fake_redis(monkeypatch):
    redis = MagicMock()
    monkeypatch.setattr(health, "Redis", redis)
    return redis


def test_check_redis_pings_with_short_timeouts_and_no_retries(monkeypatch):
    redis = fake_redis(monkeypatch)

    assert health.check_redis() is True
    redis.from_url.return_value.__enter__.return_value.ping.assert_called_once()
    options = redis.from_url.call_args.kwargs
    assert options["socket_timeout"] == 2
    assert options["socket_connect_timeout"] == 2
    assert options["retry"].get_retries() == 0


@pytest.mark.parametrize("error", [ConnectionError, TimeoutError])
def test_check_redis_is_false_when_redis_fails(monkeypatch, error):
    redis = fake_redis(monkeypatch)
    redis.from_url.return_value.__enter__.return_value.ping.side_effect = error

    assert health.check_redis() is False


@pytest.mark.django_db
def test_check_database_is_true_when_the_database_answers():
    assert health.check_database() is True


def test_check_database_is_false_on_a_database_error(monkeypatch):
    connection = MagicMock()
    connection.cursor.side_effect = OperationalError
    monkeypatch.setattr(health, "connection", connection)

    assert health.check_database() is False
