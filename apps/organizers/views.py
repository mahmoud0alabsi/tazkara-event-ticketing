"""Applying to be an organizer, and deciding on applications."""

from django.http import Http404
from drf_spectacular.utils import OpenApiResponse, extend_schema, extend_schema_view
from rest_framework import generics, status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from apps.core.permissions import IsAdmin

from . import services
from .models import OrganizerProfile
from .serializers import (
    AdminOrganizerApplicationSerializer,
    ApplicationFilterSerializer,
    OrganizerApplicationSerializer,
    RejectApplicationSerializer,
)


def _error(description):
    # The Error component is added by apps.core.schema.
    return OpenApiResponse({"$ref": "#/components/schemas/Error"}, description)


NOT_ADMIN = _error("The user is not an admin.")
UNKNOWN_APPLICATION = _error("There is no such application.")
ALREADY_DECIDED = _error("The application is not pending.")


class OrganizerApplicationView(generics.GenericAPIView):
    """The signed-in user's application to be an organizer."""

    permission_classes = [IsAuthenticated]
    serializer_class = OrganizerApplicationSerializer

    @extend_schema(
        operation_id="organizer_application_retrieve",
        tags=["organizers"],
        responses={
            200: OrganizerApplicationSerializer,
            404: _error("The user has not applied."),
        },
    )
    def get(self, request):
        """See your application."""
        application = generics.get_object_or_404(OrganizerProfile, user=request.user)
        return Response(self.get_serializer(application).data)

    @extend_schema(
        operation_id="organizer_application_create",
        tags=["organizers"],
        responses={
            201: OrganizerApplicationSerializer,
            409: _error("The application is already pending or approved."),
        },
    )
    def post(self, request):
        """Apply, or resubmit a rejected application."""
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        application = services.apply(request.user, **serializer.validated_data)
        return Response(
            self.get_serializer(application).data, status=status.HTTP_201_CREATED
        )


@extend_schema_view(
    get=extend_schema(
        operation_id="admin_organizer_applications_list",
        tags=["organizers"],
        parameters=[ApplicationFilterSerializer],
        responses={200: AdminOrganizerApplicationSerializer, 403: NOT_ADMIN},
    )
)
class AdminApplicationListView(generics.ListAPIView):
    """List organizer applications, oldest first."""

    permission_classes = [IsAdmin]
    serializer_class = AdminOrganizerApplicationSerializer
    queryset = OrganizerProfile.objects.select_related("user").order_by(
        "submitted_at", "pk"
    )

    def filter_queryset(self, queryset):
        filters = ApplicationFilterSerializer(data=self.request.query_params)
        filters.is_valid(raise_exception=True)
        return queryset.filter(**filters.validated_data)


class AdminApproveView(generics.GenericAPIView):
    """Approve a pending application."""

    permission_classes = [IsAdmin]
    serializer_class = AdminOrganizerApplicationSerializer

    @extend_schema(
        operation_id="admin_organizer_applications_approve",
        tags=["organizers"],
        request=None,
        responses={
            200: AdminOrganizerApplicationSerializer,
            403: NOT_ADMIN,
            404: UNKNOWN_APPLICATION,
            409: ALREADY_DECIDED,
        },
    )
    def post(self, request, pk):
        try:
            application = services.approve(pk, request.user)
        except OrganizerProfile.DoesNotExist as error:
            raise Http404 from error
        return Response(self.get_serializer(application).data)


class AdminRejectView(generics.GenericAPIView):
    """Reject a pending application, giving a reason."""

    permission_classes = [IsAdmin]
    serializer_class = RejectApplicationSerializer

    @extend_schema(
        operation_id="admin_organizer_applications_reject",
        tags=["organizers"],
        responses={
            200: AdminOrganizerApplicationSerializer,
            403: NOT_ADMIN,
            404: UNKNOWN_APPLICATION,
            409: ALREADY_DECIDED,
        },
    )
    def post(self, request, pk):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            application = services.reject(pk, request.user, **serializer.validated_data)
        except OrganizerProfile.DoesNotExist as error:
            raise Http404 from error
        return Response(AdminOrganizerApplicationSerializer(application).data)
