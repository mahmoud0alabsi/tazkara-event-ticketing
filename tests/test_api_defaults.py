"""Views that set nothing of their own, to check the project-wide API defaults."""

import pytest
from rest_framework import generics, serializers
from rest_framework.response import Response
from rest_framework.test import APIRequestFactory, force_authenticate
from rest_framework.views import APIView

from apps.accounts.models import User


class DefaultView(APIView):
    def get(self, request):
        return Response({"ok": True})

    def post(self, request):
        return Response(request.data)


class UserSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ["email"]


class UserList(generics.ListAPIView):
    queryset = User.objects.order_by("pk")
    serializer_class = UserSerializer


factory = APIRequestFactory()


def call(view, request, user=None):
    if user:
        force_authenticate(request, user=user)
    response = view.as_view()(request)
    response.render()
    return response


def test_authentication_is_required_by_default():
    response = call(DefaultView, factory.get("/"))

    assert response.status_code in (401, 403)


def test_html_is_not_offered():
    request = factory.get("/", headers={"accept": "text/html"})

    response = call(DefaultView, request, user=User(email="a@x.com"))

    assert response.status_code == 406
    assert response["Content-Type"] == "application/json"


def test_form_encoded_body_is_refused():
    request = factory.post(
        "/", "a=1", content_type="application/x-www-form-urlencoded"
    )

    response = call(DefaultView, request, user=User(email="a@x.com"))

    assert response.status_code == 415


@pytest.mark.django_db
def test_lists_are_paginated_by_20():
    User.objects.bulk_create(User(email=f"user{n}@x.com") for n in range(21))
    user = User.objects.first()

    first = call(UserList, factory.get("/"), user=user)
    second = call(UserList, factory.get("/", {"page": 2}), user=user)

    assert first.data["count"] == 21
    assert len(first.data["results"]) == 20
    assert len(second.data["results"]) == 1
