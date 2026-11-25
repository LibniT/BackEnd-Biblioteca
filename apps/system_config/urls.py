from django.urls import path

from .views import (
    AcademicPeriodDetailView,
    AcademicPeriodListView,
    AttentionScheduleDetailView,
    AttentionScheduleListView,
    CalendarCheckView,
    GeneralParameterDetailView,
    GeneralParameterListView,
    HolidayDetailView,
    HolidayListView,
    RulesView,
)

app_name = "system_config"

# Mounted under /api/v1/config/ (see config/urls.py). RF-28 / HU-28.
urlpatterns = [
    path("periods/", AcademicPeriodListView.as_view(), name="period-list"),
    path("periods/<int:pk>/", AcademicPeriodDetailView.as_view(), name="period-detail"),
    path("holidays/", HolidayListView.as_view(), name="holiday-list"),
    path("holidays/<int:pk>/", HolidayDetailView.as_view(), name="holiday-detail"),
    path("schedules/", AttentionScheduleListView.as_view(), name="schedule-list"),
    path("schedules/<int:pk>/", AttentionScheduleDetailView.as_view(), name="schedule-detail"),
    path("parameters/", GeneralParameterListView.as_view(), name="parameter-list"),
    path("parameters/<slug:code>/", GeneralParameterDetailView.as_view(), name="parameter-detail"),
    path("calendar/check/", CalendarCheckView.as_view(), name="calendar-check"),
    path("rules/", RulesView.as_view(), name="rules"),
]
