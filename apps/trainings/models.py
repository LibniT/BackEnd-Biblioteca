from django.conf import settings
from django.db import models
from django.db.models.functions import Lower

from apps.core.db import positive_constraint
from apps.core.models import ActiveModel, Modality, RequesterData, TimeStampedModel


class TrainingLine(ActiveModel):
    """Línea de formación que ofrece la Biblioteca (RF-09)."""

    name = models.CharField("nombre", max_length=150, unique=True)
    description = models.TextField("descripción", blank=True)

    class Meta:
        verbose_name = "línea de formación"
        verbose_name_plural = "líneas de formación"
        ordering = ["name"]
        constraints = [
            # "Normas APA" and "normas apa" are the same line (HU-09, CA2).
            models.UniqueConstraint(Lower("name"), name="training_line_name_ci_unique"),
        ]

    def __str__(self):
        return self.name


class TrainingRequest(RequesterData, TimeStampedModel):
    """Detalle de una solicitud de capacitación (RF-10, RF-12).

    El estado está en ServiceRequest. Cuando el personal propone otra fecha,
    la solicitud pasa a RESCHEDULE_PROPOSED y el usuario debe aceptarla.
    """

    service_request = models.OneToOneField(
        "core.ServiceRequest",
        on_delete=models.CASCADE,
        related_name="training",
        verbose_name="solicitud",
    )
    training_line = models.ForeignKey(
        TrainingLine,
        on_delete=models.PROTECT,
        related_name="requests",
        verbose_name="línea de formación",
    )
    modality = models.CharField("modalidad", max_length=20, choices=Modality.choices)
    desired_date = models.DateField("fecha deseada")
    desired_time = models.TimeField("hora deseada")
    objective = models.TextField("objetivo o motivo")
    group_or_subject = models.CharField("grupo o asignatura", max_length=200)
    estimated_participants = models.PositiveSmallIntegerField("participantes estimados")
    notes = models.TextField("novedades", blank=True)
    responsible = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="assigned_trainings",
        verbose_name="responsable",
    )
    proposed_date = models.DateField("fecha propuesta", null=True, blank=True)
    proposed_time = models.TimeField("hora propuesta", null=True, blank=True)
    proposal_accepted = models.BooleanField(
        "propuesta aceptada",
        null=True,
        blank=True,
        help_text="Vacío mientras el usuario no responde.",
    )
    held_at = models.DateTimeField("fecha de realización", null=True, blank=True)
    actual_participants = models.PositiveSmallIntegerField(
        "participantes reales", null=True, blank=True
    )
    result = models.TextField("resultado", blank=True)
    quality_rating = models.PositiveSmallIntegerField(
        "calificación",
        null=True,
        blank=True,
        help_text="De 1 a 5; la da el solicitante, una vez, cuando la capacitación terminó.",
    )
    quality_comment = models.TextField("comentario de la calificación", blank=True)

    class Meta:
        verbose_name = "solicitud de capacitación"
        verbose_name_plural = "solicitudes de capacitación"
        constraints = [
            positive_constraint("estimated_participants", "training_participants_positive"),
        ]

    def __str__(self):
        return f"{self.training_line} · {self.desired_date}"
