"""Request and response bodies of the endpoints under /api/v1/auth/."""

from django.contrib.auth.password_validation import validate_password
from django.contrib.auth.tokens import default_token_generator
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError, transaction
from django.utils.http import urlsafe_base64_decode
from rest_framework import serializers
from rest_framework.exceptions import AuthenticationFailed
from rest_framework_simplejwt.authentication import JWTAuthentication
from rest_framework_simplejwt.serializers import (
    PasswordField,
    TokenObtainPairSerializer,
    TokenRefreshSerializer,
)
from rest_framework_simplejwt.token_blacklist.models import (
    BlacklistedToken,
    OutstandingToken,
)
from rest_framework_simplejwt.tokens import AccessToken

from apps.organizers.models import OrganizerStatus

from .models import User

EMAIL_TAKEN = "A user with that email already exists."
BAD_LINK = "This password reset link is invalid or has expired."


def _password_field():
    # Never trimmed: spaces are part of a password.
    return serializers.CharField(
        write_only=True, trim_whitespace=False, style={"input_type": "password"}
    )


def _check_password_strength(password, user, field):
    try:
        validate_password(password, user)
    except DjangoValidationError as error:
        raise serializers.ValidationError({field: error.messages}) from error


class UserSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ["id", "email", "full_name"]
        read_only_fields = fields


class MeSerializer(UserSerializer):
    organizer_status = serializers.ChoiceField(
        choices=OrganizerStatus.choices,
        read_only=True,
        allow_null=True,
        help_text="null if the user never applied to be an organizer.",
    )

    class Meta(UserSerializer.Meta):
        fields = [*UserSerializer.Meta.fields, "organizer_status"]


class RegisterSerializer(serializers.Serializer):
    """Only these fields are read, so a request cannot grant itself any rights."""

    email = serializers.EmailField(max_length=254)
    full_name = serializers.CharField(max_length=301)
    password = _password_field()

    def validate_email(self, email):
        if User.objects.filter(email=email).exists():
            raise serializers.ValidationError(EMAIL_TAKEN)
        return email

    def validate(self, attrs):
        user = User(email=attrs["email"], full_name=attrs["full_name"])
        _check_password_strength(attrs["password"], user, "password")
        return attrs

    def create(self, validated_data):
        try:
            with transaction.atomic():
                return User.objects.create_user(**validated_data)
        except IntegrityError as error:
            # Another request registered the address after it was checked.
            if not User.objects.filter(email=validated_data["email"]).exists():
                raise
            raise serializers.ValidationError({"email": [EMAIL_TAKEN]}) from error


class LoginSerializer(TokenObtainPairSerializer):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["password"] = PasswordField(trim_whitespace=False)


class RefreshSerializer(TokenRefreshSerializer):
    def validate(self, attrs):
        try:
            data = super().validate(attrs)
        except User.DoesNotExist as error:
            # simplejwt lets this through, which would be a server error.
            raise AuthenticationFailed(
                self.error_messages["no_active_account"], "no_active_account"
            ) from error
        # simplejwt does not check for a changed password here. Refuse the new
        # access token on the same grounds as any request made with it would be.
        JWTAuthentication().get_user(AccessToken(data["access"]))
        return data


class RefreshTokenSerializer(serializers.Serializer):
    refresh = serializers.CharField(write_only=True)


class TokenPairSerializer(serializers.Serializer):
    access = serializers.CharField()
    refresh = serializers.CharField()


class AccessTokenSerializer(serializers.Serializer):
    access = serializers.CharField()


class PasswordResetSerializer(serializers.Serializer):
    email = serializers.EmailField(max_length=254)


class PasswordResetConfirmSerializer(serializers.Serializer):
    uid = serializers.CharField()
    token = serializers.CharField()
    new_password = _password_field()

    @transaction.atomic
    def save(self):
        """Check the link and set the password, holding a lock on the user."""
        data = self.validated_data
        try:
            pk = int(urlsafe_base64_decode(data["uid"]).decode())
            user = User.objects.select_for_update().get(pk=pk, is_active=True)
        except (ValueError, OverflowError, User.DoesNotExist):
            user = None
        if user is None or not default_token_generator.check_token(user, data["token"]):
            raise serializers.ValidationError({"token": [BAD_LINK]})

        _check_password_strength(data["new_password"], user, "new_password")
        user.set_password(data["new_password"])
        user.save(update_fields=["password"])
        BlacklistedToken.objects.bulk_create(
            [
                BlacklistedToken(token=token)
                for token in OutstandingToken.objects.filter(user=user)
            ],
            ignore_conflicts=True,
        )
        return user
