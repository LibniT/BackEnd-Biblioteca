from django.contrib import admin

from .models import LoanDelivery, LoanIncident, LoanReturn, Tablet, TabletLoan


@admin.register(Tablet)
class TabletAdmin(admin.ModelAdmin):
    list_display = ["internal_code", "serial", "model", "operational_status"]
    list_filter = ["operational_status"]
    search_fields = ["internal_code", "serial", "model"]


class LoanDeliveryInline(admin.StackedInline):
    model = LoanDelivery
    extra = 0
    autocomplete_fields = ["responsible"]


class LoanReturnInline(admin.StackedInline):
    model = LoanReturn
    extra = 0
    autocomplete_fields = ["responsible"]


class LoanIncidentInline(admin.TabularInline):
    model = LoanIncident
    extra = 0
    autocomplete_fields = ["reported_by"]


@admin.register(TabletLoan)
class TabletLoanAdmin(admin.ModelAdmin):
    list_display = [
        "service_request",
        "tablet",
        "reserved_date",
        "start_time",
        "due_date",
        "due_time",
    ]
    date_hierarchy = "reserved_date"
    autocomplete_fields = ["tablet"]
    raw_id_fields = ["service_request"]
    inlines = [LoanDeliveryInline, LoanReturnInline, LoanIncidentInline]


@admin.register(LoanIncident)
class LoanIncidentAdmin(admin.ModelAdmin):
    list_display = ["loan", "incident_type", "reported_by", "created_at"]
    list_filter = ["incident_type"]
    date_hierarchy = "created_at"
    raw_id_fields = ["loan"]
    autocomplete_fields = ["reported_by"]
