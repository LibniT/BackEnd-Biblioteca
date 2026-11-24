from django.conf import settings
from django.db import models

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
