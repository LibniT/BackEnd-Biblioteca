from django.contrib import admin

from .models import StatisticalRecord


@admin.register(StatisticalRecord)
class StatisticalRecordAdmin(admin.ModelAdmin):
    list_display = ["request_type", "user_type", "program", "final_status", "created_at"]
    list_filter = ["request_type", "user_type", "final_status", "modality"]
    date_hierarchy = "created_at"

    def has_add_permission(self, request):
        # Los registros los genera el sistema automáticamente (RF-25).
        return False

    def has_change_permission(self, request, obj=None):
        return False
