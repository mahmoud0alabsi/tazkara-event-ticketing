from rest_framework.permissions import BasePermission

from apps.core.permissions import IsOwner


class OwnsEvent(IsOwner):
    owner_field = "organizer"


class OwnsTicketType(IsOwner):
    owner_field = "event__organizer"


class OnlyOrganizersCreate(BasePermission):
    """POST needs an approved application, even from an admin."""

    def has_permission(self, request, view):
        if request.method != "POST":
            return True
        user = request.user
        return bool(user and user.is_authenticated and user.is_organizer)
