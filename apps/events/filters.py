"""The query parameters that narrow the public event list."""

import re
from datetime import UTC, date, datetime, time

import django_filters
from django import forms
from django.db.models import Exists, OuterRef
from django.utils.translation import gettext_lazy as _

from .models import MAX_INTEGER, Category, Event, TicketType


class IsoDateField(forms.DateField):
    """A day written as YYYY-MM-DD, and in none of the other forms Django reads."""

    default_error_messages = {"invalid": _("Enter a date as YYYY-MM-DD.")}

    def to_python(self, value):
        if value in self.empty_values:
            return None
        value = value.strip()
        if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
            try:
                return date.fromisoformat(value)
            except ValueError:
                pass
        raise forms.ValidationError(self.error_messages["invalid"], code="invalid")


class DayFilter(django_filters.DateFilter):
    """Compares a time with one end of a UTC day.

    The column is compared as it is, so that its index can be used.
    """

    field_class = IsoDateField

    def __init__(self, *args, time_of_day, **kwargs):
        super().__init__(*args, **kwargs)
        self.time_of_day = time_of_day

    def filter(self, queryset, value):
        if value is not None:
            value = datetime.combine(value, self.time_of_day, tzinfo=UTC)
        return super().filter(queryset, value)


class PriceFilter(django_filters.NumberFilter):
    """One end of the price range. PublicEventFilter applies both ends at once."""

    field_class = forms.IntegerField

    def __init__(self, *args, **kwargs):
        super().__init__(*args, min_value=0, max_value=MAX_INTEGER, **kwargs)

    def filter(self, queryset, value):
        return queryset


class PublicEventFilter(django_filters.FilterSet):
    """Every parameter given must match. Blank ones are ignored."""

    city = django_filters.CharFilter(
        field_name="venue__city",
        lookup_expr="iexact",
        label=_("The venue's city, in any case."),
    )
    date_from = DayFilter(
        field_name="start",
        lookup_expr="gte",
        time_of_day=time.min,
        label=_("Starts on this day (UTC) or later."),
    )
    date_to = DayFilter(
        field_name="start",
        lookup_expr="lte",
        time_of_day=time.max,
        label=_("Starts on this day (UTC) or earlier."),
    )
    category = django_filters.ModelChoiceFilter(
        queryset=Category.objects.all(), label=_("A category id.")
    )
    price_min = PriceFilter(
        field_name="ticket_types__price",
        lookup_expr="gte",
        label=_(
            "Has a ticket type at this price or more, in the smallest currency unit."
        ),
    )
    price_max = PriceFilter(
        field_name="ticket_types__price",
        lookup_expr="lte",
        label=_(
            "Has a ticket type at this price or less, in the smallest currency unit."
        ),
    )
    search = django_filters.CharFilter(
        field_name="title",
        lookup_expr="icontains",
        label=_("Text found anywhere in the title, in any case."),
    )

    class Meta:
        model = Event
        fields = []

    def filter_queryset(self, queryset):
        queryset = super().filter_queryset(queryset)
        bounds = {
            f"price__{self.filters[name].lookup_expr}": self.form.cleaned_data[name]
            for name in ("price_min", "price_max")
            if self.form.cleaned_data[name] is not None
        }
        if not bounds:
            return queryset
        # One subquery, so that the same ticket type meets both ends, and an
        # event with several matching ones is not repeated.
        return queryset.filter(
            Exists(TicketType.objects.filter(event=OuterRef("pk"), **bounds))
        )
