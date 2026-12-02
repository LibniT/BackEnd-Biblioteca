"""Power BI export, schema 1.0.0 (docs/plan_exportacion_powerbi.md, phase 1)."""

import csv
import datetime
import hashlib
import io
import zipfile

import pytest
from django.core.exceptions import ValidationError
from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from apps.advisories.models import AdvisoryAppointment, AdvisoryTopic
from apps.core.models import (
    Modality,
    ReasonCategory,
    RequestStatus,
    RequestType,
    ServiceRequest,
    User,
    UserType,
)
from apps.core.services import change_status
from apps.spaces.models import Space, SpaceKind, SpaceReservation
from apps.statistics import powerbi
from apps.statistics.admin import unmatched_programs
from apps.statistics.models import (
    NOT_INFORMED,
    AcademicEvent,
    AcademicEventKind,
    PowerBIExport,
    Program,
    ProgramAlias,
    StatisticalRecord,
)
from apps.system_config.models import AcademicPeriod
from apps.tablets.models import (
    DeviceCondition,
    LoanDelivery,
    LoanIncident,
    LoanReturn,
    Tablet,
    TabletLoan,
)
from apps.trainings.models import TrainingLine, TrainingRequest
from apps.trainings.tests.conftest import client_for, make_user

pytestmark = pytest.mark.django_db

URL = reverse("statistics:powerbi")
RANGE = {"from": "2026-11-01", "to": "2026-11-30"}
DAY = datetime.date(2026, 11, 10)


@pytest.fixture(autouse=True)
def hmac_key(settings):
    settings.POWERBI_HMAC_KEY = "clave-de-prueba"


@pytest.fixture
def admin():
    return make_user("admin@unicesar.edu.co", role="administrador")


@pytest.fixture
def admin_client(admin):
    return client_for(admin)


@pytest.fixture
def student():
    return make_user(
        "maria.gomez@unicesar.edu.co",
        first_name="María",
        last_name="Gómez",
        phone="3001234567",
        program="Ingeniería de Sistemas",
    )


def at(day, hour, minute=0):
    return timezone.make_aware(datetime.datetime.combine(day, datetime.time(hour, minute)))


def make_request(requester, created_at, *, record=True, **fields):
    """A request made at `created_at` and, unless `record` is False, its usage record."""
    service_request = ServiceRequest.objects.create(
        requester=requester,
        request_type=fields.pop("request_type", RequestType.SPACE_RESERVATION),
        status=fields.pop("status", RequestStatus.APPROVED),
    )
    # created_at is auto_now_add: it is set after creating.
    ServiceRequest.objects.filter(pk=service_request.pk).update(created_at=created_at)
    if record:
        StatisticalRecord.objects.create(
            service_request=service_request,
            user=requester,
            request_type=service_request.request_type,
            final_status=service_request.status,
            **{
                "user_type": UserType.STUDENT,
                "program": "Ingeniería de Sistemas",
                "department": "Facultad de Ingenierías y Tecnológicas",
                "semester": "7",
                "campus": "Valledupar",
                "modality": Modality.IN_PERSON,
                "purpose": "Estudiar para el parcial de cálculo",
                "start_datetime": at(DAY + datetime.timedelta(days=2), 8),
                "end_datetime": at(DAY + datetime.timedelta(days=2), 10, 30),
                "response_hours": 5.256,
                **fields,
            },
        )
    return service_request


def read_zip(response) -> dict[str, bytes]:
    archive = zipfile.ZipFile(io.BytesIO(response.content))
    return {name: archive.read(name) for name in archive.namelist()}


def rows(files, table) -> list[dict]:
    return list(csv.DictReader(io.StringIO(files[f"{table}.csv"].decode("utf-8-sig"))))


def export(client, params=RANGE):
    response = client.get(URL, params)
    assert response.status_code == 200, response.content
    return read_zip(response)


class TestAccess:
    def test_anonymous_gets_401(self):
        assert APIClient().get(URL, RANGE).status_code == 401

    @pytest.mark.parametrize("role", [None, "facilitador", "gestor_espacios"])
    def test_without_the_reports_permission_gets_403(self, role):
        user = make_user("otro@unicesar.edu.co", role=role)
        assert client_for(user).get(URL, RANGE).status_code == 403

    def test_admin_downloads_the_zip_and_it_is_audited(self, admin, admin_client, student):
        make_request(student, at(DAY, 9))
        response = admin_client.get(URL, RANGE)

        assert response.status_code == 200
        assert response["Content-Type"] == "application/zip"
        assert response["Content-Disposition"] == (
            'attachment; filename="BiblioUPC_Exportacion_2026-11-01_2026-11-30.zip"'
        )
        audit = PowerBIExport.objects.get()
        assert audit.user == admin
        assert (str(audit.date_from), str(audit.date_to)) == (RANGE["from"], RANGE["to"])
        assert audit.rows["Hecho_Solicitudes"] == 1

    def test_without_the_key_answers_503_and_exports_nothing(self, settings, admin_client):
        settings.POWERBI_HMAC_KEY = ""
        response = admin_client.get(URL, RANGE)

        assert response.status_code == 503
        assert "no está configurada" in response.json()["message"]
        assert not PowerBIExport.objects.exists()

    def test_from_after_to_is_rejected(self, admin_client):
        response = admin_client.get(URL, {"from": "2026-11-30", "to": "2026-11-01"})
        assert response.status_code == 400
        assert "to" in response.json()


class TestFormat:
    def test_twelve_csv_at_the_root_with_bom_and_the_contract_header(self, admin_client):
        files = export(admin_client)

        assert sorted(files) == sorted(f"{name}.csv" for name in powerbi.COLUMNS)
        for name, header in powerbi.COLUMNS.items():
            content = files[f"{name}.csv"]
            assert content.startswith(b"\xef\xbb\xbf"), name
            assert next(csv.reader(io.StringIO(content.decode("utf-8-sig")))) == header

    def test_an_empty_range_still_has_every_catalog(self, admin_client):
        files = export(admin_client)

        assert rows(files, "Hecho_Solicitudes") == []
        assert len(rows(files, "Dim_Programa")) == 35
        assert [r["Servicio_ID"] for r in rows(files, "Dim_Servicio")][:2] == ["SRV-01", "SRV-02"]
        assert len(rows(files, "Dim_Estado")) == 8

    def test_manifest_counts_and_hashes_every_file(self, admin_client, student):
        make_request(student, at(DAY, 9))
        make_request(student, at(DAY, 10))
        files = export(admin_client)
        manifest = rows(files, "Manifiesto")

        assert {r["Tabla"] for r in manifest} == set(powerbi.COLUMNS) - {"Manifiesto"}
        for row in manifest:
            content = files[f"{row['Tabla']}.csv"]
            assert row["Hash_SHA256"] == hashlib.sha256(content).hexdigest()
            assert int(row["Filas"]) == len(rows(files, row["Tabla"]))
            assert row["Esquema_Version"] == "1.1.0"
            assert row["Zona_Horaria"] == "America/Bogota"
            assert (row["Rango_Desde"], row["Rango_Hasta"]) == ("2026-11-01", "2026-11-30")

    def test_calendar_lists_the_academic_periods(self, admin_client):
        AcademicPeriod.objects.create(
            name="2026-2",
            start_date=datetime.date(2026, 7, 27),
            end_date=datetime.date(2026, 12, 4),
        )
        files = export(admin_client)

        assert rows(files, "Dim_CalendarioAcademico") == [
            {
                "Periodo_Academico": "2026-2",
                "Fecha_Inicio": "2026-07-27",
                "Fecha_Fin": "2026-12-04",
                "Tipo": "PERIODO",
            }
        ]


class TestRequests:
    def test_a_request_with_its_record(self, admin_client, student):
        AcademicPeriod.objects.create(
            name="2026-2",
            start_date=datetime.date(2026, 7, 27),
            end_date=datetime.date(2026, 12, 4),
        )
        request = make_request(student, at(DAY, 9, 15))
        [row] = rows(export(admin_client), "Hecho_Solicitudes")
        request.refresh_from_db()

        assert row == {
            "Solicitud_ID": str(request.pk),
            "Servicio_ID": "SRV-04",
            "Fecha_Solicitud": "2026-11-10",
            "Anio": "2026",
            "Periodo_Academico": "2026-2",
            "Fecha_Inicio": "2026-11-12",
            "Hora_Inicio": "08:00:00",
            "Fecha_Fin": "2026-11-12",
            "Hora_Fin": "10:30:00",
            "Programa_ID": "P20",
            "Programa_Original": "Ingeniería de Sistemas",
            "Dependencia": "Facultad de Ingenierías y Tecnológicas",
            "TipoUsuario_ID": "EST",
            "Semestre": "7",
            "Sede_ID": "VUP",
            "Modalidad": "PRESENCIAL",
            "Estado_ID": "APROB",
            "Resultado_Atencion": "ATENDIDA",
            "Motivo_Categoria": "",
            "Horas_Hasta_Respuesta": "5.26",
            "Usuario_Anonimo": powerbi.anonymous(student.pk, b"clave-de-prueba"),
            "Origen": "SISTEMA",
            "Creado_En": "2026-11-10T09:15:00",
            "Actualizado_En": timezone.localtime(request.updated_at).strftime("%Y-%m-%dT%H:%M:%S"),
        }

    def test_missing_profile_data_follows_the_contract(self, admin_client, student):
        make_request(
            student,
            at(DAY, 9),
            request_type=RequestType.ADVISORY,
            status=RequestStatus.CANCELLED,
            user_type="",
            program=NOT_INFORMED,
            department=NOT_INFORMED,
            semester=NOT_INFORMED,
            campus=NOT_INFORMED,
            modality="",
            end_datetime=None,
            response_hours=None,
        )
        [row] = rows(export(admin_client), "Hecho_Solicitudes")

        assert row["Programa_ID"] == "P35"
        assert row["Programa_Original"] == NOT_INFORMED  # the only column that keeps it
        assert (row["Dependencia"], row["Semestre"]) == ("", "")
        assert (row["TipoUsuario_ID"], row["Sede_ID"], row["Modalidad"]) == ("NI", "TODAS", "NI")
        assert (row["Fecha_Fin"], row["Hora_Fin"], row["Horas_Hasta_Respuesta"]) == ("", "", "")
        assert (row["Servicio_ID"], row["Estado_ID"]) == ("SRV-06", "CANC")
        assert row["Resultado_Atencion"] == "CANCELADA"
        assert row["Periodo_Academico"] == ""  # no period covers the day

    def test_a_request_without_record_is_exported_anyway(self, admin_client, student):
        make_request(student, at(DAY, 9), record=False, request_type=RequestType.TABLET_LOAN)
        [row] = rows(export(admin_client), "Hecho_Solicitudes")

        assert row["Servicio_ID"] == "SRV-03"
        assert (row["Programa_ID"], row["Sede_ID"], row["TipoUsuario_ID"]) == ("P35", "TODAS", "NI")
        assert row["Programa_Original"] == NOT_INFORMED  # required by the contract
        assert row["Usuario_Anonimo"] == powerbi.anonymous(student.pk, b"clave-de-prueba")

    @pytest.mark.parametrize(
        ("internal", "code", "result"),
        [
            (RequestStatus.PENDING, "PEND", "PENDIENTE"),
            (RequestStatus.RESCHEDULE_PROPOSED, "REPROG", "PENDIENTE"),
            (RequestStatus.IN_PROGRESS, "CURSO", "ATENDIDA"),
            (RequestStatus.OVERDUE, "VENC", "ATENDIDA"),
            (RequestStatus.COMPLETED, "FIN", "ATENDIDA"),
            (RequestStatus.REJECTED, "RECH", "NO_ATENDIDA"),
        ],
    )
    def test_status_codes(self, admin_client, student, internal, code, result):
        make_request(student, at(DAY, 9), status=internal)
        [row] = rows(export(admin_client), "Hecho_Solicitudes")
        assert (row["Estado_ID"], row["Resultado_Atencion"]) == (code, result)

    @pytest.mark.parametrize(
        ("written", "code"),
        [
            ("INGENIERIA DE SISTEMAS.", "P20"),
            ("  ingeniería   de sistemas ", "P20"),
            ("Licenciatura en Lengua Castellana e Inglés", "P14"),
            ("Docente", "P34"),
            # Aliases of the contract (sheet Alias_Programas).
            ("EONOMÍA", "P05"),
            ("ING. Y TECNOLOGIA", "P33"),
            ("LIC. LITERATURA Y LENGU .C", "P15"),
            ("Astrofísica cuántica", "P35"),
        ],
    )
    def test_program_is_resolved_by_alias(self, admin_client, student, written, code):
        make_request(student, at(DAY, 9), program=written)
        [row] = rows(export(admin_client), "Hecho_Solicitudes")
        assert (row["Programa_ID"], row["Programa_Original"]) == (code, written)


class TestRange:
    def test_both_days_are_included_in_bogota_time(self, admin_client, student):
        before = make_request(student, at(datetime.date(2026, 10, 31), 23, 59))
        first = make_request(student, at(datetime.date(2026, 11, 1), 0, 0))
        last = make_request(student, at(datetime.date(2026, 11, 30), 23, 30))
        after = make_request(student, at(datetime.date(2026, 12, 1), 0, 0))
        exported = {int(r["Solicitud_ID"]) for r in rows(export(admin_client), "Hecho_Solicitudes")}

        assert exported == {first.pk, last.pk}
        assert not exported & {before.pk, after.pk}

    def test_without_dates_it_goes_from_the_first_request_to_today(self, admin_client, student):
        make_request(student, at(datetime.date(2025, 8, 4), 10))
        make_request(student, timezone.now())
        response = admin_client.get(URL)

        today = timezone.localdate()
        assert response["Content-Disposition"].endswith(f'_2025-08-04_{today:%Y-%m-%d}.zip"')
        assert len(rows(read_zip(response), "Hecho_Solicitudes")) == 2

    @pytest.mark.parametrize("params", [{"to": "2020-01-01"}, {"from": "2099-01-01"}])
    def test_a_range_reversed_by_the_defaults_is_rejected(self, admin_client, student, params):
        make_request(student, at(DAY, 9))
        response = admin_client.get(URL, params)

        assert response.status_code == 400
        assert "to" in response.json()
        assert not PowerBIExport.objects.exists()


class TestPrivacy:
    def test_the_same_person_keeps_the_same_anonymous_id(self, admin_client, student):
        other = make_user("pedro@unicesar.edu.co")
        make_request(student, at(DAY, 9))
        make_request(student, at(DAY, 10))
        make_request(other, at(DAY, 11))

        first = [r["Usuario_Anonimo"] for r in rows(export(admin_client), "Hecho_Solicitudes")]
        second = [r["Usuario_Anonimo"] for r in rows(export(admin_client), "Hecho_Solicitudes")]

        assert first == second
        assert first[0] == first[1] != first[2]
        assert all(len(value) == 12 and int(value, 16) >= 0 for value in first)

    def test_no_personal_data_or_free_text_leaves(self, admin_client, student):
        make_request(student, at(DAY, 9))
        content = b"".join(export(admin_client).values()).decode("utf-8")

        for secret in [
            "María",
            "Gómez",
            student.email,
            student.institutional_id,
            "3001234567",
            str(student.pk),
            "parcial de cálculo",
        ]:
            assert secret not in content, secret

    def test_a_program_typed_as_a_formula_is_neutralized(self, admin_client, student):
        make_request(student, at(DAY, 9), program='=HYPERLINK("http://x")', semester="+1")
        [row] = rows(export(admin_client), "Hecho_Solicitudes")

        assert row["Programa_Original"] == '\'=HYPERLINK("http://x")'
        assert row["Semestre"] == "'+1"


class TestQueries:
    def test_queries_do_not_grow_with_the_rows(self, admin_client, student):
        make_request(student, at(DAY, 9))
        export(admin_client)  # the first call also loads what later calls take from the cache
        with CaptureQueriesContext(connection) as one:
            export(admin_client)
        for hour in range(10, 15):
            make_request(student, at(DAY, hour))
        with CaptureQueriesContext(connection) as many:
            export(admin_client)

        assert len(many) == len(one)


class TestUnmatchedPrograms:
    def test_lists_the_programs_without_alias(self, student):
        make_request(student, at(DAY, 9), program="Astrofísica")
        make_request(student, at(DAY, 10), program="Astrofísica")
        make_request(student, at(DAY, 11), program="INGENIERIA DE SISTEMAS")

        assert unmatched_programs() == [("Astrofísica", 2)]

    def test_an_alias_is_saved_normalized(self):
        alias = ProgramAlias.objects.create(
            alias=" Astro-física. ", program=Program.objects.first()
        )
        alias.refresh_from_db()
        assert alias.alias == "ASTRO-FISICA"

    def test_an_alias_repeated_in_other_case_is_a_validation_error(self):
        # The admin form runs full_clean: a duplicate must not reach the database (500).
        alias = ProgramAlias(alias="ingeniería de sistemas", program=Program.objects.first())
        with pytest.raises(ValidationError, match="alias"):
            alias.full_clean()


# --- Fact tables by service (phase 3) -------------------------------------------------

TEN = datetime.time(10, 0)


@pytest.fixture
def staff():
    return make_user("bibliotecaria@unicesar.edu.co", role="administrador")


def make_loan(student, staff, *, delivered=None, returned=None, **returned_fields):
    """A tablet loan requested on DAY; delivered and returned at the given moments."""
    service_request = make_request(
        student, at(DAY, 8), request_type=RequestType.TABLET_LOAN, status=RequestStatus.COMPLETED
    )
    tablet = Tablet.objects.create(
        internal_code=f"TAB-{service_request.pk}",
        serial=f"SN-{service_request.pk}",
        model="Galaxy Tab A",
        brand="Samsung",
    )
    loan = TabletLoan.objects.create(
        service_request=service_request,
        tablet=tablet if delivered else None,
        reserved_date=DAY,
        start_time=TEN,
        due_date=DAY,
        due_time=datetime.time(13, 0),
        conditions_accepted=True,
        conditions_accepted_at=at(DAY, 8),
    )
    if delivered:
        LoanDelivery.objects.create(
            loan=loan,
            delivered_at=delivered,
            device_condition=DeviceCondition.GOOD,
            observations="Pantalla con rayón",
            responsible=staff,
        )
    if returned:
        LoanReturn.objects.create(
            loan=loan,
            returned_at=returned,
            device_condition=DeviceCondition.MINOR_ISSUES,
            responsible=staff,
            **returned_fields,
        )
    return loan


class TestTablets:
    def test_a_loan_returned_on_time(self, admin_client, student, staff):
        loan = make_loan(student, staff, delivered=at(DAY, 10, 5), returned=at(DAY, 12, 35))
        LoanIncident.objects.create(loan=loan, incident_type="DAMAGE", description="Golpe")
        [row] = rows(export(admin_client), "Hecho_Tablets")

        assert row == {
            "Prestamo_ID": str(loan.pk),
            "Solicitud_ID": str(loan.service_request_id),
            "Tipo_Prestamo": "",
            "Fecha_Prestamo": "2026-11-10",
            "Hora_Prestamo": "10:05:00",
            "Fecha_Devolucion": "2026-11-10",
            "Hora_Devolucion": "12:35:00",
            "Fecha_Limite": "2026-11-10",
            "Hora_Limite": "13:00:00",
            "Programa_ID": "P20",
            "Sede_ID": "VUP",
            "Servicio_ID": "SRV-03",
            "Semestre": "7",
            "Dispositivo": "Samsung Galaxy Tab A",
            "Estado_Entrega": "BUENO",
            "Estado_Devolucion": "NOVEDADES",
            "Con_Novedad": "Sí",
            "Usuario_Anonimo": powerbi.anonymous(student.pk, b"clave-de-prueba"),
            "Duracion_Horas": "2.50",
            "Cumple_Max_3h": "Sí",
            "Devuelto_Mismo_Dia": "Sí",
            "Devolucion_Tardia": "No",
            "Minutos_Retraso": "0",
            "Estado_ID": "FIN",
            "Origen": "SISTEMA",
        }

    def test_a_late_loan_returned_the_next_day(self, admin_client, student, staff):
        make_loan(
            student,
            staff,
            delivered=at(DAY, 10),
            returned=at(DAY + datetime.timedelta(days=1), 9),
            is_late=True,
            late_minutes=1200,
        )
        [row] = rows(export(admin_client), "Hecho_Tablets")

        assert (row["Duracion_Horas"], row["Cumple_Max_3h"]) == ("23.00", "No")
        assert row["Devuelto_Mismo_Dia"] == "No"
        assert (row["Devolucion_Tardia"], row["Minutos_Retraso"]) == ("Sí", "1200")
        assert row["Con_Novedad"] == "No"

    def test_a_loan_not_delivered_yet(self, admin_client, student, staff):
        make_loan(student, staff)
        [row] = rows(export(admin_client), "Hecho_Tablets")

        assert (row["Fecha_Prestamo"], row["Hora_Prestamo"]) == ("2026-11-10", "10:00:00")
        for column in [
            "Fecha_Devolucion",
            "Hora_Devolucion",
            "Dispositivo",
            "Estado_Entrega",
            "Estado_Devolucion",
            "Duracion_Horas",
            "Minutos_Retraso",
        ]:
            assert row[column] == "", column
        assert (row["Cumple_Max_3h"], row["Devuelto_Mismo_Dia"]) == ("Sin hora", "Sin dato")
        assert row["Devolucion_Tardia"] == "No"  # required: not late until it is overdue

    def test_an_overdue_loan_not_returned_is_late(self, admin_client, student, staff):
        loan = make_loan(student, staff, delivered=at(DAY, 10))
        ServiceRequest.objects.filter(pk=loan.service_request_id).update(
            status=RequestStatus.OVERDUE
        )
        [row] = rows(export(admin_client), "Hecho_Tablets")

        assert (row["Estado_ID"], row["Devolucion_Tardia"]) == ("VENC", "Sí")
        assert (row["Fecha_Devolucion"], row["Minutos_Retraso"]) == ("", "")

    def test_a_loan_returned_at_once_has_zero_hours(self, admin_client, student, staff):
        make_loan(student, staff, delivered=at(DAY, 10), returned=at(DAY, 10))
        [row] = rows(export(admin_client), "Hecho_Tablets")
        assert (row["Duracion_Horas"], row["Cumple_Max_3h"]) == ("0.00", "Sí")

    def test_observations_never_leave(self, admin_client, student, staff):
        loan = make_loan(student, staff, delivered=at(DAY, 10), returned=at(DAY, 11))
        LoanIncident.objects.create(loan=loan, incident_type="DAMAGE", description="Golpe fuerte")
        content = b"".join(export(admin_client).values()).decode("utf-8")

        assert "rayón" not in content
        assert "Golpe fuerte" not in content


class TestSpaces:
    def test_a_reservation(self, admin_client, student):
        service_request = make_request(student, at(DAY, 9))
        space = Space.objects.create(name="Sala 2", kind=SpaceKind.STUDY_ROOM, capacity=8)
        reservation = SpaceReservation.objects.create(
            service_request=service_request,
            space=space,
            date=DAY + datetime.timedelta(days=2),
            start_time=datetime.time(8, 0),
            end_time=datetime.time(10, 30),
            purpose="Estudiar para el parcial",
            estimated_attendees=4,
        )
        [row] = rows(export(admin_client), "Hecho_Espacios")

        assert row == {
            "Reserva_ID": str(reservation.pk),
            "Solicitud_ID": str(service_request.pk),
            "Espacio_ID": str(space.pk),
            "Espacio": "Sala 2",
            "Tipo_Espacio": "SALA_ESTUDIO",
            "Capacidad": "8",
            "Asistentes_Estimados": "4",
            "Fecha_Reserva": "2026-11-12",
            "Hora_Inicio": "08:00:00",
            "Hora_Fin": "10:30:00",
            "Duracion_Horas": "2.50",
            "Programa_ID": "P20",
            "Sede_ID": "VUP",
            "Servicio_ID": "SRV-04",
            "TipoUsuario_ID": "EST",
            "Estado_ID": "APROB",
            "Resultado_Atencion": "ATENDIDA",
            "Motivo_Categoria": "",
            "Usuario_Anonimo": powerbi.anonymous(student.pk, b"clave-de-prueba"),
            "Origen": "SISTEMA",
        }


def make_appointment(student, **fields):
    service_request = make_request(student, at(DAY, 9), request_type=RequestType.ADVISORY)
    values = {
        "modality": Modality.VIRTUAL,
        "need_description": "Citar una tesis",
        "desired_date": DAY + datetime.timedelta(days=3),
        "desired_time": TEN,
        "faculty": "Ingenierías",
        **fields,
    }
    if "topic" not in values:
        values["topic"] = AdvisoryTopic.objects.get_or_create(name="Normas APA")[0]
    return AdvisoryAppointment.objects.create(service_request=service_request, **values)


class TestAdvisories:
    def test_an_attended_and_rescheduled_appointment(self, admin_client, student, staff):
        first = make_appointment(student)
        appointment = make_appointment(
            student,
            scheduled_date=DAY + datetime.timedelta(days=4),
            start_time=datetime.time(14, 0),
            end_time=datetime.time(15, 0),
            facilitator=staff,
            attended=True,
            quality_rating=5,
            quality_comment="Muy clara la explicación",
            rescheduled_from=first,
        )
        files = export(admin_client)
        exported = {r["Cita_ID"]: r for r in rows(files, "Hecho_Asesorias")}

        assert exported[str(appointment.pk)] == {
            "Cita_ID": str(appointment.pk),
            "Solicitud_ID": str(appointment.service_request_id),
            "Tema": "Normas APA",
            "Modalidad": "VIRTUAL",
            "Facultad_Declarada": "Ingenierías",
            "Fecha_Cita": "2026-11-14",
            "Hora_Inicio": "14:00:00",
            "Hora_Fin": "15:00:00",
            "Facilitador_ID": str(powerbi.anonymous_number(staff.pk, b"clave-de-prueba")),
            "Programa_ID": "P20",
            "Sede_ID": "VUP",
            "Servicio_ID": "SRV-06",
            "TipoUsuario_ID": "EST",
            "Estado_ID": "APROB",
            "Asistio": "Sí",
            "Calificacion_Calidad": "5",
            "Reprogramada": "Sí",
            "Usuario_Anonimo": powerbi.anonymous(student.pk, b"clave-de-prueba"),
            "Origen": "SISTEMA",
        }
        content = b"".join(files.values()).decode("utf-8")
        assert "Muy clara" not in content
        assert "Citar una tesis" not in content
        assert str(staff.pk) not in content

    def test_a_pending_appointment_has_no_date_yet(self, admin_client, student):
        # The contract takes the assigned date and time, not the ones the user wished.
        make_appointment(student)
        [row] = rows(export(admin_client), "Hecho_Asesorias")

        assert (row["Fecha_Cita"], row["Hora_Inicio"], row["Hora_Fin"]) == ("", "", "")
        assert (row["Facilitador_ID"], row["Asistio"], row["Reprogramada"]) == (
            "",
            "Pendiente",
            "No",
        )
        assert row["Calificacion_Calidad"] == ""


class TestTrainings:
    def test_a_held_training(self, admin_client, student):
        service_request = make_request(
            student, at(DAY, 9), request_type=RequestType.TRAINING, status=RequestStatus.COMPLETED
        )
        training = TrainingRequest.objects.create(
            service_request=service_request,
            training_line=TrainingLine.objects.create(name="Normas APA 7.ª edición"),
            modality=Modality.HYBRID,
            desired_date=DAY + datetime.timedelta(days=5),
            desired_time=TEN,
            objective="Grupo de tesis",
            group_or_subject="Ingeniería 9A",
            estimated_participants=25,
            held_at=at(DAY + datetime.timedelta(days=6), 15),
            actual_participants=18,
        )
        [row] = rows(export(admin_client), "Hecho_Capacitaciones")

        assert row == {
            "Capacitacion_ID": str(training.pk),
            "Solicitud_ID": str(service_request.pk),
            "Linea_Formacion": "Normas APA 7.ª edición",
            "Modalidad": "HIBRIDA",
            "Fecha_Solicitada": "2026-11-15",
            "Fecha_Realizacion": "2026-11-16",
            "Participantes_Estimados": "25",
            "Participantes_Asistentes": "18",
            "Programa_ID": "P20",
            "Sede_ID": "VUP",
            "Servicio_ID": "SRV-05",
            "TipoUsuario_ID": "EST",
            "Estado_ID": "FIN",
            "Resultado_Atencion": "ATENDIDA",
            "Motivo_Categoria": "",
            "Usuario_Anonimo": powerbi.anonymous(student.pk, b"clave-de-prueba"),
            "Origen": "SISTEMA",
        }


class TestFactsFollowTheRange:
    def test_only_requests_made_in_the_range(self, admin_client, student, staff):
        inside = make_loan(student, staff)
        outside = make_loan(student, staff)
        ServiceRequest.objects.filter(pk=outside.service_request_id).update(
            created_at=at(datetime.date(2026, 10, 1), 9)
        )
        files = export(admin_client)

        loans = rows(files, "Hecho_Tablets")
        assert [r["Prestamo_ID"] for r in loans] == [str(inside.pk)]
        requests = {r["Solicitud_ID"] for r in rows(files, "Hecho_Solicitudes")}
        assert {r["Solicitud_ID"] for r in loans} <= requests

    def test_queries_do_not_grow_with_the_facts(self, admin_client, student, staff):
        make_loan(student, staff, delivered=at(DAY, 10), returned=at(DAY, 11))
        make_appointment(student, facilitator=staff)
        export(admin_client)  # the first call also loads what later calls take from the cache
        with CaptureQueriesContext(connection) as one:
            export(admin_client)
        for _ in range(3):
            make_loan(student, staff, delivered=at(DAY, 10), returned=at(DAY, 11))
            make_appointment(student, facilitator=staff)
        with CaptureQueriesContext(connection) as many:
            export(admin_client)

        assert len(many) == len(one)

    def test_a_request_made_while_exporting_waits_for_the_next_export(self, student, staff):
        # Its detail row exists but Hecho_Solicitudes was read before it: no 500, no orphan.
        loan = make_loan(student, staff)
        reservation_request = make_request(student, at(DAY, 9))
        SpaceReservation.objects.create(
            service_request=reservation_request,
            space=Space.objects.create(name="Sala 3", capacity=4),
            date=DAY,
            start_time=TEN,
            end_time=datetime.time(11, 0),
            purpose="x",
            estimated_attendees=2,
        )
        appointment = make_appointment(student)
        made = {"service_request__created_at__gte": at(DAY, 0)}

        assert loan.pk and appointment.pk
        assert powerbi._tablets(made, {}) == []
        assert powerbi._spaces(made, {}) == []
        assert powerbi._advisories(made, {}, b"k") == []
        assert powerbi._trainings(made, {}) == []


class TestCalendar:
    @pytest.fixture
    def period(self):
        return AcademicPeriod.objects.create(
            name="2026-2",
            start_date=datetime.date(2026, 7, 27),
            end_date=datetime.date(2026, 12, 4),
        )

    def test_periods_exams_and_recesses_by_start_date(self, admin_client, period):
        AcademicPeriod.objects.create(
            name="2026-1",
            start_date=datetime.date(2026, 2, 2),
            end_date=datetime.date(2026, 6, 12),
        )
        AcademicEvent.objects.create(
            period=period,
            kind=AcademicEventKind.EXAMS,
            start_date=datetime.date(2026, 11, 23),
            end_date=datetime.date(2026, 12, 4),
        )
        AcademicEvent.objects.create(
            period=period,
            kind=AcademicEventKind.RECESS,
            start_date=datetime.date(2026, 10, 5),
            end_date=datetime.date(2026, 10, 9),
            description="Semana de receso",
        )
        calendar = rows(export(admin_client), "Dim_CalendarioAcademico")

        assert [tuple(row.values()) for row in calendar] == [
            ("2026-1", "2026-02-02", "2026-06-12", "PERIODO"),
            ("2026-2", "2026-07-27", "2026-12-04", "PERIODO"),
            ("2026-2", "2026-10-05", "2026-10-09", "RECESO"),
            ("2026-2", "2026-11-23", "2026-12-04", "EXAMENES"),
        ]

    def test_a_period_goes_before_an_event_of_its_first_day(self, admin_client, period):
        AcademicEvent.objects.create(
            period=period,
            kind=AcademicEventKind.RECESS,
            start_date=period.start_date,
            end_date=period.start_date,
        )
        calendar = rows(export(admin_client), "Dim_CalendarioAcademico")
        assert [row["Tipo"] for row in calendar] == ["PERIODO", "RECESO"]

    @pytest.mark.parametrize(
        ("start", "end", "field"),
        [
            (datetime.date(2026, 7, 20), datetime.date(2026, 7, 30), "__all__"),
            (datetime.date(2026, 12, 1), datetime.date(2026, 12, 10), "__all__"),
            (datetime.date(2026, 10, 9), datetime.date(2026, 10, 5), "end_date"),
        ],
    )
    def test_dates_outside_the_period_or_reversed_are_rejected(self, period, start, end, field):
        event = AcademicEvent(
            period=period, kind=AcademicEventKind.EXAMS, start_date=start, end_date=end
        )
        with pytest.raises(ValidationError) as error:
            event.full_clean()
        assert field in error.value.message_dict

    def test_deleting_a_period_in_the_config_api_takes_its_events(self, admin_client, period):
        # The config API deletes periods: the events must not turn that into a 500.
        AcademicEvent.objects.create(
            period=period,
            kind=AcademicEventKind.EXAMS,
            start_date=datetime.date(2026, 11, 23),
            end_date=datetime.date(2026, 12, 4),
        )
        url = reverse("system_config:period-detail", args=[period.pk])
        response = admin_client.delete(url)

        assert response.status_code == 204
        assert not AcademicEvent.objects.exists()

    def test_the_admin_lists_and_adds_events(self, period):
        superuser = User.objects.create_superuser(
            email="su@unicesar.edu.co",
            password="clave-segura-123",
            institutional_id="su",
            first_name="Ana",
            last_name="Ruiz",
            user_type=UserType.ADMINISTRATIVE,
        )
        client = Client()
        client.force_login(superuser)
        add_url = reverse("admin:statistics_academicevent_add")
        response = client.post(
            add_url,
            {
                "period": period.pk,
                "kind": AcademicEventKind.EXAMS,
                "start_date": "2026-11-23",
                "end_date": "2026-12-04",
                "description": "Finales",
            },
        )

        assert response.status_code == 302
        assert AcademicEvent.objects.get().description == "Finales"
        listing = client.get(reverse("admin:statistics_academicevent_changelist"))
        assert listing.status_code == 200
        outside = client.post(
            add_url,
            {
                "period": period.pk,
                "kind": AcademicEventKind.RECESS,
                "start_date": "2027-01-04",
                "end_date": "2027-01-08",
            },
        )
        assert outside.status_code == 200  # the form again, with the error
        assert AcademicEvent.objects.count() == 1


class TestReasonCategory:
    def close(self, request, status, category=""):
        change_status(request, None, status, "motivo escrito", close=True, reason_category=category)

    @pytest.mark.parametrize(
        ("status", "category", "code"),
        [
            (RequestStatus.REJECTED, ReasonCategory.NOT_AVAILABLE, "NO_DISPONIBLE"),
            (RequestStatus.REJECTED, ReasonCategory.OVER_CAPACITY, "CAPACIDAD_EXCEDIDA"),
            (RequestStatus.CANCELLED, ReasonCategory.CANCELLED_BY_USER, "CANCELADA_USUARIO"),
            (RequestStatus.CANCELLED, ReasonCategory.EXPIRED_UNAPPROVED, "VENCIDA_SIN_APROBACION"),
            (RequestStatus.CANCELLED, ReasonCategory.NOT_PICKED_UP, "NO_RECOGIDA"),
            (RequestStatus.CANCELLED, ReasonCategory.INSTITUTIONAL_BLOCK, "BLOQUEO_INSTITUCIONAL"),
            (RequestStatus.CANCELLED, ReasonCategory.OTHER, "OTRO"),
        ],
    )
    def test_the_contract_code_of_the_closing(self, admin_client, student, status, category, code):
        request = make_request(student, at(DAY, 9), status=RequestStatus.PENDING)
        self.close(request, status, category)
        [row] = rows(export(admin_client), "Hecho_Solicitudes")

        assert row["Motivo_Categoria"] == code
        assert "motivo escrito" not in row.values()

    def test_every_category_has_a_contract_code(self):
        assert set(powerbi.REASON) == set(ReasonCategory)

    def test_empty_without_category_or_when_not_closed(self, admin_client, student):
        old = make_request(student, at(DAY, 9), status=RequestStatus.PENDING)
        self.close(old, RequestStatus.CANCELLED)  # before 2.4.0: no category
        make_request(student, at(DAY, 10), status=RequestStatus.APPROVED)
        exported = [r["Motivo_Categoria"] for r in rows(export(admin_client), "Hecho_Solicitudes")]

        assert exported == ["", ""]

    def test_the_fact_tables_repeat_it(self, admin_client, student):
        reservation_request = make_request(student, at(DAY, 9), status=RequestStatus.PENDING)
        SpaceReservation.objects.create(
            service_request=reservation_request,
            space=Space.objects.create(name="Sala 4", capacity=6),
            date=DAY,
            start_time=TEN,
            end_time=datetime.time(11, 0),
            purpose="x",
            estimated_attendees=2,
        )
        self.close(reservation_request, RequestStatus.REJECTED, ReasonCategory.NOT_ACADEMIC)
        training_request = make_request(
            student, at(DAY, 10), request_type=RequestType.TRAINING, status=RequestStatus.PENDING
        )
        TrainingRequest.objects.create(
            service_request=training_request,
            training_line=TrainingLine.objects.create(name="APA"),
            modality=Modality.VIRTUAL,
            desired_date=DAY,
            desired_time=TEN,
            objective="x",
            group_or_subject="g",
            estimated_participants=10,
        )
        self.close(training_request, RequestStatus.CANCELLED, ReasonCategory.CANCELLED_BY_USER)
        files = export(admin_client)

        assert rows(files, "Hecho_Espacios")[0]["Motivo_Categoria"] == "NO_ACADEMICO"
        assert rows(files, "Hecho_Capacitaciones")[0]["Motivo_Categoria"] == "CANCELADA_USUARIO"
