"""Request and response bodies of the event endpoints."""

from django.conf import settings
from django.db.models import Sum
from django.utils import timezone
from rest_framework import serializers

from apps.core.currency import MINIMUM_CHARGES

from .models import Category, Event, EventStaff, EventStatus, TicketType, Venue
from .services import date_errors

# Fixed, because Django's own limits differ between SQLite and PostgreSQL, and
# the committed schema must not.
MAX_CAPACITY = 2**31 - 1


class OffsetDateTimeField(serializers.DateTimeField):
    """A time that must say its offset from UTC, instead of being taken as UTC."""

    default_error_messages = {
        "offset": "Include a UTC offset, such as Z or +02:00.",
    }

    def enforce_timezone(self, value):
        if timezone.is_naive(value):
            self.fail("offset")
        return super().enforce_timezone(value)


class IdField(serializers.PrimaryKeyRelatedField):
    """A related id that reports an infinite number instead of failing on it."""

    def to_internal_value(self, data):
        try:
            return super().to_internal_value(data)
        except OverflowError:
            # JSON reads 1e999 as infinity, which DRF does not catch.
            self.fail("incorrect_type", data_type=type(data).__name__)


class EventSerializer(serializers.ModelSerializer):
    serializer_related_field = IdField
    start = OffsetDateTimeField()
    end = OffsetDateTimeField()
    capacity = serializers.IntegerField(min_value=1, max_value=MAX_CAPACITY)

    class Meta:
        model = Event
        fields = [
            "id",
            "organizer",
            "title",
            "description",
            "category",
            "venue",
            "start",
            "end",
            "capacity",
            "status",
        ]
        read_only_fields = ["organizer", "status"]

    def validate(self, attrs):
        """Check the rules that involve several fields, as they would be saved."""

        def value(name):
            return attrs[name] if name in attrs else getattr(self.instance, name)

        errors = {}
        # Only at creation, so that a past event can still be edited.
        if self.instance is None and value("start") <= timezone.now():
            errors["start"] = "The start must be in the future."
        errors.update(date_errors(self.instance, value("start"), value("end")))
        limit = value("venue").capacity
        if value("capacity") > limit:
            errors["capacity"] = f"The venue holds at most {limit}."
        if self.instance is not None:
            # The ticket types must still fit. The view holds the event's lock.
            tickets = self.instance.ticket_types.aggregate(
                total=Sum("quantity", default=0)
            )
            if value("capacity") < tickets["total"]:
                errors["capacity"] = (
                    f"The ticket types already total {tickets['total']}."
                )
        # New dates come only with publishing again, which checks them.
        if self.instance is not None and self.instance.status == EventStatus.POSTPONED:
            for name in ("start", "end"):
                if value(name) != getattr(self.instance, name):
                    errors[name] = "Publish the event again to change its dates."
        if errors:
            raise serializers.ValidationError(errors)
        return attrs


class StatusChangeSerializer(serializers.Serializer):
    """The body of a move to another status."""

    note = serializers.CharField(
        required=False,
        allow_blank=True,
        max_length=1000,
        help_text="Kept in the event's history.",
    )


class PublishEventSerializer(StatusChangeSerializer):
    start = OffsetDateTimeField(
        required=False,
        help_text="Required, and different, when the event is postponed.",
    )
    end = OffsetDateTimeField(
        required=False, help_text="Required when the event is postponed."
    )


class TicketTypeSerializer(serializers.ModelSerializer):
    """A ticket type of the view's event, which the view has locked for writes."""

    # Only a floor for the schema. The currency's minimum is checked in validate().
    price = serializers.IntegerField(
        min_value=1,
        max_value=MAX_CAPACITY,
        help_text="In the smallest unit of the currency, such as cents.",
    )
    quantity = serializers.IntegerField(min_value=1, max_value=MAX_CAPACITY)
    per_person_limit = serializers.IntegerField(min_value=1, max_value=MAX_CAPACITY)
    sales_start = OffsetDateTimeField()
    sales_end = OffsetDateTimeField()
    sold_count = serializers.IntegerField(
        read_only=True, min_value=0, max_value=MAX_CAPACITY
    )
    held_count = serializers.IntegerField(
        read_only=True, min_value=0, max_value=MAX_CAPACITY
    )

    class Meta:
        model = TicketType
        fields = [
            "id",
            "event",
            "name",
            "price",
            "quantity",
            "sales_start",
            "sales_end",
            "per_person_limit",
            "sold_count",
            "held_count",
        ]
        read_only_fields = ["event"]

    def validate(self, attrs):
        """Check the values as they would be saved."""

        def value(name):
            return attrs[name] if name in attrs else getattr(self.instance, name)

        event = self.context["view"].event
        errors = {}

        minimum = MINIMUM_CHARGES[settings.CURRENCY]
        if value("price") < minimum:
            errors["price"] = (
                f"The price must be at least {minimum} for {settings.CURRENCY}."
            )

        others = event.ticket_types.all()
        taken = 0
        if self.instance is not None:
            others = others.exclude(pk=self.instance.pk)
            taken = self.instance.sold_count + self.instance.held_count
        left = (
            event.capacity - others.aggregate(total=Sum("quantity", default=0))["total"]
        )
        if value("quantity") > left:
            errors["quantity"] = f"The event's capacity leaves room for {max(left, 0)}."
        elif value("quantity") < taken:
            errors["quantity"] = f"{taken} are already sold or held."

        if value("sales_end") <= value("sales_start"):
            errors["sales_end"] = "Sales must end after they start."
        elif value("sales_end") > event.end:
            errors["sales_end"] = "Sales must not end after the event does."

        if errors:
            raise serializers.ValidationError(errors)
        return attrs


class EventStaffSerializer(serializers.ModelSerializer):
    """An invitation to be door staff. Only the address can be set."""

    email = serializers.EmailField(max_length=254)

    class Meta:
        model = EventStaff
        fields = [
            "id",
            "event",
            "email",
            "user",
            "invited_by",
            "status",
            "invited_at",
            "expires_at",
            "accepted_at",
        ]
        read_only_fields = [
            "event",
            "user",
            "invited_by",
            "status",
            "invited_at",
            "expires_at",
            "accepted_at",
        ]
        # The service checks for duplicates, and replaces an open invitation.
        validators = []


class StaffInvitationAcceptSerializer(serializers.Serializer):
    token = serializers.CharField(write_only=True)


class CategorySerializer(serializers.ModelSerializer):
    class Meta:
        model = Category
        fields = ["id", "name"]
        read_only_fields = fields


class VenueSerializer(serializers.ModelSerializer):
    capacity = serializers.IntegerField(
        read_only=True, min_value=1, max_value=MAX_CAPACITY
    )

    class Meta:
        model = Venue
        fields = ["id", "name", "address", "city", "capacity"]
        read_only_fields = ["name", "address", "city"]


# The public bodies list their fields on their own, so that a field added for
# organizers is not shown to everyone.


class PublicVenueSerializer(serializers.ModelSerializer):
    class Meta:
        model = Venue
        fields = ["id", "name", "address", "city"]
        read_only_fields = fields


class PublicTicketTypeSerializer(serializers.ModelSerializer):
    price = serializers.IntegerField(
        read_only=True,
        min_value=1,
        max_value=MAX_CAPACITY,
        help_text="In the smallest unit of the currency, such as cents.",
    )
    currency = serializers.SerializerMethodField()
    sales_start = serializers.DateTimeField(read_only=True)
    sales_end = serializers.DateTimeField(read_only=True)
    tickets_left = serializers.IntegerField(
        read_only=True,
        min_value=0,
        max_value=MAX_CAPACITY,
        help_text="Neither sold nor held. 0 means sold out, for now.",
    )
    sales_open = serializers.BooleanField(
        read_only=True,
        help_text=(
            "Whether the event is published, the sale window is running and "
            "tickets are left."
        ),
    )

    class Meta:
        model = TicketType
        fields = [
            "id",
            "name",
            "price",
            "currency",
            "sales_start",
            "sales_end",
            "tickets_left",
            "sales_open",
        ]
        read_only_fields = ["name"]

    def get_currency(self, ticket_type) -> str:
        return settings.CURRENCY


class PublicEventSerializer(serializers.ModelSerializer):
    category = CategorySerializer(read_only=True)
    venue = PublicVenueSerializer(read_only=True)
    ticket_types = PublicTicketTypeSerializer(many=True, read_only=True)

    class Meta:
        model = Event
        fields = [
            "id",
            "title",
            "description",
            "category",
            "venue",
            "start",
            "end",
            "status",
            "ticket_types",
        ]
        read_only_fields = ["title", "description", "start", "end", "status"]
