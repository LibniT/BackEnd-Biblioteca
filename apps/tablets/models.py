from django.conf import settings
from django.db import models

from apps.core.models import RequesterData, TimeStampedModel


class OperationalStatus(models.TextChoices):
    OPERATIONAL = "OPERATIONAL", "Operativa"
    MAINTENANCE = "MAINTENANCE", "En mantenimiento"
    DAMAGED = "DAMAGED", "Dañada"
    RETIRED = "RETIRED", "Dada de baja"


class Tablet(TimeStampedModel):
    """Equipo del inventario de préstamo (RF-21).

    Solo las tablets OPERATIONAL se ofrecen como disponibles (HU-21, CA3).
    """

    internal_code = models.CharField("código interno", max_length=30, unique=True)
    serial = models.CharField("serial", max_length=100, unique=True)
    model = models.CharField("modelo", max_length=100)
    accessories = models.TextField("accesorios", blank=True)
    # Data of the loan receipt (#252).
    device_type = models.CharField("tipo de equipo", max_length=50, default="Tablet")
    brand = models.CharField("marca", max_length=100, blank=True)
    asset_value = models.PositiveIntegerField("valor del bien (pesos)", null=True, blank=True)
    operational_status = models.CharField(
        "estado operativo",
        max_length=20,
        choices=OperationalStatus.choices,
        default=OperationalStatus.OPERATIONAL,
    )

    class Meta:
        verbose_name = "tablet"
        verbose_name_plural = "tablets"
        ordering = ["internal_code"]

    def __str__(self):
        return f"{self.internal_code} ({self.model})"


class TabletLoan(RequesterData, TimeStampedModel):
    """Detalle de una solicitud o reserva de tablet (RF-22, RF-24).

    La tablet concreta puede asignarse al aprobar o al entregar.
    """

    service_request = models.OneToOneField(
        "core.ServiceRequest",
        on_delete=models.CASCADE,
        related_name="tablet_loan",
        verbose_name="solicitud",
    )
    tablet = models.ForeignKey(
        Tablet,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="loans",
        verbose_name="tablet",
    )
    reserved_date = models.DateField("fecha del préstamo")
    start_time = models.TimeField("hora de inicio")
    due_date = models.DateField("fecha límite de devolución")
    due_time = models.TimeField("hora límite de devolución")
    conditions_accepted = models.BooleanField("aceptó condiciones de uso", default=False)
    conditions_accepted_at = models.DateTimeField("fecha de aceptación", null=True, blank=True)
    overdue_notified_at = models.DateTimeField(
        "alerta de vencimiento enviada", null=True, blank=True
    )
    receipt_code = models.CharField(
        "código de la constancia",
        max_length=64,
        blank=True,
        help_text="SHA-256 de los datos de la constancia, calculado al registrar la devolución.",
    )

    class Meta:
        verbose_name = "préstamo de tablet"
        verbose_name_plural = "préstamos de tablet"
        ordering = ["-reserved_date", "-start_time"]
        constraints = [
            # HU-22, CA3: sin aceptar condiciones no se registra la solicitud.
            models.CheckConstraint(
                condition=models.Q(conditions_accepted=True),
                name="tablet_loan_conditions_accepted",
            ),
            models.CheckConstraint(
                condition=models.Q(due_date__gt=models.F("reserved_date"))
                | models.Q(due_date=models.F("reserved_date"), due_time__gt=models.F("start_time")),
                name="tablet_loan_due_after_start",
            ),
        ]
        indexes = [models.Index(fields=["due_date", "due_time"], name="tablet_loan_due_idx")]

    def __str__(self):
        return f"Préstamo {self.pk} · {self.tablet or 'sin asignar'}"


class DeviceCondition(models.TextChoices):
    GOOD = "GOOD", "Buen estado"
    MINOR_ISSUES = "MINOR_ISSUES", "Con novedades menores"
    DAMAGED = "DAMAGED", "Dañada"


class FormatCondition(models.TextChoices):
    """State of the equipment as the library's receipt format names it."""

    NEW = "NEW", "Nuevo"
    OPTIMAL = "OPTIMAL", "Óptimo"
    OTHER = "OTHER", "Otro"


class LoanDelivery(TimeStampedModel):
    """Registro de la entrega de la tablet al usuario (RF-23)."""

    loan = models.OneToOneField(
        TabletLoan, on_delete=models.CASCADE, related_name="delivery", verbose_name="préstamo"
    )
    delivered_at = models.DateTimeField("fecha y hora de entrega")
    device_condition = models.CharField(
        "estado del equipo", max_length=20, choices=DeviceCondition.choices
    )
    format_condition = models.CharField(
        "estado según el formato", max_length=10, choices=FormatCondition.choices, blank=True
    )
    accessories = models.TextField("accesorios entregados", blank=True)
    observations = models.TextField("observaciones", blank=True)
    signature = models.JSONField(
        "firma del usuario",
        null=True,
        blank=True,
        help_text="Firma electrónica en pantalla: {path, width, height, signed_at}. "
        "Vacía si firmó en papel.",
    )
    responsible_signature = models.JSONField(
        "firma de quien entrega",
        null=True,
        blank=True,
        help_text="Copia de la firma del perfil de quien la registró, tal como estaba ese día.",
    )
    responsible = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="tablet_deliveries",
        verbose_name="responsable",
    )

    class Meta:
        verbose_name = "entrega de tablet"
        verbose_name_plural = "entregas de tablet"

    def __str__(self):
        return f"Entrega · {self.loan}"


class LoanReturn(TimeStampedModel):
    """Registro de la devolución; cierra el préstamo (RF-23)."""

    loan = models.OneToOneField(
        TabletLoan, on_delete=models.CASCADE, related_name="return_record", verbose_name="préstamo"
    )
    returned_at = models.DateTimeField("fecha y hora de devolución")
    device_condition = models.CharField(
        "estado del equipo", max_length=20, choices=DeviceCondition.choices
    )
    accessories = models.TextField("accesorios devueltos", blank=True)
    observations = models.TextField("observaciones", blank=True)
    is_late = models.BooleanField("devolución tardía", default=False)
    late_minutes = models.PositiveIntegerField("minutos de retraso", default=0)
    responsible_signature = models.JSONField(
        "firma de quien recibe",
        null=True,
        blank=True,
        help_text="Copia de la firma del perfil de quien la registró, tal como estaba ese día.",
    )
    responsible = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="tablet_returns",
        verbose_name="responsable",
    )

    class Meta:
        verbose_name = "devolución de tablet"
        verbose_name_plural = "devoluciones de tablet"

    def __str__(self):
        return f"Devolución · {self.loan}"


class IncidentType(models.TextChoices):
    DAMAGE = "DAMAGE", "Daño"
    MISSING_ACCESSORY = "MISSING_ACCESSORY", "Accesorio faltante"
    LATE_RETURN = "LATE_RETURN", "Devolución tardía"
    OVERDUE = "OVERDUE", "Préstamo vencido"
    LOSS = "LOSS", "Pérdida"
    OTHER = "OTHER", "Otra"


class LoanIncident(TimeStampedModel):
    """Novedad detectada en un préstamo."""

    loan = models.ForeignKey(
        TabletLoan, on_delete=models.CASCADE, related_name="incidents", verbose_name="préstamo"
    )
    incident_type = models.CharField("tipo de novedad", max_length=30, choices=IncidentType.choices)
    description = models.TextField("descripción")
    reported_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="reported_incidents",
        verbose_name="reportada por",
        help_text="Vacío cuando la registra el sistema (préstamo vencido).",
    )

    reported_at = models.DateTimeField("fecha del reporte", auto_now_add=True)

    class Meta:
        verbose_name = "novedad de préstamo"
        verbose_name_plural = "novedades de préstamo"
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.get_incident_type_display()} · {self.loan}"
