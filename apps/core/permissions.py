from django.conf import settings
from rest_framework.permissions import BasePermission


class DocsPermission(BasePermission):
    """The API docs are public when DEBUG is true, and for staff only otherwise."""

    def has_permission(self, request, view):
        return settings.DEBUG or bool(request.user and request.user.is_staff)
