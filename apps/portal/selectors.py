"""Read-only queries of the portal module."""

from django.db.models import Prefetch, Q, QuerySet
from django.utils import timezone

from apps.system_config.models import GeneralParameter

from .models import (
    AcademicResource,
    Content,
    ContentStatus,
    ResourceCategory,
    Service,
    ServiceCategory,
)


def published_services() -> QuerySet[Service]:
    return Service.objects.published().select_related("category")


def categories_with_published_services() -> QuerySet[ServiceCategory]:
    """Categories that have at least one published service, each with its
    published services already ordered (CA1)."""
    services = Service.objects.published().order_by("order", "name")
    return (
        ServiceCategory.objects.filter(services__is_published=True)
        .distinct()
        .order_by("order", "name")
        .prefetch_related(Prefetch("services", queryset=services, to_attr="published_services"))
    )


# Explicit order (Meta.ordering plus pk as tiebreaker) so the portal and the reorder
# response always agree, even when two contents share the same `order` (HU-04, CA4).
CONTENT_ORDERING = ("order", "-published_at", "pk")


def published_contents(content_type: str | None = None) -> QuerySet[Content]:
    """Contents visible in the portal, optionally only one kind (HU-04).

    A published content with a future published_at waits until that moment.
    """
    contents = Content.objects.filter(status=ContentStatus.PUBLISHED).filter(
        Q(published_at__isnull=True) | Q(published_at__lte=timezone.now())
    )
    if content_type:
        contents = contents.filter(content_type=content_type)
    return contents.order_by(*CONTENT_ORDERING)


def all_contents() -> QuerySet[Content]:
    """Every content in any status, for the administrator (HU-04)."""
    return Content.objects.order_by(*CONTENT_ORDERING)


# --- Academic resources (HU-03) --------------------------------------------------------


def categories_with_active_resources() -> QuerySet[ResourceCategory]:
    """Categories with at least one active resource, each with its active resources
    already ordered (HU-03)."""
    resources = AcademicResource.objects.filter(is_active=True).order_by("order", "name")
    return (
        ResourceCategory.objects.filter(resources__is_active=True)
        .distinct()
        .order_by("order", "name")
        .prefetch_related(Prefetch("resources", queryset=resources, to_attr="active_resources"))
    )


def all_resources() -> QuerySet[AcademicResource]:
    """Every resource, active or not, for the administrator (HU-03)."""
    return AcademicResource.objects.select_related("category").order_by(
        "category__order", "category__name", "order", "name", "pk"
    )


# --- Self-archiving (HU-11) ------------------------------------------------------------

SELF_ARCHIVE_SLUG = "autoarchivo"
REPOSITORY_URL_PARAMETER = "repository-url"


def self_archive_guide() -> Content | None:
    """The self-archiving page, only once the Library publishes it (CA1)."""
    return published_contents().filter(slug=SELF_ARCHIVE_SLUG).first()


def repository_url() -> str | None:
    """Deposit URL of the Institutional Repository, set in the general parameters (CA2)."""
    parameter = GeneralParameter.objects.filter(code=REPOSITORY_URL_PARAMETER).first()
    return (parameter.value.strip() or None) if parameter else None
