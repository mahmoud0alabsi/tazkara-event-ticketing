"""API errors share one shape. The views here use the project-wide defaults."""

import pytest
from django.core.exceptions import PermissionDenied
from django.http import Http404
from rest_framework import exceptions, serializers
from rest_framework.permissions import AllowAny, IsAdminUser
from rest_framework.response import Response
from rest_framework.test import APIRequestFactory, force_authenticate
from rest_framework.views import APIView

from apps.accounts.models import User
from apps.core import health
from apps.core.exceptions import api_exception_handler

factory = APIRequestFactory()


class ItemSerializer(serializers.Serializer):
    price = serializers.IntegerField()


class OrderSerializer(serializers.Serializer):
    name = serializers.CharField()
    items = ItemSerializer(many=True)
    tags = serializers.ListField(child=serializers.IntegerField(), required=False)

    def validate(self, attrs):
        if attrs["name"] == "taken":
            raise serializers.ValidationError("Not allowed together.")
        return attrs


class OrderView(APIView):
    permission_classes = [AllowAny]

    def post(self, request):
        OrderSerializer(data=request.data).is_valid(raise_exception=True)
        return Response()


def post_order(data):
    response = OrderView.as_view()(factory.post("/", data, format="json"))
    assert response.status_code == 400
    return response.data


def get_raising(error, permission=AllowAny, user=None):
    class View(APIView):
        permission_classes = [permission]

        def get(self, request):
            raise error

    request = factory.get("/")
    if user:
        force_authenticate(request, user=user)
    return View.as_view()(request)


def error_body(code, detail, fields=None):
    return {"code": code, "detail": detail, "fields": fields or {}}


def test_validation_errors_are_listed_by_field_path():
    body = post_order({"items": [{"price": 1}, {"price": "x"}], "tags": [1, "y"]})

    assert body == error_body(
        "invalid",
        "Invalid input.",
        {
            "name": ["This field is required."],
            "items.1.price": ["A valid integer is required."],
            "tags.1": ["A valid integer is required."],
        },
    )


def test_errors_of_no_field_are_under_non_field_errors():
    body = post_order({"name": "taken", "items": []})

    assert body["fields"] == {"non_field_errors": ["Not allowed together."]}


@pytest.mark.parametrize(
    ("detail", "fields"),
    [
        ("No.", {"non_field_errors": ["No."]}),
        (["No.", "Never."], {"non_field_errors": ["No.", "Never."]}),
        ([{}, {"price": ["No."]}], {"1.price": ["No."]}),
    ],
)
def test_validation_error_raised_by_hand(detail, fields):
    response = get_raising(exceptions.ValidationError(detail))

    assert response.data == error_body("invalid", "Invalid input.", fields)


def test_authentication_error():
    response = get_raising(AssertionError(), permission=IsAdminUser)

    assert response.status_code == 403
    assert response.data == error_body(
        "not_authenticated", "Authentication credentials were not provided."
    )


@pytest.mark.parametrize(
    "error", [exceptions.PermissionDenied(), PermissionDenied()], ids=["drf", "django"]
)
def test_permission_error(error):
    response = get_raising(error, user=User(email="a@x.com"))

    assert response.status_code == 403
    assert response.data == error_body(
        "permission_denied", "You do not have permission to perform this action."
    )


@pytest.mark.parametrize(
    "error", [exceptions.NotFound(), Http404()], ids=["drf", "django"]
)
def test_not_found_error(error):
    response = get_raising(error)

    assert response.status_code == 404
    assert response.data == error_body("not_found", "Not found.")


def test_headers_of_the_error_are_kept():
    response = get_raising(exceptions.Throttled(wait=30))

    assert response.status_code == 429
    assert response["Retry-After"] == "30"
    assert response.data["code"] == "throttled"


def test_error_with_a_structured_detail_keeps_the_shape():
    response = get_raising(exceptions.AuthenticationFailed({"reason": "expired"}))

    assert response.data == error_body(
        "authentication_failed", "Incorrect authentication credentials."
    )


def test_an_unexpected_exception_is_not_handled():
    assert api_exception_handler(RuntimeError("boom"), {}) is None
    with pytest.raises(RuntimeError):
        get_raising(RuntimeError("boom"))


def test_health_503_keeps_its_status_report(client, monkeypatch):
    monkeypatch.setattr(health, "check_database", lambda: False)
    monkeypatch.setattr(health, "check_redis", lambda: True)

    response = client.get("/api/v1/health/")

    assert response.status_code == 503
    assert response.json() == {
        "status": "unavailable",
        "database": "unavailable",
        "redis": "ok",
    }
