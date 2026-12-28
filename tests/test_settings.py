"""Load config.settings in a fresh interpreter with a controlled environment."""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from django.conf import settings

ROOT = Path(__file__).resolve().parent.parent

BASE_ENV = {
    "SECRET_KEY": "subprocess-test-key",
    "DATABASE_URL": "sqlite://:memory:",
}

CONFIGURED = (
    "SECRET_KEY",
    "DEBUG",
    "ALLOWED_HOSTS",
    "DATABASE_URL",
    "READ_DOT_ENV",
    "SECURE_COOKIES",
)

SCRIPT = """
import json
from config import settings as s
print(json.dumps({
    "SECRET_KEY": s.SECRET_KEY,
    "DEBUG": s.DEBUG,
    "ALLOWED_HOSTS": s.ALLOWED_HOSTS,
    "DATABASE": s.DATABASES["default"],
    "SESSION_COOKIE_SECURE": s.SESSION_COOKIE_SECURE,
    "CSRF_COOKIE_SECURE": s.CSRF_COOKIE_SECURE,
}))
"""


def load_settings(root=ROOT, cwd=None, **overrides):
    """Run SCRIPT on the project in root. A None override removes the variable."""
    env = {k: v for k, v in os.environ.items() if k not in CONFIGURED}
    env.update(BASE_ENV, READ_DOT_ENV="false")
    for name, value in overrides.items():
        if value is None:
            env.pop(name, None)
        else:
            env[name] = value
    return subprocess.run(
        [sys.executable, "-c", SCRIPT],
        cwd=cwd or root,
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )


def loaded(root=ROOT, cwd=None, **overrides):
    result = load_settings(root, cwd, **overrides)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


@pytest.mark.parametrize("secret_key", [None, "", "   "])
def test_refuses_to_start_without_secret_key(secret_key):
    result = load_settings(SECRET_KEY=secret_key)

    assert result.returncode != 0
    assert "ImproperlyConfigured" in result.stderr
    assert "SECRET_KEY" in result.stderr


def test_secret_key_may_start_with_a_dollar_sign():
    assert loaded(SECRET_KEY="$not-a-reference")["SECRET_KEY"] == "$not-a-reference"


@pytest.mark.parametrize("database_url", [None, "", "   "])
def test_refuses_to_start_without_database_url(database_url):
    result = load_settings(DATABASE_URL=database_url)

    assert result.returncode != 0
    assert "ImproperlyConfigured" in result.stderr
    assert "DATABASE_URL" in result.stderr


@pytest.mark.parametrize(
    "database_url",
    [
        "sqlite://db.sqlite3",
        "sqlite://data/db.sqlite3",
        "sqlite://",
        "sqlite:///",
        "sqlite:///:memory:",
    ],
)
def test_refuses_an_accidental_in_memory_database(database_url):
    result = load_settings(DATABASE_URL=database_url)

    assert result.returncode != 0
    assert "ImproperlyConfigured" in result.stderr
    assert "three slashes" in result.stderr


def test_refuses_a_database_url_without_a_scheme():
    result = load_settings(DATABASE_URL="db.sqlite3")

    assert result.returncode != 0
    assert "ImproperlyConfigured: DATABASE_URL is blank or not a valid" in result.stderr


@pytest.mark.parametrize("value", ["", "   ", "true", "TRUE", "1", "yes", "on"])
def test_cookies_stay_secure(value):
    values = loaded(SECURE_COOKIES=value)

    assert values["SESSION_COOKIE_SECURE"] is True
    assert values["CSRF_COOKIE_SECURE"] is True


@pytest.mark.parametrize("value", ["false", "False", "0", "no", "off"])
def test_secure_cookies_can_be_turned_off(value):
    values = loaded(SECURE_COOKIES=value)

    assert values["SESSION_COOKIE_SECURE"] is False
    assert values["CSRF_COOKIE_SECURE"] is False


def test_refuses_an_unrecognised_secure_cookies_value():
    result = load_settings(SECURE_COOKIES="ture")

    assert result.returncode != 0
    assert "ImproperlyConfigured" in result.stderr
    assert "SECURE_COOKIES" in result.stderr


def test_safe_defaults():
    values = loaded()

    assert values["DEBUG"] is False
    assert values["ALLOWED_HOSTS"] == []
    assert values["SESSION_COOKIE_SECURE"] is True
    assert values["CSRF_COOKIE_SECURE"] is True


def test_values_come_from_the_environment():
    values = loaded(
        DEBUG="true",
        ALLOWED_HOSTS=" example.com, api.example.com, ",
        SECURE_COOKIES="false",
        DATABASE_URL="sqlite:///other.sqlite3",
    )

    assert values["DEBUG"] is True
    assert values["ALLOWED_HOSTS"] == ["example.com", "api.example.com"]
    assert values["DATABASE"]["ENGINE"] == "django.db.backends.sqlite3"
    assert values["DATABASE"]["NAME"] == str(ROOT / "other.sqlite3")
    assert values["DATABASE"]["OPTIONS"]["transaction_mode"] == "IMMEDIATE"
    assert values["SESSION_COOKIE_SECURE"] is False
    assert values["CSRF_COOKIE_SECURE"] is False


@pytest.mark.parametrize(
    "url, name",
    [
        ("sqlite://:memory:", ":memory:"),
        ("sqlite:////tmp/absolute.sqlite3", "/tmp/absolute.sqlite3"),
        ("sqlite:///file:shared", "file:shared"),
    ],
)
def test_sqlite_names_that_are_not_relative_are_kept(url, name):
    assert loaded(DATABASE_URL=url)["DATABASE"]["NAME"] == name


def test_relative_sqlite_paths_do_not_depend_on_the_current_directory(tmp_path):
    values = loaded(
        cwd=tmp_path,
        PYTHONPATH=str(ROOT),
        DATABASE_URL="sqlite:///other.sqlite3",
    )

    assert values["DATABASE"]["NAME"] == str(ROOT / "other.sqlite3")


def copy_settings_with_dot_env(root, content):
    (root / "config").mkdir()
    for name in ("__init__.py", "settings.py"):
        shutil.copy(ROOT / "config" / name, root / "config" / name)
    (root / ".env").write_text(content)


def test_dot_env_is_loaded_and_the_environment_wins(tmp_path):
    copy_settings_with_dot_env(
        tmp_path,
        "SECRET_KEY=key-from-dot-env\nALLOWED_HOSTS=dot-env.example.com\n",
    )

    values = loaded(
        tmp_path,
        READ_DOT_ENV=None,
        SECRET_KEY=None,
        ALLOWED_HOSTS="shell.example.com",
    )

    assert values["SECRET_KEY"] == "key-from-dot-env"
    assert values["ALLOWED_HOSTS"] == ["shell.example.com"]


def test_read_dot_env_false_ignores_the_file(tmp_path):
    copy_settings_with_dot_env(tmp_path, "SECRET_KEY=key-from-dot-env\n")

    result = load_settings(tmp_path, SECRET_KEY=None)

    assert result.returncode != 0
    assert "ImproperlyConfigured" in result.stderr
    assert "SECRET_KEY" in result.stderr


def test_time_zone():
    assert settings.TIME_ZONE == "UTC"
    assert settings.USE_TZ is True
