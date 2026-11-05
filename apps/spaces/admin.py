from django.contrib import admin

from .models import Space, SpaceBlock, SpaceReservation, SpaceSchedule


class SpaceScheduleInline(admin.TabularInline):
    model = SpaceSchedule
    extra = 0


@admin.register(Space)
class SpaceAdmin(admin.ModelAdmin):
    list_display = ["name", "kind", "location", "capacity", "status", "requires_approval"]
    list_filter = ["status", "kind", "location", "requires_approval"]
    search_fields = ["name"]
    inlines = [SpaceScheduleInline]


@admin.register(SpaceReservation)
class SpaceReservationAdmin(admin.ModelAdmin):
    list_display = [
        "space",
        "date",
        "start_time",
        "end_time",
        "estimated_attendees",
        "service_request",
    ]
    list_filter = ["space"]
    date_hierarchy = "date"
    raw_id_fields = ["service_request"]


@admin.register(SpaceBlock)
class SpaceBlockAdmin(admin.ModelAdmin):
    list_display = [
        "space",
        "start_date",
        "end_date",
        "start_time",
        "end_time",
        "created_by",
        "cancelled_at",
    ]
    list_filter = ["space"]
    readonly_fields = ["created_by", "updated_by", "created_at", "updated_at"]

    def save_model(self, request, obj, form, change):
        if not change:
            obj.created_by = request.user
        obj.updated_by = request.user
        super().save_model(request, obj, form, change)
