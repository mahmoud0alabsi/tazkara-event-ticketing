"""Load config.settings in a subprocess with a controlled environment."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

BASE_DIR = Path(__file__).resolve().parent.parent

LOAD_SETTINGS = """
import json
import environ

environ.Env.read_env = lambda *args, **kwargs: None  # ignore any local .env

from config import settings

names = [
    "SECRET_KEY", "DEBUG", "ALLOWED_HOSTS", "DATABASES", "TIME_ZONE", "USE_TZ",
]
print(json.dumps({name: getattr(settings, name) for name in names}, default=str))
"""

REQUIRED = {"SECRET_KEY": "a-key", "DATABASE_URL": "sqlite:///some.sqlite3"}


def load_settings(variables):
    inherited = {k: os.environ[k] for k in ("PATH", "SYSTEMROOT") if k in os.environ}
    return subprocess.run(
        [sys.executable, "-c", LOAD_SETTINGS],
        cwd=BASE_DIR,
        env={**inherited, **variables},
        capture_output=True,
        text=True,
    )


def loaded(variables):
    result = load_settings(variables)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


@pytest.mark.parametrize("secret_key", [None, "", "   "])
def test_refuses_to_start_without_secret_key(secret_key):
    variables = {"DATABASE_URL": REQUIRED["DATABASE_URL"]}
    if secret_key is not None:
        variables["SECRET_KEY"] = secret_key

    result = load_settings(variables)

    assert result.returncode != 0
    assert "ImproperlyConfigured" in result.stderr
    assert "SECRET_KEY" in result.stderr


@pytest.mark.parametrize("secret_key", ["$abc-123", "$SECRET_KEY"])
def test_secret_key_starting_with_dollar_is_read_literally(secret_key):
    settings = loaded({**REQUIRED, "SECRET_KEY": secret_key})

    assert settings["SECRET_KEY"] == secret_key


def test_refuses_to_start_without_database_url():
    result = load_settings({"SECRET_KEY": "a-key"})

    assert result.returncode != 0
    assert "DATABASE_URL" in result.stderr


def test_defaults():
    settings = loaded(REQUIRED)

    assert settings["DEBUG"] is False
    assert settings["ALLOWED_HOSTS"] == []
    assert settings["TIME_ZONE"] == "UTC"
    assert settings["USE_TZ"] is True


def test_values_come_from_environment():
    settings = loaded(
        {
            "SECRET_KEY": "from-env",
            "DEBUG": "true",
            "ALLOWED_HOSTS": "a.example,b.example",
            "DATABASE_URL": "sqlite:///from-env.sqlite3",
        }
    )

    assert settings["SECRET_KEY"] == "from-env"
    assert settings["DEBUG"] is True
    assert settings["ALLOWED_HOSTS"] == ["a.example", "b.example"]
    database = settings["DATABASES"]["default"]
    assert database["ENGINE"] == "django.db.backends.sqlite3"
    assert database["NAME"] == "from-env.sqlite3"
