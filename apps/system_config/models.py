import datetime
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import models

from apps.core.db import date_range_constraint, time_range_constraint
from apps.core.models import ActiveModel, DayOfWeek, TimeStampedModel


class AcademicPeriod(ActiveModel):
    """Periodo académico (p. ej. 2026-2) (RF-28)."""

    name = models.CharField("nombre", max_length=50, unique=True)
    start_date = models.DateField("fecha de inicio")
    end_date = models.DateField("fecha de fin")

    class Meta:
        verbose_name = "periodo académico"
        verbose_name_plural = "periodos académicos"
        ordering = ["-start_date"]
        constraints = [date_range_constraint("academic_period_valid_dates")]

    def __str__(self):
        return self.name


class Holiday(TimeStampedModel):
    """Día festivo: no se ofrece para reservas ni citas (HU-28, CA3)."""

    date = models.DateField("fecha", unique=True)
    name = models.CharField("nombre", max_length=150)

    class Meta:
        verbose_name = "día festivo"
        verbose_name_plural = "días festivos"
        ordering = ["date"]

    def __str__(self):
        return f"{self.date} · {self.name}"


class AttentionSchedule(ActiveModel):
    """Horario general de atención de la Biblioteca, por día de la semana (RF-28)."""

    day_of_week = models.PositiveSmallIntegerField("día de la semana", choices=DayOfWeek.choices)
    opening_time = models.TimeField("hora de apertura")
    closing_time = models.TimeField("hora de cierre")

    class Meta:
        verbose_name = "horario de atención"
        verbose_name_plural = "horarios de atención"
        ordering = ["day_of_week", "opening_time"]
        constraints = [
            time_range_constraint(
                "attention_schedule_valid_times", start="opening_time", end="closing_time"
            ),
            models.UniqueConstraint(
                fields=["day_of_week", "opening_time"], name="unique_attention_schedule_start"
            ),
        ]

    def __str__(self):
        return f"{self.get_day_of_week_display()} {self.opening_time}-{self.closing_time}"


class ParameterDataType(models.TextChoices):
    STRING = "STRING", "Texto"
    INTEGER = "INTEGER", "Número entero"
    DECIMAL = "DECIMAL", "Número decimal"
    BOOLEAN = "BOOLEAN", "Sí / No"
    DATE = "DATE", "Fecha"
    TIME = "TIME", "Hora"


_BOOLEAN_VALUES = {
    "true": True,
    "1": True,
    "si": True,
    "sí": True,
    "false": False,
    "0": False,
    "no": False,
}


class GeneralParameter(TimeStampedModel):
    """Parámetro configurable, p. ej. tiempo mínimo de cancelación (RF-28).

    El valor se guarda como texto y se convierte según data_type.
    """

    code = models.SlugField("código", max_length=100, unique=True)
    value = models.TextField("valor")
    description = models.TextField("descripción", blank=True)
    data_type = models.CharField(
        "tipo de dato",
        max_length=20,
        choices=ParameterDataType.choices,
        default=ParameterDataType.STRING,
    )

    class Meta:
        verbose_name = "parámetro general"
        verbose_name_plural = "parámetros generales"
        ordering = ["code"]

    def __str__(self):
        return self.code

    @property
    def typed_value(self):
        raw = self.value.strip()
        if self.data_type == ParameterDataType.INTEGER:
            return int(raw)
        if self.data_type == ParameterDataType.DECIMAL:
            return Decimal(raw)
        if self.data_type == ParameterDataType.BOOLEAN:
            return _BOOLEAN_VALUES[raw.lower()]
        if self.data_type == ParameterDataType.DATE:
            return datetime.date.fromisoformat(raw)
        if self.data_type == ParameterDataType.TIME:
            return datetime.time.fromisoformat(raw)
        return self.value

    def clean(self):
        super().clean()
        try:
            self.typed_value  # noqa: B018
        except (ValueError, KeyError, ArithmeticError) as exc:
            message = f"El valor no es válido para el tipo «{self.get_data_type_display()}»."
            raise ValidationError({"value": message}) from exc
