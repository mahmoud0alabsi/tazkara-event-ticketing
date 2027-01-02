import os
from datetime import UTC, datetime, timedelta

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone
from drf_spectacular.generators import SchemaGenerator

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


def found(client, **query):
    response = list_events(client, **query)
    assert response.status_code == 200, response.json()
    return [event["id"] for event in response.json()["results"]]


def at(start):
    return {"start": start, "end": start + timedelta(hours=2)}


def make_venue(city):
    return Venue.objects.create(
        name="Dome", address="2 Sea Rd", city=city, capacity=500
    )


@pytest.mark.parametrize("city", ["cairo", "CAIRO", "Cairo"])
def test_city_ignores_case_and_matches_the_whole_name(client, make_event, city):
    event = make_event()
    make_event(venue=make_venue("Alexandria"))
    make_event(venue=make_venue("New Cairo"))

    assert found(client, city=city) == [event.pk]


def test_dates_include_both_whole_days_in_utc(client, make_event):
    first = datetime(2099, 3, 10, tzinfo=UTC)
    last = datetime(2099, 3, 12, 23, 59, 59, 999999, tzinfo=UTC)
    tick = timedelta(microseconds=1)
    before = make_event(**at(first - tick))
    opening = make_event(**at(first))
    closing = make_event(**at(last))
    after = make_event(**at(last + tick))

    assert found(client, date_from="2099-03-10") == [opening.pk, closing.pk, after.pk]
    assert found(client, date_to="2099-03-12") == [before.pk, opening.pk, closing.pk]
    assert found(client, date_from="2099-03-10", date_to="2099-03-12") == [
        opening.pk,
        closing.pk,
    ]


def test_category(client, make_event):
    sport = Category.objects.create(name="Sport")
    make_event()
    match = make_event(category=sport)

    assert found(client, category=sport.pk) == [match.pk]


@pytest.mark.parametrize(
    ("query", "prices"),
    [
        ({"price_min": 2000}, [2000, 5000, 5001]),
        ({"price_max": 5000}, [1999, 2000, 5000]),
        ({"price_min": 2000, "price_max": 5000}, [2000, 5000]),
        ({"price_min": 5000, "price_max": 2000}, []),
    ],
)
def test_price_range_includes_its_limits(client, make_event, query, prices):
    events = {}
    for price in (1999, 2000, 5000, 5001):
        events[price] = make_event()
        make_ticket_type(events[price], price=price)
    make_event()  # Without ticket types, so without a price.

    assert found(client, **query) == [events[price].pk for price in prices]


def test_one_ticket_type_must_meet_both_price_limits(client, make_event):
    event = make_event()
    make_ticket_type(event, price=500)
    make_ticket_type(event, name="VIP", price=10000)

    assert found(client, price_min=2000, price_max=5000) == []


def test_several_matching_ticket_types_list_the_event_once(client, make_event):
    event = make_event()
    for price in (2000, 3000, 4000):
        make_ticket_type(event, price=price)

    body = list_events(client, price_min=2000, price_max=5000).json()

    assert body["count"] == 1
    assert [row["id"] for row in body["results"]] == [event.pk]


def test_search_finds_part_of_a_title_in_any_case(client, make_event):
    match = make_event(title="Summer Jazz Night")
    make_event(title="Book fair", description="jazz")

    assert found(client, search="jAzZ") == [match.pk]


def test_search_takes_wildcards_as_plain_characters(client, make_event):
    match = make_event(title="100% cotton")
    make_event(title="100 years")

    assert found(client, search="0%") == [match.pk]
    assert found(client, search="_") == []


def test_filters_combine_with_and(client, make_event):
    sport = Category.objects.create(name="Sport")
    elsewhere = make_venue("Alexandria")
    start = datetime(2099, 3, 10, 18, tzinfo=UTC)
    wanted = {"title": "Cup final", "category": sport, **at(start)}

    def make(price=3000, **changes):
        event = make_event(**{**wanted, **changes})
        make_ticket_type(event, price=price)
        return event

    match = make()
    make(title="Book fair")
    make(category=Category.objects.get(name="Music"))
    make(venue=elsewhere)
    make(**at(start + timedelta(days=5)))
    make(**at(start - timedelta(days=5)))
    make(price=100)
    make(price=9000)

    assert found(
        client,
        city="cairo",
        date_from="2099-03-10",
        date_to="2099-03-10",
        category=sport.pk,
        price_min=2000,
        price_max=5000,
        search="cup",
    ) == [match.pk]


def test_pagination_keeps_the_filters(client, make_event):
    matches = [make_event(title="Jazz").pk for _ in range(21)]
    make_event(title="Rock")

    first = list_events(client, search="jazz").json()
    second = client.get(first["next"]).json()

    assert first["count"] == second["count"] == 21
    assert "search=jazz" in first["next"]
    assert [row["id"] for row in second["results"]] == matches[-1:]


def test_filters_never_reveal_hidden_events(client, make_event):
    hidden = [
        make_event(status=status)
        for status in (EventStatus.DRAFT, EventStatus.POSTPONED, EventStatus.CANCELLED)
    ]
    hidden.append(make_event(starts_in=-timedelta(days=1)))
    for event in hidden:
        make_ticket_type(event)

    assert (
        found(
            client,
            city="cairo",
            category=hidden[0].category_id,
            date_from="2000-01-01",
            price_min=1,
            search="launch",
        )
        == []
    )


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("date_from", "tomorrow"),
        ("date_from", "2099-02-30"),
        ("date_from", "03/10/2099"),
        ("date_to", "2099-3-1"),
        ("date_to", "20990310"),
        ("date_to", "2099-03-10T10:00:00Z"),
        ("price_min", "5.5"),
        ("price_min", "-1"),
        ("price_max", "cheap"),
        ("price_max", str(2**31)),
        ("price_max", "9" * 5000),
        ("category", "999999"),
        ("category", str(10**30)),
        ("category", "1e999"),
        ("category", "music"),
        ("city", "Cai\x00ro"),
        ("search", "\x00"),
    ],
)
def test_an_invalid_value_names_its_parameter(client, name, value):
    response = list_events(client, **{name: value})

    assert response.status_code == 400
    body = response.json()
    assert body["code"] == "invalid"
    assert list(body["fields"]) == [name]


@pytest.mark.parametrize(
    "query",
    [
        {"date_to": "9999-12-31"},
        {"date_from": "0001-01-01"},
        {"price_max": str(2**31 - 1)},
        dict.fromkeys(
            [
                "city",
                "date_from",
                "date_to",
                "category",
                "price_min",
                "price_max",
                "search",
            ],
            "",
        ),
    ],
)
def test_extreme_and_blank_values_are_accepted(client, make_event, query):
    event = make_event()
    make_ticket_type(event)

    assert found(client, **query) == [event.pk]


def test_the_schema_documents_the_filters():
    operation = SchemaGenerator().get_schema(public=True)["paths"]["/api/v1/events/"]

    parameters = {
        p["name"]: p["schema"]["type"] for p in operation["get"]["parameters"]
    }
    assert parameters == {
        "page": "integer",
        "city": "string",
        "date_from": "string",
        "date_to": "string",
        "category": "integer",
        "price_min": "integer",
        "price_max": "integer",
        "search": "string",
    }
    assert "400" in operation["get"]["responses"]


@pytest.mark.skipif(
    not os.environ.get("TEST_DATABASE_URL"), reason="TEST_DATABASE_URL is not set"
)
def test_the_title_search_has_its_index():
    with connection.cursor() as cursor:
        indexes = connection.introspection.get_constraints(cursor, "events_event")

    assert indexes["events_event_title_trgm"]["type"] == "gin"
