import unicodedata

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models

from apps.core.db import date_range_constraint
from apps.core.models import Modality, RequestStatus, RequestType, TimeStampedModel, UserType

NOT_INFORMED = "No informado"


class StatisticalRecord(TimeStampedModel):
    """Registro automático de uso de un servicio (RF-25).

    Los datos del usuario se guardan como copia histórica (snapshot) para que
    las estadísticas antiguas no cambien si el perfil cambia después.
    Un dato de perfil ausente se guarda como «No informado» (HU-25, CA2).
    """

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="statistical_records",
        verbose_name="usuario",
    )
    service_request = models.ForeignKey(
        "core.ServiceRequest",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="statistical_records",
        verbose_name="solicitud",
    )
    service = models.ForeignKey(
        "portal.Service",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="statistical_records",
        verbose_name="servicio",
    )
    request_type = models.CharField("tipo de solicitud", max_length=30, choices=RequestType.choices)
    user_type = models.CharField(
        "tipo de usuario", max_length=20, choices=UserType.choices, blank=True
    )
    program = models.CharField("programa", max_length=150, default=NOT_INFORMED)
    department = models.CharField("dependencia", max_length=150, default=NOT_INFORMED)
    semester = models.CharField("semestre", max_length=20, default=NOT_INFORMED)
    purpose = models.TextField("finalidad", blank=True)
    start_datetime = models.DateTimeField("inicio del servicio", null=True, blank=True)
    end_datetime = models.DateTimeField("fin del servicio", null=True, blank=True)
    modality = models.CharField("modalidad", max_length=20, choices=Modality.choices, blank=True)
    final_status = models.CharField("estado final", max_length=30, choices=RequestStatus.choices)
    # Indicators the librarian asked for (table 2.7): quality in times and topics.
    campus = models.CharField("sede", max_length=20, default=NOT_INFORMED)
    topic = models.CharField(
        "temática",
        max_length=150,
        blank=True,
        help_text="Tema de la asesoría o línea de formación.",
    )
    response_hours = models.FloatField(
        "horas hasta la primera respuesta",
        null=True,
        blank=True,
        help_text="Desde la solicitud hasta que el personal aprueba, rechaza o propone otra fecha.",
    )
    loan_hours = models.FloatField(
        "horas de préstamo", null=True, blank=True, help_text="De la entrega a la devolución."
    )
    rating = models.PositiveSmallIntegerField("calificación", null=True, blank=True)

    class Meta:
        verbose_name = "registro estadístico"
        verbose_name_plural = "registros estadísticos"
        ordering = ["-created_at"]
        constraints = [
            # One record per request: capturing it again updates it (HU-25).
            models.UniqueConstraint(fields=["service_request"], name="stat_unique_service_request"),
        ]
        indexes = [
            models.Index(fields=["request_type", "created_at"], name="stat_type_created_idx"),
            models.Index(fields=["user_type", "created_at"], name="stat_usertype_created_idx"),
        ]

    def __str__(self):
        return f"{self.get_request_type_display()} · {self.created_at:%Y-%m-%d}"


def normalize_program(text: str) -> str:
    """The key a program name is matched by: no accents, dots or extra spaces, upper case."""
    without_accents = "".join(
        char for char in unicodedata.normalize("NFKD", text) if not unicodedata.combining(char)
    )
    return " ".join(without_accents.replace(".", "").upper().split())


class Program(models.Model):
    """Catalog of academic programs of the Power BI export (Dim_Programa, codes P01…).

    The codes are never renumbered or reused: the data team's dashboard depends on them.
    """

    code = models.CharField("código", max_length=5, unique=True)
    name = models.CharField("programa", max_length=150)
    level = models.CharField("nivel", max_length=50)
    faculty = models.CharField("facultad", max_length=150)
    report_category = models.CharField("categoría del reporte", max_length=100)
    note = models.TextField("nota", blank=True)
    include_in_ranking = models.BooleanField("incluir en el ranking", default=True)

    class Meta:
        verbose_name = "programa (Power BI)"
        verbose_name_plural = "programas (Power BI)"
        ordering = ["code"]

    def __str__(self):
        return f"{self.code} · {self.name}"


class ProgramAlias(models.Model):
    """A way a program is written in the profiles, mapped to its catalog code.

    Saved normalized, so «Ingeniería de Sistemas» and «INGENIERIA DE SISTEMAS.» are one alias.
    """

    alias = models.CharField("alias", max_length=200, unique=True)
    program = models.ForeignKey(
        Program, on_delete=models.PROTECT, related_name="aliases", verbose_name="programa"
    )

    class Meta:
        verbose_name = "alias de programa"
        verbose_name_plural = "alias de programas"
        ordering = ["alias"]

    def __str__(self):
        return f"{self.alias} → {self.program.code}"

    def save(self, *args, **kwargs):
        self.alias = normalize_program(self.alias)
        super().save(*args, **kwargs)

    def clean(self):
        # Before the unique check of the admin form, or a duplicate in other case is a 500.
        self.alias = normalize_program(self.alias)


class PowerBIExport(TimeStampedModel):
    """Who downloaded the Power BI export, when and which range (audit)."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        related_name="powerbi_exports",
        verbose_name="usuario",
    )
    date_from = models.DateField("desde")
    date_to = models.DateField("hasta")
    rows = models.JSONField("filas por tabla", default=dict)

    class Meta:
        verbose_name = "exportación a Power BI"
        verbose_name_plural = "exportaciones a Power BI"
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.date_from} a {self.date_to} · {self.created_at:%Y-%m-%d %H:%M}"


class AcademicEventKind(models.TextChoices):
    EXAMS = "EXAMS", "Semana de exámenes"
    RECESS = "RECESS", "Receso"


class AcademicEvent(TimeStampedModel):
    """Exams or recess inside an academic period (Dim_CalendarioAcademico of Power BI).

    The data team reads the peaks of use against these dates.
    """

    period = models.ForeignKey(
        "system_config.AcademicPeriod",
        # Deleting a period (config API) takes its events: PROTECT would answer 500 there.
        on_delete=models.CASCADE,
        related_name="calendar_events",
        verbose_name="periodo académico",
    )
    kind = models.CharField("tipo", max_length=10, choices=AcademicEventKind.choices)
    start_date = models.DateField("fecha de inicio")
    end_date = models.DateField("fecha de fin")
    description = models.CharField("descripción", max_length=150, blank=True)

    class Meta:
        verbose_name = "evento del calendario académico"
        verbose_name_plural = "eventos del calendario académico"
        ordering = ["start_date"]
        constraints = [date_range_constraint("academic_event_valid_dates")]

    def __str__(self):
        return f"{self.get_kind_display()} · {self.period} ({self.start_date} a {self.end_date})"

    def clean(self):
        if self.start_date and self.end_date and self.end_date < self.start_date:
            raise ValidationError(
                {"end_date": "La fecha de fin no puede ser anterior a la de inicio."}
            )
        period = self.period if self.period_id else None
        if (
            period
            and self.start_date
            and self.end_date
            and not (period.start_date <= self.start_date and self.end_date <= period.end_date)
        ):
            raise ValidationError(
                f"Las fechas deben estar dentro del periodo {period} "
                f"({period.start_date:%Y-%m-%d} a {period.end_date:%Y-%m-%d})."
            )
