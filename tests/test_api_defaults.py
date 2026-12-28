from rest_framework.authentication import SessionAuthentication
from rest_framework.pagination import PageNumberPagination
from rest_framework.parsers import JSONParser
from rest_framework.renderers import JSONRenderer
from rest_framework.response import Response
from rest_framework.settings import api_settings
from rest_framework.test import APIRequestFactory, force_authenticate
from rest_framework.views import APIView

from apps.accounts.models import User


class PlainView(APIView):
    def get(self, request):
        return Response({})


def test_anonymous_requests_are_rejected_by_default():
    response = PlainView.as_view()(APIRequestFactory().get("/"))

    assert response.status_code == 403


def test_ordinary_users_are_allowed_by_default():
    request = APIRequestFactory().get("/")
    force_authenticate(request, user=User(email="sam@x.com"))

    response = PlainView.as_view()(request)

    assert response.status_code == 200


def test_session_authentication_only():
    assert api_settings.DEFAULT_AUTHENTICATION_CLASSES == [SessionAuthentication]


def test_json_only():
    assert api_settings.DEFAULT_RENDERER_CLASSES == [JSONRenderer]
    assert api_settings.DEFAULT_PARSER_CLASSES == [JSONParser]
    assert api_settings.TEST_REQUEST_DEFAULT_FORMAT == "json"


def test_pagination():
    assert api_settings.DEFAULT_PAGINATION_CLASS is PageNumberPagination
    assert api_settings.PAGE_SIZE == 20
