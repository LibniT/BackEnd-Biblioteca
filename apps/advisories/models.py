from django.conf import settings
from django.db import models

from apps.core.db import date_range_constraint, positive_constraint, time_range_constraint
from apps.core.models import ActiveModel, DayOfWeek, Modality, TimeStampedModel


class AdvisoryTopic(ActiveModel):
    """Tema de asesoría (RF-13)."""

    name = models.CharField("nombre", max_length=150, unique=True)
    description = models.TextField("descripción", blank=True)

    class Meta:
        verbose_name = "tema de asesoría"
        verbose_name_plural = "temas de asesoría"
        ordering = ["name"]

    def __str__(self):
        return self.name


class AdvisorySchedule(ActiveModel):
    """Jornada recurrente de un facilitador para un tema (RF-13).

    A partir de ella se generan las franjas (AdvisorySlot).
    """

    topic = models.ForeignKey(
        AdvisoryTopic, on_delete=models.PROTECT, related_name="schedules", verbose_name="tema"
    )
    facilitator = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="advisory_schedules",
        verbose_name="facilitador",
    )
    start_date = models.DateField("inicio de vigencia")
    end_date = models.DateField("fin de vigencia")
    start_time = models.TimeField("hora de inicio")
    end_time = models.TimeField("hora de fin")
    slot_duration = models.PositiveSmallIntegerField("duración de franja (minutos)")
    capacity = models.PositiveSmallIntegerField("cupos por franja", default=1)
    modality = models.CharField("modalidad", max_length=20, choices=Modality.choices)

    class Meta:
        verbose_name = "jornada de asesoría"
        verbose_name_plural = "jornadas de asesoría"
        ordering = ["-start_date", "start_time"]
        constraints = [
            date_range_constraint("advisory_schedule_valid_dates"),
            time_range_constraint("advisory_schedule_valid_times"),
            positive_constraint("slot_duration", "advisory_slot_duration_positive"),
            positive_constraint("capacity", "advisory_schedule_capacity_positive"),
        ]

    def __str__(self):
        return f"{self.topic} · {self.facilitator} ({self.start_date} – {self.end_date})"


class AdvisoryScheduleDay(TimeStampedModel):
    """Día de la semana en que se repite una jornada."""

    schedule = models.ForeignKey(
        AdvisorySchedule, on_delete=models.CASCADE, related_name="days", verbose_name="jornada"
    )
    day_of_week = models.PositiveSmallIntegerField("día de la semana", choices=DayOfWeek.choices)

    class Meta:
        verbose_name = "día de jornada"
        verbose_name_plural = "días de jornada"
        ordering = ["schedule", "day_of_week"]
        constraints = [
            models.UniqueConstraint(fields=["schedule", "day_of_week"], name="unique_schedule_day"),
        ]

    def __str__(self):
        return self.get_day_of_week_display()


class ExceptionType(models.TextChoices):
    FULL_DAY = "FULL_DAY", "Día completo sin atención"
    PARTIAL = "PARTIAL", "Franja horaria sin atención"


class AdvisoryScheduleException(TimeStampedModel):
    """Fecha excluida de una jornada; sus franjas no se ofrecen (HU-13, CA3)."""

    schedule = models.ForeignKey(
        AdvisorySchedule,
        on_delete=models.CASCADE,
        related_name="exceptions",
        verbose_name="jornada",
    )
    date = models.DateField("fecha")
    exception_type = models.CharField(
        "tipo de excepción",
        max_length=20,
        choices=ExceptionType.choices,
        default=ExceptionType.FULL_DAY,
    )
    start_time = models.TimeField("hora de inicio", null=True, blank=True)
    end_time = models.TimeField("hora de fin", null=True, blank=True)
    reason = models.CharField("motivo", max_length=255, blank=True)

    class Meta:
        verbose_name = "excepción de jornada"
        verbose_name_plural = "excepciones de jornada"
        ordering = ["date"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(
                    exception_type=ExceptionType.FULL_DAY,
                    start_time__isnull=True,
                    end_time__isnull=True,
                )
                | models.Q(
                    exception_type=ExceptionType.PARTIAL,
                    start_time__isnull=False,
                    end_time__isnull=False,
                    end_time__gt=models.F("start_time"),
                ),
                name="advisory_exception_valid_times",
            ),
        ]

    def __str__(self):
        return f"{self.schedule} · {self.date}"


class SlotStatus(models.TextChoices):
    AVAILABLE = "AVAILABLE", "Disponible"
    FULL = "FULL", "Sin cupos"
    CANCELLED = "CANCELLED", "Cancelada"


class AdvisorySlot(TimeStampedModel):
    """Franja concreta (fecha y hora) generada a partir de una jornada."""

    schedule = models.ForeignKey(
        AdvisorySchedule, on_delete=models.CASCADE, related_name="slots", verbose_name="jornada"
    )
    date = models.DateField("fecha")
    start_time = models.TimeField("hora de inicio")
    end_time = models.TimeField("hora de fin")
    capacity = models.PositiveSmallIntegerField("cupos")
    status = models.CharField(
        "estado", max_length=20, choices=SlotStatus.choices, default=SlotStatus.AVAILABLE
    )

    class Meta:
        verbose_name = "franja de asesoría"
        verbose_name_plural = "franjas de asesoría"
        ordering = ["date", "start_time"]
        constraints = [
            time_range_constraint("advisory_slot_valid_times"),
            positive_constraint("capacity", "advisory_slot_capacity_positive"),
            models.UniqueConstraint(
                fields=["schedule", "date", "start_time"], name="unique_slot_per_schedule"
            ),
        ]
        indexes = [models.Index(fields=["date", "status"], name="advisory_slot_date_status_idx")]

    def __str__(self):
        return f"{self.schedule.topic} · {self.date} {self.start_time}"


class AdvisoryAppointment(TimeStampedModel):
    """Cita agendada en una franja (RF-14, RF-15). Una franja admite tantas citas como cupos."""

    service_request = models.OneToOneField(
        "core.ServiceRequest",
        on_delete=models.CASCADE,
        related_name="advisory",
        verbose_name="solicitud",
    )
    slot = models.ForeignKey(
        AdvisorySlot, on_delete=models.PROTECT, related_name="appointments", verbose_name="franja"
    )
    need_description = models.TextField("necesidad de atención")
    attended = models.BooleanField(
        "asistió",
        null=True,
        blank=True,
        help_text="Vacío hasta que el facilitador registra la cita.",
    )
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
        ordering = ["slot__date", "slot__start_time"]

    def __str__(self):
        return f"Cita {self.pk} · {self.slot}"
