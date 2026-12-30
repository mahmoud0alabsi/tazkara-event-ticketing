"""The CURRENCY setting and the minimum charges."""

import os
import subprocess
import sys

import pytest

from apps.core.currency import MINIMUM_CHARGES

from .test_settings import BASE_DIR, REQUIRED, load_settings

PRINT_CURRENCY = """
import environ

environ.Env.read_env = lambda *args, **kwargs: None  # ignore any local .env

import config.settings

print(config.settings.CURRENCY)
"""


def currency(variables):
    """CURRENCY as config.settings reads it, in a subprocess."""
    inherited = {k: os.environ[k] for k in ("PATH", "SYSTEMROOT") if k in os.environ}
    result = subprocess.run(
        [sys.executable, "-c", PRINT_CURRENCY],
        cwd=BASE_DIR,
        env={**inherited, **REQUIRED, **variables},
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    return result.stdout.strip()


@pytest.mark.parametrize(
    ("variables", "expected"),
    [({}, "usd"), ({"CURRENCY": "GBP"}, "gbp"), ({"CURRENCY": "jpy"}, "jpy")],
    ids=["default", "uppercase", "lowercase"],
)
def test_the_currency(variables, expected):
    assert currency(variables) == expected


@pytest.mark.parametrize("value", ["", "   ", "xyz", "egp"])
def test_refuses_to_start_with_a_blank_or_unsupported_currency(value):
    result = load_settings({**REQUIRED, "CURRENCY": value})

    assert result.returncode != 0
    assert "ImproperlyConfigured" in result.stderr
    assert "CURRENCY" in result.stderr


def test_the_minimum_charges_are_in_stripe_units():
    assert MINIMUM_CHARGES["usd"] == 50
    assert MINIMUM_CHARGES["gbp"] == 30
    assert MINIMUM_CHARGES["jpy"] == 50
    assert all(type(amount) is int for amount in MINIMUM_CHARGES.values())
