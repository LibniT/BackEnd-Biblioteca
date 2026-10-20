from django.urls import path

from .views import (
    SpaceAvailabilityView,
    SpaceDetailView,
    SpaceListView,
    SpaceManageDetailView,
    SpaceManageListView,
    SpaceReservationCreateView,
    SpaceScheduleDetailView,
    SpaceScheduleListView,
    SpaceStatusView,
)

app_name = "spaces"

# Mounted under /api/v1/spaces/ (see config/urls.py). Space catalog: RF-16 / HU-16.
urlpatterns = [
    path("", SpaceListView.as_view(), name="space-list"),
    path("<int:pk>/", SpaceDetailView.as_view(), name="space-detail"),
    path("<int:pk>/availability/", SpaceAvailabilityView.as_view(), name="space-availability"),
    path("manage/", SpaceManageListView.as_view(), name="manage-space-list"),
    path("manage/<int:pk>/", SpaceManageDetailView.as_view(), name="manage-space-detail"),
    path("manage/<int:pk>/status/", SpaceStatusView.as_view(), name="manage-space-status"),
    path(
        "manage/<int:space_pk>/schedules/",
        SpaceScheduleListView.as_view(),
        name="manage-schedule-list",
    ),
    path(
        "manage/<int:space_pk>/schedules/<int:pk>/",
        SpaceScheduleDetailView.as_view(),
        name="manage-schedule-detail",
    ),
    path("reservations/", SpaceReservationCreateView.as_view(), name="reservation-create"),
]
