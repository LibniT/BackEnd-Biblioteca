"""Read-only queries of the portal module."""

from django.db.models import Prefetch, QuerySet

from .models import Content, ContentStatus, Service, ServiceCategory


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
    """Contents visible in the portal, optionally only one kind (HU-04)."""
    contents = Content.objects.filter(status=ContentStatus.PUBLISHED)
    if content_type:
        contents = contents.filter(content_type=content_type)
    return contents.order_by(*CONTENT_ORDERING)


def all_contents() -> QuerySet[Content]:
    """Every content in any status, for the administrator (HU-04)."""
    return Content.objects.order_by(*CONTENT_ORDERING)
