"""The rules of an event's status and dates."""

from django.db import transaction
from django.db.models import Max
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.core.exceptions import Conflict

from .models import Event, EventStatus, EventStatusChange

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
