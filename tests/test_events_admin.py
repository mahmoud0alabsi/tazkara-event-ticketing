"""Managing categories and venues in the Django admin."""

from datetime import timedelta

import pytest
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import User
from apps.events.models import Category, Event, Venue

pytestmark = pytest.mark.django_db

VENUE = {"name": "Main Hall", "address": "1 Nile St", "city": "Cairo"}


@pytest.fixture
def admin(client):
    client.force_login(User.objects.create_superuser("boss@x.com"))
    return client


def test_staff_add_categories_and_venues(admin):
    category = admin.post(reverse("admin:events_category_add"), {"name": "Music"})
    venue = admin.post(reverse("admin:events_venue_add"), {**VENUE, "capacity": 100})

    assert category.status_code == venue.status_code == 302
    assert Category.objects.get().name == "Music"
    assert Venue.objects.get().capacity == 100


def test_a_venue_needs_a_positive_capacity(admin):
    response = admin.post(reverse("admin:events_venue_add"), {**VENUE, "capacity": 0})

    assert response.status_code == 200
    assert not Venue.objects.exists()


@pytest.mark.parametrize(("capacity", "accepted"), [(49, False), (50, True)])
def test_venue_capacity_cannot_go_below_an_events(admin, capacity, accepted):
    venue = Venue.objects.create(**VENUE, capacity=100)
    start = timezone.now() + timedelta(days=1)
    Event.objects.create(
        organizer=User.objects.create_user("ann@x.com"),
        title="Launch night",
        category=Category.objects.create(name="Music"),
        venue=venue,
        start=start,
        end=start + timedelta(hours=1),
        capacity=50,
    )

    response = admin.post(
        reverse("admin:events_venue_change", args=[venue.pk]),
        {**VENUE, "capacity": capacity},
    )

    assert response.status_code == (302 if accepted else 200)
    venue.refresh_from_db()
    assert venue.capacity == (capacity if accepted else 100)
