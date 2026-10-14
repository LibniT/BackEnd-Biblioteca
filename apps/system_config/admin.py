from django.contrib import admin

from .models import AcademicPeriod, AttentionSchedule, GeneralParameter, Holiday


@admin.register(AcademicPeriod)
class AcademicPeriodAdmin(admin.ModelAdmin):
    list_display = ["name", "start_date", "end_date", "is_active"]
    list_filter = ["is_active"]


@admin.register(Holiday)
class HolidayAdmin(admin.ModelAdmin):
    list_display = ["date", "name"]
    date_hierarchy = "date"


@admin.register(AttentionSchedule)
class AttentionScheduleAdmin(admin.ModelAdmin):
    list_display = ["day_of_week", "opening_time", "closing_time", "is_active"]
    list_filter = ["day_of_week", "is_active"]


@admin.register(GeneralParameter)
class GeneralParameterAdmin(admin.ModelAdmin):
    list_display = ["code", "value", "data_type"]
    list_filter = ["data_type"]
    search_fields = ["code", "description"]
