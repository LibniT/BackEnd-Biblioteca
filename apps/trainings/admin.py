from django.contrib import admin

from .models import TrainingLine, TrainingRequest


@admin.register(TrainingLine)
class TrainingLineAdmin(admin.ModelAdmin):
    list_display = ["name", "is_active", "updated_at"]
    list_filter = ["is_active"]
    search_fields = ["name"]


@admin.register(TrainingRequest)
class TrainingRequestAdmin(admin.ModelAdmin):
    list_display = ["service_request", "training_line", "modality", "desired_date", "responsible"]
    list_filter = ["training_line", "modality"]
    autocomplete_fields = ["responsible"]
    raw_id_fields = ["service_request"]
