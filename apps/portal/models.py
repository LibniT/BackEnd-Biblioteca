from django.db import models

from apps.core.models import ActiveModel, AuditModel, Campus, TimeStampedModel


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


class ResourceCategory(TimeStampedModel):
    """Group of external academic resources (e.g. Bases de datos, Revistas)."""

    name = models.CharField("nombre", max_length=100, unique=True)
    description = models.TextField("descripción", blank=True)
    order = models.PositiveSmallIntegerField("orden", default=0)

    class Meta:
        ordering = ["order", "name"]
        verbose_name = "categoría de recurso"
        verbose_name_plural = "categorías de recurso"

    def __str__(self) -> str:
        return self.name


class AcademicResource(ActiveModel):
    """Direct link to a subscribed database or institutional resource (RF-03 / HU-03)."""

    category = models.ForeignKey(
        ResourceCategory,
        verbose_name="categoría",
        on_delete=models.PROTECT,
        related_name="resources",
    )
    name = models.CharField("nombre", max_length=150)
    description = models.TextField("descripción", blank=True)
    url = models.URLField("enlace", max_length=500)
    requires_authentication = models.BooleanField("requiere autenticación", default=False)
    order = models.PositiveSmallIntegerField("orden", default=0)

    class Meta:
        ordering = ["category__order", "order", "name"]
        verbose_name = "recurso académico"
        verbose_name_plural = "recursos académicos"
        constraints = [
            models.UniqueConstraint(
                fields=["category", "name"], name="unique_resource_name_per_category"
            ),
        ]

    def __str__(self) -> str:
        return self.name


class ContentKind(models.TextChoices):
    NOTICE = "NOTICE", "Aviso"
    NEWS = "NEWS", "Noticia"
    PAGE = "PAGE", "Página informativa"


class ContentStatus(models.TextChoices):
    DRAFT = "DRAFT", "Borrador"
    PUBLISHED = "PUBLISHED", "Publicado"
    HIDDEN = "HIDDEN", "Oculto"


class Content(AuditModel):
    """Notices, news and informative pages of the portal (RF-04 / HU-04).

    Informative pages include the thesis self-archiving guide (RF-11).
    """

    title = models.CharField("título", max_length=200)
    slug = models.SlugField("slug", max_length=220, unique=True)
    content_type = models.CharField("tipo de contenido", max_length=20, choices=ContentKind.choices)
    body = models.TextField("contenido")
    status = models.CharField(
        "estado", max_length=20, choices=ContentStatus.choices, default=ContentStatus.DRAFT
    )
    published_at = models.DateTimeField("fecha de publicación", null=True, blank=True)
    order = models.PositiveSmallIntegerField("orden", default=0)

    class Meta:
        ordering = ["order", "-published_at"]
        verbose_name = "contenido"
        verbose_name_plural = "contenidos"

    def __str__(self) -> str:
        return self.title


# --- Library guides (HU-29) and photos of the home screen (#290) -------------------------


class Guide(AuditModel):
    """A guide the library publishes: written in the app, a link (Drive, a web page) or a
    PDF that the community downloads and reads without connection."""

    title = models.CharField("título", max_length=200)
    description = models.CharField("descripción", max_length=500, blank=True)
    body = models.TextField("contenido", blank=True, help_text="La guía escrita, si la hay.")
    link = models.URLField("enlace", max_length=500, blank=True)
    file = models.FileField("PDF", upload_to="guides/", blank=True)
    file_name = models.CharField("nombre del archivo", max_length=255, blank=True)
    file_size = models.PositiveIntegerField("tamaño del archivo (bytes)", default=0)
    campus = models.CharField("sede", max_length=20, choices=Campus.choices, blank=True)
    is_published = models.BooleanField("publicada", default=False)

    class Meta:
        ordering = ["title", "pk"]
        verbose_name = "guía"
        verbose_name_plural = "guías"

    def __str__(self) -> str:
        return self.title


MAX_PUBLISHED_HOME_PHOTOS = 5


class HomePhoto(AuditModel):
    """A photo of the carousel of the home screen; at most 5 published at once."""

    image = models.ImageField("imagen", upload_to="home/")
    description = models.CharField(
        "descripción", max_length=300, help_text="Para el lector de pantalla."
    )
    order = models.PositiveSmallIntegerField("orden", default=0)
    is_published = models.BooleanField("publicada", default=False)

    class Meta:
        ordering = ["order", "pk"]
        verbose_name = "foto de Inicio"
        verbose_name_plural = "fotos de Inicio"

    def __str__(self) -> str:
        return self.description
