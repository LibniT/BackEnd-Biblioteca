from django.contrib import admin

from .models import AdvisoryAppointment, AdvisoryTopic


@admin.register(AdvisoryTopic)
class AdvisoryTopicAdmin(admin.ModelAdmin):
    list_display = ["name", "is_active"]
    list_filter = ["is_active"]
    search_fields = ["name"]


@admin.register(AdvisoryAppointment)
class AdvisoryAppointmentAdmin(admin.ModelAdmin):
    list_display = ["service_request", "topic", "desired_date", "scheduled_date", "attended"]
    list_filter = ["topic", "modality", "attended"]
    date_hierarchy = "desired_date"
    raw_id_fields = ["service_request", "facilitator", "rescheduled_from"]
