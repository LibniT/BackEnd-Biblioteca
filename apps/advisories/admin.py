from django.contrib import admin

from .models import (
    AdvisoryAppointment,
    AdvisorySchedule,
    AdvisoryScheduleDay,
    AdvisoryScheduleException,
    AdvisorySlot,
    AdvisoryTopic,
)


@admin.register(AdvisoryTopic)
class AdvisoryTopicAdmin(admin.ModelAdmin):
    list_display = ["name", "is_active"]
    list_filter = ["is_active"]
    search_fields = ["name"]


class AdvisoryScheduleDayInline(admin.TabularInline):
    model = AdvisoryScheduleDay
    extra = 0


class AdvisoryScheduleExceptionInline(admin.TabularInline):
    model = AdvisoryScheduleException
    extra = 0


@admin.register(AdvisorySchedule)
class AdvisoryScheduleAdmin(admin.ModelAdmin):
    list_display = [
        "topic",
        "facilitator",
        "start_date",
        "end_date",
        "start_time",
        "end_time",
        "is_active",
    ]
    list_filter = ["topic", "modality", "is_active"]
    autocomplete_fields = ["facilitator"]
    inlines = [AdvisoryScheduleDayInline, AdvisoryScheduleExceptionInline]


@admin.register(AdvisorySlot)
class AdvisorySlotAdmin(admin.ModelAdmin):
    list_display = ["schedule", "date", "start_time", "end_time", "capacity", "status"]
    list_filter = ["status", "schedule__topic"]
    date_hierarchy = "date"


@admin.register(AdvisoryAppointment)
class AdvisoryAppointmentAdmin(admin.ModelAdmin):
    list_display = ["service_request", "slot", "attended", "cancelled_at"]
    list_filter = ["attended"]
    raw_id_fields = ["service_request", "slot", "rescheduled_from"]
