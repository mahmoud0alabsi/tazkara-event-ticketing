from rest_framework.negotiation import DefaultContentNegotiation
from rest_framework.permissions import AllowAny
from rest_framework.renderers import JSONRenderer
from rest_framework.response import Response
from rest_framework.views import APIView


class IgnoreAcceptHeader(DefaultContentNegotiation):
    """Answer with the first renderer instead of 406 on an unmatched Accept."""

    def select_renderer(self, request, renderers, format_suffix=None):
        return renderers[0], renderers[0].media_type


class HealthView(APIView):
    """Liveness check. Public, and does not touch the database."""

    authentication_classes = []
    permission_classes = [AllowAny]
    renderer_classes = [JSONRenderer]
    # Probes may send any Accept header. A healthy app must not look down.
    content_negotiation_class = IgnoreAcceptHeader

    def get(self, request):
        return Response({"status": "ok"})
