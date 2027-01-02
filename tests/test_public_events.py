from datetime import timedelta

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import User
from apps.events.models import Category, Event, EventStatus, TicketType, Venue

pytestmark = pytest.mark.django_db


@pytest.fixture
def organizer():
    return User.objects.create_user("organizer@example.com", "a-long-passphrase")


@pytest.fixture
def make_event(organizer):
    category = Category.objects.create(name="Music")
    venue = Venue.objects.create(
        name="Hall", address="1 Nile St", city="Cairo", capacity=500
    )

    def make(starts_in=timedelta(days=30), status=EventStatus.PUBLISHED, **fields):
        start = timezone.now() + starts_in
        values = {
            "organizer": organizer,
            "title": "Launch night",
            "category": category,
            "venue": venue,
            "start": start,
            "end": start + timedelta(hours=2),
            "capacity": 100,
            "status": status,
        }
        return Event.objects.create(**{**values, **fields})

    return make


def make_ticket_type(event, **fields):
    now = timezone.now()
    values = {
        "event": event,
        "name": "General",
        "price": 500,
        "quantity": 10,
        "sales_start": now - timedelta(days=1),
        "sales_end": now + timedelta(days=1),
        "per_person_limit": 4,
    }
    return TicketType.objects.create(**{**values, **fields})


def list_events(client, **query):
    return client.get(reverse("event-list"), query)


def open_event(client, pk):
    return client.get(reverse("event-detail", kwargs={"pk": pk}))


def listed_ids(client):
    return [event["id"] for event in list_events(client).json()["results"]]


def test_anonymous_lists_and_opens_events(client, make_event):
    event = make_event()
    make_ticket_type(event)

    listed = list_events(client)
    opened = open_event(client, event.pk)

    assert listed.status_code == opened.status_code == 200
    assert listed.json()["results"] == [opened.json()]


def test_an_invalid_token_is_ignored(client, make_event):
    event = make_event()
    headers = {"authorization": "Bearer not-a-token"}

    for url in (
        reverse("event-list"),
        reverse("event-detail", kwargs={"pk": event.pk}),
    ):
        assert client.get(url, headers=headers).status_code == 200


def test_list_has_only_published_events_that_have_not_ended(client, make_event):
    upcoming = make_event()
    in_progress = make_event(starts_in=-timedelta(hours=1))
    make_event(starts_in=-timedelta(days=1))
    for status in (EventStatus.DRAFT, EventStatus.POSTPONED, EventStatus.CANCELLED):
        make_event(status=status)

    assert listed_ids(client) == [in_progress.pk, upcoming.pk]


def test_list_is_soonest_first_then_by_id(client, make_event):
    later = make_event(starts_in=timedelta(days=3))
    start = timezone.now() + timedelta(days=1)
    times = {"start": start, "end": start + timedelta(hours=1)}
    first = make_event(**times)
    second = make_event(**times)

    assert listed_ids(client) == [first.pk, second.pk, later.pk]


def test_list_has_20_per_page(client, make_event):
    for _ in range(21):
        make_event()

    first = list_events(client).json()

    assert first["count"] == 21
    assert len(first["results"]) == 20
    assert len(list_events(client, page=2).json()["results"]) == 1
    assert list_events(client, page=3).status_code == 404


def test_a_draft_is_reported_like_an_unknown_event(client, make_event):
    draft = make_event(status=EventStatus.DRAFT)

    hidden = open_event(client, draft.pk)
    unknown = open_event(client, draft.pk + 1)

    assert hidden.status_code == unknown.status_code == 404
    assert hidden.json() == unknown.json()


def test_an_id_too_large_for_the_database_is_unknown(client):
    assert open_event(client, 10**30).status_code == 404


@pytest.mark.parametrize("status", [EventStatus.POSTPONED, EventStatus.CANCELLED])
def test_a_stopped_event_opens_with_its_status(client, make_event, status):
    event = make_event(status=status)
    make_ticket_type(event)

    body = open_event(client, event.pk).json()

    assert body["status"] == status
    assert body["ticket_types"][0]["sales_open"] is False


def test_an_ended_event_still_opens(client, make_event):
    event = make_event(starts_in=-timedelta(days=1))

    assert open_event(client, event.pk).status_code == 200


def test_only_public_fields_are_shown(client, make_event):
    event = make_event()
    make_ticket_type(event, sold_count=2, held_count=3)

    body = open_event(client, event.pk).json()

    assert set(body) == {
        "id",
        "title",
        "description",
        "category",
        "venue",
        "start",
        "end",
        "status",
        "ticket_types",
    }
    assert set(body["category"]) == {"id", "name"}
    assert set(body["venue"]) == {"id", "name", "address", "city"}
    assert set(body["ticket_types"][0]) == {
        "id",
        "name",
        "price",
        "currency",
        "sales_start",
        "sales_end",
        "tickets_left",
        "sales_open",
    }


def test_price_and_currency(client, make_event, settings):
    settings.CURRENCY = "eur"
    event = make_event()
    make_ticket_type(event, price=1250)

    ticket_type = open_event(client, event.pk).json()["ticket_types"][0]

    assert ticket_type["price"] == 1250
    assert isinstance(ticket_type["price"], int)
    assert ticket_type["currency"] == "eur"


@pytest.mark.parametrize(
    ("sold", "held", "left", "is_open"),
    [(0, 0, 10, True), (4, 5, 1, True), (10, 0, 0, False), (4, 6, 0, False)],
)
def test_tickets_left_and_sold_out(client, make_event, sold, held, left, is_open):
    event = make_event()
    make_ticket_type(event, sold_count=sold, held_count=held)

    ticket_type = open_event(client, event.pk).json()["ticket_types"][0]

    assert ticket_type["tickets_left"] == left
    assert ticket_type["sales_open"] is is_open


def test_tickets_left_is_never_negative():
    # The database refuses to save this, so it is never stored.
    ticket_type = TicketType(quantity=1, sold_count=2, held_count=1)

    assert ticket_type.tickets_left == 0


@pytest.mark.parametrize(
    ("offset", "is_open"),
    [
        (-timedelta(seconds=1), False),
        (timedelta(0), True),
        (timedelta(hours=1) - timedelta(seconds=1), True),
        (timedelta(hours=1), False),
    ],
)
def test_sales_are_open_only_in_the_window(make_event, monkeypatch, offset, is_open):
    start = timezone.now()
    ticket_type = make_ticket_type(
        make_event(), sales_start=start, sales_end=start + timedelta(hours=1)
    )
    monkeypatch.setattr(timezone, "now", lambda: start + offset)

    assert ticket_type.sales_open is is_open


def test_list_query_count_does_not_grow(client, make_event):
    def count_queries():
        with CaptureQueriesContext(connection) as queries:
            assert list_events(client).status_code == 200
        return len(queries)

    make_ticket_type(make_event())
    one = count_queries()
    for _ in range(5):
        event = make_event(
            category=Category.objects.create(
                name=f"Category {Category.objects.count()}"
            )
        )
        make_ticket_type(event)
        make_ticket_type(event, name="VIP")

    assert count_queries() == one == 3
