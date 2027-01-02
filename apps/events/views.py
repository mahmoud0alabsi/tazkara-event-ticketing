"""The public events, an organizer's events and door staff, categories and venues."""

from django.db import transaction
from django.http import Http404
from django.utils import timezone
from django.utils.functional import cached_property
from django_filters.rest_framework import DjangoFilterBackend
from drf_spectacular.utils import extend_schema, extend_schema_view
from rest_framework import generics, status
from rest_framework.generics import get_object_or_404
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response

from apps.core.exceptions import Conflict
from apps.core.permissions import IsApprovedOrganizer
from apps.core.schema import error_response

from . import services
from .filters import PublicEventFilter
from .models import (
    Category,
    Event,
    EventStaff,
    EventStatus,
    TicketType,
    Venue,
)
from .permissions import OnlyOrganizersCreate, OwnsEvent, OwnsTicketType
from .serializers import (
    CategorySerializer,
    EventSerializer,
    EventStaffSerializer,
    PublicEventSerializer,
    PublishEventSerializer,
    StaffInvitationAcceptSerializer,
    StatusChangeSerializer,
    TicketTypeSerializer,
    VenueSerializer,
)

INVALID = error_response("The input is invalid.")
NOT_SIGNED_IN = error_response("The access token is missing or invalid.")
NOT_ORGANIZER = error_response("The user is not an approved organizer or an admin.")
CANNOT_CREATE = error_response("The user is not an approved organizer.")
UNKNOWN_EVENT = error_response("There is no such event among those you may reach.")
UNKNOWN_PAGE = error_response("There is no such page.")
UNKNOWN_EVENT_OR_PAGE = error_response(
    "There is no such event among those you may reach, or no such page."
)
UNKNOWN_TICKET_TYPE = error_response(
    "There is no such event among those you may reach, or it has no such ticket type."
)
IN_USE = error_response("Tickets of this type are sold or held.")
UNKNOWN_STAFF = error_response(
    "There is no such event among those you may reach, or it has no such invitation."
)
ALREADY_STAFF = error_response("The person is already staff at this event.")
ALREADY_REVOKED = error_response("The invitation is already revoked.")
BAD_INVITATION = error_response(
    "The token is missing, altered, expired, revoked or already used."
)
NOT_INVITED = error_response("The invitation is for another account.")
CANNOT_PUBLISH = error_response(
    "The event cannot be published from its status, or has no ticket type."
)
CANNOT_POSTPONE = error_response("The event is not published.")
CANNOT_CANCEL = error_response("The event is not published or postponed.")
NO_PUBLIC_EVENT = error_response("There is no such event.")


class PublicEventsMixin:
    """Events as anyone sees them, signed in or not."""

    permission_classes = [AllowAny]
    # No token is read, so that an expired one does not stop anyone browsing.
    authentication_classes = []
    serializer_class = PublicEventSerializer
    queryset = Event.objects.select_related("category", "venue").prefetch_related(
        "ticket_types"
    )


@extend_schema_view(
    get=extend_schema(
        operation_id="events_list",
        tags=["events"],
        responses={200: PublicEventSerializer, 400: INVALID, 404: UNKNOWN_PAGE},
    )
)
class PublicEventListView(PublicEventsMixin, generics.ListAPIView):
    """Published events that have not ended, soonest first."""

    filter_backends = [DjangoFilterBackend]
    filterset_class = PublicEventFilter

    def get_queryset(self):
        return (
            super()
            .get_queryset()
            .filter(status=EventStatus.PUBLISHED, end__gt=timezone.now())
            .order_by("start", "pk")
        )


@extend_schema_view(
    get=extend_schema(
        operation_id="events_retrieve",
        tags=["events"],
        responses={200: PublicEventSerializer, 404: NO_PUBLIC_EVENT},
    )
)
class PublicEventDetailView(PublicEventsMixin, generics.RetrieveAPIView):
    """A published, postponed or cancelled event, even one that has ended."""

    def get_queryset(self):
        return super().get_queryset().exclude(status=EventStatus.DRAFT)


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


class EventStatusView(OwnEventsMixin, generics.GenericAPIView):
    """Move one of your events to another status."""

    # The service function that makes the move.
    move = None

    def post(self, request, *args, **kwargs):
        event = self.get_object()
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        event = self.move(event.pk, request.user, **serializer.validated_data)
        context = self.get_serializer_context()
        return Response(EventSerializer(event, context=context).data)


def _status_schema(action, conflict):
    return extend_schema_view(
        post=extend_schema(
            operation_id=f"organizer_events_{action}",
            tags=["events"],
            responses={
                200: EventSerializer,
                400: INVALID,
                401: NOT_SIGNED_IN,
                403: NOT_ORGANIZER,
                404: UNKNOWN_EVENT,
                409: conflict,
            },
        )
    )


@_status_schema("publish", CANNOT_PUBLISH)
class EventPublishView(EventStatusView):
    """Publish a draft, or a postponed event with new dates."""

    serializer_class = PublishEventSerializer
    move = staticmethod(services.publish)


@_status_schema("postpone", CANNOT_POSTPONE)
class EventPostponeView(EventStatusView):
    """Postpone a published event. It sells nothing until published again."""

    serializer_class = StatusChangeSerializer
    move = staticmethod(services.postpone)


@_status_schema("cancel", CANNOT_CANCEL)
class EventCancelView(EventStatusView):
    """Cancel a published or postponed event. This cannot be undone."""

    serializer_class = StatusChangeSerializer
    move = staticmethod(services.cancel)


class EventLookupMixin:
    """The event named by event_pk. Another organizer's event is missing."""

    def _find_event(self, events):
        events = OwnsEvent.scope(events, self.request.user)
        return get_object_or_404(events, pk=self.kwargs["event_pk"])

    @cached_property
    def event(self):
        return self._find_event(Event.objects.all())

    def lock_event(self):
        """Call inside a transaction, before reading anything that is checked."""
        self.event = self._find_event(Event.objects.select_for_update())


class EventTicketTypesMixin(EventLookupMixin):
    """The ticket types of one event.

    Writes lock the event first, so that simultaneous ones cannot exceed its
    capacity together.
    """

    permission_classes = [IsApprovedOrganizer, OwnsTicketType]
    serializer_class = TicketTypeSerializer
    queryset = TicketType.objects.all()

    def get_queryset(self):
        return super().get_queryset().filter(event=self.event)


@extend_schema_view(
    get=extend_schema(
        operation_id="organizer_ticket_types_list",
        tags=["events"],
        responses={
            200: TicketTypeSerializer,
            401: NOT_SIGNED_IN,
            403: NOT_ORGANIZER,
            404: UNKNOWN_EVENT_OR_PAGE,
        },
    ),
    post=extend_schema(
        operation_id="organizer_ticket_types_create",
        tags=["events"],
        responses={
            201: TicketTypeSerializer,
            400: INVALID,
            401: NOT_SIGNED_IN,
            403: NOT_ORGANIZER,
            404: UNKNOWN_EVENT,
        },
    ),
)
class TicketTypeListView(EventTicketTypesMixin, generics.ListCreateAPIView):
    """An event's ticket types, oldest first, or a new one."""

    @transaction.atomic
    def post(self, request, *args, **kwargs):
        self.lock_event()
        return super().post(request, *args, **kwargs)

    def perform_create(self, serializer):
        serializer.save(event=self.event)


@extend_schema_view(
    get=extend_schema(
        operation_id="organizer_ticket_types_retrieve",
        tags=["events"],
        responses={
            200: TicketTypeSerializer,
            401: NOT_SIGNED_IN,
            403: NOT_ORGANIZER,
            404: UNKNOWN_TICKET_TYPE,
        },
    ),
    patch=extend_schema(
        operation_id="organizer_ticket_types_partial_update",
        tags=["events"],
        responses={
            200: TicketTypeSerializer,
            400: INVALID,
            401: NOT_SIGNED_IN,
            403: NOT_ORGANIZER,
            404: UNKNOWN_TICKET_TYPE,
        },
    ),
    delete=extend_schema(
        operation_id="organizer_ticket_types_destroy",
        tags=["events"],
        responses={
            204: None,
            401: NOT_SIGNED_IN,
            403: NOT_ORGANIZER,
            404: UNKNOWN_TICKET_TYPE,
            409: IN_USE,
        },
    ),
)
class TicketTypeDetailView(
    EventTicketTypesMixin, generics.RetrieveUpdateDestroyAPIView
):
    """See, change or delete a ticket type."""

    http_method_names = ["get", "patch", "delete", "head", "options"]

    def get_queryset(self):
        queryset = super().get_queryset()
        if self.request.method in ("PATCH", "DELETE"):
            return queryset.select_for_update()
        return queryset

    @transaction.atomic
    def patch(self, request, *args, **kwargs):
        self.lock_event()
        return super().patch(request, *args, **kwargs)

    @transaction.atomic
    def delete(self, request, *args, **kwargs):
        self.lock_event()
        return super().delete(request, *args, **kwargs)

    def perform_destroy(self, instance):
        if instance.sold_count or instance.held_count:
            raise Conflict("A ticket type with sold or held tickets cannot be deleted.")
        instance.delete()


@extend_schema_view(
    get=extend_schema(
        operation_id="organizer_event_staff_list",
        tags=["events"],
        responses={
            200: EventStaffSerializer,
            401: NOT_SIGNED_IN,
            403: NOT_ORGANIZER,
            404: UNKNOWN_EVENT_OR_PAGE,
        },
    ),
    post=extend_schema(
        operation_id="organizer_event_staff_create",
        tags=["events"],
        responses={
            201: EventStaffSerializer,
            400: INVALID,
            401: NOT_SIGNED_IN,
            403: NOT_ORGANIZER,
            404: UNKNOWN_EVENT,
            409: ALREADY_STAFF,
        },
    ),
)
class EventStaffListView(EventLookupMixin, generics.ListCreateAPIView):
    """An event's door staff invitations, oldest first, or a new one by email."""

    permission_classes = [IsApprovedOrganizer, OwnsEvent]
    serializer_class = EventStaffSerializer
    queryset = EventStaff.objects.all()

    def get_queryset(self):
        return super().get_queryset().filter(event=self.event)

    def post(self, request, *args, **kwargs):
        # Before reading the body, so that a stranger learns only 404.
        self.event
        return super().post(request, *args, **kwargs)

    def perform_create(self, serializer):
        serializer.instance = services.invite(
            self.event.pk, serializer.validated_data["email"], self.request.user
        )


class EventStaffRevokeView(EventLookupMixin, generics.GenericAPIView):
    """Withdraw an invitation, or the rights of an accepted one."""

    permission_classes = [IsApprovedOrganizer, OwnsEvent]
    serializer_class = EventStaffSerializer

    @extend_schema(
        operation_id="organizer_event_staff_revoke",
        tags=["events"],
        request=None,
        responses={
            200: EventStaffSerializer,
            401: NOT_SIGNED_IN,
            403: NOT_ORGANIZER,
            404: UNKNOWN_STAFF,
            409: ALREADY_REVOKED,
        },
    )
    def post(self, request, event_pk, pk):
        try:
            staff = services.revoke(self.event.pk, pk)
        except EventStaff.DoesNotExist as error:
            raise Http404("No invitation matches the given query.") from error
        return Response(self.get_serializer(staff).data)


class StaffInvitationAcceptView(generics.GenericAPIView):
    """Accept the invitation sent to your email address."""

    permission_classes = [IsAuthenticated]
    serializer_class = StaffInvitationAcceptSerializer

    @extend_schema(
        operation_id="event_staff_accept",
        tags=["events"],
        responses={
            200: EventStaffSerializer,
            400: BAD_INVITATION,
            401: NOT_SIGNED_IN,
            403: NOT_INVITED,
            409: ALREADY_STAFF,
        },
    )
    def post(self, request):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        staff = services.accept(serializer.validated_data["token"], request.user)
        return Response(EventStaffSerializer(staff).data, status=status.HTTP_200_OK)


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
