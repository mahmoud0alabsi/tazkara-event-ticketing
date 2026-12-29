"""What the OpenAPI schema says about authentication."""

from pathlib import Path

import pytest
import yaml

SCHEMA = yaml.safe_load(
    (Path(__file__).resolve().parent.parent / "openapi.yaml").read_text("utf-8")
)
PUBLIC = [
    "register",
    "login",
    "refresh",
    "logout",
    "password-reset",
    "password-reset/confirm",
]


def test_declares_jwt_bearer_authentication():
    scheme = SCHEMA["components"]["securitySchemes"]["jwtAuth"]

    assert scheme == {"type": "http", "scheme": "bearer", "bearerFormat": "JWT"}


def test_me_requires_it():
    assert SCHEMA["paths"]["/api/v1/auth/me/"]["get"]["security"] == [{"jwtAuth": []}]


@pytest.mark.parametrize("route", PUBLIC)
def test_public_routes_do_not(route):
    operation = SCHEMA["paths"][f"/api/v1/auth/{route}/"]["post"]

    assert not any(operation.get("security", []))
    assert operation["requestBody"]
