"""Organizers' draft events, and the categories and venues they choose from."""

import json
from datetime import datetime, timedelta
from pathlib import Path

import pytest
import yaml
from django.db import IntegrityError
from django.db.models import ProtectedError
from django.urls import reverse
from django.utils import timezone
from rest_framework_simplejwt.tokens import AccessToken

from apps.events.models import Category, Event, EventStatus, Venue
from apps.organizers.models import OrganizerProfile, OrganizerStatus

from .roles import DETAILS, make_user

pytestmark = pytest.mark.django_db

LIST = "organizer-event-list"
DETAIL = "organizer-event-detail"
LOOKUPS = ["organizer-category-list", "organizer-venue-list"]


@pytest.fixture
def owner():
    return make_user("organizer")


@pytest.fixture
def admin():
    return make_user("admin")


@pytest.fixture
def category():
    return Category.objects.create(name="Music")


@pytest.fixture
def venue():
    return Venue.objects.create(
        name="Main Hall", address="1 Nile St", city="Cairo", capacity=100
    )


def in_days(days):
    return (timezone.now() + timedelta(days=days)).replace(microsecond=0)


@pytest.fixture
def body(category, venue):
    return {
        "title": "Launch night",
        "category": category.pk,
        "venue": venue.pk,
        "start": in_days(30).isoformat(),
        "end": in_days(31).isoformat(),
        "capacity": 50,
    }


def make_event(organizer, category, venue, **fields):
    values = {
        "title": "Launch night",
        "start": in_days(30),
        "end": in_days(31),
        "capacity": 50,
        **fields,
    }
    return Event.objects.create(
        organizer=organizer, category=category, venue=venue, **values
    )


@pytest.fixture
def event(owner, category, venue):
    return make_event(owner, category, venue)


def call(client, user, method, route, data=None, **kwargs):
    headers = {"authorization": f"Bearer {AccessToken.for_user(user)}"} if user else {}
    options = {"headers": headers}
    if data is not None:
        options.update(data=data, content_type="application/json")
    return getattr(client, method)(reverse(route, kwargs=kwargs), **options)


def create(client, user, data):
    return call(client, user, "post", LIST, data)


def edit(client, user, event, data):
    return call(client, user, "patch", DETAIL, data, pk=event.pk)


def assert_field_error(response, name):
    assert response.status_code == 400
    assert response.json()["code"] == "invalid"
    assert list(response.json()["fields"]) == [name]


def stored(event):
    return Event.objects.filter(pk=event.pk).values().get()


def test_a_new_event_is_a_draft_of_the_caller(client, owner, body):
    other = make_user("organizer")

    response = create(
        client, owner, {**body, "organizer": other.pk, "status": "published"}
    )

    assert response.status_code == 201
    event = Event.objects.get()
    assert event.organizer == owner
    assert event.status == EventStatus.DRAFT
    assert event.description == ""
    assert response.json()["organizer"] == owner.pk
    assert response.json()["status"] == "draft"
    assert response.json()["category"] == body["category"]
    assert response.json()["venue"] == body["venue"]


def test_the_list_shows_own_events_and_all_to_admins(
    client, owner, admin, category, venue
):
    later = make_event(owner, category, venue, start=in_days(40), end=in_days(41))
    sooner = make_event(owner, category, venue)
    other = make_event(make_user("organizer"), category, venue)

    mine = call(client, owner, "get", LIST).json()
    everything = call(client, admin, "get", LIST).json()

    assert [row["id"] for row in mine["results"]] == [sooner.pk, later.pk]
    assert {row["id"] for row in everything["results"]} == {
        sooner.pk,
        later.pk,
        other.pk,
    }


@pytest.mark.parametrize("method", ["get", "patch"])
def test_another_organizer_gets_404(client, event, method):
    other = make_user("organizer")
    data = {"title": "Taken"} if method == "patch" else None
    before = stored(event)

    refused = call(client, other, method, DETAIL, data, pk=event.pk)
    missing = call(client, other, method, DETAIL, data, pk=10**9)

    assert refused.status_code == missing.status_code == 404
    assert refused.json() == missing.json()
    assert stored(event) == before


@pytest.mark.parametrize("who", ["owner", "admin"])
def test_the_owner_and_an_admin_can_edit(client, owner, admin, event, who):
    user = {"owner": owner, "admin": admin}[who]

    assert call(client, user, "get", DETAIL, pk=event.pk).status_code == 200
    response = edit(
        client,
        user,
        event,
        {"title": "Renamed", "organizer": admin.pk, "status": "published"},
    )

    assert response.status_code == 200
    event.refresh_from_db()
    assert event.title == "Renamed"
    assert event.organizer == owner
    assert event.status == EventStatus.DRAFT


@pytest.mark.parametrize("method", ["put", "delete"])
def test_events_are_not_replaced_or_deleted(client, owner, event, method):
    assert call(client, owner, method, DETAIL, pk=event.pk).status_code == 405


@pytest.mark.parametrize(
    "status", [None, OrganizerStatus.PENDING, OrganizerStatus.REJECTED]
)
def test_only_approved_organizers_reach_events(client, event, body, status):
    user = make_user("attendee")
    if status:
        decided_at = None if status == OrganizerStatus.PENDING else timezone.now()
        OrganizerProfile.objects.create(
            user=user, status=status, decided_at=decided_at, **DETAILS
        )

    assert call(client, user, "get", LIST).status_code == 403
    assert create(client, user, body).status_code == 403
    assert call(client, user, "get", DETAIL, pk=event.pk).status_code == 403
    assert edit(client, user, event, {"title": "Taken"}).status_code == 403
    assert Event.objects.get().title == "Launch night"


def test_anonymous_callers_get_401(client, event, body):
    assert call(client, None, "get", LIST).status_code == 401
    assert create(client, None, body).status_code == 401
    assert call(client, None, "get", DETAIL, pk=event.pk).status_code == 401
    assert edit(client, None, event, {"title": "Taken"}).status_code == 401


def test_an_admin_without_an_application_cannot_create(client, admin, body):
    assert create(client, admin, body).status_code == 403
    assert not Event.objects.exists()


@pytest.mark.parametrize("days", [0, -1], ids=["now", "past"])
def test_the_start_must_be_in_the_future_at_creation(client, owner, body, days):
    data = {**body, "start": in_days(days).isoformat()}

    assert_field_error(create(client, owner, data), "start")
    assert not Event.objects.exists()


@pytest.mark.parametrize("hours", [0, -1], ids=["equal", "before"])
def test_the_end_must_be_after_the_start(client, owner, body, hours):
    start = in_days(30)
    data = {
        **body,
        "start": start.isoformat(),
        "end": (start + timedelta(hours=hours)).isoformat(),
    }

    assert_field_error(create(client, owner, data), "end")
    assert not Event.objects.exists()


@pytest.mark.parametrize(
    ("name", "days"),
    [("end", 30), ("end", 29), ("start", 31), ("start", 32)],
)
def test_editing_one_time_keeps_the_end_after_the_start(
    client, owner, category, venue, name, days
):
    start, end = in_days(30), in_days(31)
    event = make_event(owner, category, venue, start=start, end=end)
    before = stored(event)
    value = start + timedelta(days=days - 30)

    response = edit(client, owner, event, {name: value.isoformat()})

    assert_field_error(response, "end")
    assert stored(event) == before


@pytest.mark.parametrize("capacity", [0, -1, 101, 2**31])
def test_a_wrong_capacity_is_rejected(client, owner, body, event, capacity):
    before = stored(event)

    created = create(client, owner, {**body, "capacity": capacity})
    edited = edit(client, owner, event, {"capacity": capacity})

    assert_field_error(created, "capacity")
    assert_field_error(edited, "capacity")
    assert Event.objects.count() == 1
    assert stored(event) == before


def test_the_venue_capacity_itself_is_accepted(client, owner, body):
    assert create(client, owner, {**body, "capacity": 100}).status_code == 201


def test_moving_to_a_smaller_venue_is_checked(client, owner, event):
    small = Venue.objects.create(name="Room", address="2 St", city="Giza", capacity=10)

    assert_field_error(edit(client, owner, event, {"venue": small.pk}), "capacity")
    assert stored(event)["venue_id"] != small.pk

    response = edit(client, owner, event, {"venue": small.pk, "capacity": 10})
    assert response.status_code == 200


@pytest.mark.parametrize("value", ["1e999", "-1e999", "1e300"])
@pytest.mark.parametrize("name", ["category", "venue"])
def test_an_overflowing_category_or_venue_is_rejected(
    client, owner, body, event, name, value
):
    # Raw JSON, as json.dumps would write infinity as the refused Infinity.
    headers = {"authorization": f"Bearer {AccessToken.for_user(owner)}"}
    before = stored(event)

    created = client.post(
        reverse(LIST),
        data=json.dumps({**body, name: "?"}).replace('"?"', value),
        content_type="application/json",
        headers=headers,
    )
    edited = client.patch(
        reverse(DETAIL, kwargs={"pk": event.pk}),
        data=f'{{"{name}": {value}}}',
        content_type="application/json",
        headers=headers,
    )

    assert_field_error(created, name)
    assert_field_error(edited, name)
    assert Event.objects.count() == 1
    assert stored(event) == before


@pytest.mark.parametrize("name", ["category", "venue"])
def test_an_unknown_category_or_venue_is_rejected(client, owner, body, name):
    assert_field_error(create(client, owner, {**body, name: 10**9}), name)


def test_times_are_accepted_with_an_offset_and_returned_in_utc(client, owner, body):
    year = timezone.now().year + 1
    data = {
        **body,
        "start": f"{year}-06-01T20:00:00+02:00",
        "end": f"{year}-06-01T23:00:00+02:00",
    }

    response = create(client, owner, data)

    assert response.status_code == 201
    assert response.json()["start"] == f"{year}-06-01T18:00:00Z"
    assert response.json()["end"] == f"{year}-06-01T21:00:00Z"
    assert Event.objects.get().start == datetime.fromisoformat(data["start"])


@pytest.mark.parametrize("name", ["start", "end"])
@pytest.mark.parametrize(
    "value", ["2099-06-01T20:00:00", "2099-06-01"], ids=["naive", "date"]
)
def test_a_time_without_an_offset_is_rejected(client, owner, body, event, name, value):
    assert_field_error(create(client, owner, {**body, name: value}), name)
    assert_field_error(edit(client, owner, event, {name: value}), name)


def test_a_started_event_can_still_be_edited(client, owner, category, venue):
    event = make_event(owner, category, venue, start=in_days(-1), end=in_days(1))

    response = edit(client, owner, event, {"title": "Renamed"})

    assert response.status_code == 200


def test_withdrawing_an_approval_keeps_the_events(client, owner, admin, event):
    owner.organizer_profile.delete()
    owner.refresh_from_db()

    assert Event.objects.get() == event
    assert edit(client, admin, event, {"title": "Kept"}).status_code == 200
    for row in (owner, event.category, event.venue):
        with pytest.raises(ProtectedError):
            row.delete()


@pytest.mark.parametrize(
    ("fields", "constraint"),
    [
        ({"end": timedelta(0)}, "events_event_end_after_start"),
        ({"end": timedelta(hours=-1)}, "events_event_end_after_start"),
        ({"capacity": 0}, "events_event_capacity_positive"),
    ],
    ids=["end-equal", "end-before", "capacity-zero"],
)
def test_the_database_refuses_an_invalid_event(
    owner, category, venue, fields, constraint
):
    start = in_days(30)
    values = {"start": start, **fields}
    if "end" in values:
        values["end"] = start + values["end"]

    with pytest.raises(IntegrityError, match=constraint):
        make_event(owner, category, venue, **values)


def test_categories_are_listed_by_name(client, owner):
    music = Category.objects.create(name="Music")
    art = Category.objects.create(name="Art")

    response = call(client, owner, "get", "organizer-category-list")

    assert response.json()["results"] == [
        {"id": art.pk, "name": "Art"},
        {"id": music.pk, "name": "Music"},
    ]


def test_venues_are_listed_by_name_and_paginated(client, owner):
    for number in reversed(range(21)):
        Venue.objects.create(
            name=f"Hall {number:02}", address="1 St", city="Cairo", capacity=5
        )

    body = call(client, owner, "get", "organizer-venue-list").json()

    assert body["count"] == 21
    assert body["next"]
    assert [row["name"] for row in body["results"]] == [
        f"Hall {number:02}" for number in range(20)
    ]
    first = Venue.objects.get(name="Hall 00")
    assert body["results"][0] == {
        "id": first.pk,
        "name": "Hall 00",
        "address": "1 St",
        "city": "Cairo",
        "capacity": 5,
    }


def test_listed_ids_can_be_used_to_create_an_event(client, owner, body):
    ids = {
        name: call(client, owner, "get", route).json()["results"][0]["id"]
        for name, route in zip(("category", "venue"), LOOKUPS, strict=True)
    }

    assert create(client, owner, {**body, **ids}).status_code == 201


@pytest.mark.parametrize("route", LOOKUPS)
@pytest.mark.parametrize(
    ("role", "status"),
    [("anonymous", 401), ("attendee", 403), ("organizer", 200), ("admin", 200)],
)
def test_who_sees_the_lookup_lists(client, route, role, status):
    assert call(client, make_user(role), "get", route).status_code == status


@pytest.mark.parametrize("route", LOOKUPS)
def test_the_lookup_lists_are_read_only(client, admin, route):
    assert call(client, admin, "post", route, {"name": "New"}).status_code == 405


def test_the_schema_lists_the_operations_and_their_responses():
    path = Path(__file__).resolve().parent.parent / "openapi.yaml"
    paths = yaml.safe_load(path.read_text(encoding="utf-8"))["paths"]
    events = "/api/v1/organizer/events/"
    expected = {
        (events, "get"): {"200", "401", "403", "404"},
        (events, "post"): {"201", "400", "401", "403"},
        (events + "{id}/", "get"): {"200", "401", "403", "404"},
        (events + "{id}/", "patch"): {"200", "400", "401", "403", "404"},
        ("/api/v1/organizer/categories/", "get"): {"200", "401", "403", "404"},
        ("/api/v1/organizer/venues/", "get"): {"200", "401", "403", "404"},
    }

    for (url, method), statuses in expected.items():
        assert set(paths[url][method]["responses"]) == statuses | {"default"}
