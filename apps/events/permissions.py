from django.db.models import Exists, OuterRef, Q
from rest_framework.permissions import BasePermission

from apps.core.permissions import IsOwner
from apps.organizers.models import OrganizerStatus

from .models import EventStaff, EventStaffStatus


class OwnsEvent(IsOwner):
    owner_field = "organizer"


class OwnsTicketType(IsOwner):
    owner_field = "event__organizer"


class IsEventStaff(IsOwner):
    """Who may scan at an event: its accepted staff, its owner while an approved
    organizer, and admins.

    For Event objects only. As with IsOwner, anyone else gets 404, and a list
    view must filter with scope().
    """

    @classmethod
    def scope(cls, events, user):
        """The events of the queryset that the user is staff at, read afresh."""
        if not (user and user.is_authenticated):
            return events.none()
        if user.is_staff:
            return events.all()
        accepted = EventStaff.objects.filter(
            event=OuterRef("pk"), user=user, status=EventStaffStatus.ACCEPTED
        )
        owned = Q(
            organizer=user,
            organizer__organizer_profile__status=OrganizerStatus.APPROVED,
        )
        return events.filter(Q(Exists(accepted)) | owned)


class OnlyOrganizersCreate(BasePermission):
    """POST needs an approved application, even from an admin."""

    def has_permission(self, request, view):
        if request.method != "POST":
            return True
        user = request.user
        return bool(user and user.is_authenticated and user.is_organizer)
