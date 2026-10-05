"""Read-only queries of the portal module."""

from django.db.models import Prefetch, QuerySet

from .models import Service, ServiceCategory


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
