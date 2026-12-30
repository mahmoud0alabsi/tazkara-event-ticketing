"""Door staff: inviting, accepting, revoking and the rights that follow."""

import re
from datetime import timedelta
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest
import yaml
from django.db import IntegrityError
from django.urls import reverse
from django.utils import timezone
from rest_framework import generics
from rest_framework.response import Response
from rest_framework.test import APIRequestFactory
from rest_framework_simplejwt.tokens import AccessToken

from apps.accounts.models import User
from apps.events import services, tokens
from apps.events.models import (
    Category,
    Event,
    EventStaff,
    EventStaffStatus,
    Venue,
)
from apps.events.permissions import IsEventStaff
from apps.events.tasks import send_staff_invite_email
from apps.organizers.models import OrganizerProfile

from .roles import PASSWORD, make_user
from .test_events import DETAIL, assert_field_error, call, make_event

pytestmark = pytest.mark.django_db

LIST = "organizer-event-staff-list"
REVOKE = "organizer-event-staff-revoke"
ACCEPT = "event-staff-accept"


# A stand-in: no endpoint uses staff rights until tickets can be scanned.
class ScanView(generics.GenericAPIView):
    permission_classes = [IsEventStaff]
    queryset = Event.objects.all()

    def get(self, request, pk):
        self.get_object()
        return Response()


@pytest.fixture
def owner():
    return make_user("organizer")


@pytest.fixture
def category():
    return Category.objects.create(name="Music")


@pytest.fixture
def venue():
    return Venue.objects.create(
        name="Main Hall", address="1 Nile St", city="Cairo", capacity=100
    )


@pytest.fixture
def event(owner, category, venue):
    return make_event(owner, category, venue)


@pytest.fixture
def door():
    return User.objects.create_user("door@x.com", PASSWORD)


@pytest.fixture
def staff(event, owner, door):
    return services.invite(event.pk, door.email, owner)


def invite(client, user, event, email):
    return call(client, user, "post", LIST, {"email": email}, event_pk=event.pk)


def accept(client, user, token):
    return call(client, user, "post", ACCEPT, {"token": token})


def revoke(client, user, staff, event_pk=None):
    return call(
        client, user, "post", REVOKE, event_pk=event_pk or staff.event_id, pk=staff.pk
    )


def scan(headers, event):
    request = APIRequestFactory().get("/", headers=headers)
    return ScanView.as_view()(request, pk=event.pk).status_code


def bearer(user):
    return {"authorization": f"Bearer {AccessToken.for_user(user)}"}


def token_in(message):
    url = urlsplit(re.search(r"http\S+", message.body).group())
    assert f"{url.scheme}://{url.netloc}{url.path}" == (
        "http://front.example/staff-invitation"
    )
    [token] = parse_qs(url.query)["token"]
    return token


@pytest.mark.parametrize("role", ["owner", "admin"])
def test_the_owner_and_an_admin_invite_list_and_revoke(client, owner, event, role):
    user = owner if role == "owner" else make_user("admin")

    created = invite(client, user, event, "Door@X.com")
    assert created.status_code == 201
    body = created.json()
    assert body["email"] == "door@x.com"
    assert body["status"] == "invited"
    assert body["event"] == event.pk
    assert body["invited_by"] == user.pk
    assert body["user"] is None

    row = EventStaff.objects.get()
    revoked = revoke(client, user, row)
    assert revoked.status_code == 200
    assert revoked.json()["status"] == "revoked"
    listed = call(client, user, "get", LIST, event_pk=event.pk)
    assert listed.status_code == 200
    assert [item["status"] for item in listed.json()["results"]] == ["revoked"]


@pytest.mark.parametrize(
    ("role", "expected"), [("organizer", 404), ("attendee", 403), ("anonymous", 401)]
)
def test_others_cannot_invite_list_or_revoke(client, event, staff, role, expected):
    user = make_user(role)

    assert invite(client, user, event, "new@x.com").status_code == expected
    assert invite(client, user, event, "not an address").status_code == expected
    assert call(client, user, "get", LIST, event_pk=event.pk).status_code == expected
    assert revoke(client, user, staff).status_code == expected
    assert [row.status for row in EventStaff.objects.all()] == ["invited"]


def test_one_link_is_emailed_and_the_api_never_shows_the_token(
    client, owner, event, mailoutbox, django_capture_on_commit_callbacks
):
    with django_capture_on_commit_callbacks(execute=True):
        created = invite(client, owner, event, "door@x.com")

    [message] = mailoutbox
    assert message.to == ["door@x.com"]
    token = token_in(message)
    listed = call(client, owner, "get", LIST, event_pk=event.pk)
    for response in (created, listed):
        assert "token" not in response.content.decode()
        assert token not in response.content.decode()


def test_a_new_person_registers_then_accepts(
    client, owner, event, mailoutbox, django_capture_on_commit_callbacks
):
    with django_capture_on_commit_callbacks(execute=True):
        invite(client, owner, event, "new@x.com")
    token = token_in(mailoutbox[0])
    credentials = {"email": "NEW@X.com", "password": "a-Long-test-passphrase-42"}
    registered = client.post(
        reverse("auth-register"),
        {**credentials, "full_name": "New Person"},
        content_type="application/json",
    )
    assert registered.status_code == 201
    login = client.post(
        reverse("auth-login"), credentials, content_type="application/json"
    )

    response = client.post(
        reverse(ACCEPT),
        {"token": token},
        content_type="application/json",
        headers={"authorization": f"Bearer {login.json()['access']}"},
    )

    assert response.status_code == 200
    assert response.json()["status"] == "accepted"
    assert response.json()["user"] == registered.json()["id"]
    assert response.json()["accepted_at"]


def test_an_existing_account_accepts(client, door, staff):
    response = accept(client, door, tokens.make_invite_token(staff))

    assert response.status_code == 200
    staff.refresh_from_db()
    assert (staff.status, staff.user) == (EventStaffStatus.ACCEPTED, door)


@pytest.mark.parametrize("who", ["attendee", "admin", "owner"])
def test_only_the_invited_account_accepts(client, owner, door, staff, who):
    other = owner if who == "owner" else make_user(who)
    token = tokens.make_invite_token(staff)

    assert accept(client, other, token).status_code == 403
    staff.refresh_from_db()
    assert (staff.status, staff.user) == (EventStaffStatus.INVITED, None)
    assert accept(client, door, token).status_code == 200


@pytest.mark.parametrize("state", ["altered", "expired", "old", "revoked", "used"])
def test_a_bad_link_is_refused(client, door, staff, settings, state):
    token = tokens.make_invite_token(staff)
    if state == "altered":
        token = token[:-1] + ("A" if token[-1] != "A" else "B")
    elif state == "expired":
        EventStaff.objects.update(expires_at=timezone.now() - timedelta(seconds=1))
    elif state == "old":
        settings.STAFF_INVITE_TIMEOUT = -1
    elif state == "revoked":
        services.revoke(staff.event_id, staff.pk)
    else:
        assert accept(client, door, token).status_code == 200
    before = EventStaff.objects.values().get()

    assert_field_error(accept(client, door, token), "token")
    assert EventStaff.objects.values().get() == before


def test_a_revoked_accepted_link_cannot_be_reused(client, door, staff):
    token = tokens.make_invite_token(staff)
    accept(client, door, token)
    services.revoke(staff.event_id, staff.pk)

    assert_field_error(accept(client, door, token), "token")


def test_inviting_again_replaces_the_older_link(client, owner, event, door, staff):
    old = tokens.make_invite_token(staff)

    assert invite(client, owner, event, "DOOR@x.com").status_code == 201
    new = EventStaff.objects.get(status=EventStaffStatus.INVITED)

    assert_field_error(accept(client, door, old), "token")
    assert accept(client, door, tokens.make_invite_token(new)).status_code == 200


def test_accepted_staff_cannot_be_invited_again(client, owner, event, door, staff):
    services.accept(tokens.make_invite_token(staff), door)

    assert invite(client, owner, event, door.email).status_code == 409
    assert EventStaff.objects.get().status == EventStaffStatus.ACCEPTED


def test_staff_under_a_new_address_cannot_accept_twice(
    client, owner, event, door, staff
):
    services.accept(tokens.make_invite_token(staff), door)
    door.email = "moved@x.com"
    door.save()
    second = services.invite(event.pk, door.email, owner)

    assert accept(client, door, tokens.make_invite_token(second)).status_code == 409


def test_the_owners_address_cannot_be_invited(client, owner, event):
    response = invite(client, make_user("admin"), event, owner.email.upper())

    assert_field_error(response, "email")
    assert not EventStaff.objects.exists()


def test_revoking_twice_or_through_another_event(client, owner, category, venue, staff):
    other = make_event(owner, category, venue)

    assert revoke(client, owner, staff, event_pk=other.pk).status_code == 404
    assert revoke(client, owner, staff).status_code == 200
    assert revoke(client, owner, staff).status_code == 409


def test_rights_cover_one_event_from_accepting_until_revoking(
    owner, category, venue, event, door, staff
):
    other = make_event(owner, category, venue)
    headers = bearer(door)
    assert scan(headers, event) == 404

    services.accept(tokens.make_invite_token(staff), door)

    assert scan(headers, event) == 200
    assert scan(headers, other) == 404
    assert list(IsEventStaff.scope(Event.objects.all(), door)) == [event]

    services.revoke(event.pk, staff.pk)

    assert scan(headers, event) == 404
    assert not IsEventStaff.scope(Event.objects.all(), door).exists()


def test_the_approved_owner_and_admins_pass_the_staff_rule(owner, event):
    headers = bearer(owner)

    assert scan(headers, event) == 200
    assert scan(bearer(make_user("admin")), event) == 200
    assert scan(bearer(make_user("organizer")), event) == 404
    assert scan({}, event) == 401
    OrganizerProfile.objects.filter(user=owner).delete()
    assert scan(headers, event) == 404


def test_staff_cannot_read_edit_or_invite(client, event, door, staff):
    services.accept(tokens.make_invite_token(staff), door)

    read = call(client, door, "get", DETAIL, pk=event.pk)
    edited = call(client, door, "patch", DETAIL, {"title": "Mine"}, pk=event.pk)

    assert read.status_code == edited.status_code == 403
    assert invite(client, door, event, "friend@x.com").status_code == 403


def test_an_invite_is_saved_if_its_email_cannot_be_queued(
    client, owner, event, monkeypatch, django_capture_on_commit_callbacks
):
    def fail(*args):
        raise ConnectionError("Redis is down")

    monkeypatch.setattr(send_staff_invite_email, "delay", fail)

    with django_capture_on_commit_callbacks(execute=True):
        response = invite(client, owner, event, "door@x.com")

    assert response.status_code == 201
    assert EventStaff.objects.get().status == EventStaffStatus.INVITED


@pytest.mark.parametrize("state", ["revoked", "accepted", "expired"])
def test_a_closed_invite_is_not_emailed(door, staff, mailoutbox, state):
    if state == "revoked":
        services.revoke(staff.event_id, staff.pk)
    elif state == "accepted":
        services.accept(tokens.make_invite_token(staff), door)
    else:
        EventStaff.objects.update(expires_at=timezone.now())

    send_staff_invite_email(staff.pk)

    assert not mailoutbox


@pytest.mark.parametrize(
    "status", [EventStaffStatus.INVITED, EventStaffStatus.ACCEPTED]
)
def test_the_database_refuses_a_second_active_row(owner, door, staff, status):
    with pytest.raises(IntegrityError):
        EventStaff.objects.create(
            event=staff.event,
            email="DOOR@x.com",
            user=door,
            status=status,
            invited_by=owner,
            expires_at=staff.expires_at,
        )


def test_the_schema_lists_the_operations_and_their_responses():
    path = Path(__file__).resolve().parent.parent / "openapi.yaml"
    paths = yaml.safe_load(path.read_text(encoding="utf-8"))["paths"]
    staff = "/api/v1/organizer/events/{event_pk}/staff/"
    expected = {
        (staff, "get"): {"200", "401", "403", "404"},
        (staff, "post"): {"201", "400", "401", "403", "404", "409"},
        (staff + "{id}/revoke/", "post"): {"200", "401", "403", "404", "409"},
        ("/api/v1/staff-invitations/accept/", "post"): {
            "200",
            "400",
            "401",
            "403",
            "409",
        },
    }

    for (url, method), statuses in expected.items():
        assert set(paths[url][method]["responses"]) == statuses | {"default"}
