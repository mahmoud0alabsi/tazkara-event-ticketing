"""Tests against real services. Skipped unless tests.settings is given their URLs."""

import os

import pytest
from django.db import connection

needs_database = pytest.mark.skipif(
    not os.environ.get("TEST_DATABASE_URL"), reason="TEST_DATABASE_URL is not set"
)
needs_redis = pytest.mark.skipif(
    not os.environ.get("TEST_REDIS_URL"), reason="TEST_REDIS_URL is not set"
)


@needs_database
def test_tests_run_on_postgresql():
    assert connection.vendor == "postgresql"


@needs_database
@needs_redis
@pytest.mark.django_db
def test_health_is_ok_with_real_services(client):
    response = client.get("/api/v1/health/")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "database": "ok", "redis": "ok"}
