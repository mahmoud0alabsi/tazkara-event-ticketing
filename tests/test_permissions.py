"""The role rules, and which role may use each endpoint."""

import pytest
from django.core.exceptions import ImproperlyConfigured
from django.urls import include, path, reverse
from django.utils import timezone
from rest_framework import generics, serializers, viewsets
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.routers import SimpleRouter
from rest_framework.test import APIRequestFactory
from rest_framework.views import APIView
from rest_framework_simplejwt.tokens import AccessToken

from apps.accounts.models import User
from apps.core import health
from apps.core.permissions import IsAdmin, IsApprovedOrganizer, IsOwner
from apps.organizers.models import OrganizerProfile, OrganizerStatus

from .roles import (
    DETAILS,
    MATRIX,
    ROLES,
    Endpoint,
    api_endpoints,
    has_explicit_permission,
    make_user,
    request_as,
)


class OwnsProfile(IsOwner):
    owner_field = "user"


class OwnsThroughProfile(IsOwner):
    owner_field = "organizer_profile__user"


class OwnsDecision(IsOwner):
    owner_field = "decided_by"


class ProfileSerializer(serializers.ModelSerializer):
    class Meta:
        model = OrganizerProfile
        fields = ["organization_name"]


# Stand-ins: no endpoint owned by an organizer exists yet.
class ProfileView(generics.RetrieveUpdateAPIView):
    permission_classes = [IsApprovedOrganizer, OwnsProfile]
    serializer_class = ProfileSerializer
    queryset = OrganizerProfile.objects.all()


class DecisionView(generics.RetrieveAPIView):
    permission_classes = [OwnsDecision]
    serializer_class = ProfileSerializer
    queryset = OrganizerProfile.objects.all()


class OrganizerOnlyView(APIView):
    permission_classes = [IsApprovedOrganizer]

    def get(self, request):
        return Response()

    def post(self, request):
        return Response()


class AdminOnlyView(APIView):
    permission_classes = [IsAdmin]

    def get(self, request):
        return Response()


class SampleViewSet(viewsets.ViewSet):
    permission_classes = [AllowAny]

    def list(self, request):
        return Response()

    def create(self, request):
        return Response(status=201)


router = SimpleRouter()
router.register("samples", SampleViewSet, basename="sample")
# Used only by the test marked with this module as its URL config.
urlpatterns = [path("api/", include(router.urls))]


def bearer(user, **claims):
    token = AccessToken.for_user(user)
    for name, value in claims.items():
        token[name] = value
    return {"authorization": f"Bearer {token}"}


def call(view, user=None, *, method="get", data=None, query="", claims=None, **kwargs):
    """Call a view with a real token, so that the user is loaded as in production."""
    headers = bearer(user, **(claims or {})) if user else {}
    request = getattr(APIRequestFactory(), method)(
        f"/{query}", data, format="json", headers=headers
    )
    response = view.as_view()(request, **kwargs)
    response.render()
    return response


@pytest.fixture
def services_up(monkeypatch):
    monkeypatch.setattr(health, "check_database", lambda: True)
    monkeypatch.setattr(health, "check_redis", lambda: True)


@pytest.mark.django_db
@pytest.mark.parametrize("role", ROLES)
@pytest.mark.parametrize(
    "endpoint", MATRIX, ids=[f"{e.method}-{e.route}" for e in MATRIX]
)
def test_role_matrix(client, services_up, endpoint, role):
    response = request_as(client, make_user(role), endpoint)

    assert response.status_code == endpoint.expected[role]


def test_matrix_covers_every_endpoint():
    routed = {(route, method) for route, method, _ in api_endpoints()}
    listed = [(endpoint.route, endpoint.method) for endpoint in MATRIX]

    assert set(listed) == routed
    assert len(listed) == len(set(listed))
    assert all(set(endpoint.expected) == set(ROLES) for endpoint in MATRIX)


@pytest.mark.django_db
@pytest.mark.urls(__name__)
def test_the_helper_covers_viewset_routes(client):
    expected = {("sample-list", "get"), ("sample-list", "post")}

    def routed():
        return {(route, method) for route, method, _ in api_endpoints()}

    assert routed() == expected
    for route, method in expected:
        response = request_as(client, None, Endpoint(route, method, {}))
        assert response.status_code in (200, 201)
    # Serving a request must not change what is listed.
    assert routed() == expected
    assert all(has_explicit_permission(view) for _, _, view in api_endpoints())


def test_every_api_view_declares_its_permission():
    missing = {
        route
        for route, _, callback in api_endpoints()
        if not has_explicit_permission(callback)
    }

    assert not missing


def test_the_declaration_check_catches_a_view_without_permissions():
    class Inherits(APIView):
        pass

    class Empty(APIView):
        permission_classes = []

    class Declares(APIView):
        permission_classes = [AllowAny]

    @api_view()
    def inherits(request):
        return Response()

    @api_view()
    @permission_classes([AllowAny])
    def declares(request):
        return Response()

    def plain(request):
        return None

    for view in (Inherits.as_view(), Empty.as_view(), inherits, plain):
        assert not has_explicit_permission(view)
    assert not has_explicit_permission(Declares.as_view(permission_classes=[]))
    assert has_explicit_permission(Declares.as_view())
    assert has_explicit_permission(declares)


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("status", "expected"),
    [
        (OrganizerStatus.PENDING, 403),
        (OrganizerStatus.REJECTED, 403),
        (OrganizerStatus.APPROVED, 200),
    ],
)
def test_only_an_approved_application_makes_an_organizer(status, expected):
    user = make_user("attendee")
    decided_at = None if status == OrganizerStatus.PENDING else timezone.now()
    OrganizerProfile.objects.create(
        user=user, status=status, decided_at=decided_at, **DETAILS
    )

    assert call(OrganizerOnlyView, user).status_code == expected


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("role", "expected"),
    [("anonymous", 401), ("attendee", 403), ("organizer", 200), ("admin", 200)],
)
def test_organizer_rule(role, expected):
    assert call(OrganizerOnlyView, make_user(role)).status_code == expected


@pytest.mark.django_db
def test_the_request_cannot_grant_a_role(client):
    user = make_user("attendee")
    fields = {"is_staff": True, "is_organizer": True, "role": "admin"}
    claims = {**fields, "organizer_status": "approved"}
    query = "?is_staff=true&is_organizer=true&role=admin"

    for view in (AdminOnlyView, OrganizerOnlyView):
        assert call(view, user, query=query, claims=claims).status_code == 403
    response = call(OrganizerOnlyView, user, method="post", data=fields, claims=claims)
    assert response.status_code == 403

    response = client.post(
        reverse("organizer-application"),
        {**DETAILS, **fields, "status": "approved"},
        content_type="application/json",
        headers=bearer(user),
    )
    assert response.status_code == 201
    assert response.json()["status"] == "pending"


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("role", "view"), [("admin", AdminOnlyView), ("organizer", OrganizerOnlyView)]
)
def test_losing_a_role_takes_effect_with_the_same_token(role, view):
    user = make_user(role)
    headers = bearer(user)

    def status():
        request = APIRequestFactory().get("/", headers=headers)
        return view.as_view()(request).status_code

    assert status() == 200

    User.objects.filter(pk=user.pk).update(is_staff=False)
    OrganizerProfile.objects.filter(user=user).delete()

    assert status() == 403


@pytest.mark.django_db
@pytest.mark.parametrize("method", ["get", "patch"])
def test_an_organizer_reaches_only_their_own_object(method):
    owner, other = make_user("organizer"), make_user("organizer")
    pk = owner.organizer_profile.pk
    data = {"organization_name": "Renamed"} if method == "patch" else None

    refused = call(ProfileView, other, method=method, data=data, pk=pk)
    unchanged = OrganizerProfile.objects.get(pk=pk).organization_name
    missing = call(ProfileView, other, method=method, data=data, pk=10**9)
    allowed = call(ProfileView, owner, method=method, data=data, pk=pk)

    assert refused.status_code == missing.status_code == 404
    assert refused.data == missing.data
    assert unchanged == DETAILS["organization_name"]
    assert allowed.status_code == 200


@pytest.mark.django_db
def test_an_admin_reads_and_changes_any_object():
    profile = make_user("organizer").organizer_profile
    admin = make_user("admin")

    read = call(ProfileView, admin, pk=profile.pk)
    changed = call(
        ProfileView,
        admin,
        method="patch",
        data={"organization_name": "Renamed"},
        pk=profile.pk,
    )

    assert read.status_code == changed.status_code == 200
    profile.refresh_from_db()
    assert profile.organization_name == "Renamed"


@pytest.mark.django_db
def test_an_object_without_an_owner_is_reached_only_by_admins():
    pk = make_user("organizer").organizer_profile.pk

    assert call(DecisionView, make_user("attendee"), pk=pk).status_code == 404
    assert call(DecisionView, make_user("admin"), pk=pk).status_code == 200
    assert call(DecisionView, pk=pk).status_code == 401


@pytest.mark.django_db
@pytest.mark.parametrize("role", ["attendee", "admin"])
def test_a_missing_owner_field_is_named(role):
    class Forgetful(IsOwner):
        pass

    with pytest.raises(ImproperlyConfigured, match="Forgetful must set owner_field"):
        Forgetful.scope(OrganizerProfile.objects.all(), make_user(role))


@pytest.mark.django_db
def test_scope_keeps_only_the_users_own_rows():
    owner, other = make_user("organizer"), make_user("organizer")
    admin = make_user("admin")
    profiles = OrganizerProfile.objects.all()

    assert list(OwnsProfile.scope(profiles, owner)) == [owner.organizer_profile]
    assert list(OwnsThroughProfile.scope(User.objects.all(), other)) == [other]
    assert set(OwnsProfile.scope(profiles, admin)) == set(profiles)
    assert len(OwnsProfile.scope(profiles, admin)) == 2
    assert not OwnsDecision.scope(profiles, None).exists()
