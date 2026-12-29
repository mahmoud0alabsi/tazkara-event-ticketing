"""The generated API schema, the committed copy of it, and who can see the docs."""

from pathlib import Path

import pytest
import yaml
from django.core.management import call_command
from django.urls import reverse

from apps.accounts.models import User
from apps.core import schema as core_schema

COMMITTED = Path(__file__).resolve().parent.parent / "openapi.yaml"
DOCS_ROUTES = ["docs", "schema"]


@pytest.fixture(scope="module")
def generated(tmp_path_factory):
    """The output of the documented command. Raises on a warning or invalid schema."""
    path = tmp_path_factory.mktemp("schema") / "openapi.yaml"
    call_command("spectacular", file=str(path), validate=True, fail_on_warn=True)
    return path.read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def operations(generated):
    paths = yaml.safe_load(generated)["paths"]
    return [operation for path in paths.values() for operation in path.values()]


def test_routes():
    assert reverse("schema") == "/api/v1/schema/"
    assert reverse("docs") == "/api/v1/docs/"


@pytest.mark.parametrize("route", DOCS_ROUTES)
def test_anyone_can_see_the_docs_in_debug(client, settings, route):
    settings.DEBUG = True

    assert client.get(reverse(route)).status_code == 200


@pytest.mark.django_db
@pytest.mark.parametrize("route", DOCS_ROUTES)
@pytest.mark.parametrize(
    ("is_staff", "status"),
    [(None, 403), (False, 403), (True, 200)],
    ids=["anonymous", "non-staff", "staff"],
)
def test_only_staff_can_see_the_docs_without_debug(client, route, is_staff, status):
    if is_staff is not None:
        client.force_login(User.objects.create(email="a@x.com", is_staff=is_staff))

    assert client.get(reverse(route)).status_code == status


def test_docs_page_loads_the_schema_and_no_cdn(client, settings):
    settings.DEBUG = True

    page = client.get(reverse("docs")).content.decode()

    assert reverse("schema") in page
    assert "/static/drf_spectacular_sidecar/" in page
    assert "cdn.jsdelivr.net" not in page


def test_served_schema_lists_health_with_both_responses(client, settings):
    settings.DEBUG = True

    response = client.get(reverse("schema"), headers={"accept": "application/json"})

    paths = response.json()["paths"]
    assert list(paths) == ["/api/v1/health/"]
    health = paths["/api/v1/health/"]["get"]
    assert health["operationId"] == "health_retrieve"
    assert health["tags"] == ["health"]
    for status in ("200", "503"):
        schema = health["responses"][status]["content"]["application/json"]["schema"]
        assert schema == {"$ref": "#/components/schemas/Health"}


def test_committed_schema_is_up_to_date(generated):
    assert COMMITTED.read_text(encoding="utf-8") == generated, (
        "openapi.yaml is out of date; regenerate it with the command in the README."
    )


def test_every_operation_has_a_tag_and_a_unique_id(operations):
    ids = [operation["operationId"] for operation in operations]

    assert len(ids) == len(set(ids))
    assert all(operation["tags"] for operation in operations)


@pytest.mark.parametrize(
    ("schemas", "warned"),
    [
        ({}, False),
        ({"Error": core_schema.ERROR_SCHEMA}, False),
        ({"Error": {"type": "object"}}, True),
    ],
    ids=["absent", "same", "different"],
)
def test_another_error_component_is_not_replaced_silently(monkeypatch, schemas, warned):
    warnings = []
    monkeypatch.setattr(core_schema, "warn", warnings.append)
    result = {"paths": {}, "components": {"schemas": dict(schemas)}}

    core_schema.add_error_response(result, None, None, True)

    assert bool(warnings) is warned


def test_every_operation_uses_the_shared_error(generated, operations):
    error = yaml.safe_load(generated)["components"]["schemas"]["Error"]

    assert error["required"] == ["code", "detail", "fields"]
    for operation in operations:
        schema = operation["responses"]["default"]["content"]["application/json"]
        assert schema["schema"] == {"$ref": "#/components/schemas/Error"}
