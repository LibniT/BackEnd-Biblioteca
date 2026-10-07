from django.contrib import admin

from .models import Notification, NotificationTemplate


@admin.register(NotificationTemplate)
class NotificationTemplateAdmin(admin.ModelAdmin):
    list_display = ["name", "event_type", "request_type", "is_active"]
    list_filter = ["event_type", "request_type", "is_active"]
    search_fields = ["name", "subject"]


@admin.register(Notification)
class NotificationAdmin(admin.ModelAdmin):
    list_display = ["subject", "recipient_email", "status", "attempts", "scheduled_for", "sent_at"]
    list_filter = ["status"]
    search_fields = ["recipient_email", "subject"]
    raw_id_fields = ["user", "service_request"]
