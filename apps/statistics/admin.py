from django.contrib import admin
from django.db.models import Count

from .models import (
    AcademicEvent,
    PowerBIExport,
    Program,
    ProgramAlias,
    StatisticalRecord,
    normalize_program,
)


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


class ProgramAliasInline(admin.TabularInline):
    model = ProgramAlias
    extra = 1


@admin.register(Program)
class ProgramAdmin(admin.ModelAdmin):
    list_display = ["code", "name", "level", "faculty", "include_in_ranking"]
    search_fields = ["code", "name"]
    inlines = [ProgramAliasInline]
    change_list_template = "admin/statistics/program/change_list.html"

    def get_readonly_fields(self, request, obj=None):
        # The dashboard depends on the codes: they never change once created.
        return ["code"] if obj else []

    def changelist_view(self, request, extra_context=None):
        extra_context = {**(extra_context or {}), "unmatched": unmatched_programs()}
        return super().changelist_view(request, extra_context)


def unmatched_programs() -> list[tuple[str, int]]:
    """Programs in the records that no alias matches (they export as P35), most used first."""
    known = set(ProgramAlias.objects.values_list("alias", flat=True))
    counts = StatisticalRecord.objects.values("program").annotate(total=Count("id"))
    unmatched = [
        (row["program"], row["total"])
        for row in counts
        if normalize_program(row["program"]) not in known
    ]
    return sorted(unmatched, key=lambda item: -item[1])


@admin.register(PowerBIExport)
class PowerBIExportAdmin(admin.ModelAdmin):
    list_display = ["created_at", "user", "date_from", "date_to"]
    date_hierarchy = "created_at"

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        # Audit trail: nobody erases it from the admin.
        return False


@admin.register(AcademicEvent)
class AcademicEventAdmin(admin.ModelAdmin):
    list_display = ["period", "kind", "start_date", "end_date", "description"]
    list_filter = ["kind", "period"]
