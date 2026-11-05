from django.urls import path

from .views import (
    ReservationApproveView,
    ReservationCancelView,
    ReservationInboxView,
    ReservationManageDetailView,
    ReservationRejectView,
    SpaceAvailabilityView,
    SpaceBlockCancelView,
    SpaceBlockListCreateView,
    SpaceDetailView,
    SpaceListView,
    SpaceManageDetailView,
    SpaceManageListView,
    SpaceReservationCancelView,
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
    path(
        "reservations/<int:request_id>/cancel/",
        SpaceReservationCancelView.as_view(),
        name="reservation-cancel",
    ),
    # Reservation management (HU-19)
    path("manage/reservations/", ReservationInboxView.as_view(), name="manage-reservation-list"),
    path(
        "manage/reservations/<int:pk>/",
        ReservationManageDetailView.as_view(),
        name="manage-reservation-detail",
    ),
    path(
        "manage/reservations/<int:pk>/approve/",
        ReservationApproveView.as_view(),
        name="manage-reservation-approve",
    ),
    path(
        "manage/reservations/<int:pk>/reject/",
        ReservationRejectView.as_view(),
        name="manage-reservation-reject",
    ),
    path(
        "manage/reservations/<int:pk>/cancel/",
        ReservationCancelView.as_view(),
        name="manage-reservation-cancel",
    ),
    # Blocks (HU-20)
    path("blocks/", SpaceBlockListCreateView.as_view(), name="block-create"),
    path("blocks/<int:pk>/cancel/", SpaceBlockCancelView.as_view(), name="block-cancel"),
]
