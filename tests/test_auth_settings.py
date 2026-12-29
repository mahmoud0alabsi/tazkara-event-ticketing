"""Settings for tokens, links and email."""

import os
import subprocess
import sys
from datetime import timedelta
from pathlib import Path

import pytest

BASE_DIR = Path(__file__).resolve().parent.parent

PRINT_SETTING = """
import sys

import environ

environ.Env.read_env = lambda *args, **kwargs: None  # ignore any local .env

from config import settings

print(getattr(settings, sys.argv[1]))
"""


def load(name, **variables):
    env = {k: os.environ[k] for k in ("PATH", "SYSTEMROOT") if k in os.environ}
    result = subprocess.run(
        [sys.executable, "-c", PRINT_SETTING, name],
        cwd=BASE_DIR,
        env={**env, "SECRET_KEY": "a-key", **variables},
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    return result.stdout.strip()


def test_lifetimes(settings):
    assert settings.SIMPLE_JWT["ACCESS_TOKEN_LIFETIME"] == timedelta(minutes=15)
    assert settings.SIMPLE_JWT["REFRESH_TOKEN_LIFETIME"] == timedelta(days=7)
    assert settings.PASSWORD_RESET_TIMEOUT == 3600


@pytest.mark.parametrize(("debug", "backend"), [("true", "console"), ("false", "smtp")])
def test_email_backend_follows_debug(debug, backend):
    assert load("EMAIL_BACKEND", DEBUG=debug) == (
        f"django.core.mail.backends.{backend}.EmailBackend"
    )


def test_email_password_starting_with_dollar_is_read_literally():
    value = load("EMAIL_HOST_PASSWORD", EMAIL_HOST_PASSWORD="$SECRET_KEY")

    assert value == "$SECRET_KEY"


def test_front_end_url():
    assert load("FRONTEND_URL") == "http://localhost:3000"
    assert load("FRONTEND_URL", FRONTEND_URL="https://a.example/") == (
        "https://a.example"
    )


def test_rate_limits_are_counted_in_redis():
    value = load("CACHES", REDIS_URL="redis://elsewhere:6380/1")

    assert "django.core.cache.backends.redis.RedisCache" in value
    assert "redis://elsewhere:6380/1" in value
