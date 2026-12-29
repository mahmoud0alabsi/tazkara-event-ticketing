from drf_spectacular.utils import extend_schema
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from . import health
from .serializers import HealthSerializer


class HealthView(APIView):
    """Public health check. Returns 503 if the database or Redis is down."""

    # No authentication, so bad credentials cannot block the check.
    authentication_classes = []
    permission_classes = [AllowAny]

    @extend_schema(
        operation_id="health_retrieve",
        tags=["health"],
        responses={200: HealthSerializer, 503: HealthSerializer},
    )
    def get(self, request):
        checks = {
            "database": health.check_database(),
            "redis": health.check_redis(),
        }
        healthy = all(checks.values())
        body = {
            name: "ok" if passed else "unavailable"
            for name, passed in {"status": healthy, **checks}.items()
        }
        return Response(body, status=200 if healthy else 503)
