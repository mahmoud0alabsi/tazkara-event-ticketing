"""What each role may do. Views take their rules from here.

Roles come from the signed-in user's database record, never from the request
body, the query or the claims of a token.

- Attendee: every signed-in user. Use DRF's IsAuthenticated.
- Organizer: a user with an approved organizer profile. Use IsApprovedOrganizer.
- Door staff: assigned per event. The rule comes with the assignment model
  (P03-T04).
- Admin: an active user with is_staff. Use IsAdmin. Admins pass every rule here.

Every API view sets permission_classes itself, AllowAny for a public one.
"""

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.http import Http404
from rest_framework.permissions import BasePermission


def _is_admin(user):
    return bool(user and user.is_staff)


class IsAdmin(BasePermission):
    def has_permission(self, request, view):
        return _is_admin(request.user)


class IsApprovedOrganizer(BasePermission):
    """Approved organizers, and admins."""

    def has_permission(self, request, view):
        user = request.user
        if not (user and user.is_authenticated):
            return False
        return _is_admin(user) or user.is_organizer


class IsOwner(BasePermission):
    """Base class: only the owner of an object, or an admin, may reach it.

    A subclass sets owner_field, the lookup path from the object to its owning
    user, such as "user" or "organizer__user". The path must not cross a
    many-valued relation. For organizer objects, put IsApprovedOrganizer first:
    [IsApprovedOrganizer, OwnsEvent].

    Someone else's object is reported as missing (404), not forbidden. The check
    raises instead of returning False, so do not put a subclass on the left of
    "|": the other side would never be tried.

    DRF checks objects only when a view calls get_object(). A list view must
    filter its queryset with scope().
    """

    owner_field = None

    @classmethod
    def scope(cls, queryset, user):
        """The rows of the queryset that the user may reach."""
        # Checked before the role, so that testing as an admin shows the mistake.
        if not cls.owner_field:
            raise ImproperlyConfigured(f"{cls.__name__} must set owner_field.")
        if not (user and user.is_authenticated):
            return queryset.none()
        if _is_admin(user):
            return queryset.all()
        return queryset.filter(**{cls.owner_field: user})

    def has_permission(self, request, view):
        return bool(request.user and request.user.is_authenticated)

    def has_object_permission(self, request, view, obj):
        rows = type(obj)._base_manager.filter(pk=obj.pk)
        if self.scope(rows, request.user).exists():
            return True
        # Worded as get_object() words it for a missing object, so that the
        # answer does not reveal that this one exists.
        raise Http404(f"No {obj._meta.object_name} matches the given query.")


class DocsPermission(BasePermission):
    """The API docs are public when DEBUG is true, and for admins only otherwise."""

    def has_permission(self, request, view):
        return settings.DEBUG or _is_admin(request.user)
