from django.conf import settings
from django.db import models

from apps.core.db import positive_constraint
from apps.core.models import ActiveModel, Modality, TimeStampedModel


class AdvisoryTopic(ActiveModel):
    """Tema de asesoría (RF-13, tabla 2.2)."""

    name = models.CharField("nombre", max_length=150, unique=True)
    description = models.TextField("descripción", blank=True)

    class Meta:
        verbose_name = "tema de asesoría"
        verbose_name_plural = "temas de asesoría"
        ordering = ["name"]

    def __str__(self):
        return self.name


class EducationLevel(models.TextChoices):
    UNDERGRADUATE = "UNDERGRADUATE", "Pregrado"
    POSTGRADUATE = "POSTGRADUATE", "Posgrado"
    OTHER = "OTHER", "Otro"


class AdvisoryAppointment(TimeStampedModel):
    """Solicitud de asesoría (RF-14, RF-15). Su estado está en la ServiceRequest.

    No hay jornadas ni franjas fijas (respuesta 1.1): el usuario pide una fecha y una hora
    y la bibliotecóloga, al aprobar, fija la fecha, la hora y quién la atiende. Una
    reprogramación es una solicitud nueva que se aprueba de nuevo (decisión 2).
    """

    service_request = models.OneToOneField(
        "core.ServiceRequest",
        on_delete=models.CASCADE,
        related_name="advisory",
        verbose_name="solicitud",
    )
    topic = models.ForeignKey(
        AdvisoryTopic, on_delete=models.PROTECT, related_name="appointments", verbose_name="tema"
    )
    modality = models.CharField("modalidad", max_length=20, choices=Modality.choices)
    need_description = models.TextField("necesidad de atención")
    # What the requester asked for.
    desired_date = models.DateField("fecha deseada")
    desired_time = models.TimeField("hora deseada")
    education_level = models.CharField(
        "nivel de formación", max_length=20, choices=EducationLevel.choices, blank=True
    )
    faculty = models.CharField("facultad", max_length=150, blank=True)
    program = models.CharField("programa académico", max_length=150, blank=True)
    semester = models.CharField("semestre", max_length=10, blank=True)
    subject = models.CharField("asignatura", max_length=150, blank=True)
    group_size = models.PositiveSmallIntegerField("cantidad de personas", default=1)
    members = models.JSONField(
        "integrantes", default=list, blank=True, help_text="Nombres de los demás integrantes."
    )
    contact_phone = models.CharField("teléfono de contacto", max_length=20, blank=True)
    # Set when it is approved.
    scheduled_date = models.DateField("fecha asignada", null=True, blank=True)
    start_time = models.TimeField("hora de inicio", null=True, blank=True)
    end_time = models.TimeField("hora de fin", null=True, blank=True)
    facilitator = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="advisory_appointments",
        verbose_name="facilitador",
    )
    virtual_link = models.URLField("enlace de la sesión virtual", max_length=500, blank=True)
    # Recorded by the facilitator at the end.
    attended = models.BooleanField(
        "asistió",
        null=True,
        blank=True,
        help_text="Vacío hasta que el facilitador registra la cita.",
    )
    quality_rating = models.PositiveSmallIntegerField(
        "calificación de la calidad",
        null=True,
        blank=True,
        help_text="De 1 a 5, la da quien solicitó la asesoría después de asistir.",
    )
    quality_comment = models.TextField("comentario de la calificación", blank=True)
    result = models.TextField("resultado de la cita", blank=True)
    cancelled_at = models.DateTimeField("fecha de cancelación", null=True, blank=True)
    rescheduled_from = models.ForeignKey(
        "self",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        verbose_name="reprogramada desde",
    )

    class Meta:
        verbose_name = "cita de asesoría"
        verbose_name_plural = "citas de asesoría"
        ordering = ["-created_at", "-pk"]
        constraints = [
            positive_constraint("group_size", "advisory_group_size_positive"),
            models.CheckConstraint(
                condition=models.Q(quality_rating__isnull=True)
                | models.Q(quality_rating__gte=1, quality_rating__lte=5),
                name="advisory_quality_rating_range",
            ),
            models.CheckConstraint(
                condition=models.Q(scheduled_date__isnull=True)
                | models.Q(
                    start_time__isnull=False,
                    end_time__isnull=False,
                    end_time__gt=models.F("start_time"),
                ),
                name="advisory_scheduled_times_valid",
            ),
        ]
        indexes = [
            models.Index(fields=["scheduled_date"], name="advisory_scheduled_date_idx"),
        ]

    def __str__(self):
        return f"Cita {self.pk} · {self.topic}"

    @property
    def date(self):
        """The assigned date, or the desired one while it is not approved."""
        return self.scheduled_date or self.desired_date

    @property
    def time(self):
        return self.start_time or self.desired_time
