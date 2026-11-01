from django.contrib import admin

from .models import AcademicResource, Content, ResourceCategory, Service, ServiceCategory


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


@admin.register(ResourceCategory)
class ResourceCategoryAdmin(admin.ModelAdmin):
    list_display = ("name", "order")
    list_editable = ("order",)
    search_fields = ("name",)


@admin.register(AcademicResource)
class AcademicResourceAdmin(admin.ModelAdmin):
    list_display = ("name", "category", "requires_authentication", "is_active", "order")
    list_editable = ("is_active", "order")
    list_filter = ("category", "is_active", "requires_authentication")
    search_fields = ("name", "url")


@admin.register(Content)
class ContentAdmin(admin.ModelAdmin):
    list_display = ("title", "content_type", "status", "published_at", "order")
    list_editable = ("status", "order")
    list_filter = ("content_type", "status")
    search_fields = ("title", "body")
    prepopulated_fields = {"slug": ("title",)}
    readonly_fields = ("created_by", "updated_by", "created_at", "updated_at")

    def save_model(self, request, obj, form, change):
        if not change:
            obj.created_by = request.user
        obj.updated_by = request.user
        super().save_model(request, obj, form, change)
