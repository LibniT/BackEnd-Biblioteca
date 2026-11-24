"""HU-26 · Consultar y exportar estadísticas (CA1-CA3)."""

import datetime
import io

import pytest
from django.urls import reverse
from django.utils import timezone
from openpyxl import load_workbook
from rest_framework.test import APIClient

from apps.core.models import Modality, RequestStatus, RequestType, UserType
from apps.statistics.models import NOT_INFORMED, StatisticalRecord
from apps.trainings.tests.conftest import client_for, make_user

pytestmark = pytest.mark.django_db

SUMMARY_URL = reverse("statistics:summary")
EXPORT_URL = reverse("statistics:export")
DAY = datetime.date(2026, 10, 15)
PERIOD = {"from": "2026-10-01", "to": "2026-11-30"}
TODAY = datetime.date(2026, 11, 30)


@pytest.fixture(autouse=True)
def today(monkeypatch):
    """`to` is capped at today, so the fixed dates above need a fixed today."""
    monkeypatch.setattr(timezone, "localdate", lambda *args, **kwargs: TODAY)
    return TODAY


def at(day, hour, minute=0):
    return timezone.make_aware(datetime.datetime.combine(day, datetime.time(hour, minute)))


def make_record(**fields):
    values = {
        "request_type": RequestType.TRAINING,
        "user_type": UserType.STUDENT,
        "program": "Derecho",
        "semester": "4",
        "modality": Modality.IN_PERSON,
        "final_status": RequestStatus.COMPLETED,
        "purpose": "Normas APA",
        "start_datetime": at(DAY, 10),
        **fields,
    }
    return StatisticalRecord.objects.create(**values)


@pytest.fixture
def admin():
    return make_user("admin@unicesar.edu.co", role="administrador")


@pytest.fixture
def admin_client(admin):
    return client_for(admin)


@pytest.fixture
def records(admin):
    make_record(user=admin)
    make_record(request_type=RequestType.ADVISORY, program="Medicina", modality=Modality.VIRTUAL)
    make_record(
        request_type=RequestType.SPACE_RESERVATION,
        user_type=UserType.TEACHER,
        program=NOT_INFORMED,
        final_status=RequestStatus.CANCELLED,
        start_datetime=at(DAY + datetime.timedelta(days=20), 9),
    )


class TestAccess:
    @pytest.mark.parametrize("url", [SUMMARY_URL, EXPORT_URL])
    def test_anonymous_gets_401(self, url):
        assert APIClient().get(url, PERIOD).status_code == 401

    @pytest.mark.parametrize("role", [None, "facilitador", "gestor_espacios"])
    @pytest.mark.parametrize("url", [SUMMARY_URL, EXPORT_URL])
    def test_without_view_reports_gets_403(self, url, role):
        user = make_user(f"u{role or 'x'}@unicesar.edu.co".replace(" ", ""), role=role)
        assert client_for(user).get(url, PERIOD).status_code == 403


class TestCA1IndicatorsWithFilters:
    def test_totals_and_series(self, admin_client, records):
        body = admin_client.get(SUMMARY_URL, PERIOD).json()

        assert body["from"] == "2026-10-01"
        assert body["total"] == 3
        assert body["message"] is None
        series = dict(zip(body["by_service"]["labels"], body["by_service"]["values"], strict=True))
        assert series == {"Capacitación": 1, "Asesoría": 1, "Reserva de espacio": 1}
        assert body["by_month"] == {"labels": ["2026-10", "2026-11"], "values": [2, 1]}
        assert body["by_semester"] == {"labels": ["2026-2"], "values": [3]}
        assert "No informado" in body["by_program"]["labels"]
        assert set(body["by_user_type"]["labels"]) == {"Estudiante", "Docente"}
        assert set(body["by_status"]["labels"]) == {"Finalizada", "Cancelada"}
        assert set(body["by_modality"]["labels"]) == {"Presencial", "Virtual"}

    def test_unique_users_department_and_crosses_by_service(self, admin_client, admin):
        law = "Facultad de Derecho"
        make_record(user=admin, department=law)
        make_record(
            user=admin, department=law, start_datetime=at(DAY + datetime.timedelta(days=20), 9)
        )
        make_record(request_type=RequestType.ADVISORY)

        body = admin_client.get(SUMMARY_URL, PERIOD).json()

        assert body["unique_users"] == 1
        assert body["by_department"] == {"labels": [law, NOT_INFORMED], "values": [2, 1]}
        assert body["by_service_month"] == {
            "Asesoría": {"labels": ["2026-10"], "values": [1]},
            "Capacitación": {"labels": ["2026-10", "2026-11"], "values": [1, 1]},
        }
        assert body["by_service_department"] == {
            "Asesoría": {"labels": [NOT_INFORMED], "values": [1]},
            "Capacitación": {"labels": [law], "values": [2]},
        }

    @pytest.mark.parametrize(
        ("params", "total"),
        [
            ({"service": RequestType.ADVISORY}, 1),
            ({"user_type": UserType.TEACHER}, 1),
            ({"program": "Derecho"}, 1),
            ({"status": RequestStatus.COMPLETED}, 2),
            ({"modality": Modality.VIRTUAL}, 1),
            ({"from": "2026-10-16"}, 1),
        ],
    )
    def test_filters(self, admin_client, records, params, total):
        assert admin_client.get(SUMMARY_URL, {**PERIOD, **params}).json()["total"] == total

    def test_to_includes_its_whole_day_in_bogota(self, admin_client):
        make_record(start_datetime=at(DAY, 23, 59))
        make_record(start_datetime=at(DAY + datetime.timedelta(days=1), 0, 0))

        body = admin_client.get(SUMMARY_URL, {"from": DAY, "to": DAY}).json()

        assert body["total"] == 1

    def test_without_dates_uses_the_twelve_calendar_months_up_to_today(self, admin_client):
        make_record(start_datetime=at(TODAY, 8))
        make_record(start_datetime=at(datetime.date(2025, 12, 1), 0, 0))
        make_record(start_datetime=at(datetime.date(2025, 11, 30), 23, 59))

        body = admin_client.get(SUMMARY_URL).json()

        assert (body["from"], body["to"]) == ("2025-12-01", "2026-11-30")
        assert body["total"] == 2
        assert body["by_month"]["labels"] == ["2025-12", "2026-11"]

    def test_a_service_that_has_not_happened_is_not_a_use_yet(self, admin_client, today):
        make_record(start_datetime=at(today, 9))
        make_record(start_datetime=at(today + datetime.timedelta(days=1), 9))

        body = admin_client.get(SUMMARY_URL, {"from": "2026-11-01", "to": "2026-12-31"}).json()

        assert body["to"] == "2026-11-30"
        assert body["total"] == 1

    def test_a_future_from_is_400(self, admin_client):
        response = admin_client.get(SUMMARY_URL, {"from": "2026-12-01", "to": "2026-12-31"})

        assert response.status_code == 400
        assert "from" in response.json()

    def test_months_across_the_new_year(self, admin_client, monkeypatch):
        monkeypatch.setattr(timezone, "localdate", lambda *a, **k: datetime.date(2027, 1, 10))
        make_record(start_datetime=at(datetime.date(2026, 12, 31), 23, 0))
        make_record(start_datetime=at(datetime.date(2027, 1, 1), 0, 30))

        body = admin_client.get(SUMMARY_URL, {"from": "2026-12-01"}).json()

        assert body["by_month"] == {"labels": ["2026-12", "2027-01"], "values": [1, 1]}
        assert body["by_semester"] == {"labels": ["2026-2", "2027-1"], "values": [1, 1]}

    @pytest.mark.parametrize(
        ("params", "field"),
        [
            ({"from": "2026-10-31", "to": "2026-10-01"}, "to"),
            ({"from": "2023-01-01", "to": "2026-10-01"}, "to"),
            ({"from": "31/10/2026"}, "from"),
            ({"service": "BOOKS"}, "service"),
            ({"modality": "X"}, "modality"),
        ],
    )
    def test_invalid_filters_are_400_in_spanish(self, admin_client, params, field):
        response = admin_client.get(SUMMARY_URL, params)

        assert response.status_code == 400
        assert field in response.json()

    def test_query_count_does_not_grow(self, admin_client, django_assert_max_num_queries):
        for _ in range(30):
            make_record()

        # One query per series, whatever the number of records.
        with django_assert_max_num_queries(18):
            response = admin_client.get(SUMMARY_URL, PERIOD)

        assert response.json()["total"] == 30


class TestCA2Export:
    def test_xlsx_has_summary_and_detail(self, admin_client, records):
        response = admin_client.get(EXPORT_URL, {**PERIOD, "format": "xlsx"})

        assert response.status_code == 200
        assert response["Content-Type"].startswith("application/vnd.openxmlformats")
        assert response["Content-Disposition"] == (
            'attachment; filename="estadisticas_2026-10-01_2026-11-30.xlsx"'
        )
        workbook = load_workbook(io.BytesIO(response.content))
        assert workbook.sheetnames == ["Resumen", "Detalle"]
        summary = {row[0]: row[1] for row in workbook["Resumen"].iter_rows(values_only=True)}
        assert summary["Total de usos"] == 3
        detail = list(workbook["Detalle"].iter_rows(values_only=True))
        assert len(detail) == 4
        assert detail[1][1] == "Capacitación"
        assert detail[1][9] == datetime.datetime(2026, 10, 15, 10, 0)

    def test_xlsx_is_the_default_format(self, admin_client, records):
        response = admin_client.get(EXPORT_URL, PERIOD)

        assert response["Content-Disposition"].endswith('.xlsx"')

    def test_csv_keeps_accents_and_has_a_bom(self, admin_client, records):
        make_record(program="Ingeniería de Diseño Español")

        response = admin_client.get(EXPORT_URL, {**PERIOD, "format": "csv"})

        assert response.status_code == 200
        assert response["Content-Type"] == "text/csv; charset=utf-8"
        assert response["Content-Disposition"].endswith('.csv"')
        content = b"".join(response.streaming_content).decode("utf-8")
        assert content.startswith("﻿Solicitud,Servicio")
        assert "Ingeniería de Diseño Español" in content
        assert len(content.strip().splitlines()) == 5

    def test_formulas_are_neutralized(self, admin_client):
        make_record(purpose='=HYPERLINK("http://malo.test","clic")', program="+SUM(A1)")

        csv_text = b"".join(
            admin_client.get(EXPORT_URL, {**PERIOD, "format": "csv"}).streaming_content
        ).decode("utf-8")
        workbook = load_workbook(
            io.BytesIO(admin_client.get(EXPORT_URL, {**PERIOD, "format": "xlsx"}).content)
        )

        assert "'=HYPERLINK" in csv_text
        assert "'+SUM(A1)" in csv_text
        detail = list(workbook["Detalle"].iter_rows(values_only=True))
        assert detail[1][8] == '\'=HYPERLINK("http://malo.test","clic")'

    def test_no_personal_contact_data(self, admin_client, admin, records):
        content = b"".join(
            admin_client.get(EXPORT_URL, {**PERIOD, "format": "csv"}).streaming_content
        ).decode("utf-8")

        header = content.splitlines()[0].lower()
        for word in ("correo", "email", "documento", "teléfono", "phone"):
            assert word not in header
        assert admin.email not in content
        assert admin.institutional_id not in content

    def test_pdf_has_the_summary(self, admin_client, records):
        response = admin_client.get(EXPORT_URL, {**PERIOD, "format": "pdf"})

        assert response.status_code == 200
        assert response["Content-Type"] == "application/pdf"
        assert response["Content-Disposition"].endswith('.pdf"')
        assert response.content.startswith(b"%PDF-1.4")
        assert response.content.rstrip().endswith(b"%%EOF")
        assert b"(Total de usos: 3) Tj" in response.content
        assert b"(POR SEMESTRE) Tj" in response.content
        # Accents in WinAnsi, and parentheses escaped.
        assert "Capacitación".encode("cp1252") in response.content

    def test_pdf_with_many_rows_has_several_pages(self, admin_client):
        for number in range(80):
            make_record(program=f"Programa {number} (sede)")

        content = admin_client.get(EXPORT_URL, {**PERIOD, "format": "pdf"}).content

        assert content.count(b"/Type /Page ") >= 2
        assert rb"(Programa 0 \(sede\): 1) Tj" in content

    def test_invalid_format_is_400(self, admin_client, records):
        response = admin_client.get(EXPORT_URL, {**PERIOD, "format": "docx"})

        assert response.status_code == 400
        assert response.json() == {"format": ["Formato no válido. Usa xlsx, csv o pdf."]}


class TestCA3NoResults:
    def test_summary_without_data_has_a_message(self, admin_client):
        body = admin_client.get(SUMMARY_URL, PERIOD).json()

        assert body["total"] == 0
        assert body["message"] == "No hay resultados para los filtros seleccionados."
        assert body["by_service"] == {"labels": [], "values": []}

    @pytest.mark.parametrize("file_format", ["xlsx", "csv", "pdf"])
    def test_export_without_data_is_404(self, admin_client, file_format):
        response = admin_client.get(EXPORT_URL, {**PERIOD, "format": file_format})

        assert response.status_code == 404
        assert response.json() == {"message": "No hay datos para exportar con esos filtros."}
