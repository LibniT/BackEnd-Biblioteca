from django.conf import settings
from django.db import models

from apps.core.models import ActiveModel, RequestType, TimeStampedModel


class EventType(models.TextChoices):
    REQUEST_CREATED = "REQUEST_CREATED", "Solicitud creada"
    REQUEST_APPROVED = "REQUEST_APPROVED", "Solicitud aprobada"
    REQUEST_REJECTED = "REQUEST_REJECTED", "Solicitud rechazada"
    REQUEST_MODIFIED = "REQUEST_MODIFIED", "Solicitud modificada"
    REQUEST_CANCELLED = "REQUEST_CANCELLED", "Solicitud cancelada"
    REQUEST_COMPLETED = "REQUEST_COMPLETED", "Solicitud finalizada"
    RESCHEDULE_PROPOSED = "RESCHEDULE_PROPOSED", "Nueva fecha propuesta"
    REMINDER = "REMINDER", "Recordatorio previo"
    LOAN_OVERDUE_USER = "LOAN_OVERDUE_USER", "Préstamo vencido (usuario)"
    LOAN_OVERDUE_STAFF = "LOAN_OVERDUE_STAFF", "Préstamo vencido (responsable)"


class NotificationTemplate(ActiveModel):
    """Texto configurable de un correo automático (RF-27, RF-28).

    Sin tipo de solicitud, la plantilla aplica a todos los servicios.
    """

    name = models.CharField("nombre", max_length=150, unique=True)
    event_type = models.CharField("evento", max_length=30, choices=EventType.choices)
    request_type = models.CharField(
        "tipo de solicitud", max_length=30, choices=RequestType.choices, blank=True
    )
    subject = models.CharField("asunto", max_length=255)
    body = models.TextField("cuerpo del mensaje")

    class Meta:
        verbose_name = "plantilla de notificación"
        verbose_name_plural = "plantillas de notificación"
        ordering = ["event_type", "request_type"]
        constraints = [
            models.UniqueConstraint(
                fields=["event_type", "request_type"], name="unique_template_per_event_and_type"
            ),
        ]

    def __str__(self):
        return self.name


class NotificationStatus(models.TextChoices):
    PENDING = "PENDING", "Pendiente"
    SENT = "SENT", "Enviada"
    FAILED = "FAILED", "Fallida"
    # The event had no active template: the bell shows it, no e-mail is sent.
    NOT_SENT = "NOT_SENT", "Sin correo"


class Notification(TimeStampedModel):
    """Correo enviado o por enviar, con sus reintentos (RF-24, RF-27).

    Asunto y cuerpo se guardan ya construidos para conservar lo que se envió.
    """

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="notifications",
        verbose_name="destinatario",
    )
    template = models.ForeignKey(
        NotificationTemplate,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="notifications",
        verbose_name="plantilla",
    )
    service_request = models.ForeignKey(
        "core.ServiceRequest",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="notifications",
        verbose_name="solicitud",
    )
    event_type = models.CharField("evento", max_length=30, choices=EventType.choices, blank=True)
    recipient_email = models.EmailField("correo de destino")
    subject = models.CharField("asunto", max_length=255)
    body = models.TextField("cuerpo del mensaje")
    status = models.CharField(
        "estado",
        max_length=20,
        choices=NotificationStatus.choices,
        default=NotificationStatus.PENDING,
    )
    attempts = models.PositiveSmallIntegerField("intentos", default=0)
    scheduled_for = models.DateTimeField(
        "programada para",
        null=True,
        blank=True,
        help_text="Para recordatorios; vacío = envío inmediato.",
    )
    sent_at = models.DateTimeField("fecha de envío", null=True, blank=True)
    error_message = models.TextField("último error", blank=True)
    read_at = models.DateTimeField(
        "leída", null=True, blank=True, help_text="Cuándo la vio el usuario en la campana."
    )

    class Meta:
        verbose_name = "notificación"
        verbose_name_plural = "notificaciones"
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["status", "scheduled_for"], name="notification_queue_idx"),
            models.Index(fields=["user", "read_at"], name="notification_user_read_idx"),
        ]

    def __str__(self):
        return f"{self.subject} → {self.recipient_email}"
