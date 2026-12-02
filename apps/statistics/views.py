"""Indicators, report and Power BI export of service use (RF-26 / HU-26).

Requires statistics.view_reports.
"""

from django.http import HttpResponse, StreamingHttpResponse
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiExample, OpenApiResponse, extend_schema
from rest_framework import status
from rest_framework.renderers import JSONRenderer
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.permissions import HasPermissionCode

from . import exports, powerbi, selectors
from .models import PowerBIExport
from .serializers import (
    ExportQuerySerializer,
    PowerBIQuerySerializer,
    StatisticsQuerySerializer,
    SummarySerializer,
)

# Seeded by statistics.0003 for the Administrador role.
VIEW_REPORTS = "statistics.view_reports"
NO_RESULTS_MESSAGE = "No hay resultados para los filtros seleccionados."
NO_EXPORT_DATA_MESSAGE = "No hay datos para exportar con esos filtros."
NOT_CONFIGURED_MESSAGE = "La exportación a Power BI no está configurada en el servidor."
TAGS = ["statistics"]


class ReportsMixin:
    permission_classes = [HasPermissionCode]
    required_permission = VIEW_REPORTS


class SummaryView(ReportsMixin, APIView):
    @extend_schema(
        summary="Indicadores de uso",
        description=(
            "Total de usos, usuarios distintos (`unique_users`) y series para graficar "
            "(`labels` y `values`) por servicio, mes, tipo de usuario, programa, dependencia, "
            "estado y modalidad (CA1), más los cruces servicio × mes (`by_service_month`) y "
            "servicio × dependencia (`by_service_department`). También sede (`by_campus`), "
            "temática (`by_topic`), día de la semana (`by_weekday`), horas hasta la primera "
            "respuesta del personal (`response_hours`), préstamos de tablet (`tablet_loans`), "
            "calificación promedio (`average_rating`) y asistentes (`attendees`). Filtra "
            "también por `department` y `campus`. Las fechas `from` y `to` son las "
            "del servicio, ambas incluidas. Un uso es un servicio que ya ocurrió o empezó: un "
            "`to` posterior a hoy se recorta a hoy (la respuesta trae el `to` aplicado) y un "
            "`from` futuro responde 400. Sin `from`, los 12 meses calendario hasta `to`, el "
            "mes en curso incluido; máximo dos años. Sin datos responde 200 con `total` 0 y "
            "`message` (CA3)."
        ),
        parameters=[StatisticsQuerySerializer],
        responses={200: SummarySerializer},
        tags=TAGS,
    )
    def get(self, request):
        query = StatisticsQuerySerializer(data=request.query_params)
        query.is_valid(raise_exception=True)
        filters = query.validated_data
        data = selectors.summary(selectors.usage_records(filters))
        return Response(
            {
                "from": filters["from"],
                "to": filters["to"],
                **data,
                "message": None if data["total"] else NO_RESULTS_MESSAGE,
            }
        )


class ExportView(ReportsMixin, APIView):
    def perform_content_negotiation(self, request, force=False):
        # ?format= picks the file type here, not a DRF renderer; errors stay JSON.
        renderer = JSONRenderer()
        return renderer, renderer.media_type

    @extend_schema(
        summary="Exportar estadísticas",
        description=(
            "Descarga el reporte con los mismos filtros de los indicadores (CA2). `xlsx`: hojas "
            "«Resumen» y «Detalle». `csv`: el detalle, en UTF-8 con BOM para Excel. El detalle "
            "no incluye correo, documento ni teléfono. Sin datos responde 404 con `message`."
        ),
        parameters=[ExportQuerySerializer],
        responses={
            (200, exports.XLSX_TYPE): OpenApiTypes.BINARY,
            (200, "text/csv"): OpenApiTypes.BINARY,
            404: OpenApiResponse(
                description="Los filtros no arrojan datos.",
                examples=[OpenApiExample("Sin datos", value={"message": NO_EXPORT_DATA_MESSAGE})],
            ),
        },
        tags=TAGS,
    )
    def get(self, request):
        query = ExportQuerySerializer(data=request.query_params)
        query.is_valid(raise_exception=True)
        filters = query.validated_data
        records = selectors.usage_records(filters)
        if not records.exists():
            return Response({"message": NO_EXPORT_DATA_MESSAGE}, status=status.HTTP_404_NOT_FOUND)

        period = f"{filters['from']:%Y-%m-%d}_{filters['to']:%Y-%m-%d}"
        filename = f"estadisticas_{period}.{filters['format']}"
        if filters["format"] == "csv":
            response = StreamingHttpResponse(
                exports.csv_lines(records), content_type=exports.CSV_TYPE
            )
        elif filters["format"] == "pdf":
            content = exports.pdf_file(selectors.summary(records), period.replace("_", " a "))
            response = HttpResponse(content, content_type=exports.PDF_TYPE)
        else:
            summary = selectors.summary(records)
            content = exports.xlsx_file(summary, records, period.replace("_", " a "))
            response = HttpResponse(content, content_type=exports.XLSX_TYPE)
        response["Content-Disposition"] = f'attachment; filename="{filename}"'
        return response


class PowerBIExportView(ReportsMixin, APIView):
    def perform_content_negotiation(self, request, force=False):
        # The answer is a ZIP, not a DRF renderer; errors stay JSON.
        renderer = JSONRenderer()
        return renderer, renderer.media_type

    @extend_schema(
        summary="Exportar a Power BI",
        description=(
            "ZIP con los 12 CSV del contrato de análisis de datos (esquema "
            f"{powerbi.SCHEMA_VERSION}): hechos de las solicitudes hechas entre `from` y `to` "
            "(fecha de la solicitud, hora de Bogotá, ambos días incluidos) y catálogos completos. "
            "Sin `from`, desde la primera solicitud; sin `to`, hasta hoy. Sin datos personales. "
            "El nombre del archivo viene en `Content-Disposition`. Cada descarga queda auditada."
        ),
        parameters=[PowerBIQuerySerializer],
        responses={
            (200, "application/zip"): OpenApiTypes.BINARY,
            503: OpenApiResponse(
                description="Falta configurar la clave de `Usuario_Anonimo` en el servidor.",
                examples=[OpenApiExample("Sin clave", value={"message": NOT_CONFIGURED_MESSAGE})],
            ),
        },
        tags=TAGS,
    )
    def get(self, request):
        query = PowerBIQuerySerializer(data=request.query_params)
        query.is_valid(raise_exception=True)
        date_from, date_to = query.validated_data["from"], query.validated_data["to"]
        try:
            export = powerbi.build(date_from, date_to)
        except powerbi.NotConfigured:
            return Response(
                {"message": NOT_CONFIGURED_MESSAGE}, status=status.HTTP_503_SERVICE_UNAVAILABLE
            )
        PowerBIExport.objects.create(
            user=request.user, date_from=date_from, date_to=date_to, rows=export.rows
        )
        response = HttpResponse(export.content, content_type="application/zip")
        response["Content-Disposition"] = f'attachment; filename="{export.filename}"'
        return response
