"""Sign-up, sign-in and password recovery.

The public views authenticate nobody, so a stale token cannot block them.
"""

from drf_spectacular.utils import extend_schema, extend_schema_view
from rest_framework import generics, status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework_simplejwt.views import (
    TokenBlacklistView,
    TokenObtainPairView,
    TokenRefreshView,
)

from .serializers import (
    AccessTokenSerializer,
    LoginSerializer,
    MeSerializer,
    PasswordResetConfirmSerializer,
    PasswordResetSerializer,
    RefreshSerializer,
    RefreshTokenSerializer,
    RegisterSerializer,
    TokenPairSerializer,
    UserSerializer,
)
from .tasks import send_password_reset_email


class PublicView(generics.GenericAPIView):
    authentication_classes = []
    permission_classes = [AllowAny]


class RegisterView(PublicView):
    """Create an account."""

    serializer_class = RegisterSerializer
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "register"

    @extend_schema(
        operation_id="auth_register", tags=["auth"], responses={201: UserSerializer}
    )
    def post(self, request):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = serializer.save()
        return Response(UserSerializer(user).data, status=status.HTTP_201_CREATED)


@extend_schema_view(
    post=extend_schema(
        operation_id="auth_login",
        tags=["auth"],
        responses={200: TokenPairSerializer},
    )
)
class LoginView(TokenObtainPairView):
    """Exchange an email and password for an access and a refresh token."""

    permission_classes = [AllowAny]
    serializer_class = LoginSerializer
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "login"


@extend_schema_view(
    post=extend_schema(
        operation_id="auth_refresh",
        tags=["auth"],
        request=RefreshTokenSerializer,
        responses={200: AccessTokenSerializer},
    )
)
class RefreshView(TokenRefreshView):
    """Get a new access token with a refresh token."""

    permission_classes = [AllowAny]
    serializer_class = RefreshSerializer


class LogoutView(TokenBlacklistView):
    """Make a refresh token unusable."""

    permission_classes = [AllowAny]

    @extend_schema(
        operation_id="auth_logout",
        tags=["auth"],
        request=RefreshTokenSerializer,
        responses={204: None},
    )
    def post(self, request, *args, **kwargs):
        super().post(request, *args, **kwargs)
        return Response(status=status.HTTP_204_NO_CONTENT)


class PasswordResetView(PublicView):
    """Email a reset link. The answer is the same whether or not the account exists."""

    serializer_class = PasswordResetSerializer
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "password_reset"

    @extend_schema(
        operation_id="auth_password_reset", tags=["auth"], responses={204: None}
    )
    def post(self, request):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        # The task looks up the account, so the timing reveals nothing either.
        send_password_reset_email.delay(serializer.validated_data["email"])
        return Response(status=status.HTTP_204_NO_CONTENT)


class PasswordResetConfirmView(PublicView):
    """Set a new password with the uid and token of a reset link."""

    serializer_class = PasswordResetConfirmSerializer
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "password_reset"

    @extend_schema(
        operation_id="auth_password_reset_confirm",
        tags=["auth"],
        responses={204: None},
    )
    def post(self, request):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(status=status.HTTP_204_NO_CONTENT)


class MeView(generics.GenericAPIView):
    """The signed-in user."""

    permission_classes = [IsAuthenticated]
    serializer_class = MeSerializer

    @extend_schema(operation_id="auth_me", tags=["auth"])
    def get(self, request):
        return Response(self.get_serializer(request.user).data)
