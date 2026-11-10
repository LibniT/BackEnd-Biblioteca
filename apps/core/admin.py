from django.contrib import admin

from .models import (
    Permission,
    RequestDocument,
    Role,
    RolePermission,
    ServiceRequest,
    ServiceRequestHistory,
    User,
    UserRole,
)


class UserRoleInline(admin.TabularInline):
    model = UserRole
    fk_name = "user"
    extra = 0
    autocomplete_fields = ("role",)
    readonly_fields = ("assigned_by", "assigned_at")


@admin.register(User)
class UserAdmin(admin.ModelAdmin):
    """Institutional users have no password here: they log in with their University account.
    Technical admin accounts are created with `manage.py createsuperuser`."""

    list_display = ("email", "first_name", "last_name", "user_type", "is_active", "is_staff")
    list_filter = ("user_type", "is_active", "is_staff", "is_superuser")
    search_fields = ("email", "institutional_id", "first_name", "last_name")
    readonly_fields = ("id", "last_login", "created_at", "updated_at")
    fieldsets = (
        (
            "Datos institucionales",
            {
                "fields": (
                    "id",
                    "institutional_id",
                    "email",
                    "first_name",
                    "last_name",
                    "user_type",
                )
            },
        ),
        ("Perfil", {"fields": ("program", "department", "semester", "phone")}),
        ("Acceso", {"fields": ("is_active", "is_staff", "is_superuser", "last_login")}),
        ("Auditoría", {"fields": ("created_at", "updated_at")}),
    )
    inlines = (UserRoleInline,)

    def save_model(self, request, obj, form, change):
        if not change:
            obj.set_unusable_password()
        super().save_model(request, obj, form, change)

    def save_formset(self, request, form, formset, change):
        instances = formset.save(commit=False)
        for instance in instances:
            if isinstance(instance, UserRole) and instance.assigned_by_id is None:
                instance.assigned_by = request.user
            instance.save()
        for obj in formset.deleted_objects:
            obj.delete()
        formset.save_m2m()


class RolePermissionInline(admin.TabularInline):
    model = RolePermission
    extra = 0
    autocomplete_fields = ("permission",)


@admin.register(Role)
class RoleAdmin(admin.ModelAdmin):
    list_display = ("code", "name", "is_active", "updated_at")
    list_filter = ("is_active",)
    search_fields = ("code", "name")
    inlines = (RolePermissionInline,)


@admin.register(Permission)
class PermissionAdmin(admin.ModelAdmin):
    list_display = ("code", "name")
    search_fields = ("code", "name")


class ServiceRequestHistoryInline(admin.TabularInline):
    model = ServiceRequestHistory
    extra = 0
    readonly_fields = ("previous_status", "new_status", "changed_by", "reason", "created_at")
    can_delete = False


class RequestDocumentInline(admin.TabularInline):
    model = RequestDocument
    extra = 0
    autocomplete_fields = ("uploaded_by",)


@admin.register(ServiceRequest)
class ServiceRequestAdmin(admin.ModelAdmin):
    list_display = ("id", "request_type", "requester", "status", "created_at")
    list_filter = ("request_type", "status")
    search_fields = ("requester__email", "requester__first_name", "requester__last_name")
    autocomplete_fields = ("requester", "created_by")
    date_hierarchy = "created_at"
    inlines = (ServiceRequestHistoryInline, RequestDocumentInline)
