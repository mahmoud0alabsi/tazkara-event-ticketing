"""An organizer's events, and the categories and venues they can choose from."""

from django.db import transaction
from drf_spectacular.utils import extend_schema, extend_schema_view
from rest_framework import generics

from apps.core.permissions import IsApprovedOrganizer
from apps.core.schema import error_response

from .models import Category, Event, Venue
from .permissions import OnlyOrganizersCreate, OwnsEvent
from .serializers import CategorySerializer, EventSerializer, VenueSerializer

INVALID = error_response("The input is invalid.")
NOT_SIGNED_IN = error_response("The access token is missing or invalid.")
NOT_ORGANIZER = error_response("The user is not an approved organizer or an admin.")
CANNOT_CREATE = error_response("The user is not an approved organizer.")
UNKNOWN_EVENT = error_response("There is no such event among those you may reach.")
UNKNOWN_PAGE = error_response("There is no such page.")


class OwnEventsMixin:
    """Another organizer's event is left out, so it is reported as missing."""

    permission_classes = [IsApprovedOrganizer, OwnsEvent]
    serializer_class = EventSerializer
    queryset = Event.objects.all()

    def get_queryset(self):
        return OwnsEvent.scope(super().get_queryset(), self.request.user)


@extend_schema_view(
    get=extend_schema(
        operation_id="organizer_events_list",
        tags=["events"],
        responses={
            200: EventSerializer,
            401: NOT_SIGNED_IN,
            403: NOT_ORGANIZER,
            404: UNKNOWN_PAGE,
        },
    ),
    post=extend_schema(
        operation_id="organizer_events_create",
        tags=["events"],
        responses={
            201: EventSerializer,
            400: INVALID,
            401: NOT_SIGNED_IN,
            403: CANNOT_CREATE,
        },
    ),
)
class EventListView(OwnEventsMixin, generics.ListCreateAPIView):
    """Your events, earliest first, or a new draft. Admins see every event."""

    permission_classes = [*OwnEventsMixin.permission_classes, OnlyOrganizersCreate]

    def perform_create(self, serializer):
        serializer.save(organizer=self.request.user)


@extend_schema_view(
    get=extend_schema(
        operation_id="organizer_events_retrieve",
        tags=["events"],
        responses={
            200: EventSerializer,
            401: NOT_SIGNED_IN,
            403: NOT_ORGANIZER,
            404: UNKNOWN_EVENT,
        },
    ),
    patch=extend_schema(
        operation_id="organizer_events_partial_update",
        tags=["events"],
        responses={
            200: EventSerializer,
            400: INVALID,
            401: NOT_SIGNED_IN,
            403: NOT_ORGANIZER,
            404: UNKNOWN_EVENT,
        },
    ),
)
class EventDetailView(OwnEventsMixin, generics.RetrieveUpdateAPIView):
    """See or change one of your events."""

    http_method_names = ["get", "patch", "head", "options"]

    def get_queryset(self):
        queryset = super().get_queryset()
        if self.request.method == "PATCH":
            return queryset.select_for_update()
        return queryset

    # The row stays locked from reading it to saving it, so that two edits at
    # once cannot combine into an invalid event.
    @transaction.atomic
    def patch(self, request, *args, **kwargs):
        return super().patch(request, *args, **kwargs)


@extend_schema_view(
    get=extend_schema(
        operation_id="organizer_categories_list",
        tags=["events"],
        responses={
            200: CategorySerializer,
            401: NOT_SIGNED_IN,
            403: NOT_ORGANIZER,
            404: UNKNOWN_PAGE,
        },
    )
)
class CategoryListView(generics.ListAPIView):
    """The categories an event can have, by name."""

    permission_classes = [IsApprovedOrganizer]
    serializer_class = CategorySerializer
    queryset = Category.objects.order_by("name", "pk")


@extend_schema_view(
    get=extend_schema(
        operation_id="organizer_venues_list",
        tags=["events"],
        responses={
            200: VenueSerializer,
            401: NOT_SIGNED_IN,
            403: NOT_ORGANIZER,
            404: UNKNOWN_PAGE,
        },
    )
)
class VenueListView(generics.ListAPIView):
    """The venues an event can be held at, by name."""

    permission_classes = [IsApprovedOrganizer]
    serializer_class = VenueSerializer
    queryset = Venue.objects.order_by("name", "pk")
