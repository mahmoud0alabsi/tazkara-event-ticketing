"""Request and response bodies of the organizer's event endpoints."""

from django.utils import timezone
from rest_framework import serializers

from .models import Category, Event, Venue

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
        if value("end") <= value("start"):
            errors["end"] = "The end must be after the start."
        limit = value("venue").capacity
        if value("capacity") > limit:
            errors["capacity"] = f"The venue holds at most {limit}."
        if errors:
            raise serializers.ValidationError(errors)
        return attrs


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
