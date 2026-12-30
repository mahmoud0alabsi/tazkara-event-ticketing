"""The rules of an event's status and dates, and of door staff invitations.

Each change locks the event before reading what it checks, so that changes to one
event happen one at a time.
"""

from datetime import timedelta

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import Max
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.core.exceptions import Conflict

from .models import (
    Event,
    EventStaff,
    EventStaffStatus,
    EventStatus,
    EventStatusChange,
)
from .tasks import send_staff_invite_email
from .tokens import read_invite_token

# The statuses an event can move to from each one. Cancelled is final.
ALLOWED_MOVES = {
    EventStatus.DRAFT: {EventStatus.PUBLISHED},
    EventStatus.PUBLISHED: {EventStatus.POSTPONED, EventStatus.CANCELLED},
    EventStatus.POSTPONED: {EventStatus.PUBLISHED, EventStatus.CANCELLED},
    EventStatus.CANCELLED: set(),
}


def date_errors(event, start, end):
    """What is wrong with these dates for the event, which is None if it is new."""
    errors = {}
    if end <= start:
        errors["end"] = "The end must be after the start."
    if event is not None:
        last_end = event.ticket_types.aggregate(last_end=Max("sales_end"))["last_end"]
        if last_end and end < last_end:
            errors["end"] = "Ticket sales would end after the event does."
    return errors


@transaction.atomic
def publish(event_id, changed_by, note="", start=None, end=None):
    """Publish a draft, or a postponed event with new dates."""
    event = _lock_for_move(event_id, EventStatus.PUBLISHED)
    errors = {}
    if event.status == EventStatus.POSTPONED:
        for name, value in (("start", start), ("end", end)):
            if value is None:
                errors[name] = f"A postponed event needs a new {name}."
        if errors:
            raise ValidationError(errors)
        if start == event.start:
            errors["start"] = "A postponed event needs a new start."

    event.start = start or event.start
    event.end = end or event.end
    if event.start <= timezone.now():
        errors["start"] = "The start must be in the future."
    errors.update(date_errors(event, event.start, event.end))
    if errors:
        raise ValidationError(errors)
    if not event.ticket_types.exists():
        raise Conflict("An event needs a ticket type before it is published.")
    return _move(event, EventStatus.PUBLISHED, changed_by, note)


@transaction.atomic
def postpone(event_id, changed_by, note=""):
    """Stop a published event's sales until it has new dates."""
    event = _lock_for_move(event_id, EventStatus.POSTPONED)
    return _move(event, EventStatus.POSTPONED, changed_by, note)


@transaction.atomic
def cancel(event_id, changed_by, note=""):
    """Cancel a published or postponed event for good."""
    event = _lock_for_move(event_id, EventStatus.CANCELLED)
    return _move(event, EventStatus.CANCELLED, changed_by, note)


def _lock_for_move(event_id, status):
    """Raises Event.DoesNotExist, or Conflict if the move is not allowed."""
    event = Event.objects.select_for_update().get(pk=event_id)
    if status not in ALLOWED_MOVES[event.status]:
        raise Conflict(f"A {event.status} event cannot become {status}.")
    return event


def _move(event, status, changed_by, note):
    """Save the locked event's new status and its history, in one transaction."""
    from_status = event.status
    event.status = status
    event.save(update_fields=["status", "start", "end"])
    EventStatusChange.objects.create(
        event=event,
        from_status=from_status,
        to_status=status,
        changed_by=changed_by,
        note=note,
    )
    return event


BAD_LINK = "This invitation link is invalid, expired or already used."


def _lock_event(event_id):
    return Event.objects.select_for_update().get(pk=event_id)


@transaction.atomic
def invite(event_id, email, invited_by):
    """Invite an address, replacing any open invitation to it."""
    event = _lock_event(event_id)
    email = get_user_model().objects.normalize_email(email)
    if email == event.organizer.email:
        raise ValidationError({"email": ["This is the event owner's address."]})
    active = EventStaff.objects.filter(event=event, email=email).exclude(
        status=EventStaffStatus.REVOKED
    )
    if active.filter(status=EventStaffStatus.ACCEPTED).exists():
        raise Conflict("This person is already staff at this event.")
    # Only the newest link works.
    active.update(status=EventStaffStatus.REVOKED)
    staff = EventStaff.objects.create(
        event=event,
        email=email,
        invited_by=invited_by,
        expires_at=timezone.now() + timedelta(seconds=settings.STAFF_INVITE_TIMEOUT),
    )

    # A named function: Django's logging of a robust callback needs its __qualname__.
    def queue_email():
        send_staff_invite_email.delay(staff.pk)

    # Robust: a queue that is down must not turn a saved invitation into an error.
    transaction.on_commit(queue_email, robust=True)
    return staff


@transaction.atomic
def accept(token, user):
    """Make the invited account staff at the event."""
    bad_link = ValidationError({"token": [BAD_LINK]})
    staff_id = read_invite_token(token)
    if staff_id is None:
        raise bad_link
    event_id = (
        EventStaff.objects.filter(pk=staff_id)
        .values_list("event_id", flat=True)
        .first()
    )
    if event_id is None:
        raise bad_link
    _lock_event(event_id)
    # Read again under the lock: it may have just been revoked or accepted.
    staff = EventStaff.objects.select_for_update().get(pk=staff_id)
    now = timezone.now()
    if staff.status != EventStaffStatus.INVITED or staff.expires_at <= now:
        raise bad_link
    if user.email != staff.email:
        raise PermissionDenied("This invitation is for another account.")
    if EventStaff.objects.filter(
        event_id=event_id, user=user, status=EventStaffStatus.ACCEPTED
    ).exists():
        raise Conflict("You are already staff at this event.")
    staff.user = user
    staff.status = EventStaffStatus.ACCEPTED
    staff.accepted_at = now
    staff.save(update_fields=["user", "status", "accepted_at"])
    return staff


@transaction.atomic
def revoke(event_id, staff_id):
    """Withdraw an invitation or the rights it gave.

    Raises EventStaff.DoesNotExist if the event has no such row.
    """
    _lock_event(event_id)
    staff = EventStaff.objects.select_for_update().get(pk=staff_id, event_id=event_id)
    if staff.status == EventStaffStatus.REVOKED:
        raise Conflict("This invitation is already revoked.")
    staff.status = EventStaffStatus.REVOKED
    staff.save(update_fields=["status"])
    return staff
