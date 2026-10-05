from django.contrib import admin

from .models import Service, ServiceCategory


class ServiceInline(admin.TabularInline):
    model = Service
    fields = ("name", "is_published", "is_active", "order")
    extra = 0
    show_change_link = True


@admin.register(ServiceCategory)
class ServiceCategoryAdmin(admin.ModelAdmin):
    list_display = ("name", "order")
    list_editable = ("order",)
    prepopulated_fields = {"slug": ("name",)}
    inlines = [ServiceInline]


@admin.register(Service)
class ServiceAdmin(admin.ModelAdmin):
    list_display = (
        "name",
        "category",
        "is_published",
        "is_active",
        "requires_authentication",
        "order",
    )
    list_editable = ("is_published", "is_active", "order")
    list_filter = ("category", "is_published", "is_active", "requires_authentication")
    search_fields = ("name", "summary", "description")
    prepopulated_fields = {"slug": ("name",)}
    fieldsets = (
        (None, {"fields": ("category", "name", "slug", "summary", "order")}),
        (
            "Información para el usuario",
            {"fields": ("description", "target_audience", "request_method", "schedule")},
        ),
        ("Acceso", {"fields": ("access_url", "requires_authentication")}),
        ("Visibilidad", {"fields": ("is_published", "is_active")}),
    )
