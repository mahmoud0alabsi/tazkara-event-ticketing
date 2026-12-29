"""Request and response bodies of the organizer application endpoints."""

from rest_framework import serializers

from apps.accounts.serializers import UserSerializer

from .models import OrganizerProfile, OrganizerStatus


class OrganizerApplicationSerializer(serializers.ModelSerializer):
    """The applicant's view. It does not say who decided."""

    class Meta:
        model = OrganizerProfile
        fields = [
            "id",
            "organization_name",
            "contact_email",
            "contact_phone",
            "status",
            "submitted_at",
            "decided_at",
            "rejection_reason",
        ]
        read_only_fields = [
            "status",
            "submitted_at",
            "decided_at",
            "rejection_reason",
        ]


class AdminOrganizerApplicationSerializer(serializers.ModelSerializer):
    user = UserSerializer(read_only=True)

    class Meta:
        model = OrganizerProfile
        fields = [*OrganizerApplicationSerializer.Meta.fields, "user", "decided_by"]
        read_only_fields = fields


class RejectApplicationSerializer(serializers.Serializer):
    rejection_reason = serializers.CharField()


class ApplicationFilterSerializer(serializers.Serializer):
    """Query parameters of the admin list."""

    status = serializers.ChoiceField(choices=OrganizerStatus.choices, required=False)
