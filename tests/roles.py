"""The role matrix: who gets which answer from each API endpoint.

A new endpoint needs a row in MATRIX for each of its methods, or a test fails.
"""

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import timedelta
from itertools import count

from django.contrib.auth.tokens import default_token_generator
from django.urls import URLResolver, get_resolver, reverse
from django.utils import timezone
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode
from rest_framework.views import APIView
from rest_framework_simplejwt.tokens import RefreshToken

from apps.accounts.models import User
from apps.events import models as event_models
from apps.events import tokens
from apps.events.models import Category, Event, Venue
from apps.organizers import services
from apps.organizers.models import OrganizerProfile, OrganizerStatus

ROLES = ("anonymous", "attendee", "organizer", "admin")
PASSWORD = "correct-horse-battery-staple"
DETAILS = {
    "organization_name": "Cairo Nights",
    "contact_email": "hello@nights.example",
    "contact_phone": "+20 100 000 0000",
}
_numbers = count()


def _new_user(**fields):
    email = f"user{next(_numbers)}@roles.example"
    return User.objects.create_user(email, PASSWORD, **fields)


def make_user(role):
    """A new user with the role, or None for anonymous."""
    if role not in ROLES:
        raise ValueError(f"Unknown role: {role}")
    if role == "anonymous":
        return None
    user = _new_user(is_staff=role == "admin")
    if role == "organizer":
        OrganizerProfile.objects.create(
            user=user,
            status=OrganizerStatus.APPROVED,
            decided_at=timezone.now(),
            **DETAILS,
        )
    return user


@dataclass(frozen=True)
class Endpoint:
    """One method of a route, and the status each role gets from it.

    A callable in place of kwargs or data is called just before the request,
    to create what the request needs.
    """

    route: str
    method: str
    expected: dict
    kwargs: dict | Callable = field(default_factory=dict)
    data: dict | Callable | None = None


def request_as(client, user, endpoint):
    """Send the endpoint's request as the user, or anonymously if None."""
    kwargs, data = (
        value() if callable(value) else value
        for value in (endpoint.kwargs, endpoint.data)
    )
    headers = {}
    client.logout()
    if user:
        # The API reads the token, and the docs read the session.
        client.force_login(user)
        token = RefreshToken.for_user(user).access_token
        headers["authorization"] = f"Bearer {token}"
    options = {"headers": headers}
    if endpoint.method != "get":
        options.update(data=data or {}, content_type="application/json")
    url = reverse(endpoint.route, kwargs=kwargs)
    return getattr(client, endpoint.method)(url, **options)


def _routes(patterns, prefix="", namespace=""):
    for pattern in patterns:
        path = prefix + str(pattern.pattern)
        if isinstance(pattern, URLResolver):
            inner = namespace
            if pattern.namespace:
                inner += f"{pattern.namespace}:"
            yield from _routes(pattern.url_patterns, path, inner)
        else:
            name = f"{namespace}{pattern.name}" if pattern.name else path
            yield path, name, pattern.callback


def api_endpoints():
    """(route name, method, view) for everything under /api/ in the URL config."""
    endpoints = []
    for path, name, callback in _routes(get_resolver().url_patterns):
        if not path.startswith("api/"):
            continue
        actions = getattr(callback, "actions", None)
        if actions:
            # A viewset route names its methods here. DRF adds "head" to the same
            # dict once the route has served a request.
            methods = [method for method in actions if method != "head"]
        else:
            view = getattr(callback, "view_class", None)
            methods = [
                method
                for method in getattr(view, "http_method_names", [])
                if method != "options" and hasattr(view, method)
            ]
        # A plain function lists no methods. Keep it, so that the tests see it.
        endpoints += [(name, method, callback) for method in methods or [None]]
    return endpoints


def has_explicit_permission(callback):
    """Whether the view names its permissions, rather than inheriting the default."""
    view = getattr(callback, "cls", None) or getattr(callback, "view_class", None)
    if view is None or not issubclass(view, APIView):
        return False
    initkwargs = getattr(callback, "initkwargs", {})
    classes = initkwargs.get("permission_classes", view.permission_classes)
    # @api_view copies the default onto its class, so compare the object itself.
    return bool(classes) and classes is not APIView.permission_classes


def _expect(anonymous, attendee, organizer, admin):
    return dict(zip(ROLES, (anonymous, attendee, organizer, admin), strict=True))


def _everyone(status):
    return _expect(status, status, status, status)


ADMIN_ONLY = _expect(401, 403, 403, 200)
# The docs use session sign-in, which answers 403 to anonymous callers.
DOCS = _expect(403, 403, 403, 200)


def _registration():
    return {
        "email": f"new{next(_numbers)}@roles.example",
        "full_name": "New Person",
        "password": PASSWORD,
    }


def _credentials():
    return {"email": _new_user().email, "password": PASSWORD}


def _refresh_token():
    return {"refresh": str(RefreshToken.for_user(_new_user()))}


def _email():
    return {"email": _new_user().email}


def _reset_link():
    user = _new_user()
    return {
        "uid": urlsafe_base64_encode(force_bytes(user.pk)),
        "token": default_token_generator.make_token(user),
        "new_password": "another-long-passphrase",
    }


def _pending_application():
    return {"pk": services.apply(_new_user(), **DETAILS).pk}


def _event_fields():
    """A valid body for a new event, with a new category and venue."""
    number = next(_numbers)
    start = timezone.now() + timedelta(days=30)
    venue = Venue.objects.create(
        name=f"Hall {number}", address="1 Nile St", city="Cairo", capacity=100
    )
    return {
        "title": "Launch night",
        "category": Category.objects.create(name=f"Music {number}").pk,
        "venue": venue.pk,
        "start": start.isoformat(),
        "end": (start + timedelta(hours=2)).isoformat(),
        "capacity": 50,
    }


def _someone_elses_event():
    fields = _event_fields()
    fields["category_id"] = fields.pop("category")
    fields["venue_id"] = fields.pop("venue")
    organizer = make_user("organizer")
    return {"pk": Event.objects.create(organizer=organizer, **fields).pk}


def _ticket_type_fields():
    now = timezone.now()
    return {
        "name": "General",
        "price": 500,
        "quantity": 10,
        "sales_start": (now + timedelta(days=1)).isoformat(),
        "sales_end": (now + timedelta(days=2)).isoformat(),
        "per_person_limit": 4,
    }


def _someone_elses_ticket_type_list():
    return {"event_pk": _someone_elses_event()["pk"]}


def _someone_elses_ticket_type():
    kwargs = _someone_elses_ticket_type_list()
    ticket_type = event_models.TicketType.objects.create(
        event_id=kwargs["event_pk"], **_ticket_type_fields()
    )
    return {**kwargs, "pk": ticket_type.pk}


def _staff_invitation():
    event = Event.objects.get(pk=_someone_elses_event()["pk"])
    return event_models.EventStaff.objects.create(
        event=event,
        email=f"door{next(_numbers)}@roles.example",
        invited_by=event.organizer,
        expires_at=timezone.now() + timedelta(days=1),
    )


def _someone_elses_staff_invitation():
    staff = _staff_invitation()
    return {"event_pk": staff.event_id, "pk": staff.pk}


def _invitation_token():
    return {"token": tokens.make_invite_token(_staff_invitation())}


def _someone_elses_publishable_event():
    kwargs = _someone_elses_event()
    event_models.TicketType.objects.create(
        event_id=kwargs["pk"], **_ticket_type_fields()
    )
    return kwargs


def _someone_elses_published_event():
    kwargs = _someone_elses_event()
    published = event_models.EventStatus.PUBLISHED
    Event.objects.filter(**kwargs).update(status=published)
    return kwargs


MATRIX = [
    Endpoint("health", "get", _everyone(200)),
    Endpoint("schema", "get", DOCS),
    Endpoint("docs", "get", DOCS),
    Endpoint("auth-register", "post", _everyone(201), data=_registration),
    Endpoint("auth-login", "post", _everyone(200), data=_credentials),
    Endpoint("auth-refresh", "post", _everyone(200), data=_refresh_token),
    Endpoint("auth-logout", "post", _everyone(204), data=_refresh_token),
    Endpoint("auth-password-reset", "post", _everyone(204), data=_email),
    Endpoint("auth-password-reset-confirm", "post", _everyone(204), data=_reset_link),
    Endpoint("auth-me", "get", _expect(401, 200, 200, 200)),
    Endpoint("organizer-application", "get", _expect(401, 404, 200, 404)),
    Endpoint(
        "organizer-application", "post", _expect(401, 201, 409, 201), data=DETAILS
    ),
    Endpoint("admin-organizer-application-list", "get", ADMIN_ONLY),
    Endpoint(
        "admin-organizer-application-approve",
        "post",
        ADMIN_ONLY,
        kwargs=_pending_application,
    ),
    Endpoint(
        "admin-organizer-application-reject",
        "post",
        ADMIN_ONLY,
        kwargs=_pending_application,
        data={"rejection_reason": "Too vague"},
    ),
    Endpoint("organizer-event-list", "get", _expect(401, 403, 200, 200)),
    Endpoint(
        "organizer-event-list",
        "post",
        _expect(401, 403, 201, 403),
        data=_event_fields,
    ),
    # The event is another organizer's, so the organizer here gets 404.
    Endpoint(
        "organizer-event-detail",
        "get",
        _expect(401, 403, 404, 200),
        kwargs=_someone_elses_event,
    ),
    Endpoint(
        "organizer-event-detail",
        "patch",
        _expect(401, 403, 404, 200),
        kwargs=_someone_elses_event,
        data={"title": "Renamed"},
    ),
    Endpoint(
        "organizer-event-publish",
        "post",
        _expect(401, 403, 404, 200),
        kwargs=_someone_elses_publishable_event,
    ),
    Endpoint(
        "organizer-event-postpone",
        "post",
        _expect(401, 403, 404, 200),
        kwargs=_someone_elses_published_event,
    ),
    Endpoint(
        "organizer-event-cancel",
        "post",
        _expect(401, 403, 404, 200),
        kwargs=_someone_elses_published_event,
    ),
    Endpoint(
        "organizer-ticket-type-list",
        "get",
        _expect(401, 403, 404, 200),
        kwargs=_someone_elses_ticket_type_list,
    ),
    Endpoint(
        "organizer-ticket-type-list",
        "post",
        _expect(401, 403, 404, 201),
        kwargs=_someone_elses_ticket_type_list,
        data=_ticket_type_fields,
    ),
    Endpoint(
        "organizer-ticket-type-detail",
        "get",
        _expect(401, 403, 404, 200),
        kwargs=_someone_elses_ticket_type,
    ),
    Endpoint(
        "organizer-ticket-type-detail",
        "patch",
        _expect(401, 403, 404, 200),
        kwargs=_someone_elses_ticket_type,
        data={"name": "Renamed"},
    ),
    Endpoint(
        "organizer-ticket-type-detail",
        "delete",
        _expect(401, 403, 404, 204),
        kwargs=_someone_elses_ticket_type,
    ),
    Endpoint(
        "organizer-event-staff-list",
        "get",
        _expect(401, 403, 404, 200),
        kwargs=_someone_elses_ticket_type_list,
    ),
    Endpoint(
        "organizer-event-staff-list",
        "post",
        _expect(401, 403, 404, 201),
        kwargs=_someone_elses_ticket_type_list,
        data=_email,
    ),
    Endpoint(
        "organizer-event-staff-revoke",
        "post",
        _expect(401, 403, 404, 200),
        kwargs=_someone_elses_staff_invitation,
    ),
    # The invitation is for someone else, whatever the caller's role.
    Endpoint(
        "event-staff-accept",
        "post",
        _expect(401, 403, 403, 403),
        data=_invitation_token,
    ),
    Endpoint("organizer-category-list", "get", _expect(401, 403, 200, 200)),
    Endpoint("organizer-venue-list", "get", _expect(401, 403, 200, 200)),
    Endpoint("event-list", "get", _everyone(200)),
    Endpoint(
        "event-detail", "get", _everyone(200), kwargs=_someone_elses_published_event
    ),
]
