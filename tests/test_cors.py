"""Which origins a browser may call the API from."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

BASE_DIR = Path(__file__).resolve().parent.parent
LISTED = "http://front.example"
ALLOW_ORIGIN = "access-control-allow-origin"

PRINT_ORIGINS = """
import environ

environ.Env.read_env = lambda *args, **kwargs: None  # ignore any local .env

from config import settings

print(settings.CORS_ALLOWED_ORIGINS)
"""


def preflight(client, origin, path="/api/v1/health/"):
    headers = {"origin": origin, "access-control-request-method": "GET"}
    return client.options(path, headers=headers)


def test_preflight_from_a_listed_origin_gets_cors_headers(client, settings):
    settings.CORS_ALLOWED_ORIGINS = [LISTED]

    response = preflight(client, LISTED)

    assert response.status_code == 200
    assert response[ALLOW_ORIGIN] == LISTED
    assert "GET" in response["access-control-allow-methods"]
    assert "access-control-allow-credentials" not in response


def test_preflight_from_another_origin_gets_none(client, settings):
    settings.CORS_ALLOWED_ORIGINS = [LISTED]

    response = preflight(client, "http://other.example")

    assert ALLOW_ORIGIN not in response


def test_paths_outside_the_api_get_no_cors_headers(client, settings):
    settings.CORS_ALLOWED_ORIGINS = [LISTED]

    response = preflight(client, LISTED, path="/admin/login/")

    assert ALLOW_ORIGIN not in response


def test_responses_from_other_middleware_get_cors_headers(client, settings):
    settings.CORS_ALLOWED_ORIGINS = [LISTED]
    settings.SECURE_SSL_REDIRECT = True  # SecurityMiddleware answers the request

    response = client.get("/api/v1/health/", headers={"origin": LISTED})

    assert response.status_code == 301
    assert response[ALLOW_ORIGIN] == LISTED


@pytest.mark.parametrize(
    ("value", "origins"),
    [
        (None, []),
        ("", []),
        (
            "http://a.example, http://localhost:3000,",
            ["http://a.example", "http://localhost:3000"],
        ),
    ],
    ids=["unset", "blank", "comma-separated"],
)
def test_origins_come_from_the_environment(value, origins):
    env = {k: os.environ[k] for k in ("PATH", "SYSTEMROOT") if k in os.environ}
    env["SECRET_KEY"] = "a-key"
    if value is not None:
        env["CORS_ALLOWED_ORIGINS"] = value

    result = subprocess.run(
        [sys.executable, "-c", PRINT_ORIGINS],
        cwd=BASE_DIR,
        env=env,
        capture_output=True,
        text=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == str(origins)
