"""Publishing, postponing and cancelling events."""

from datetime import timedelta
from pathlib import Path

import pytest
import yaml
from django.db import DatabaseError

from apps.events import services
from apps.events.models import (
    Category,
    Event,
    EventStatus,
    EventStatusChange,
    Venue,
)

from .roles import make_user
from .test_events import DETAIL, assert_field_error, call, in_days, make_event
from .test_ticket_types import make_type

pytestmark = pytest.mark.django_db

DRAFT = EventStatus.DRAFT
PUBLISHED = EventStatus.PUBLISHED
POSTPONED = EventStatus.POSTPONED
CANCELLED = EventStatus.CANCELLED
ROUTES = {
    "publish": "organizer-event-publish",
    "postpone": "organizer-event-postpone",
    "cancel": "organizer-event-cancel",
}
ALLOWED = [
    ("publish", DRAFT, PUBLISHED),
    ("postpone", PUBLISHED, POSTPONED),
    ("cancel", PUBLISHED, CANCELLED),
    ("publish", POSTPONED, PUBLISHED),
    ("cancel", POSTPONED, CANCELLED),
]
REFUSED = [
    (action, status)
    for action in ROUTES
    for status in EventStatus
    if (action, status) not in {(a, f) for a, f, _ in ALLOWED}
]


@pytest.fixture
def owner():
    return make_user("organizer")


@pytest.fixture
def event(owner):
    category = Category.objects.create(name="Music")
    venue = Venue.objects.create(
        name="Main Hall", address="1 Nile St", city="Cairo", capacity=100
    )
    event = make_event(owner, category, venue)
    make_type(event)
    return event


def put_in(event, status):
    Event.objects.filter(pk=event.pk).update(status=status)


def new_dates(days=60):
    start = in_days(days)
    return {
        "start": start.isoformat(),
        "end": (start + timedelta(hours=2)).isoformat(),
    }


def act(client, user, action, event, data=None):
    return call(client, user, "post", ROUTES[action], data or {}, pk=event.pk)


def stored(event):
    return Event.objects.filter(pk=event.pk).values().get()


def assert_unchanged(event, before):
    assert stored(event) == before
    assert not EventStatusChange.objects.exists()


@pytest.mark.parametrize("who", ["owner", "admin"])
@pytest.mark.parametrize(("action", "from_status", "to_status"), ALLOWED)
def test_an_allowed_move_is_made_and_recorded(
    client, owner, event, who, action, from_status, to_status
):
    user = owner if who == "owner" else make_user("admin")
    put_in(event, from_status)
    data = {"note": "Because"}
    if (action, from_status) == ("publish", POSTPONED):
        data.update(new_dates())

    response = act(client, user, action, event, data)

    assert response.status_code == 200
    assert response.json()["status"] == to_status
    assert stored(event)["status"] == to_status
    change = event.status_changes.get()
    assert (change.from_status, change.to_status) == (from_status, to_status)
    assert (change.changed_by, change.note) == (user, "Because")
    assert change.changed_at is not None


@pytest.mark.parametrize(("action", "status"), REFUSED)
def test_a_disallowed_move_changes_nothing(client, owner, event, action, status):
    put_in(event, status)
    before = stored(event)

    response = act(client, owner, action, event, new_dates())

    assert response.status_code == 409
    assert response.json()["code"] == "conflict"
    assert_unchanged(event, before)


def test_the_history_keeps_every_move(client, owner, event):
    act(client, owner, "publish", event)
    act(client, owner, "postpone", event)
    act(client, owner, "publish", event, new_dates())
    act(client, owner, "cancel", event)

    moves = list(event.status_changes.values_list("to_status", flat=True))
    assert moves == [PUBLISHED, POSTPONED, PUBLISHED, CANCELLED]
    assert event.status_changes.first().note == ""


def test_a_draft_can_be_published_with_new_dates(client, owner, event):
    dates = new_dates()
    assert act(client, owner, "publish", event, dates).status_code == 200
    event.refresh_from_db()
    assert event.start.isoformat() == dates["start"]
    assert event.end.isoformat() == dates["end"]


@pytest.mark.parametrize("days", [-1, 0])
def test_publishing_needs_a_future_start(client, owner, event, days):
    # Sales that are long over, so that only the start is wrong.
    event.ticket_types.update(sales_start=in_days(-10), sales_end=in_days(-5))
    before = stored(event)
    response = act(client, owner, "publish", event, new_dates(days))
    assert_field_error(response, "start")
    assert_unchanged(event, before)


def test_a_draft_whose_start_has_passed_is_not_published(client, owner, event):
    Event.objects.filter(pk=event.pk).update(start=in_days(-1))
    before = stored(event)
    assert_field_error(act(client, owner, "publish", event), "start")
    assert_unchanged(event, before)


def test_publishing_needs_a_ticket_type(client, owner, event):
    event.ticket_types.all().delete()
    before = stored(event)
    assert act(client, owner, "publish", event).status_code == 409
    assert_unchanged(event, before)


@pytest.mark.parametrize("name", ["start", "end"])
def test_republishing_needs_both_dates(client, owner, event, name):
    put_in(event, POSTPONED)
    before = stored(event)
    dates = new_dates()
    del dates[name]
    assert_field_error(act(client, owner, "publish", event, dates), name)
    assert_unchanged(event, before)


def test_republishing_needs_a_new_start(client, owner, event):
    put_in(event, POSTPONED)
    before = stored(event)
    dates = {**new_dates(), "start": event.start.isoformat()}
    assert_field_error(act(client, owner, "publish", event, dates), "start")
    assert_unchanged(event, before)


def test_republishing_saves_the_new_dates(client, owner, event):
    put_in(event, POSTPONED)
    dates = new_dates()
    assert act(client, owner, "publish", event, dates).status_code == 200
    event.refresh_from_db()
    assert event.start.isoformat() == dates["start"]
    assert event.end.isoformat() == dates["end"]


@pytest.mark.parametrize(
    ("start", "end"),
    [
        (60, 59),  # Ends before it starts.
        (10, 11),  # Ends before the ticket sales do, on day 29.
    ],
)
def test_republishing_checks_the_end(client, owner, event, start, end):
    put_in(event, POSTPONED)
    before = stored(event)
    dates = {"start": in_days(start).isoformat(), "end": in_days(end).isoformat()}
    assert_field_error(act(client, owner, "publish", event, dates), "end")
    assert_unchanged(event, before)


def test_a_long_note_is_rejected(client, owner, event):
    before = stored(event)
    response = act(client, owner, "publish", event, {"note": "a" * 1001})
    assert_field_error(response, "note")
    assert_unchanged(event, before)


@pytest.mark.parametrize("status", list(EventStatus))
def test_a_patch_leaves_the_status_alone(client, owner, event, status):
    put_in(event, status)
    other = DRAFT if status != DRAFT else PUBLISHED
    response = call(client, owner, "patch", DETAIL, {"status": other}, pk=event.pk)
    assert response.status_code == 200
    assert stored(event)["status"] == status
    assert not EventStatusChange.objects.exists()


@pytest.mark.parametrize("name", ["start", "end"])
def test_a_patch_cannot_move_a_postponed_event(client, owner, event, name):
    put_in(event, POSTPONED)
    before = stored(event)
    data = {name: (getattr(event, name) + timedelta(minutes=30)).isoformat()}
    response = call(client, owner, "patch", DETAIL, data, pk=event.pk)
    assert_field_error(response, name)
    assert_unchanged(event, before)


def test_a_postponed_event_can_still_be_renamed(client, owner, event):
    put_in(event, POSTPONED)
    data = {"title": "Renamed", "start": event.start.isoformat()}
    response = call(client, owner, "patch", DETAIL, data, pk=event.pk)
    assert response.status_code == 200
    assert stored(event)["title"] == "Renamed"


@pytest.mark.parametrize("status", list(EventStatus))
def test_only_a_published_event_sells_tickets(status):
    assert Event(status=status).sells_tickets is (status == PUBLISHED)


@pytest.mark.parametrize("action", ROUTES)
@pytest.mark.parametrize(
    ("role", "code"), [("organizer", 404), ("attendee", 403), ("anonymous", 401)]
)
def test_others_cannot_move_the_event(client, event, action, role, code):
    before = stored(event)
    assert act(client, make_user(role), action, event).status_code == code
    assert_unchanged(event, before)


def test_a_failed_history_rolls_the_move_back(owner, event, monkeypatch):
    def fail(**kwargs):
        raise DatabaseError("no history")

    monkeypatch.setattr(EventStatusChange.objects, "create", fail)
    before = stored(event)
    with pytest.raises(DatabaseError):
        services.publish(event.pk, owner, **{"start": in_days(60), "end": in_days(61)})
    assert_unchanged(event, before)


def test_the_schema_lists_the_actions_and_their_responses():
    schema = yaml.safe_load((Path(__file__).parent.parent / "openapi.yaml").read_text())
    for action in ROUTES:
        operation = schema["paths"][f"/api/v1/organizer/events/{{id}}/{action}/"]
        responses = set(operation["post"]["responses"])
        assert responses == {"200", "400", "401", "403", "404", "409", "default"}
        assert "requestBody" in operation["post"]
