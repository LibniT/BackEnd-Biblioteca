"""Export for the data team's Power BI dashboard (schema 1.0.0).

A ZIP with 12 CSV files exactly as the contract `Contrato_Exportacion_BiblioUPC.xlsx` defines
them, checked by their `validar_exportacion.py`. The backend keeps its values in English
(RNF-16); this module translates them to the contract's codes. Nothing personal leaves:
no name, document, e-mail, phone, real user id or free text (spec, section 10).

Plan and column sources: docs/plan_exportacion_powerbi.md.
"""

import csv
import dataclasses
import datetime
import hashlib
import hmac
import io
import zipfile

from django.conf import settings
from django.db.models import Exists, Min, OuterRef, Prefetch
from django.utils import timezone

from apps.advisories.models import AdvisoryAppointment
from apps.core.models import (
    Modality,
    ReasonCategory,
    RequestStatus,
    RequestType,
    ServiceRequest,
    ServiceRequestHistory,
    UserType,
)
from apps.spaces.models import SpaceKind, SpaceReservation
from apps.system_config.models import AcademicPeriod
from apps.tablets.models import DeviceCondition, LoanIncident, TabletLoan
from apps.trainings.models import TrainingRequest

from .exports import FORMULA_STARTS
from .models import (
    NOT_INFORMED,
    AcademicEvent,
    AcademicEventKind,
    Program,
    ProgramAlias,
    normalize_program,
)

SCHEMA_VERSION = "1.1.0"
TIME_ZONE = "America/Bogota"
ORIGIN = "SISTEMA"  # PAPEL and HISTORICO need an importer that does not exist yet.
NO_PROGRAM = "P35"

SERVICE = {
    RequestType.TABLET_LOAN: "SRV-03",
    RequestType.SPACE_RESERVATION: "SRV-04",
    RequestType.TRAINING: "SRV-05",
    RequestType.ADVISORY: "SRV-06",
}
# final status -> (Estado_ID, Resultado_Atencion)
STATUS = {
    RequestStatus.PENDING: ("PEND", "PENDIENTE"),
    RequestStatus.RESCHEDULE_PROPOSED: ("REPROG", "PENDIENTE"),
    RequestStatus.APPROVED: ("APROB", "ATENDIDA"),
    RequestStatus.IN_PROGRESS: ("CURSO", "ATENDIDA"),
    RequestStatus.OVERDUE: ("VENC", "ATENDIDA"),
    RequestStatus.COMPLETED: ("FIN", "ATENDIDA"),
    RequestStatus.REJECTED: ("RECH", "NO_ATENDIDA"),
    RequestStatus.CANCELLED: ("CANC", "CANCELADA"),
}
USER_TYPE = {UserType.STUDENT: "EST", UserType.TEACHER: "DOC", UserType.ADMINISTRATIVE: "ADM"}
MODALITY = {
    Modality.IN_PERSON: "PRESENCIAL",
    Modality.VIRTUAL: "VIRTUAL",
    Modality.HYBRID: "HIBRIDA",
}
REASON = {
    ReasonCategory.NOT_AVAILABLE: "NO_DISPONIBLE",
    ReasonCategory.NOT_ACADEMIC: "NO_ACADEMICO",
    ReasonCategory.OUTSIDE_HOURS: "FUERA_HORARIO",
    ReasonCategory.REQUIREMENTS_NOT_MET: "INCUMPLE_REQUISITOS",
    ReasonCategory.OVER_CAPACITY: "CAPACIDAD_EXCEDIDA",
    ReasonCategory.INSTITUTIONAL_BLOCK: "BLOQUEO_INSTITUCIONAL",
    ReasonCategory.CANCELLED_BY_USER: "CANCELADA_USUARIO",
    ReasonCategory.EXPIRED_UNAPPROVED: "VENCIDA_SIN_APROBACION",
    ReasonCategory.NOT_PICKED_UP: "NO_RECOGIDA",
    ReasonCategory.OTHER: "OTRO",
}
CLOSED_WITH_REASON = (RequestStatus.REJECTED, RequestStatus.CANCELLED)
# StatisticalRecord.campus keeps the label of core.Campus.
CAMPUS = {"Valledupar": "VUP", "Aguachica": "AGU"}
NOT_KNOWN = "NI"
ALL_CAMPUSES = "TODAS"
# Proposed codes (plan, questions P3 and P4): the example leaves these columns empty.
CONDITION = {
    DeviceCondition.GOOD: "BUENO",
    DeviceCondition.MINOR_ISSUES: "NOVEDADES",
    DeviceCondition.DAMAGED: "DANADA",
}
SPACE_KIND = {
    SpaceKind.STUDY_ROOM: "SALA_ESTUDIO",
    SpaceKind.MEETING_ROOM: "SALA_REUNIONES",
    SpaceKind.MULTIMEDIA_ROOM: "SALA_MULTIMEDIA",
    SpaceKind.CUBICLE: "CUBICULO",
    SpaceKind.LABORATORY: "LABORATORIO",
}
CALENDAR_KIND = {AcademicEventKind.EXAMS: "EXAMENES", AcademicEventKind.RECESS: "RECESO"}
MAX_LOAN_HOURS = 3  # the column is Cumple_Max_3h: another limit is another column (P1)

# Header of every file, in the order of the sheet Columnas of the contract (v1.1.0).
COLUMNS = {
    "Hecho_Solicitudes": [
        "Solicitud_ID", "Servicio_ID", "Fecha_Solicitud", "Anio", "Periodo_Academico",
        "Fecha_Inicio", "Hora_Inicio", "Fecha_Fin", "Hora_Fin", "Programa_ID",
        "Programa_Original", "Dependencia", "TipoUsuario_ID", "Semestre", "Sede_ID", "Modalidad",
        "Estado_ID", "Resultado_Atencion", "Motivo_Categoria", "Horas_Hasta_Respuesta",
        "Usuario_Anonimo", "Origen", "Creado_En", "Actualizado_En",
    ],
    "Hecho_Tablets": [
        "Prestamo_ID", "Solicitud_ID", "Tipo_Prestamo", "Fecha_Prestamo", "Hora_Prestamo",
        "Fecha_Devolucion", "Hora_Devolucion", "Fecha_Limite", "Hora_Limite", "Programa_ID",
        "Sede_ID", "Servicio_ID", "Semestre", "Dispositivo", "Estado_Entrega",
        "Estado_Devolucion", "Con_Novedad", "Usuario_Anonimo", "Duracion_Horas", "Cumple_Max_3h",
        "Devuelto_Mismo_Dia", "Devolucion_Tardia", "Minutos_Retraso", "Estado_ID", "Origen",
    ],
    "Hecho_Espacios": [
        "Reserva_ID", "Solicitud_ID", "Espacio_ID", "Espacio", "Tipo_Espacio", "Capacidad",
        "Asistentes_Estimados", "Fecha_Reserva", "Hora_Inicio", "Hora_Fin", "Duracion_Horas",
        "Programa_ID", "Sede_ID", "Servicio_ID", "TipoUsuario_ID", "Estado_ID",
        "Resultado_Atencion", "Motivo_Categoria", "Usuario_Anonimo", "Origen",
    ],
    "Hecho_Asesorias": [
        "Cita_ID", "Solicitud_ID", "Tema", "Modalidad", "Facultad_Declarada", "Fecha_Cita",
        "Hora_Inicio", "Hora_Fin", "Facilitador_ID", "Programa_ID", "Sede_ID", "Servicio_ID",
        "TipoUsuario_ID", "Estado_ID", "Asistio", "Calificacion_Calidad", "Reprogramada",
        "Usuario_Anonimo", "Origen",
    ],
    "Hecho_Capacitaciones": [
        "Capacitacion_ID", "Solicitud_ID", "Linea_Formacion", "Modalidad", "Fecha_Solicitada",
        "Fecha_Realizacion", "Participantes_Estimados", "Participantes_Asistentes",
        "Programa_ID", "Sede_ID", "Servicio_ID", "TipoUsuario_ID", "Estado_ID",
        "Resultado_Atencion", "Motivo_Categoria", "Usuario_Anonimo", "Origen",
    ],
    "Dim_Programa": [
        "Programa_ID", "Programa", "Nivel", "Facultad", "Categoria_Reporte", "Nota",
        "Incluir_En_Ranking",
    ],
    "Dim_Servicio": ["Servicio_ID", "Servicio", "Unidad_de_medida", "Origen_del_dato"],
    "Dim_Sede": ["Sede_ID", "Sede"],
    "Dim_TipoUsuario": ["TipoUsuario_ID", "Tipo_de_usuario"],
    "Dim_Estado": ["Estado_ID", "Estado", "Resultado_Atencion", "Orden"],
    "Dim_CalendarioAcademico": ["Periodo_Academico", "Fecha_Inicio", "Fecha_Fin", "Tipo"],
    "Manifiesto": [
        "Esquema_Version", "Generado_En", "Rango_Desde", "Rango_Hasta", "Zona_Horaria", "Tabla",
        "Filas", "Hash_SHA256",
    ],
}  # fmt: skip

# Small, stable catalogs: changing them is a new version of the contract, not admin work.
DIM_SERVICIO = [
    ("SRV-01", "Préstamo de recursos físicos", "Préstamos", "HISTORICO"),
    ("SRV-02", "Bases de datos académicas", "Consultas", "HISTORICO"),
    ("SRV-03", "Préstamo de tablets", "Préstamos", "SISTEMA"),
    ("SRV-04", "Reserva de espacios", "Reservas", "SISTEMA"),
    ("SRV-05", "Capacitaciones", "Solicitudes", "SISTEMA"),
    ("SRV-06", "Asesorías", "Citas", "SISTEMA"),
]
DIM_SEDE = [
    ("VUP", "Valledupar"),
    ("AGU", "Aguachica"),
    ("TODAS", "Todas las sedes / no discriminada"),
]
DIM_TIPO_USUARIO = [
    ("EST", "Estudiante"),
    ("DOC", "Docente"),
    ("ADM", "Administrativo"),
    ("NI", "No informado"),
]
DIM_ESTADO = [
    ("PEND", "Pendiente", "PENDIENTE", 1),
    ("REPROG", "Nueva fecha propuesta", "PENDIENTE", 2),
    ("APROB", "Aprobada", "ATENDIDA", 3),
    ("CURSO", "En curso", "ATENDIDA", 4),
    ("FIN", "Finalizada", "ATENDIDA", 5),
    ("VENC", "Vencida", "ATENDIDA", 6),
    ("RECH", "Rechazada", "NO_ATENDIDA", 7),
    ("CANC", "Cancelada", "CANCELADA", 8),
]


class NotConfigured(Exception):
    """The HMAC key of Usuario_Anonimo is missing: exporting without it is never allowed."""


@dataclasses.dataclass(frozen=True)
class Export:
    filename: str
    content: bytes
    rows: dict[str, int]


def default_range(date_from: datetime.date | None, date_to: datetime.date | None):
    """Without `from`, the day of the first request; without `to`, today (Bogotá)."""
    today = timezone.localdate()
    if date_from is None:
        first = ServiceRequest.objects.aggregate(first=Min("created_at"))["first"]
        date_from = timezone.localdate(first) if first else today
    return date_from, date_to or today


def build(date_from: datetime.date, date_to: datetime.date) -> Export:
    """The ZIP for requests made between both days, included. Catalogs always go whole."""
    key = settings.POWERBI_HMAC_KEY
    if not key:
        raise NotConfigured
    key = key.encode()
    made = {
        "service_request__created_at__gte": _local_midnight(date_from),
        "service_request__created_at__lt": _local_midnight(date_to + datetime.timedelta(days=1)),
    }
    requests = _requests(made, key)
    common = {row.request_id: row for row in requests}
    tables = {
        "Hecho_Solicitudes": [row.values for row in requests],
        # Only rows of the requests above, so every Solicitud_ID exists in Hecho_Solicitudes.
        "Hecho_Tablets": _tablets(made, common),
        "Hecho_Espacios": _spaces(made, common),
        "Hecho_Asesorias": _advisories(made, common, key),
        "Hecho_Capacitaciones": _trainings(made, common),
        "Dim_Programa": [
            (p.code, p.name, p.level, p.faculty, p.report_category, p.note, p.include_in_ranking)
            for p in Program.objects.all()
        ],
        "Dim_Servicio": DIM_SERVICIO,
        "Dim_Sede": DIM_SEDE,
        "Dim_TipoUsuario": DIM_TIPO_USUARIO,
        "Dim_Estado": DIM_ESTADO,
        "Dim_CalendarioAcademico": _calendar(),
    }
    files = {name: _csv(COLUMNS[name], rows) for name, rows in tables.items()}
    generated = timezone.localtime().replace(microsecond=0, tzinfo=None)
    files["Manifiesto"] = _csv(
        COLUMNS["Manifiesto"],
        [
            (SCHEMA_VERSION, generated, date_from, date_to, TIME_ZONE, name, len(tables[name]),
             hashlib.sha256(content).hexdigest())
            for name, content in files.items()
        ],
    )  # fmt: skip

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, content in files.items():
            archive.writestr(f"{name}.csv", content)
    return Export(
        filename=f"BiblioUPC_Exportacion_{date_from:%Y-%m-%d}_{date_to:%Y-%m-%d}.zip",
        content=buffer.getvalue(),
        rows={name: len(rows) for name, rows in tables.items()},
    )


def anonymous(user_id, key: bytes) -> str:
    """The same 12 hex characters for the same person in every export; not reversible."""
    return hmac.new(key, str(user_id).encode(), hashlib.sha256).hexdigest()[:12]


def anonymous_number(user_id, key: bytes) -> int:
    """The same anonymous id as a number, for columns the contract types as Entero."""
    return int(anonymous(user_id, key), 16)


@dataclasses.dataclass(frozen=True)
class _Request:
    """A row of Hecho_Solicitudes and the columns the other fact tables repeat from it."""

    request_id: int
    values: tuple
    program: str
    campus: str
    user_type: str
    semester: str | None
    status: str
    result: str
    reason: str | None
    user: str


def _requests(made: dict, key: bytes) -> list[_Request]:
    requests = (
        ServiceRequest.objects.filter(
            created_at__gte=made["service_request__created_at__gte"],
            created_at__lt=made["service_request__created_at__lt"],
        )
        .prefetch_related(
            "statistical_records",
            Prefetch(
                "history",
                queryset=ServiceRequestHistory.objects.filter(
                    new_status__in=CLOSED_WITH_REASON
                ).order_by("created_at", "pk"),
                to_attr="closings",
            ),
        )
        .order_by("pk")
    )
    aliases = dict(ProgramAlias.objects.values_list("alias", "program__code"))
    periods = list(AcademicPeriod.objects.order_by("start_date"))
    rows = []
    for request in requests:
        # One record per request (stat_unique_service_request); it may be missing if the
        # capture failed, and the request is exported anyway.
        record = next(iter(request.statistical_records.all()), None)
        requested = timezone.localtime(request.created_at)
        # Programa_Original is required: a request without record shows it as not informed.
        program = record.program if record else NOT_INFORMED
        status, result = STATUS[request.status]
        # The category of the rejection or cancellation that closed it; empty before 2.4.0.
        closing = request.closings[-1] if request.closings else None
        reason = None
        if request.status in CLOSED_WITH_REASON and closing:
            reason = REASON.get(closing.reason_category)
        common = _Request(
            request_id=request.pk,
            values=(),
            program=aliases.get(normalize_program(program), NO_PROGRAM),
            campus=CAMPUS.get(record and record.campus, ALL_CAMPUSES),
            user_type=USER_TYPE.get(record and record.user_type, NOT_KNOWN),
            semester=_informed(record and record.semester),
            status=status,
            result=result,
            reason=reason,
            # The requester (PROTECT) and not record.user, which a deleted user empties.
            user=anonymous(request.requester_id, key),
        )
        values = (
            request.pk,
            SERVICE[request.request_type],
            requested.date(),
            requested.year,
            next(
                (p.name for p in periods if p.start_date <= requested.date() <= p.end_date),
                None,
            ),
            *_split(record and record.start_datetime),
            *_split(record and record.end_datetime),
            common.program,
            program,
            _informed(record and record.department),
            common.user_type,
            common.semester,
            common.campus,
            MODALITY.get(record and record.modality, NOT_KNOWN),
            status,
            result,
            reason,
            _decimal(record and record.response_hours),
            common.user,
            ORIGIN,
            request.created_at,
            request.updated_at,
        )
        rows.append(dataclasses.replace(common, values=values))
    return rows


def _tablets(made: dict, common: dict[int, _Request]) -> list[tuple]:
    loans = (
        TabletLoan.objects.filter(**made)
        .select_related("tablet", "delivery", "return_record")
        .annotate(has_incident=Exists(LoanIncident.objects.filter(loan=OuterRef("pk"))))
        .order_by("pk")
    )
    rows = []
    for loan in loans:
        request = common.get(loan.service_request_id)
        if request is None:
            continue  # made after Hecho_Solicitudes was read: it goes in the next export
        delivery = getattr(loan, "delivery", None)
        returned = getattr(loan, "return_record", None)
        if delivery:
            lent_on, lent_at = _split(delivery.delivered_at)
        else:
            lent_on, lent_at = loan.reserved_date, loan.start_time
        returned_on, returned_at = _split(returned and returned.returned_at)
        duration = returned.returned_at - delivery.delivered_at if delivery and returned else None
        if duration is None:
            within_limit = "Sin hora"
        else:
            within_limit = duration <= datetime.timedelta(hours=MAX_LOAN_HOURS)
        rows.append(
            (
                loan.pk,
                loan.service_request_id,
                None,  # Tipo_Prestamo: not recorded (plan, section 2).
                lent_on,
                lent_at,
                returned_on,
                returned_at,
                loan.due_date,
                loan.due_time,
                request.program,
                request.campus,
                SERVICE[RequestType.TABLET_LOAN],
                request.semester,
                # Contract: brand and model of the device.
                f"{loan.tablet.brand} {loan.tablet.model}".strip() if loan.tablet else None,
                CONDITION.get(delivery and delivery.device_condition),
                CONDITION.get(returned and returned.device_condition),
                loan.has_incident,
                request.user,
                _decimal(None if duration is None else duration.total_seconds() / 3600),
                within_limit,
                (returned_on == lent_on) if returned_on else "Sin dato",
                # Required: a loan not returned yet is late only once it is overdue.
                returned.is_late if returned else request.status == "VENC",
                returned.late_minutes if returned else None,
                request.status,
                ORIGIN,
            )
        )
    return rows


def _spaces(made: dict, common: dict[int, _Request]) -> list[tuple]:
    reservations = SpaceReservation.objects.filter(**made).select_related("space").order_by("pk")
    rows = []
    for reservation in reservations:
        request = common.get(reservation.service_request_id)
        if request is None:
            continue  # made after Hecho_Solicitudes was read: it goes in the next export
        space = reservation.space
        minutes = _minutes(reservation.end_time) - _minutes(reservation.start_time)
        rows.append(
            (
                reservation.pk,
                reservation.service_request_id,
                space.pk,
                space.name,
                SPACE_KIND.get(space.kind),
                space.capacity,
                reservation.estimated_attendees,
                reservation.date,
                reservation.start_time,
                reservation.end_time,
                _decimal(minutes / 60),
                request.program,
                # Space.location has no campus (P7): the requester's campus, as in the request.
                request.campus,
                SERVICE[RequestType.SPACE_RESERVATION],
                request.user_type,
                request.status,
                request.result,
                request.reason,
                request.user,
                ORIGIN,
            )
        )
    return rows


def _advisories(made: dict, common: dict[int, _Request], key: bytes) -> list[tuple]:
    appointments = AdvisoryAppointment.objects.filter(**made).select_related("topic").order_by("pk")
    rows = []
    for appointment in appointments:
        request = common.get(appointment.service_request_id)
        if request is None:
            continue  # made after Hecho_Solicitudes was read: it goes in the next export
        attended = "Pendiente" if appointment.attended is None else appointment.attended
        facilitator = appointment.facilitator_id
        rows.append(
            (
                appointment.pk,
                appointment.service_request_id,
                appointment.topic.name,
                MODALITY.get(appointment.modality, NOT_KNOWN),
                appointment.faculty or None,
                # The assigned date and time (contract); empty until the librarian sets them.
                appointment.scheduled_date,
                appointment.start_time,
                appointment.end_time,
                # Staff are people too: their real id never leaves (P5). Entero in the contract.
                anonymous_number(facilitator, key) if facilitator else None,
                request.program,
                request.campus,
                SERVICE[RequestType.ADVISORY],
                request.user_type,
                request.status,
                attended,
                appointment.quality_rating,
                appointment.rescheduled_from_id is not None,
                request.user,
                ORIGIN,
            )
        )
    return rows


def _trainings(made: dict, common: dict[int, _Request]) -> list[tuple]:
    trainings = (
        TrainingRequest.objects.filter(**made).select_related("training_line").order_by("pk")
    )
    rows = []
    for training in trainings:
        request = common.get(training.service_request_id)
        if request is None:
            continue  # made after Hecho_Solicitudes was read: it goes in the next export
        rows.append(
            (
                training.pk,
                training.service_request_id,
                training.training_line.name,
                MODALITY.get(training.modality, NOT_KNOWN),
                training.desired_date,
                _split(training.held_at)[0],
                training.estimated_participants,
                training.actual_participants,
                request.program,
                request.campus,
                SERVICE[RequestType.TRAINING],
                request.user_type,
                request.status,
                request.result,
                request.reason,
                request.user,
                ORIGIN,
            )
        )
    return rows


def _calendar() -> list[tuple]:
    """Every period (PERIODO) and its exams and recesses, by start date."""
    rows = [
        (period.name, period.start_date, period.end_date, "PERIODO")
        for period in AcademicPeriod.objects.all()
    ]
    rows += [
        (event.period.name, event.start_date, event.end_date, CALENDAR_KIND[event.kind])
        for event in AcademicEvent.objects.select_related("period")
    ]
    # A period goes before the events that start on its first day.
    return sorted(rows, key=lambda row: (row[1], row[3] != "PERIODO", row[2]))


def _csv(header: list[str], rows) -> bytes:
    """UTF-8 with BOM, comma, one header row; every value formatted by _cell."""
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\r\n")
    writer.writerow(header)
    for row in rows:
        if len(row) != len(header):
            raise ValueError(f"{len(row)} values for {len(header)} columns: {header[0]}")
        writer.writerow([_cell(value) for value in row])
    return ("\ufeff" + out.getvalue()).encode("utf-8")


def _cell(value) -> str:
    if value is None:
        return ""
    if value is True:
        return "Sí"
    if value is False:
        return "No"
    if isinstance(value, datetime.datetime):
        if timezone.is_aware(value):
            value = timezone.localtime(value)
        return value.strftime("%Y-%m-%dT%H:%M:%S")
    if isinstance(value, datetime.date):
        return value.strftime("%Y-%m-%d")
    if isinstance(value, datetime.time):
        return value.strftime("%H:%M:%S")
    if isinstance(value, str) and value.startswith(FORMULA_STARTS):
        # Program, faculty and semester are typed by people: never a formula in Excel.
        return "'" + value
    return str(value)


def _split(moment: datetime.datetime | None) -> tuple:
    """(date, time) in Bogotá, or two empty cells."""
    if not moment:
        return None, None
    local = timezone.localtime(moment)
    return local.date(), local.time().replace(microsecond=0)


def _decimal(hours: float | None) -> str | None:
    """Hours with two decimals and a decimal point, or an empty cell."""
    return None if hours is None else f"{hours:.2f}"


def _minutes(moment: datetime.time) -> int:
    return moment.hour * 60 + moment.minute


def _informed(value: str | None) -> str | None:
    """«No informado» and blanks are an empty cell, never a label (contract rule)."""
    return None if not value or value == NOT_INFORMED else value


def _local_midnight(day: datetime.date) -> datetime.datetime:
    return timezone.make_aware(datetime.datetime.combine(day, datetime.time.min))
