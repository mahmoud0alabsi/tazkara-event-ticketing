"""An event's ticket types: their limits, and who can change them."""

from datetime import timedelta
from pathlib import Path

import pytest
import yaml
from django.db import IntegrityError

from apps.events.models import Category, TicketType, Venue

from .roles import make_user
from .test_events import DETAIL, assert_field_error, call, in_days, make_event

pytestmark = pytest.mark.django_db

LIST = "organizer-ticket-type-list"
ONE = "organizer-ticket-type-detail"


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


@pytest.fixture
def event(owner, category, venue):
    return make_event(owner, category, venue)


@pytest.fixture
def body():
    return {
        "name": "General",
        "price": 500,
        "quantity": 10,
        "sales_start": in_days(1).isoformat(),
        "sales_end": in_days(29).isoformat(),
        "per_person_limit": 4,
    }


def make_type(event, **fields):
    values = {
        "name": "General",
        "price": 500,
        "quantity": 10,
        "sales_start": in_days(1),
        "sales_end": in_days(29),
        "per_person_limit": 4,
        **fields,
    }
    return TicketType.objects.create(event=event, **values)


@pytest.fixture
def ticket_type(event):
    return make_type(event)


def create(client, user, event, data):
    return call(client, user, "post", LIST, data, event_pk=event.pk)


def act(client, user, method, ticket_type, data=None, event_pk=None):
    return call(
        client,
        user,
        method,
        ONE,
        data,
        event_pk=event_pk or ticket_type.event_id,
        pk=ticket_type.pk,
    )


def edit(client, user, ticket_type, data):
    return act(client, user, "patch", ticket_type, data)


def stored(ticket_type):
    return TicketType.objects.filter(pk=ticket_type.pk).values().get()


@pytest.mark.parametrize("who", ["owner", "admin"])
def test_create_list_read_and_edit(
    client,
    owner,
    admin,
    event,
    category,
    venue,
    body,
    who,
):
    user = {"owner": owner, "admin": admin}[who]
    make_type(make_event(owner, category, venue))

    created = create(client, user, event, body)

    assert created.status_code == 201
    ticket_type = TicketType.objects.get(event=event)
    assert created.json()["id"] == ticket_type.pk
    assert created.json()["event"] == event.pk
    assert created.json()["sold_count"] == created.json()["held_count"] == 0

    listed = call(client, user, "get", LIST, event_pk=event.pk).json()
    assert [row["id"] for row in listed["results"]] == [ticket_type.pk]
    assert act(client, user, "get", ticket_type).json() == created.json()

    edited = edit(client, user, ticket_type, {"name": "VIP", "price": 900})
    assert edited.status_code == 200
    ticket_type.refresh_from_db()
    assert (ticket_type.name, ticket_type.price) == ("VIP", 900)


@pytest.mark.parametrize("who", ["owner", "admin"])
def test_deleting_an_unsold_type_frees_its_quantity(
    client,
    owner,
    admin,
    event,
    body,
    who,
):
    user = {"owner": owner, "admin": admin}[who]
    ticket_type = make_type(event, quantity=event.capacity)
    data = {**body, "quantity": event.capacity}
    assert_field_error(create(client, user, event, data), "quantity")

    response = act(client, user, "delete", ticket_type)

    assert response.status_code == 204
    assert not TicketType.objects.exists()
    assert create(client, user, event, data).status_code == 201


@pytest.mark.parametrize("counter", ["sold_count", "held_count"])
def test_a_type_with_tickets_is_not_deleted(client, owner, event, counter):
    ticket_type = make_type(event, **{counter: 1})

    response = act(client, owner, "delete", ticket_type)

    assert response.status_code == 409
    assert response.json()["code"] == "conflict"
    assert TicketType.objects.filter(pk=ticket_type.pk).exists()


def test_another_organizer_gets_404(client, event, ticket_type, body):
    other = make_user("organizer")
    before = stored(ticket_type)
    requests = [
        ("get", LIST, None, {}),
        ("post", LIST, body, {}),
        ("get", ONE, None, {"pk": ticket_type.pk}),
        ("patch", ONE, {"name": "Taken"}, {"pk": ticket_type.pk}),
        ("delete", ONE, None, {"pk": ticket_type.pk}),
    ]

    for method, route, data, kwargs in requests:
        refused = call(client, other, method, route, data, event_pk=event.pk, **kwargs)
        missing = call(client, other, method, route, data, event_pk=10**9, **kwargs)

        assert refused.status_code == missing.status_code == 404
        assert refused.json() == missing.json()
    assert stored(ticket_type) == before
    assert TicketType.objects.count() == 1


@pytest.mark.parametrize("method", ["get", "patch", "delete"])
def test_a_type_under_the_wrong_event_is_missing(
    client,
    owner,
    category,
    venue,
    ticket_type,
    method,
):
    wrong = make_event(owner, category, venue)
    before = stored(ticket_type)
    data = {"name": "Moved"} if method == "patch" else None

    response = act(client, owner, method, ticket_type, data, event_pk=wrong.pk)

    assert response.status_code == 404
    assert stored(ticket_type) == before


@pytest.mark.parametrize(("role", "status"), [("anonymous", 401), ("attendee", 403)])
def test_others_are_refused(client, event, ticket_type, body, role, status):
    user = make_user(role)
    before = stored(ticket_type)

    responses = [
        call(client, user, "get", LIST, event_pk=event.pk),
        create(client, user, event, body),
        act(client, user, "get", ticket_type),
        edit(client, user, ticket_type, {"name": "Taken"}),
        act(client, user, "delete", ticket_type),
    ]

    assert [response.status_code for response in responses] == [status] * 5
    assert stored(ticket_type) == before
    assert TicketType.objects.count() == 1


@pytest.mark.parametrize("price", [49, 0, -1, 50.5, "50.5", None, 2**31])
def test_a_wrong_price_is_refused(
    client,
    owner,
    event,
    ticket_type,
    body,
    price,
):
    before = stored(ticket_type)

    created = create(client, owner, event, {**body, "price": price})
    edited = edit(client, owner, ticket_type, {"price": price})

    assert_field_error(created, "price")
    assert_field_error(edited, "price")
    assert TicketType.objects.count() == 1
    assert stored(ticket_type) == before


@pytest.mark.parametrize(("currency", "minimum"), [("usd", 50), ("gbp", 30)])
def test_the_minimum_price_follows_the_currency(
    client,
    owner,
    event,
    body,
    settings,
    currency,
    minimum,
):
    settings.CURRENCY = currency

    below = create(client, owner, event, {**body, "price": minimum - 1})
    exact = create(client, owner, event, {**body, "price": minimum})

    assert_field_error(below, "price")
    assert exact.status_code == 201


@pytest.mark.parametrize("name", ["quantity", "per_person_limit"])
def test_zero_is_refused(client, owner, event, ticket_type, body, name):
    assert_field_error(create(client, owner, event, {**body, name: 0}), name)
    assert_field_error(edit(client, owner, ticket_type, {name: 0}), name)


def test_quantities_total_at_most_the_capacity(client, owner, event, body):
    first = make_type(event, quantity=30)

    over = create(client, owner, event, {**body, "quantity": 21})
    exact = create(client, owner, event, {**body, "quantity": 20})

    assert_field_error(over, "quantity")
    assert exact.status_code == 201
    assert_field_error(edit(client, owner, first, {"quantity": 31}), "quantity")
    # Its own old quantity is not counted twice.
    assert edit(client, owner, first, {"quantity": 30}).status_code == 200


@pytest.mark.parametrize("counter", ["sold_count", "held_count"])
def test_quantity_stays_at_least_sold_plus_held(
    client,
    owner,
    event,
    counter,
):
    counts = {"sold_count": 2, "held_count": 2, counter: 3}
    ticket_type = make_type(event, **counts)

    assert_field_error(edit(client, owner, ticket_type, {"quantity": 4}), "quantity")
    assert edit(client, owner, ticket_type, {"quantity": 5}).status_code == 200


def test_counters_cannot_be_written(client, owner, event, body):
    counters = {"sold_count": 7, "held_count": 8}

    assert create(client, owner, event, {**body, **counters}).status_code == 201
    ticket_type = TicketType.objects.get()
    assert (ticket_type.sold_count, ticket_type.held_count) == (0, 0)

    TicketType.objects.update(sold_count=1, held_count=2)
    assert edit(client, owner, ticket_type, counters).status_code == 200
    ticket_type.refresh_from_db()
    assert (ticket_type.sold_count, ticket_type.held_count) == (1, 2)


@pytest.mark.parametrize(
    ("name", "days"),
    [("sales_end", 1), ("sales_end", 0), ("sales_end", 32), ("sales_start", 29)],
    ids=["equal", "before", "after-event", "start-moved-to-end"],
)
def test_a_wrong_sales_window_is_refused(
    client,
    owner,
    category,
    venue,
    name,
    days,
):
    start, sales_end = in_days(1), in_days(29)
    event = make_event(owner, category, venue)
    ticket_type = make_type(event, sales_start=start, sales_end=sales_end)
    data = {
        "name": "New",
        "price": 500,
        "quantity": 1,
        "sales_start": start.isoformat(),
        "sales_end": sales_end.isoformat(),
        "per_person_limit": 1,
        name: (start + timedelta(days=days - 1)).isoformat(),
    }
    before = stored(ticket_type)

    created = create(client, owner, event, data)
    edited = edit(client, owner, ticket_type, {name: data[name]})

    assert_field_error(created, "sales_end")
    assert_field_error(edited, "sales_end")
    assert TicketType.objects.count() == 1
    assert stored(ticket_type) == before


def test_sales_can_end_with_the_event(client, owner, event, body):
    data = {**body, "sales_end": event.end.isoformat()}

    assert create(client, owner, event, data).status_code == 201


@pytest.mark.parametrize("name", ["sales_start", "sales_end"])
def test_a_time_without_an_offset_is_refused(
    client,
    owner,
    event,
    body,
    name,
):
    data = {**body, name: "2099-06-01T20:00:00"}

    assert_field_error(create(client, owner, event, data), name)


def test_capacity_cannot_drop_below_the_ticket_total(client, owner, event):
    make_type(event, quantity=20)
    make_type(event, quantity=10)

    refused = call(client, owner, "patch", DETAIL, {"capacity": 29}, pk=event.pk)
    exact = call(client, owner, "patch", DETAIL, {"capacity": 30}, pk=event.pk)

    assert_field_error(refused, "capacity")
    assert exact.status_code == 200


def test_the_event_cannot_end_before_sales_do(client, owner, event):
    last = in_days(30) + timedelta(hours=12)
    make_type(event, sales_end=in_days(2))
    make_type(event, sales_end=last)

    def move_end(value):
        data = {"end": value.isoformat()}
        return call(client, owner, "patch", DETAIL, data, pk=event.pk)

    assert_field_error(move_end(last - timedelta(seconds=1)), "end")
    assert move_end(last).status_code == 200


@pytest.mark.parametrize(
    ("fields", "constraint"),
    [
        ({"sold_count": 11}, "events_tickettype_not_oversold"),
        ({"held_count": 11}, "events_tickettype_not_oversold"),
        ({"sold_count": 6, "held_count": 5}, "events_tickettype_not_oversold"),
        ({"sold_count": -1}, "sold_count"),
        ({"held_count": -1}, "held_count"),
        ({"price": 0}, "events_tickettype_price_positive"),
        ({"quantity": 0}, "events_tickettype_quantity_positive"),
        ({"per_person_limit": 0}, "events_tickettype_per_person_limit_positive"),
    ],
)
def test_the_database_refuses_an_invalid_row(ticket_type, fields, constraint):
    with pytest.raises(IntegrityError, match=constraint):
        TicketType.objects.filter(pk=ticket_type.pk).update(**fields)


def test_the_database_refuses_sales_ending_at_their_start(event):
    moment = in_days(2)

    with pytest.raises(IntegrityError, match="events_tickettype_sales_end_after_start"):
        make_type(event, sales_start=moment, sales_end=moment)


def test_the_database_accepts_a_sold_out_row(event):
    make_type(event, sold_count=6, held_count=4)


def test_the_schema_lists_the_operations_and_their_responses():
    path = Path(__file__).resolve().parent.parent / "openapi.yaml"
    paths = yaml.safe_load(path.read_text(encoding="utf-8"))["paths"]
    types = "/api/v1/organizer/events/{event_pk}/ticket-types/"
    expected = {
        (types, "get"): {"200", "401", "403", "404"},
        (types, "post"): {"201", "400", "401", "403", "404"},
        (types + "{id}/", "get"): {"200", "401", "403", "404"},
        (types + "{id}/", "patch"): {"200", "400", "401", "403", "404"},
        (types + "{id}/", "delete"): {"204", "401", "403", "404", "409"},
    }

    for (url, method), statuses in expected.items():
        assert set(paths[url][method]["responses"]) == statuses | {"default"}
