from django.db import models

from apps.core.models import TimeStampedModel


class ServiceCategory(TimeStampedModel):
    """Group of services shown together in the portal (e.g. Espacios, Préstamos)."""

    name = models.CharField("nombre", max_length=100, unique=True)
    slug = models.SlugField("slug", max_length=120, unique=True)
    description = models.TextField("descripción", blank=True)
    order = models.PositiveSmallIntegerField("orden", default=0)

    class Meta:
        ordering = ["order", "name"]
        verbose_name = "categoría de servicio"
        verbose_name_plural = "categorías de servicio"

    def __str__(self) -> str:
        return self.name


class ServiceQuerySet(models.QuerySet):
    def published(self):
        """Services visible in the portal (active or temporarily unavailable)."""
        return self.filter(is_published=True)


class Service(TimeStampedModel):
    """A library service presented in the public portal (RF-01 / HU-01).

    Two independent flags (CU-01, alternative flow 2.1):
    - is_published: the administrator decides whether it appears in the portal at all.
    - is_active: a published service can be temporarily unavailable; the portal
      still lists it, marked as disabled.
    """

    category = models.ForeignKey(
        ServiceCategory,
        verbose_name="categoría",
        on_delete=models.PROTECT,
        related_name="services",
    )
    name = models.CharField("nombre", max_length=150)
    slug = models.SlugField("slug", max_length=160, unique=True)
    summary = models.CharField(
        "resumen", max_length=255, help_text="Texto corto para la tarjeta del portal."
    )
    description = models.TextField("descripción")
    target_audience = models.CharField("público objetivo", max_length=255)
    request_method = models.TextField(
        "forma de solicitud", help_text="Cómo se solicita o accede al servicio."
    )
    schedule = models.TextField("horarios")
    access_url = models.CharField(
        "enlace a la funcionalidad",
        max_length=500,
        blank=True,
        help_text="Ruta interna del frontend (p. ej. /espacios) o URL externa.",
    )
    requires_authentication = models.BooleanField(
        "requiere autenticación",
        default=False,
        help_text="Si está marcado, el frontend redirige al inicio de sesión antes de acceder.",
    )
    is_published = models.BooleanField("publicado", default=True)
    is_active = models.BooleanField(
        "activo",
        default=True,
        help_text="Desmárcalo si el servicio está temporalmente fuera de servicio.",
    )
    order = models.PositiveSmallIntegerField("orden", default=0)

    objects = ServiceQuerySet.as_manager()

    class Meta:
        ordering = ["category__order", "order", "name"]
        verbose_name = "servicio"
        verbose_name_plural = "servicios"

    def __str__(self) -> str:
        return self.name
