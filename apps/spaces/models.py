from django.db import models

from apps.core.db import date_range_constraint, positive_constraint, time_range_constraint
from apps.core.models import ActiveModel, AuditModel, DayOfWeek, RequesterData, TimeStampedModel


class SpaceStatus(models.TextChoices):
    ACTIVE = "ACTIVE", "Activo"
    MAINTENANCE = "MAINTENANCE", "En mantenimiento"
    INACTIVE = "INACTIVE", "Inactivo"


class SpaceKind(models.TextChoices):
    STUDY_ROOM = "STUDY_ROOM", "Sala de estudio"
    MEETING_ROOM = "MEETING_ROOM", "Sala de reuniones"
    MULTIMEDIA_ROOM = "MULTIMEDIA_ROOM", "Sala multimedia"
    CUBICLE = "CUBICLE", "Cubículo"
    LABORATORY = "LABORATORY", "Laboratorio"


class SpaceLocation(models.TextChoices):
    LIBRARY_FLOOR_1 = "LIBRARY_FLOOR_1", "Biblioteca piso 1"
    LIBRARY_FLOOR_2 = "LIBRARY_FLOOR_2", "Biblioteca piso 2"


class Space(TimeStampedModel):
    """Espacio reservable de la Biblioteca (RF-16).

    La disponibilidad no es un campo: se calcula con horarios, reservas y bloqueos.
    """

    name = models.CharField("nombre", max_length=150, unique=True)
    description = models.TextField("descripción", blank=True)
    kind = models.CharField("tipo", max_length=20, choices=SpaceKind.choices, blank=True)
    location = models.CharField(
        "ubicación", max_length=20, choices=SpaceLocation.choices, blank=True
    )
    capacity = models.PositiveSmallIntegerField(
        "capacidad", help_text="Referencia: no limita la reserva; si hace falta, se agregan sillas."
    )
    photo = models.ImageField("fotografía", upload_to="spaces/", blank=True)
    status = models.CharField(
        "estado", max_length=20, choices=SpaceStatus.choices, default=SpaceStatus.ACTIVE
    )

    class Meta:
        verbose_name = "espacio"
        verbose_name_plural = "espacios"
        ordering = ["name"]
        constraints = [
            positive_constraint("capacity", "space_capacity_positive"),
        ]

    def __str__(self):
        return self.name


class SpaceSchedule(ActiveModel):
    """Horario de funcionamiento de un espacio, por día de la semana."""

    space = models.ForeignKey(
        Space, on_delete=models.CASCADE, related_name="schedules", verbose_name="espacio"
    )
    day_of_week = models.PositiveSmallIntegerField("día de la semana", choices=DayOfWeek.choices)
    start_time = models.TimeField("hora de apertura")
    end_time = models.TimeField("hora de cierre")

    class Meta:
        verbose_name = "horario de espacio"
        verbose_name_plural = "horarios de espacio"
        ordering = ["space", "day_of_week", "start_time"]
        constraints = [
            time_range_constraint("space_schedule_valid_times"),
            models.UniqueConstraint(
                fields=["space", "day_of_week", "start_time"], name="unique_space_schedule_start"
            ),
        ]

    def __str__(self):
        return f"{self.space} · {self.get_day_of_week_display()} {self.start_time}-{self.end_time}"


class SupportResource(models.TextChoices):
    """Support resources a reservation can ask for (answer of the librarian)."""

    LAPTOP = "LAPTOP", "Portátil"
    HDMI = "HDMI", "Cable HDMI"
    NETWORK_CABLE = "NETWORK_CABLE", "Cable de red"
    MOUSE = "MOUSE", "Mouse"
    MARKERS = "MARKERS", "Marcadores"


class SpaceReservation(RequesterData, TimeStampedModel):
    """Detalle de una solicitud de reserva de espacio (RF-18, RF-19)."""

    service_request = models.OneToOneField(
        "core.ServiceRequest",
        on_delete=models.CASCADE,
        related_name="space_reservation",
        verbose_name="solicitud",
    )
    space = models.ForeignKey(
        Space, on_delete=models.PROTECT, related_name="reservations", verbose_name="espacio"
    )
    date = models.DateField("fecha")
    start_time = models.TimeField("hora de inicio")
    end_time = models.TimeField("hora de finalización")
    purpose = models.TextField("propósito")
    estimated_attendees = models.PositiveSmallIntegerField("asistentes estimados")
    additional_requirements = models.TextField("requerimientos adicionales", blank=True)
    support_resources = models.JSONField(
        "recursos de apoyo", default=list, blank=True, help_text="Códigos de SupportResource."
    )

    class Meta:
        verbose_name = "reserva de espacio"
        verbose_name_plural = "reservas de espacio"
        ordering = ["date", "start_time"]
        constraints = [
            time_range_constraint("space_reservation_valid_times"),
            positive_constraint("estimated_attendees", "space_attendees_positive"),
        ]
        indexes = [models.Index(fields=["space", "date"], name="space_reservation_date_idx")]

    def __str__(self):
        return f"{self.space} · {self.date} {self.start_time}-{self.end_time}"


class SpaceBlock(AuditModel):
    """Bloqueo institucional de un espacio por franjas, días o rangos (RF-20).

    Sin horas, el bloqueo cubre los días completos. Quitar un bloqueo no lo borra: queda
    cancelado con su motivo (y quien lo quitó en updated_by) para la auditoría.
    """

    space = models.ForeignKey(
        Space, on_delete=models.PROTECT, related_name="blocks", verbose_name="espacio"
    )
    start_date = models.DateField("fecha de inicio")
    end_date = models.DateField("fecha de fin")
    start_time = models.TimeField("hora de inicio", null=True, blank=True)
    end_time = models.TimeField("hora de fin", null=True, blank=True)
    reason = models.TextField("motivo")
    cancelled_at = models.DateTimeField("cancelado el", null=True, blank=True)
    cancel_reason = models.TextField("motivo de la cancelación", blank=True)

    class Meta:
        verbose_name = "bloqueo de espacio"
        verbose_name_plural = "bloqueos de espacio"
        ordering = ["-start_date"]
        constraints = [
            date_range_constraint("space_block_valid_dates"),
            models.CheckConstraint(
                condition=models.Q(start_time__isnull=True, end_time__isnull=True)
                | models.Q(
                    start_time__isnull=False,
                    end_time__isnull=False,
                    end_time__gt=models.F("start_time"),
                ),
                name="space_block_valid_times",
            ),
        ]

    def __str__(self):
        return f"{self.space} bloqueado {self.start_date} – {self.end_date}"
