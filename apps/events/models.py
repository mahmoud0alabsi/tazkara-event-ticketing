from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models.functions import Upper
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from apps.accounts.fields import LowercaseEmailField

# The largest value a positive integer column holds. Fixed, because Django's own
# limits differ between SQLite and PostgreSQL, and the committed schema must not.
MAX_INTEGER = 2**31 - 1


class EventStatus(models.TextChoices):
    DRAFT = "draft", _("Draft")
    PUBLISHED = "published", _("Published")
    POSTPONED = "postponed", _("Postponed")
    CANCELLED = "cancelled", _("Cancelled")


class EventStaffStatus(models.TextChoices):
    INVITED = "invited", _("Invited")
    ACCEPTED = "accepted", _("Accepted")
    REVOKED = "revoked", _("Revoked")


class Category(models.Model):
    name = models.CharField(_("name"), max_length=100, unique=True)

    class Meta:
        verbose_name = _("category")
        verbose_name_plural = _("categories")
        ordering = ["name"]

    def __str__(self):
        return self.name


class Venue(models.Model):
    """A place for events, shared by all organizers."""

    name = models.CharField(_("name"), max_length=200)
    address = models.CharField(_("address"), max_length=255)
    city = models.CharField(_("city"), max_length=100)
    capacity = models.PositiveIntegerField(
        _("capacity"), validators=[MinValueValidator(1)]
    )

    class Meta:
        verbose_name = _("venue")
        verbose_name_plural = _("venues")
        ordering = ["name", "pk"]
        # For the public list's city filter, which ignores case.
        indexes = [models.Index(Upper("city"), name="events_venue_city_upper")]

    def __str__(self):
        return f"{self.name}, {self.city}"

    def clean(self):
        """An edit must not leave an event here above the venue's capacity."""
        super().clean()
        if self.pk is None or self.capacity is None:
            return
        if self.events.filter(capacity__gt=self.capacity).exists():
            raise ValidationError(
                {"capacity": _("An event at this venue has a larger capacity.")}
            )


class Event(models.Model):
    # The user, not their OrganizerProfile: deleting the profile withdraws an
    # approval, which must neither delete events nor be blocked by them.
    organizer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="events",
        verbose_name=_("organizer"),
    )
    title = models.CharField(_("title"), max_length=200)
    description = models.TextField(_("description"), blank=True)
    category = models.ForeignKey(
        Category,
        on_delete=models.PROTECT,
        related_name="events",
        verbose_name=_("category"),
    )
    venue = models.ForeignKey(
        Venue,
        on_delete=models.PROTECT,
        related_name="events",
        verbose_name=_("venue"),
    )
    start = models.DateTimeField(_("start"))
    end = models.DateTimeField(_("end"))
    capacity = models.PositiveIntegerField(
        _("capacity"), validators=[MinValueValidator(1)]
    )
    status = models.CharField(
        _("status"),
        max_length=16,
        choices=EventStatus.choices,
        default=EventStatus.DRAFT,
    )

    class Meta:
        verbose_name = _("event")
        verbose_name_plural = _("events")
        ordering = ["start", "pk"]
        indexes = [
            models.Index(fields=["status", "start"], name="events_event_status_start")
        ]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(end__gt=models.F("start")),
                name="events_event_end_after_start",
            ),
            models.CheckConstraint(
                condition=models.Q(capacity__gte=1),
                name="events_event_capacity_positive",
            ),
        ]

    def __str__(self):
        return self.title

    @property
    def sells_tickets(self):
        """Checkout must ask this while holding the event's lock."""
        return self.status == EventStatus.PUBLISHED


class EventStatusChange(models.Model):
    """One move of an event from a status to another. Never edited."""

    event = models.ForeignKey(
        Event,
        on_delete=models.PROTECT,
        related_name="status_changes",
        verbose_name=_("event"),
    )
    from_status = models.CharField(
        _("from status"), max_length=16, choices=EventStatus.choices
    )
    to_status = models.CharField(
        _("to status"), max_length=16, choices=EventStatus.choices
    )
    changed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="event_status_changes",
        verbose_name=_("changed by"),
    )
    changed_at = models.DateTimeField(_("changed at"), auto_now_add=True)
    note = models.CharField(_("note"), max_length=1000, blank=True)

    class Meta:
        verbose_name = _("event status change")
        verbose_name_plural = _("event status changes")
        ordering = ["pk"]

    def __str__(self):
        return f"{self.from_status} to {self.to_status}"


class TicketType(models.Model):
    """Something an event sells. Every number here is a whole number."""

    event = models.ForeignKey(
        Event,
        on_delete=models.PROTECT,
        related_name="ticket_types",
        verbose_name=_("event"),
    )
    name = models.CharField(_("name"), max_length=100)
    # In the smallest unit of settings.CURRENCY, such as cents.
    price = models.PositiveIntegerField(_("price"), validators=[MinValueValidator(1)])
    quantity = models.PositiveIntegerField(
        _("quantity"), validators=[MinValueValidator(1)]
    )
    sales_start = models.DateTimeField(_("sales start"))
    sales_end = models.DateTimeField(_("sales end"))
    per_person_limit = models.PositiveIntegerField(
        _("per-person limit"), validators=[MinValueValidator(1)]
    )
    sold_count = models.PositiveIntegerField(_("sold"), default=0)
    held_count = models.PositiveIntegerField(_("held"), default=0)

    class Meta:
        verbose_name = _("ticket type")
        verbose_name_plural = _("ticket types")
        ordering = ["pk"]
        indexes = [
            models.Index(
                fields=["event", "price"], name="events_tickettype_event_price"
            )
        ]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(
                    quantity__gte=models.F("sold_count") + models.F("held_count")
                ),
                name="events_tickettype_not_oversold",
            ),
            models.CheckConstraint(
                condition=models.Q(sales_end__gt=models.F("sales_start")),
                name="events_tickettype_sales_end_after_start",
            ),
            models.CheckConstraint(
                condition=models.Q(price__gte=1),
                name="events_tickettype_price_positive",
            ),
            models.CheckConstraint(
                condition=models.Q(quantity__gte=1),
                name="events_tickettype_quantity_positive",
            ),
            models.CheckConstraint(
                condition=models.Q(per_person_limit__gte=1),
                name="events_tickettype_per_person_limit_positive",
            ),
        ]

    def __str__(self):
        return self.name

    @property
    def tickets_left(self):
        """Neither sold nor held. Checkout must ask while holding the event's lock."""
        return max(self.quantity - self.sold_count - self.held_count, 0)

    @property
    def sales_open(self):
        """Checkout must ask this while holding the event's lock."""
        return (
            self.event.sells_tickets
            and self.sales_start <= timezone.now() < self.sales_end
            and self.tickets_left > 0
        )


class EventStaff(models.Model):
    """An invitation to scan tickets at one event, and the rights once accepted.

    Change rows through apps.events.services, which enforces the rules.
    """

    event = models.ForeignKey(
        Event,
        on_delete=models.PROTECT,
        related_name="staff",
        verbose_name=_("event"),
    )
    # The invited address. Only the account that has it can accept.
    email = LowercaseEmailField(_("email address"))
    # Empty until accepted.
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="staffed_events",
        verbose_name=_("user"),
    )
    invited_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="sent_staff_invites",
        verbose_name=_("invited by"),
    )
    status = models.CharField(
        _("status"),
        max_length=16,
        choices=EventStaffStatus.choices,
        default=EventStaffStatus.INVITED,
    )
    invited_at = models.DateTimeField(_("invited at"), auto_now_add=True)
    expires_at = models.DateTimeField(_("expires at"))
    accepted_at = models.DateTimeField(_("accepted at"), null=True, blank=True)

    class Meta:
        verbose_name = _("event staff member")
        verbose_name_plural = _("event staff")
        ordering = ["pk"]
        constraints = [
            models.UniqueConstraint(
                fields=["event", "email"],
                condition=~models.Q(status=EventStaffStatus.REVOKED),
                name="events_eventstaff_one_active_per_email",
            ),
            models.UniqueConstraint(
                fields=["event", "user"],
                condition=models.Q(status=EventStaffStatus.ACCEPTED),
                name="events_eventstaff_one_accepted_per_user",
            ),
            models.CheckConstraint(
                condition=~models.Q(status=EventStaffStatus.ACCEPTED)
                | models.Q(user__isnull=False),
                name="events_eventstaff_accepted_has_user",
            ),
        ]

    def __str__(self):
        return f"{self.email} ({self.status})"
