from django.db import connection
from drf_spectacular.utils import extend_schema, inline_serializer
from rest_framework import serializers
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView


class HealthCheckView(APIView):
    """Simple check that the API is up and the database answers."""

    permission_classes = [AllowAny]
    authentication_classes: list = []

    @extend_schema(
        summary="Estado del servicio",
        tags=["core"],
        responses=inline_serializer(
            name="HealthCheck",
            fields={"status": serializers.CharField(), "database": serializers.CharField()},
        ),
    )
    def get(self, request):
        try:
            with connection.cursor() as cursor:
                cursor.execute("SELECT 1")
            database = "ok"
        except Exception:  # pragma: no cover - only when the DB is down
            database = "unavailable"
        status_code = 200 if database == "ok" else 503
        return Response({"status": "ok", "database": database}, status=status_code)
