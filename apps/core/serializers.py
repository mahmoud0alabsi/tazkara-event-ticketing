from django.db import models
from rest_framework import serializers


class ServiceStatus(models.TextChoices):
    OK = "ok"
    UNAVAILABLE = "unavailable"


class HealthSerializer(serializers.Serializer):
    """State of the application and the services it needs."""

    status = serializers.ChoiceField(
        choices=ServiceStatus.choices, help_text="ok only if every service is ok."
    )
    database = serializers.ChoiceField(choices=ServiceStatus.choices)
    redis = serializers.ChoiceField(choices=ServiceStatus.choices)
